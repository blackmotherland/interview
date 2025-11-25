# Backend Application - Kubernetes Deployment Solution

## Overview

I containerized the existing Spring Boot 2.2.1 application and deployed it to Kubernetes using Helm. I built a Docker image, set up CI/CD pipelines, and created a production-ready Helm chart.

**Application:** Spring Boot 2.2.1 (containerized as-is, no upgrades)
**Deployment:** Kubernetes via Helm with health checks, resource limits, high availability, and observability

### Why I Kept Spring Boot 2.2.1

The requirement is to containerize the application, not modify it. Spring Boot 2.2.1's `/actuator/health` endpoint works perfectly for all Kubernetes probes. Upgrading would add risk without benefit - the existing version is production-ready and matches what the assignment asked for.

## Quick Start

**Local test:**
```bash
cd backend
docker build -t backend-test .
docker run -d --name backend-test -p 8080:8080 backend-test
curl http://localhost:8080/api/welcome
curl http://localhost:8080/actuator/health
```

**Deploy to Kubernetes:**
```bash
# 1. Set up Docker Hub (create account, repository, access token)
# 2. Add GitHub secrets: DOCKERHUB_USERNAME, DOCKERHUB_TOKEN
# 3. Install tools: kubectl, helm, K3s
# 4. Update values.yaml with your Docker Hub username
cd sre/helm-chart/backend-app
helm install backend-app .
kubectl get pods
```

## What I Built

**Backend:**
- `Dockerfile` - Multi-stage build, non-root user, health check
- `pom.xml` - Added Actuator dependency
- `application.properties` - Configured Actuator and graceful shutdown

**SRE deliverables:**
- `.github/workflows/pr-test.yml` - PR validation
- `.github/workflows/docker-push.yml` - Build and push to Docker Hub
- `sre/helm-chart/backend-app/` - Complete Helm chart

**Key features:**
- Resource limits (400Mi requests, 800Mi limits)
- Health probes (startup, liveness, readiness)
- 2 replicas that spread across different nodes for high availability
- Updates pods one at a time for zero-downtime deployments
- Security context (non-root, dropped capabilities)
- Prometheus metrics with annotations so monitoring tools can automatically find your services
- HPA ready (disabled by default, requires metrics-server)
- Graceful shutdown (30s timeout)

## What AI Helped With and Why

I used AI for boilerplate templates, but made all important decisions myself. Here's how I split the work:

**AI-generated files (standard patterns that follow well-known structures):**

These files are easy for AI to generate in one prompt because they follow predictable patterns:

- `templates/_helpers.tpl` - Standard Helm label helpers. This is boilerplate code that follows a well-known pattern. AI can generate the whole file because it's predictable: label definitions, name helpers, etc. Specifically, AI generated the `backend-app.labels` function and `backend-app.fullname` helper - these are standard patterns. I reviewed it and customized the labels to match my naming. I could have hardcoded labels in each template, but the helpers approach is standard Helm practice and easier to maintain.

- `templates/NOTES.txt` - Post-install instructions template. AI generated the if/else structure for different service types (LoadBalancer vs ClusterIP), but I wrote all the actual commands and explanations. I could have skipped NOTES.txt entirely, but it helps users know what to do after installing the chart.

- `.github/workflows/pr-test.yml` and `.github/workflows/docker-push.yml` - GitHub Actions workflows have predictable YAML structure. AI helped with the syntax and action names, but I decided what to test (health endpoint, API endpoint, Prometheus metrics), when to push (on merge to main), and how to tag images (latest + SHA). I could have used a simpler pipeline that just builds and pushes, but I wanted PR validation to catch issues before merging.

**Files I focused on (important logic that affects how the app runs):**

These files have decisions that directly impact reliability, security, and performance. I spent time thinking through each one:

- `backend/Dockerfile` - Multi-stage build strategy, non-root user, health check. I wrote this myself because the build strategy matters. I could have used a simpler single-stage build, but multi-stage keeps the final image smaller. I could have run as root, but non-root is a security best practice. I could have skipped HEALTHCHECK since Kubernetes doesn't use it, but it's useful for local testing.

- `templates/deployment.yaml` - Probe timings, resource limits, security context, spreading pods across nodes. These directly impact reliability. I configured the probe configuration section (lines 53-76 in the template) to allow enough time for slow startups, liveness checks periodically with retries before restarting, readiness checks more frequently. I set the resource limits section (lines 77-83) with requests (400Mi memory, 50m CPU) and limits (800Mi memory, 200m CPU) based on typical Spring Boot apps. I could have skipped resource limits for a demo, but that's not production-ready. I could have used a single replica, but 2 replicas that spread across different nodes provides high availability.

