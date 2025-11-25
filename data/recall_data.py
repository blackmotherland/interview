"""
NASA Near Earth Object (NEO) Data Extraction Script

Extracts 200 unique NEOs from NASA's Browse API and produces:
1. Main dataset: Parquet files with closest approach per NEO (200 rows, 17 columns)
2. Aggregations: JSON files counting all approach events for website reporting
"""

import os
import json
import logging
import time
from typing import Dict, List, Tuple, Optional
import requests
import pandas as pd

# Configuration
API_KEY = os.getenv('NASA_API_KEY')
if not API_KEY:
    raise ValueError(
        "NASA_API_KEY environment variable must be set.\n"
        "Get your key at https://api.nasa.gov\n"
        "Then set it with: export NASA_API_KEY='your_key_here'"
    )

BASE_URL = 'https://api.nasa.gov/neo/rest/v1/neo/browse'
NEO_LIMIT = 200
OUTPUT_DIR = '.'

# API parameters
MAX_RETRIES = 3
REQUEST_TIMEOUT = 30
PAGE_SIZE = 20
EXPECTED_COLUMNS = 17

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Module level session for connection pooling
session = requests.Session()


def safe_float(value) -> Optional[float]:
    """Convert value to float, returning None if conversion fails."""
    try:
        return float(value) if value else None
    except (ValueError, TypeError, AttributeError):
        return None


