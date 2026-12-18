# Voting Pipeline Cloud

**CSC418 – DevOps for Cloud Computing | Lab Project**  
*Design and Implementation of an Automated, Scalable, and Resilient Microservices-Based Application Deployment and Monitoring System*

---

## Architecture Overview

`voting-pipeline-cloud` is a lightweight 3-microservice Python/Flask cloud voting application backed by PostgreSQL with persistent Kubernetes storage (PV + PVC), automated through an 8-stage Jenkins CI/CD pipeline, and monitored with Prometheus + Grafana + `kube-state-metrics`.

```text
                Browser / Selenium WebDriver / Locust
                                 │
                                 ▼  (NodePort :30080)
                    ┌─────────────────────────┐
                    │    frontend-service     │  Flask Web UI (:5000)
                    │  (Replicas: 2, /metrics)│
                    └───────┬─────────┬───────┘
                       HTTP │         │ HTTP
                            ▼         ▼
       ┌─────────────────────────┐   ┌──────────────────────────┐
       │      vote-service       │◄──┤     results-service      │
       │   Flask REST API (:5001)│   │  Flask Analytics (:5002) │
       │  HPA: 1 → 5 pods (CPU)  │   │   (/api/results, /metrics)│
       └────────────┬────────────┘   └────────────┬─────────────┘
                    │ SQL                         │ SQL
                    ▼                             ▼
                  ┌─────────────────────────────────┐
                  │       PostgreSQL 16 (:5432)     │
                  │    PersistentVolume + PVC (2Gi) │
                  └─────────────────────────────────┘
```

### Microservices
1. **`vote-service`** (`services/vote-service/`): Manages poll creation, poll retrieval, and vote submission (`POST /api/votes`) with cryptographic SHA-256 voter receipt hashing. Persists data to PostgreSQL and serves as the Horizontal Pod Autoscaler (HPA) scaling target.
2. **`results-service`** (`services/results-service/`): Queries PostgreSQL vote aggregates and communicates over HTTP with `vote-service` to compute live vote percentages, totals, and poll leaders.
3. **`frontend-service`** (`services/frontend-service/`): Interactive web UI communicating with both `vote-service` and `results-service`. Displays live `APP_VERSION` and serving pod hostname for rolling-update and fault-tolerance verification.
4. **Observability Instrumentation**: Every microservice exposes `/health` and Prometheus `/metrics` (`http_requests_total`, `http_request_duration_seconds`, `votes_cast_total`, `polls_created_total`).

---

## Project Structure

```text
voting-pipeline-cloud/
├── Jenkinsfile                       # 8-stage CI/CD pipeline (Webhook -> Build -> Unit Test -> DockerHub -> Selenium -> K8s -> Monitoring -> Cleanup)
├── docker-compose.test.yml           # Ephemeral stack + Selenium Chrome for Stage 5 functional tests
├── services/
│   ├── vote-service/                 # Microservice 1 + Dockerfile + pytest unit tests
│   ├── results-service/              # Microservice 2 + Dockerfile + pytest unit tests
│   └── frontend-service/             # Microservice 3 + templates/static + Dockerfile + pytest unit tests
├── tests/functional/                 # Stage 5: Selenium WebDriver E2E tests + automatic failure screenshots
├── k8s/
│   ├── base/                         # Stage 6: Namespace, ConfigMap/Secret, PV/PVC, Postgres, 3 Services, HPA
│   └── monitoring/                   # Stage 7: kube-state-metrics, Prometheus, auto-provisioned Grafana dashboard
├── load-tests/                       # Stage 7c: Locust workload generator
├── scripts/
│   ├── setup-ec2.sh                  # Automated Ubuntu AWS EC2 setup (Docker, Minikube, kubectl, Jenkins, Locust)
│   ├── demo_hpa_scaling.sh           # Stage 6b: HPA scaling demonstration
│   ├── demo_fault_tolerance.sh       # Stage 6c: Pod termination & auto-recovery verification
│   ├── demo_rolling_update.sh        # Stage 6d: Zero-downtime rolling update verification
│   └── run_load_evaluation.sh        # Stage 7c: Locust normal vs high load (before & after HPA)
└── docs/
    └── AWS_EC2_AND_JENKINS_GUIDE.md  # Full EC2/Jenkins/Webhook setup & technical report checklist
```

---

## Quick Start

### Run Unit Tests Locally
```bash
pip install -r services/vote-service/requirements.txt -r services/results-service/requirements.txt -r services/frontend-service/requirements.txt
pytest -v services/vote-service/tests services/results-service/tests services/frontend-service/tests
```

### Run Full Stack + Selenium Tests Locally (Docker Compose)
```bash
docker compose -f docker-compose.test.yml up -d --build
# Visit http://localhost:5050 in your browser!
docker compose -f docker-compose.test.yml down -v
```

### Deploy on AWS EC2 + Jenkins + Minikube
Follow the step-by-step walkthrough in [`docs/AWS_EC2_AND_JENKINS_GUIDE.md`](docs/AWS_EC2_AND_JENKINS_GUIDE.md).

---

## Repository & Container Registry Links

- **GitHub Repository**: https://github.com/TalalNA12/Voting-Pipeline
- **DockerHub Images**:
  - `talalna12/voting-vote-service`
  - `talalna12/voting-results-service`
  - `talalna12/voting-frontend-service`