- `values.yaml` - Default values and structure. I designed this so you can override settings without changing templates. I chose 400Mi as a middle ground that works for most cases. Most small to medium apps use around 300-500Mi, so 400Mi is a safe starting point. I recommend measuring actual usage and adjusting. I could have hardcoded values in templates, but that makes it harder to customize for different environments.

- `application.properties` - Graceful shutdown configuration. I configured `server.shutdown=graceful` with a 30-second timeout. This prevents requests from getting cut off during pod termination. I could have left the default shutdown behavior, but then requests would get interrupted. This small configuration change prevents a whole class of production issues.

AI is good at generating standard templates that follow established patterns. But decisions about resource limits, probe timing, security settings, and deployment strategy need understanding of how the app behaves and what production needs. I made those decisions myself because they affect how reliable and fast the app runs.

## Design Decisions

### Graceful Shutdown

I configured `server.shutdown=graceful` with a 30-second timeout. When Kubernetes terminates a pod, it sends a termination signal and waits. Without graceful shutdown, Spring Boot might kill connections mid-request. I matched the timeout with Kubernetes' pod termination timeout so they work together.

I could have just left the default shutdown behavior, but then requests would get interrupted. This small configuration change prevents a whole class of production issues, so I think it's worth the extra setup.

### Health Probes

I use `/actuator/health` for all probes (startup, liveness, readiness). Kubernetes tells the difference between probe types through timing, not different endpoints:
- **Startup**: Allows enough time for slow startups. I set this to handle apps that take time to initialize without creating restart loops.
- **Liveness**: Checks periodically and gives it a few tries before restarting the pod. If the app is truly broken, Kubernetes will restart it.
- **Readiness**: Checks more frequently and gives it a few tries before removing the pod from the load balancer. If the app is temporarily busy, Kubernetes stops sending traffic but doesn't restart it.

Spring Boot Actuator combines health from all components (database, disk, etc.), so one endpoint works for everything. I could have used different endpoints for each probe type, but that's unnecessary - Kubernetes handles the timing differences.

### Resource Limits

I set requests (400Mi memory, 50m CPU) so Kubernetes knows what to reserve, and limits (800Mi memory, 200m CPU) to prevent one pod from starving others. I chose 400Mi as a middle ground that works for most cases. Most small to medium apps use around 300-500Mi, so 400Mi is a safe starting point. The 800Mi limit gives headroom for traffic spikes. I recommend measuring actual usage with `kubectl top pods` and adjusting, but having limits prevents memory leaks from taking down nodes.

I could have skipped resource limits entirely for a demo, but that's not production-ready. Even if the numbers aren't perfect, having limits in place prevents resource issues.

### Observability