def fetch_page(page: int, size: int = PAGE_SIZE) -> Optional[Dict]:
    """
    Fetch a single page from the Browse API using the global session.
    Returns None if request fails after retries.
    """
    params = {
        'page': page,
        'size': size,
        'api_key': API_KEY
    }
    
    for attempt in range(MAX_RETRIES):
        try:
            response = session.get(BASE_URL, params=params, timeout=REQUEST_TIMEOUT)
            
            if response.status_code == 200:
                return response.json()
            elif response.status_code == 429:
                wait_time = 2 ** attempt
                logger.warning(f"Rate limited. Waiting {wait_time}s before retry...")
                time.sleep(wait_time)
            else:
                logger.error(f"API returned status {response.status_code}")
                return None
                
        except requests.exceptions.RequestException as e:
            logger.warning(f"Request failed (attempt {attempt + 1}/{MAX_RETRIES}): {e}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(2 ** attempt)
    
    logger.error(f"Failed to fetch page {page} after {MAX_RETRIES} attempts")
    return None


def extract_neo_fields(neo: Dict) -> Dict:
    """
    Extract 17 required fields from a NEO object.
    Returns flat dictionary with proper field names.
    """
    # Safely get nested values
    estimated_diameter = neo.get('estimated_diameter', {}).get('meters', {})
    orbital_data = neo.get('orbital_data', {})
    
    return {
        'id': neo.get('id'),
        'neo_reference_id': neo.get('neo_reference_id'),
        'name': neo.get('name'),
        'name_limited': neo.get('name_limited'),
        'designation': neo.get('designation'),
        'nasa_jpl_url': neo.get('nasa_jpl_url'),
        'absolute_magnitude_h': neo.get('absolute_magnitude_h'),
        'is_potentially_hazardous_asteroid': neo.get('is_potentially_hazardous_asteroid'),
        'minimum_estimated_diameter_meters': estimated_diameter.get('estimated_diameter_min'),
        'maximum_estimated_diameter_meters': estimated_diameter.get('estimated_diameter_max'),
        'first_observation_date': orbital_data.get('first_observation_date'),
        'last_observation_date': orbital_data.get('last_observation_date'),
        'observations_used': orbital_data.get('observations_used'),
        'orbital_period': orbital_data.get('orbital_period'),
        # Closest approach fields will be added by find_closest_approach
        'closest_approach_miss_distance_kilometers': None,
        'closest_approach_date': None,
        'closest_approach_relative_velocity_kps': None,
    }


def find_closest_approach(close_approach_data: List[Dict]) -> Optional[Dict]:
    """
    Find the closest approach from a list of approaches.
    Returns the approach with minimum miss_distance.astronomical.
    
    Critical: Main dataset stores closest approach per NEO.
    Aggregations use all approaches.
    """
    if not close_approach_data:
        return None
    
    def get_distance(approach):
        astronomical = approach.get('miss_distance', {}).get('astronomical')
        return safe_float(astronomical) or float('inf')
    
    return min(close_approach_data, key=get_distance, default=None)


def extract_closest_approach_fields(approach: Optional[Dict]) -> Tuple[Optional[float], Optional[str], Optional[float]]:
    """
    Extract the 3 closest approach fields.
    Returns (miss_distance_km, date, velocity_kps)
    """
    if not approach:
        return None, None, None
    
    miss_distance = approach.get('miss_distance', {})
    relative_velocity = approach.get('relative_velocity', {})
    
    distance_km = safe_float(miss_distance.get('kilometers'))
    velocity_kps = safe_float(relative_velocity.get('kilometers_per_second'))
    date = approach.get('close_approach_date')
    
    return distance_km, date, velocity_kps


def collect_neos(limit: int = 200) -> Tuple[List[Dict], int, Dict]:
    """
    Collect NEOs from Browse API until reaching the limit.
    Computes aggregations on-the-fly.
    Returns (neo_records, count_under_threshold, year_counts).
    """
    unique_ids = set()
    neo_records = []
    
    # Aggregation counters
    count_under_threshold = 0
    year_counts = {}
    
    page = 0
    
    while len(unique_ids) < limit:
        logger.info(f"Fetching page {page}... ({len(unique_ids)}/{limit} NEOs collected)")
        
        page_data = fetch_page(page)
        if not page_data:
            logger.error(f"Failed to fetch page {page}")
            break
        
        neos = page_data.get('near_earth_objects', [])
        if not neos:
            logger.info("No more NEOs available")
            break
        
        for neo in neos:
            neo_id = neo.get('id')
            if neo_id and neo_id not in unique_ids:
                unique_ids.add(neo_id)
                
                # Extract base fields
                record = extract_neo_fields(neo)
                
                # Find and add closest approach
                close_approach_data = neo.get('close_approach_data', [])
                closest = find_closest_approach(close_approach_data)
                distance_km, date, velocity_kps = extract_closest_approach_fields(closest)
                
                record['closest_approach_miss_distance_kilometers'] = distance_km
                record['closest_approach_date'] = date
                record['closest_approach_relative_velocity_kps'] = velocity_kps
                
                neo_records.append(record)
                
                # Stream aggregations immediately
                for approach in close_approach_data:
                    # Aggregation 1: approaches < 0.2 AU
                    astronomical = approach.get('miss_distance', {}).get('astronomical')
                    distance = safe_float(astronomical)
                    if distance and distance < 0.2:
                        count_under_threshold += 1
                    
                    # Aggregation 2: counts per year
                    date_str = approach.get('close_approach_date')
                    if date_str and len(date_str) >= 4:
                        try:
                            year = int(date_str[:4])
                            year_counts[year] = year_counts.get(year, 0) + 1
                        except (ValueError, TypeError):
                            continue
                
                if len(unique_ids) >= limit:
                    logger.info(f"Reached limit of {limit} unique NEOs")
                    break
        
        page += 1
    
    logger.info(f"Collected {len(neo_records)} NEOs")
    return neo_records, count_under_threshold, year_counts


def save_to_parquet(neo_records: List[Dict]):
    """
    Save NEO records to Parquet with S3-style date partitioning.
    """
    df = pd.DataFrame(neo_records)
    
    logger.info(f"Dataset shape: {df.shape}")
    logger.info(f"Columns: {list(df.columns)}")
    
    if len(df) != NEO_LIMIT:
        logger.warning(f"Expected {NEO_LIMIT} rows, got {len(df)}")
    
    if len(df.columns) != EXPECTED_COLUMNS:
        logger.warning(f"Expected {EXPECTED_COLUMNS} columns, got {len(df.columns)}")
    
    df['closest_approach_date'] = pd.to_datetime(df['closest_approach_date'])
    df['year'] = df['closest_approach_date'].dt.year
    df['month'] = df['closest_approach_date'].dt.month
    df['day'] = df['closest_approach_date'].dt.day
    
    # Save with S3-style partitioning
    output_path = os.path.join(OUTPUT_DIR, 'raw')
    logger.info(f"Writing Parquet to {output_path} with date partitioning...")
    
    df.to_parquet(
        output_path,
        partition_cols=['year', 'month', 'day'],
        index=False,
        engine='pyarrow'
    )
    
    logger.info(f"Parquet files written successfully")


def save_aggregations(count_under_threshold: int, year_counts: Dict):
    """
    Save aggregations to JSON files for website consumption.
    """
    aggregations_dir = os.path.join(OUTPUT_DIR, 'aggregations')
    os.makedirs(aggregations_dir, exist_ok=True)
    
    # Aggregation 1: Total approaches under 0.2 AU
    agg1 = {
        'total_approaches_under_0.2au': count_under_threshold,
        'threshold_au': 0.2,
        'data_source': '200 NEOs from NASA Browse API'
    }
    
    with open(os.path.join(aggregations_dir, 'close_approaches_under_0.2au.json'), 'w') as f:
        json.dump(agg1, f, indent=2)
    
    # Aggregation 2: Approaches by year
    sorted_years = dict(sorted(year_counts.items()))
    agg2 = {
        'years': sorted_years,
        'total_approaches': sum(year_counts.values()),
        'year_range': f"{min(year_counts.keys())} to {max(year_counts.keys())}" if year_counts else "N/A"
    }
    
    with open(os.path.join(aggregations_dir, 'close_approaches_by_year.json'), 'w') as f:
        json.dump(agg2, f, indent=2)
    
    logger.info(f"Aggregation 1: {count_under_threshold} approaches under 0.2 AU")
    logger.info(f"Aggregation 2: {len(year_counts)} unique years")
    logger.info(f"Aggregations saved to {aggregations_dir}")


def main():
    """
    Main execution function.
    """
    logger.info("Starting NASA NEO data extraction")
    logger.info(f"Target: {NEO_LIMIT} unique NEOs")
    
    neo_records, count_under_threshold, year_counts = collect_neos(NEO_LIMIT)
    
    if len(neo_records) < NEO_LIMIT:
        logger.warning(f"Collected {len(neo_records)} NEOs out of {NEO_LIMIT} requested")
    
    save_to_parquet(neo_records)
    
    # Save aggregations (computed on-the-fly)
    save_aggregations(count_under_threshold, year_counts)
    
    logger.info("Extraction complete!")
    logger.info(f"- Main dataset: {len(neo_records)} NEOs saved to Parquet")
    logger.info(f"- Aggregations: Processed approach data efficiently")


if __name__ == '__main__':
    main()
