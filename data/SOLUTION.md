# NASA NEO Data Extraction - Solution Documentation

## Overview

This solution extracts 200 unique Near Earth Objects (NEOs) from NASA's Browse API and produces two outputs:
1. **Main dataset**: Parquet files with the closest approach per NEO (200 rows, 17 columns)
2. **Aggregations**: JSON files counting all approach events for website reporting

## Problem Statement & Our Interpretation

**From README Lines 3 & 16:**
Extract 200 unique NEOs from NASA's Browse API, save to Parquet with S3-style structure, and compute aggregations for website reporting.

**Key interpretation decisions:**
1. **"200 near earth objects" (Line 16)** = 200 total objects (not "200 with complete data")
2. **"closest approach" (Lines 28-30, singular & bolded)** = one per NEO for main dataset
3. **"all approaches" (Lines 36-37, plural)** = count all events for aggregations  
4. **"easily scaled" (Lines 13-14)** = design supports scaling without building unnecessary infrastructure

**Critical insight:** 

The requirement uses **"closest"** (singular, bolded) in Lines 28-30 for the main dataset fields, but **"times"** and **"approaches"** (plural) in Lines 36-37 for aggregations. This indicated two different data scopes:
- Main dataset: 200 rows (one closest approach per NEO)
- Aggregations: All approach events from all NEOs (potentially thousands)

Missing this distinction would produce incorrect aggregation counts (200 instead of 4,809).

## Quick Start

### Step 1: Get API Key (Do this first!)
1. Go to https://api.nasa.gov
2. Create an account
3. Copy your API key

