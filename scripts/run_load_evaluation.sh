#!/usr/bin/env bash
# Stage 7c: Workload Generation & Performance Evaluation using Locust.
# Compares:
#   1) Normal workload (10 users)
#   2) High workload BEFORE horizontal scaling (fixed 1 replica)
#   3) High workload WITH HPA horizontal scaling (1 -> 5 replicas)
# Generates CSV + HTML reports for the technical report!

set -euo pipefail

NAMESPACE="${NAMESPACE:-voting-app}"
MINIKUBE_IP="${MINIKUBE_IP:-$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')}"
APP_URL="${APP_URL:-http://${MINIKUBE_IP}:30080}"
REPORT_DIR="${REPORT_DIR:-load-reports}"
NORMAL_USERS="${NORMAL_USERS:-10}"
HIGH_USERS="${HIGH_USERS:-60}"
NORMAL_TIME="${NORMAL_TIME:-30s}"
HIGH_TIME="${HIGH_TIME:-90s}"

mkdir -p "${REPORT_DIR}"
chmod 777 "${REPORT_DIR}" || true

run_locust() {
  local name="$1"
  local users="$2"
  local spawn_rate="$3"
  local run_time="$4"

  echo "--- Running Locust scenario: ${name} (${users} users, spawn ${spawn_rate}/s, duration ${run_time}) ---"
  if command -v locust >/dev/null 2>&1; then
    locust -f load-tests/locustfile.py \
      --headless \
      --host "${APP_URL}" \
      -u "${users}" -r "${spawn_rate}" -t "${run_time}" \
      --csv "${REPORT_DIR}/${name}" \
      --html "${REPORT_DIR}/${name}.html" \
      --exit-code-on-error 0 \
      --only-summary
  else
    # Fallback: run Locust inside Docker container on host network
    docker run --rm --network host \
      -v "$(pwd)/load-tests:/mnt/locust" \
      -v "$(pwd)/${REPORT_DIR}:/mnt/reports" \
      locustio/locust:2.31.8 \
      -f /mnt/locust/locustfile.py \
      --headless \
      --host "${APP_URL}" \
      -u "${users}" -r "${spawn_rate}" -t "${run_time}" \
      --csv "/mnt/reports/${name}" \
      --html "/mnt/reports/${name}.html" \
      --exit-code-on-error 0 \
      --only-summary
  fi
}

echo "================================================================"
echo " Stage 7c: Locust Workload & HPA Performance Evaluation"
echo " Target URL : ${APP_URL}"
echo " Reports    : ${REPORT_DIR}/"
echo "================================================================"

echo "[Phase 1/3] Normal Workload Evaluation (${NORMAL_USERS} users)..."
run_locust "1_normal_load" "${NORMAL_USERS}" 2 "${NORMAL_TIME}"
kubectl get hpa,pods -n "${NAMESPACE}" | tee "${REPORT_DIR}/phase1_k8s_state.txt"

echo "[Phase 2/3] High Workload BEFORE Horizontal Scaling (temporarily pinning maxReplicas=1)..."
kubectl patch hpa vote-service-hpa -n "${NAMESPACE}" --type='merge' -p '{"spec":{"maxReplicas":1}}'
kubectl scale deployment/vote-service -n "${NAMESPACE}" --replicas=1
kubectl rollout status deployment/vote-service -n "${NAMESPACE}" --timeout=60s

run_locust "2_high_load_no_hpa" "${HIGH_USERS}" 10 "45s"
kubectl get hpa,pods -n "${NAMESPACE}" | tee "${REPORT_DIR}/phase2_k8s_no_hpa.txt"

echo "[Phase 3/3] High Workload WITH Horizontal Scaling Enabled (HPA 1 -> 5 replicas)..."
kubectl patch hpa vote-service-hpa -n "${NAMESPACE}" --type='merge' -p '{"spec":{"maxReplicas":5}}'

# Background HPA observer during high load
(
  for i in $(seq 1 8); do
    echo "=== Snapshot #${i} ($(date -u '+%H:%M:%S UTC')) ==="
    kubectl get hpa vote-service-hpa -n "${NAMESPACE}" --no-headers || true
    kubectl top pods -n "${NAMESPACE}" -l app=vote-service 2>/dev/null || true
    sleep 12
  done
) > "${REPORT_DIR}/phase3_hpa_scaling_timeline.txt" &
OBS_PID=$!

run_locust "3_high_load_with_hpa" "${HIGH_USERS}" 10 "${HIGH_TIME}"
wait "${OBS_PID}" || true

kubectl get hpa,pods -n "${NAMESPACE}" | tee "${REPORT_DIR}/phase3_k8s_with_hpa.txt"

echo "================================================================"
echo " Performance Summary (CSV stats in ${REPORT_DIR}/):"
echo "================================================================"
for f in 1_normal_load 2_high_load_no_hpa 3_high_load_with_hpa; do
  echo ">>> ${f}:"
  tail -n 1 "${REPORT_DIR}/${f}_stats.csv" || true
done
echo "HPA Scaling Timeline:"
cat "${REPORT_DIR}/phase3_hpa_scaling_timeline.txt" || true
