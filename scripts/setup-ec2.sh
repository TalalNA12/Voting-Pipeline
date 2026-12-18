#!/usr/bin/env bash
# ==============================================================================
# Automated AWS EC2 (Ubuntu 22.04 / 24.04) Provisioning Script
# Project: Voting Pipeline Cloud (CSC418 - DevOps for Cloud Computing)
#
# Installs & configures:
#   - 4 GB Swap (if host RAM < 8 GB, protects t3.medium against OOM)
#   - Docker Engine + Docker Compose plugin
#   - kubectl + Minikube (with metrics-server addon enabled for HPA)
#   - OpenJDK 17 + Jenkins LTS (with docker group & Minikube kubeconfig access)
#   - Python 3 + Locust (for Stage 7c workload generation)
#   - Automatic TCP forwarding (socat) for NodePorts 30080, 30090, 30300
#
# Run as regular ubuntu user (script uses sudo where required):
#   chmod +x scripts/setup-ec2.sh && ./scripts/setup-ec2.sh
# ==============================================================================

set -euo pipefail

echo "================================================================"
echo " Voting Pipeline Cloud - AWS EC2 DevOps Stack Setup"
echo "================================================================"

# 1. System update & base utilities
echo "[1/8] Updating apt packages and installing base tools..."
sudo apt-get update -y
sudo apt-get install -y \
  ca-certificates curl gnupg lsb-release git jq socat \
  python3 python3-pip python3-venv fontconfig openjdk-21-jre

# 2. Configure 4 GB Swap if host has < 7 GB RAM and no swap yet
TOTAL_MEM_MB=$(free -m | awk '/^Mem:/{print $2}')
if [ "${TOTAL_MEM_MB}" -lt 7000 ] && [ ! -f /swapfile ]; then
  echo "[2/8] Host RAM is ${TOTAL_MEM_MB} MiB -> creating 4 GB swapfile for stability..."
  sudo fallocate -l 4G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
else
  echo "[2/8] Swap check complete (RAM: ${TOTAL_MEM_MB} MiB)."
fi

# 3. Install Docker Engine & Docker Compose plugin
if ! command -v docker >/dev/null 2>&1; then
  echo "[3/8] Installing Docker Engine and Docker Compose plugin..."
  sudo install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
    $(. /etc/os-release && echo "${VERSION_CODENAME}") stable" | \
    sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  sudo systemctl enable --now docker
else
  echo "[3/8] Docker is already installed: $(docker --version)"
fi

sudo usermod -aG docker "${USER}"

