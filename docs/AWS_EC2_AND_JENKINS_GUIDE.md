# AWS EC2, Jenkins, GitHub Webhook & Report Walkthrough Guide

This guide walks you step by step through launching your AWS EC2 instance, setting up Jenkins + Docker + Minikube, wiring GitHub Webhooks & DockerHub credentials, running all 8 CI/CD pipeline stages, and capturing every screenshot required for your **CSC418 Technical Report**.

---

## 1. Launch AWS EC2 Instance

1. Open the **AWS Console → EC2 → Launch Instance**:
   - **Name**: `voting-pipeline-cloud-devops`
   - **AMI**: Ubuntu Server 22.04 LTS or 24.04 LTS (64-bit x86)
   - **Instance Type**: **`t3.large`** (2 vCPU, 8 GB RAM — strongly recommended) or minimum `t3.medium` (2 vCPU, 4 GB RAM; our setup script automatically creates 4 GB swap)
   - **Storage**: **30 GB gp3** EBS volume (for Docker images, Minikube, Prometheus, Jenkins)
   - **Key Pair**: Create or select your `.pem` key pair

2. **Security Group Inbound Rules** (open these TCP ports):
   | Port | Service | Source |
   |------|---------|--------|
   | `22` | SSH | My IP |
   | `8080` | Jenkins UI & GitHub Webhook | `0.0.0.0/0` *(required so GitHub Webhooks can reach Jenkins!)* |
   | `30080` | Voting Pipeline Cloud Web UI | `0.0.0.0/0` (or My IP) |
   | `30090` | Prometheus UI | `0.0.0.0/0` (or My IP) |
   | `30300` | Grafana Dashboards | `0.0.0.0/0` (or My IP) |
   | `8089` | Locust Web UI *(optional)* | My IP |

---

## 2. Bootstrap the EC2 Instance (One Command)

SSH into your EC2 instance:

```bash
ssh -i your-key.pem ubuntu@<EC2_PUBLIC_IP>
```

Clone your GitHub repository and run the automated setup script:

```bash
git clone https://github.com/TalalNA12/Voting-Pipeline.git
cd Voting-Pipeline
chmod +x scripts/setup-ec2.sh
./scripts/setup-ec2.sh
```

What `setup-ec2.sh` sets up automatically:
- Docker Engine + Docker Compose plugin
- `kubectl` and `minikube` (with `metrics-server` enabled for HPA)
- Jenkins LTS with `jenkins` added to the `docker` group and a flattened Minikube `kubeconfig` at `/var/lib/jenkins/.kube/config`
- Locust load-testing tool
- `minikube-port-forward.service` forwarding EC2 ports `30080`, `30090`, and `30300` straight to Minikube

At the end, it prints your **Jenkins URL** and **Initial Admin Password**.

---

## 3. Configure Jenkins (Plugins, Credentials, Pipeline Job)

1. Open `http://<EC2_PUBLIC_IP>:8080` in your browser, paste the initial admin password, and click **Install suggested plugins**.
2. Install required extra plugins (**Manage Jenkins → Plugins → Available plugins**):
   - **Docker Pipeline** (`docker-workflow`)
   - **GitHub Integration** (`github`)
   - **JUnit** *(usually pre-installed)*
   - **Pipeline: Stage View** *(great for report screenshots!)*
   - Restart Jenkins if prompted.

3. Add **DockerHub Credentials** (**Manage Jenkins → Credentials → System → Global credentials → Add Credentials**):
   - **Kind**: `Username with password`
   - **Username**: `<YOUR_DOCKERHUB_USERNAME>`
   - **Password**: Your DockerHub password or Personal Access Token (PAT)
   - **ID**: `dockerhub-credentials` *(must match `Jenkinsfile` exactly!)*

4. Create the **Pipeline Job**:
   - Click **New Item** → Name: `Voting-Pipeline` → Type: **Pipeline** → OK.
   - Under **Build Triggers**, check:
     - **`GitHub hook trigger for GITScm polling`**
   - Under **Pipeline**:
     - **Definition**: `Pipeline script from SCM`
     - **SCM**: `Git`
     - **Repository URL**: `https://github.com/TalalNA12/Voting-Pipeline.git`
     - **Branch Specifier**: `*/main`
     - **Script Path**: `Jenkinsfile`
   - Click **Save**.

5. **Run First Build**:
   - Click **Build Now** (first run registers parameters from `Jenkinsfile`), then click **Build with Parameters**:
     - Set `DOCKERHUB_USER` to your DockerHub username (or edit the default value directly in `Jenkinsfile` and push to GitHub so webhook builds use it automatically!).

---

## 4. Configure GitHub Webhook (Stage 1c)

1. Go to your GitHub repository → **Settings → Webhooks → Add webhook**:
   - **Payload URL**: `http://<EC2_PUBLIC_IP>:8080/github-webhook/` *(keep the trailing slash!)*
   - **Content type**: `application/json`
   - **Which events would you like to trigger this webhook?**: `Just the push event`
   - **Active**: Checked → click **Add webhook**.
2. Verify the green checkmark in **Recent Deliveries**.
3. Test it by pushing any small commit (e.g., updating `README.md`) — Jenkins will trigger Stage 1 automatically!