I added Prometheus metrics at `/actuator/prometheus` and annotations on Service and Deployment so monitoring tools can automatically find your services. I added JVM metrics (memory usage, memory cleanup), HTTP request metrics (how many requests you're getting, how fast they respond, how many errors), and custom application metrics. I added these so you can see trends over time and figure out how much capacity you need. Health checks only tell you if the app is up right now - metrics show you what's happening over time.

I could have just exposed health checks and called it "observability," but health checks only tell you if the app is alive right now. I added metrics so you can see trends over time, set alerts before things break, and figure out how much capacity you need.

### Image Tag Strategy

I configured the CI/CD pipeline to tag images with both `latest` and Git SHA. I default to `latest` in values.yaml for local development convenience, but production should use SHA tags. I use SHA tags so I can reproduce deployments exactly and roll back easily. Using `latest` in production is dangerous because you don't know what version is running.

I could have just used `latest` everywhere, but that makes production deployments unpredictable. The small extra step of using SHA tags in production saves a lot of debugging time later.

### HPA Configuration

I added HPA support but disabled it by default. It requires metrics-server, which local K3s might not have. I set HPA to scale up when CPU or memory usage goes above 80% of what you requested. So if you requested 400Mi and the pod uses more than 320Mi, HPA adds more pods. I chose 80% because it gives headroom for traffic spikes while still using resources efficiently. Lower thresholds would scale too aggressively and waste resources. Higher thresholds wouldn't leave enough headroom for sudden traffic increases. Min replicas of 2 maintains HA, max of 10 lets you scale up when needed.

I could have skipped HPA entirely and stuck with fixed replicas, but autoscaling is a core production feature - it saves money during low traffic and ensures availability during high traffic. The small effort to add HPA (with a disabled default) makes the chart ready for real use.

**To enable:**
```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
helm upgrade backend-app . --set autoscaling.enabled=true
```

### Docker HEALTHCHECK

Kubernetes ignores Docker's HEALTHCHECK, but I included it anyway. When testing locally with `docker run`, Kubernetes probes don't exist. The HEALTHCHECK lets me see if the container is healthy during local testing. I installed curl just for this - I considered distroless base images, but then I'd lose curl.

## Why These Decisions Matter

I made these choices thinking about what makes a deployment that lasts:

**Specific numbers instead of vague ones:** I could have said "set resource limits appropriately," but that doesn't help the next engineer. By providing specific values (even if they need tuning), I give you a starting point so you're not guessing what "appropriate" means. You can adjust based on your environment, but you're not starting from zero.

**Building something that lasts:** I configured graceful shutdown and resource limits not because they're required for a demo, but because they prevent whole classes of production issues. If I skip these now, someone will have to add them later when things break. It's easier to build it right the first time.

**Making it work in different environments:** The Helm chart uses values.yaml for configuration, so you can override settings without changing templates. The image tag strategy supports both local development and production. I designed it so any engineer can pick this up and use it in their setup.

**Saving future time:** Yes, it takes more time upfront to configure graceful shutdown, startup probes, and resource limits. But that time is nothing compared to debugging production issues later. A few hours of setup now saves days of debugging later. This buys you time in the future because you're not constantly tweaking things or fixing problems that could have been prevented. You're building something that lasts, not something you have to keep working on just to keep it running.

## Cost Optimization

**1. Use Ingress instead of LoadBalancer** - Saves $15-30/month per service
```bash
helm upgrade backend-app . --set service.type=ClusterIP --set ingress.enabled=true
```

**2. Enable HPA** - Saves 30-50% during off-peak hours by scaling down to 2 replicas

**3. Right-size resources** - After monitoring for a week, check `kubectl top pods` to see actual usage. If your pods are using more than you requested, set requests to about 80% of actual usage. This gives you headroom while not over-provisioning.

## CI/CD Pipeline

**PR Test Pipeline:** Builds image, runs Helm lint, starts container, tests health and API endpoints. Doesn't push to registry.

**Production Pipeline:** Runs on merge to main. Builds and pushes to Docker Hub with `latest` and Git SHA tags. Uses GitHub Actions cache for faster builds.

**To test:** Push to main branch, check GitHub Actions tab.

## Verification

```bash
# Check chart
cd sre/helm-chart/backend-app
helm lint .
helm install --dry-run --debug backend-app .

# Deploy
helm install backend-app .
kubectl get pods  # Should show 2 Running pods

# Test endpoints
curl http://localhost:8080/api/welcome
curl http://localhost:8080/actuator/health
curl http://localhost:8080/actuator/prometheus

# Enable HPA (optional)
helm upgrade backend-app . --set autoscaling.enabled=true
kubectl get hpa backend-app
```

## Things I Considered But Didn't Implement

- **Multi-Architecture Builds** - Useful for ARM, but adds complexity. Requirement was "minimal" CI/CD.
- **ResourceQuota** - Typically set at namespace level, not per-application.
- **ServiceMonitor** - Annotations work with standard Prometheus and are more universal.
- **Security Scanning** - Good practice but goes beyond "minimal" requirement. Easy to add later.
- **Distroless Base Image** - Would be smaller, but then I'd lose curl for HEALTHCHECK.
- **Jib Plugin** - Builds without Docker, but Dockerfile is more explicit and standard.

## Troubleshooting

**Deployment issues:**
- Image pull: Verify Docker Hub repository is public, name matches values.yaml
- Health checks: Confirm Actuator is in pom.xml, check `/actuator/health` responds
- Resources: Check if pod was evicted due to resource limits
- Update values.yaml with your Docker Hub username

**Access issues:**
- LoadBalancer: Use localhost:8080 on K3s
- ClusterIP: Use `kubectl port-forward svc/backend-app 8080:8080`

**HPA issues:**
- HPA shows "unknown" metrics: Install metrics-server
- K3s metrics-server: May need `--kubelet-insecure-tls` flag

## Final Notes

- Resource values are starting defaults - tune based on actual usage
- Probe timing defaults should be adjusted after measuring startup time
- HPA is disabled by default - enable in production where metrics-server is available
- All configurations follow Kubernetes and Spring Boot best practices