# 4. Install kubectl
if ! command -v kubectl >/dev/null 2>&1; then
  echo "[4/8] Installing kubectl..."
  KUBECTL_VERSION=$(curl -L -s https://dl.k8s.io/release/stable.txt)
  curl -LO "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl"
  sudo install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl
  rm -f kubectl
else
  echo "[4/8] kubectl is already installed: $(kubectl version --client --short 2>/dev/null || kubectl version --client)"
fi

# 5. Install Minikube
if ! command -v minikube >/dev/null 2>&1; then
  echo "[5/8] Installing Minikube..."
  curl -LO https://storage.googleapis.com/minikube/releases/latest/minikube-linux-amd64
  sudo install minikube-linux-amd64 /usr/local/bin/minikube
  rm -f minikube-linux-amd64
else
  echo "[5/8] Minikube is already installed: $(minikube version --short)"
fi

# 6. Install Jenkins LTS
if ! command -v jenkins >/dev/null 2>&1; then
  echo "[6/8] Installing Jenkins LTS..."
  sudo wget -O /usr/share/keyrings/jenkins-keyring.asc \
    https://pkg.jenkins.io/debian-stable/jenkins.io-2026.key
  echo "deb [signed-by=/usr/share/keyrings/jenkins-keyring.asc] https://pkg.jenkins.io/debian-stable binary/" | \
    sudo tee /etc/apt/sources.list.d/jenkins.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y jenkins
  sudo systemctl enable jenkins
else
  echo "[6/8] Jenkins is already installed."
fi

# Grant Jenkins permission to run Docker commands and restart Jenkins
sudo usermod -aG docker jenkins
sudo systemctl restart jenkins

# 7. Install Locust CLI for Stage 7c workload generation
echo "[7/8] Installing Locust..."
python3 -m pip install --break-system-packages --quiet locust==2.31.8 2>/dev/null \
  || python3 -m pip install --user --quiet locust==2.31.8 || true

# 8. Start Minikube, enable metrics-server, share kubeconfig with Jenkins, & forward NodePorts
echo "[8/8] Starting Minikube cluster with metrics-server..."
MINIKUBE_MEM="2800"
if [ "${TOTAL_MEM_MB}" -ge 7000 ]; then
  MINIKUBE_MEM="4096"
fi

# Start Minikube inside a new docker-group subshell so group change takes effect immediately
sg docker -c "minikube status >/dev/null 2>&1 || minikube start --driver=docker --cpus=2 --memory=${MINIKUBE_MEM} --disk-size=15g"
sg docker -c "minikube addons enable metrics-server"

MINIKUBE_IP=$(sg docker -c "minikube ip")
echo "Minikube IP: ${MINIKUBE_IP}"

# Export flattened kubeconfig (embeds certs) for the jenkins user
sudo mkdir -p /var/lib/jenkins/.kube
kubectl config view --raw --flatten | sudo tee /var/lib/jenkins/.kube/config >/dev/null
sudo chown -R jenkins:jenkins /var/lib/jenkins/.kube
sudo chmod 600 /var/lib/jenkins/.kube/config

# Create systemd service to expose Minikube NodePorts on the EC2 host IP
#   30080 -> Voting Pipeline Cloud Web UI
#   30090 -> Prometheus UI
#   30300 -> Grafana UI
cat <<EOF | sudo tee /usr/local/bin/minikube-port-forward.sh >/dev/null
#!/usr/bin/env bash
set -euo pipefail
TARGET_IP="${MINIKUBE_IP}"
socat TCP-LISTEN:30080,fork,reuseaddr TCP:\${TARGET_IP}:30080 &
socat TCP-LISTEN:30090,fork,reuseaddr TCP:\${TARGET_IP}:30090 &
socat TCP-LISTEN:30300,fork,reuseaddr TCP:\${TARGET_IP}:30300 &
wait
EOF
sudo chmod +x /usr/local/bin/minikube-port-forward.sh

cat <<EOF | sudo tee /etc/systemd/system/minikube-port-forward.service >/dev/null
[Unit]
Description=Forward EC2 NodePorts (30080, 30090, 30300) to Minikube
After=docker.service

[Service]
ExecStart=/usr/local/bin/minikube-port-forward.sh
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now minikube-port-forward.service

EC2_PUBLIC_IP=$(curl -s --max-time 3 http://169.254.169.254/latest/meta-data/public-ipv4 || echo "<YOUR_EC2_PUBLIC_IP>")

echo ""
echo "================================================================"
echo " SETUP COMPLETE!"
echo "================================================================"
echo " Jenkins UI            : http://${EC2_PUBLIC_IP}:8080"
echo " Voting App (after S6) : http://${EC2_PUBLIC_IP}:30080"
echo " Prometheus (after S7) : http://${EC2_PUBLIC_IP}:30090"
echo " Grafana    (after S7) : http://${EC2_PUBLIC_IP}:30300  (admin / admin123)"
echo ""
echo " Initial Jenkins Admin Password:"
sudo cat /var/lib/jenkins/secrets/initialAdminPassword || true
echo ""
echo " IMPORTANT: Log out and log back in (or run 'newgrp docker') so your shell"
echo " picks up the 'docker' group membership."
echo "================================================================"