---

## 5. How Each of the 8 Pipeline Stages Works

| Stage | Rubric Marks | What Happens |
|-------|-------------|--------------|
| **1. Code Fetch** | 3 | Checks out repo from GitHub (triggered by Webhook) and logs repo URL, branch, commit SHA, author, and checkout status. |
| **2. Code Build** | 3 | Spins up a `python:3.11-slim` **Docker build agent** container to resolve/install dependencies and compile all 3 microservices. Fails fast on error. |
| **3. Code Unit Testing** | 4 | Runs `pytest` inside Docker for `vote-service`, `results-service`, and `frontend-service`, publishing JUnit XML reports in Jenkins. |
| **4. Docker Image Creation** | 4 | Builds 3 Docker images tagged `<version>-<build>` & `latest` and pushes them to DockerHub. |
| **5. Functional Testing** | 6 | Launches the 3 freshly built images + PostgreSQL + `selenium/standalone-chrome` via `docker-compose.test.yml`, runs Selenium E2E tests, captures **PNG screenshots on failure** (plus baseline verified screenshot), and archives JUnit + HTML reports. |
| **6. Kubernetes Deployment** | 15 | Substitutes exact DockerHub image tags into `k8s/base/*.yaml`, deploys PostgreSQL with **PV + PVC**, deploys all 3 microservices + Services + **HPA**, verifies health, and runs Fault Tolerance (pod kill recovery) + Zero-Downtime Rolling Update checks. |
| **7. Prometheus & Grafana** | 12 | Deploys `kube-state-metrics`, Prometheus, and Grafana (auto-provisioned datasource + 10-panel dashboard) in `monitoring` namespace, then runs **Locust** normal load, high load *without* HPA, and high load *with* HPA scaling! |
| **8. Cleanup** | 3 | Waits `CLEANUP_DELAY_SECONDS` (allowing verification/screenshots), then tears down all K8s deployments, Services, HPA, PV/PVC, Prometheus, Grafana, and local Docker containers/images. |

---

## 6. Technical Report Screenshot & Evidence Checklist (All 10 Sections)

> **Tip**: For your final screenshot-gathering run, set `SKIP_CLEANUP = true` so the app, Prometheus, and Grafana stay live while you browse and take crisp screenshots, then run one full pipeline build with `SKIP_CLEANUP = false` to screenshot Stage 8 completing cleanly!

1. **Architecture**: Use the diagram from `README.md` showing `frontend-service`, `vote-service`, `results-service`, and `PostgreSQL (PV/PVC)`.
2. **Cloud Infra & Tools**: Screenshot AWS EC2 instance summary (`t3.large`/`t3.medium`, Security Group ports) + `minikube status` + `docker --version` + Jenkins dashboard.
3. **Implementation Steps**:
   - GitHub repo + Webhook green delivery screenshot
   - Jenkins Stage View showing all 8 green stages
   - Jenkins JUnit unit test report (Stage 3)
   - DockerHub repositories showing pushed `voting-*` images (Stage 4)
   - Selenium HTML report & archived screenshots (Stage 5 — you can even intentionally break one assertion once to screenshot the automatic failure screenshot feature!)
4. **Jenkinsfile**: Include `Jenkinsfile` and summarize stages 1–8.
5. **Dockerfiles**: Include all 3 `services/*/Dockerfile` files.
6. **Kubernetes YAMLs**: Include `k8s/base/*.yaml` + terminal output of `kubectl get pv,pvc,deploy,svc,pods,hpa -n voting-app`.
7. **Prometheus & Grafana**:
   - Include `k8s/monitoring/prometheus-config.yaml`
   - Screenshot Prometheus **Status → Targets** (`http://<EC2_PUBLIC_IP>:30090/targets`) showing all targets `UP`
   - Screenshot Grafana dashboard (`http://<EC2_PUBLIC_IP>:30300`) showing Pod CPU, Pod Memory, Running Replicas/HPA, Restarts, HTTP Throughput, and p95 Response Time
8. **Experimental Results**:
   - **HPA Scaling**: Output of `scripts/demo_hpa_scaling.sh` / `load-reports/phase3_hpa_scaling_timeline.txt` + Grafana replica graph rising from `1` → `3–5`
   - **Fault Tolerance**: Output of `scripts/demo_fault_tolerance.sh` showing pod deleted, new pod spawned, `30/30 HTTP 200`
   - **Rolling Updates**: Output of `scripts/demo_rolling_update.sh` + browser showing `Version: v2.0` with `0` failed requests
   - **Load Evaluation (Locust)**: Compare `1_normal_load.html`, `2_high_load_no_hpa.html`, and `3_high_load_with_hpa.html` (median/p95 response time & RPS before vs after HPA!)
9. **Problem Analysis & Optimizations**: Discuss CPU bottleneck on single `vote-service` pod under 60 concurrent users, how HPA + readiness probes + `maxUnavailable: 0` resolved latency spikes and eliminated rollout downtime, and resource tuning (`requests`/`limits`).
10. **Links**: Your GitHub repository URL and DockerHub image links.