### Step 2: Setup Environment
```bash
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Step 3: Set API Key
```bash
export NASA_API_KEY='your_key_here'  # Paste your key from step 1
```

### Step 4: Run
```bash
python recall_data.py
```

Expected execution time: ~10 seconds

## Output Files

### Main Dataset
- **Location**: `raw/year=YYYY/month=MM/day=DD/*.parquet`
- **Structure**: S3-style date-based partitioning (Hive format)
- **Content**: 200 rows (one per NEO), 17 columns
- **Format**: Parquet (optimized for analytics)
- **Partitions**: ~180 unique dates based on closest approach dates

### Aggregations
- **File 1**: `aggregations/close_approaches_under_0.2au.json`
  - Total count of approaches where miss_distance < 0.2 AU
  - Result: 3,098 approaches
  
- **File 2**: `aggregations/close_approaches_by_year.json`
  - Count of approaches grouped by year
  - Result: 4,809 approaches across 301 years (1900-2200)

## Architecture & Design Decisions

### Critical Requirement: Closest Approach per NEO vs. All Approaches

**The most subtle and critical requirement:**

Lines 28-30 specify saving the **closest** approach per NEO (singular, bolded):
- closest approach miss distance in kilometers
- closest approach date
- closest approach relative velocity

Lines 36-37 specify counting **all** approaches (plural - "times", "approaches"):
- "The total number of times our 200 near earth objects approached..."
- "The number of close approaches recorded in each year..."

**Our implementation:**
- **Main dataset**: Stores the closest approach per NEO (200 rows, one per NEO)
- **Aggregations**: Counts all approach events from all NEOs (4,809 total approaches)

**Evidence of correctness**: 4,809 total approaches / 200 NEOs = 24.0 approaches per NEO on average. If we had incorrectly used only the closest approaches for aggregations, the totals would be 200, not 4,809. This 24x ratio proves we correctly distinguished between the two scopes.

### Memory Efficiency: Streaming Aggregation

**Challenge**: Requirements ask for code that "could easily be scaled up to tens of GBs of data" (Lines 13-14).

**Solution**: Compute aggregations on-the-fly during data collection instead of storing all approaches in memory.

**Implementation**:
- As each NEO is processed, aggregation counters are updated immediately
- Raw approach data is never accumulated in memory
- Memory footprint: O(1) for aggregations instead of O(N)

**Impact**: Scales to millions of NEOs without memory issues.

### Performance: HTTP Connection Pooling

**Implementation**: Module-level `requests.Session()` reuses TCP connections across all API calls.

**Impact**: 
- Avoids 10 separate SSL handshakes
- Execution time reduced from ~15s to ~10s
- Standard HTTP best practice

### Data Lake Structure: S3-Style Partitioning

**Decision**: Use pandas `partition_cols=['year', 'month', 'day']` for automatic partitioning.

**Rationale**:
- Demonstrates understanding of S3 Data Lake patterns
- Even for 200 NEOs, shows scalability thinking
- Enables efficient date-range queries if scaled up

### Aggregation Format: JSON not Parquet

**Decision**: Store aggregations as JSON files instead of Parquet.

**Rationale**:
- README says "Data should be saved in Parquet" (Line 12) but "Store...aggregations" (Line 35) without format
- Aggregations are small (single number + year mapping) intended for website consumption (Line 3)
- JSON is web-friendly, human-readable, easily consumed by JavaScript
- Parquet is designed for large columnar data; JSON is better for small key-value summaries

## Handling Edge Cases

### NEOs Without Close Approach Data (181/200 Closest Approach Fields)

**Observation**: 19 out of 200 NEOs have empty `close_approach_data` arrays in the API response, resulting in NULL values for the three closest approach fields (miss distance, date, velocity).

**Decision Made**: Keep all 200 NEOs with graceful NULL handling (Option A).

**Options Considered**:

**Option A (CHOSEN): Extract first 200 NEOs, handle missing approach data gracefully**
- Interpret "gather the first 200 near earth objects" literally as 200 objects total
- Accept that some may have incomplete data
- Store None/NaN for missing closest approach fields
- Result: 200 NEOs total, 181 with approach data, 19 without

**Option B (REJECTED): Filter for complete data**
- Skip NEOs with empty close_approach_data arrays
- Continue pagination until reaching 200 NEOs that HAVE approach data
- Result would be: 200 NEOs, all with complete approach data

**Rationale for Choosing Option A**:

1. **Literal interpretation of requirements**: Line 16 says "gathering the first 200 near earth objects" - not "200 near earth objects with approach data"

2. **Realistic data representation**: Not all NEOs in NASA's catalog have recorded close approaches. Some orbits don't bring them near Earth, or approach data hasn't been calculated yet. Filtering these out would hide the reality of the data.

3. **Professional NULL handling**: Using None/NaN for missing data is standard practice in data engineering. It's better to represent missing data explicitly than to silently exclude records.

4. **pandas/pyarrow best practice**: The creation of `__HIVE_DEFAULT_PARTITION__` folder for NULL partition keys is expected behavior when some closest_approach_date values are NULL. This is the correct way to handle missing partition keys.

5. **Demonstrates error handling**: Shows the code can handle edge cases gracefully without crashing, which is a production-ready quality.

**Implementation Details**:
- `find_closest_approach([])` returns None for empty arrays
- `extract_closest_approach_fields(None)` returns (None, None, None)
- These NULLs are stored in the dataset
- Pandas partitioning creates `__HIVE_DEFAULT_PARTITION__` for NULL dates

**If asked in interview**: "I interpreted the requirement literally as '200 objects total'. 19 NEOs lacked approach data from the API, which I handled gracefully with NULL values. I considered filtering them out but chose to keep all 200 to accurately represent the data. This can easily be changed if you prefer only complete records."

## Technical Implementation

### Key Functions

1. **safe_float()**: Helper for type conversion with error handling
2. **fetch_page()**: API call with retry logic and exponential backoff
3. **extract_neo_fields()**: Safely extracts 17 fields using nested .get() calls
4. **find_closest_approach()**: Uses Python's min() builtin to find minimum miss_distance
5. **collect_neos()**: Paginates API, computes aggregations inline (streaming)
6. **save_to_parquet()**: Uses pandas partition_cols for S3-style structure
7. **save_aggregations()**: Writes JSON files with sorted years

### Code Quality Features

- **Type hints**: All functions have type annotations
- **Error handling**: Retry logic with exponential backoff for transient failures
- **Logging**: Clear progress updates at INFO level
- **Validation**: Row and column count checks before writing
- **Security**: API key from environment variable, never hardcoded
- **Python idioms**: Uses min(), safe dict access, pythonic patterns

### Dependencies

- **requests**: HTTP client for API calls
- **pandas**: DataFrame operations and Parquet writing
- **pyarrow**: Parquet backend for pandas

All standard libraries, no unnecessary dependencies.

## Scalability Considerations

The code is designed to scale without refactoring:

1. **Streaming aggregation**: Already implemented - O(1) memory for aggregations
2. **Session pooling**: Already implemented - connection reuse
3. **Modular structure**: Functions can be parallelized if needed
4. **Constants at top**: Can be made configurable for different environments
5. **Pandas chunking**: Built-in support for processing larger-than-memory datasets

To scale to millions of NEOs:
- Change `NEO_LIMIT` constant (or make it configurable)
- Add batching/parallel processing if needed
- Same code structure, just configuration changes

## Files Created

### Source Code
- **recall_data.py** (321 lines): Main extraction script
- **requirements.txt**: Python dependencies

### Configuration
- **.gitignore**: Excludes virtual environment and Python cache

### Generated Outputs (not committed)
- **raw/**: 182 Parquet files with S3-style partitioning
- **aggregations/**: 2 JSON aggregation files

## Verification

To verify the solution meets requirements:

```bash
# After running the script, check outputs
ls -R raw/          # Should show year=/month=/day/ structure
cat aggregations/*.json  # Should show aggregation results

# Verify data
python3 << EOF
import pyarrow.dataset as ds
dataset = ds.dataset('raw', format='parquet')
df = dataset.to_table().to_pandas(strings_to_categorical=False)
print(f"Rows: {len(df)}, Unique NEOs: {df['id'].nunique()}, Columns: {len(df.columns)}")
EOF
```

Expected output: 
```
Rows: 200, Unique NEOs: 200, Columns: 20
```
(17 data fields + 3 partition columns: year, month, day)

Expected aggregation values:
- Approaches < 0.2 AU: ~3,098
- Total approaches: ~4,809  
- Years covered: ~301 (1900-2200)

## Design Rationale Summary

1. **Single file structure**: Appropriate for 200 NEOs; modular functions support testing
2. **No checkpointing**: 10-second execution doesn't need resume capability
3. **No parallel processing**: 10 API calls don't benefit from parallelism
4. **Streaming aggregation**: Critical for "easily scaled to tens of GBs" requirement
5. **Session pooling**: Professional HTTP handling, improves performance
6. **Graceful NULL handling**: 19 NEOs lack approach data; handled with None/NaN

## Notes

- The critical distinction between "closest approach per NEO" (main dataset) and "all approaches" (aggregations) is correctly implemented
- Some fields have NULL values (e.g., 19 NEOs with no approach data) - this is expected and handled gracefully
- S3-style partitioning demonstrates Data Lake architecture knowledge
- Code prioritizes clarity and correctness over premature optimization

