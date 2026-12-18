#!/usr/bin/env bash
# Stage 6b: Demonstrate Horizontal Pod Autoscaling (HPA) by gradually ramping workload
# and logging CPU utilization + replica scaling in real time.

set -euo pipefail

NAMESPACE="${NAMESPACE:-voting-app}"
MINIKUBE_IP="${MINIKUBE_IP:-$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')}"
APP_URL="${APP_URL:-http://${MINIKUBE_IP}:30080}"
DURATION_SECONDS="${DURATION_SECONDS:-120}"
CONCURRENCY="${CONCURRENCY:-25}"

echo "================================================================"
echo " Stage 6b: HPA Autoscaling Demonstration"
echo " Target App : ${APP_URL}"
echo " Namespace  : ${NAMESPACE}"
echo "================================================================"

echo "[1/4] Initial HPA and Pod status (before load):"
kubectl get hpa -n "${NAMESPACE}"
kubectl get pods -n "${NAMESPACE}" -l app=vote-service

echo "[2/4] Starting gradual HTTP vote load (${CONCURRENCY} parallel workers for ${DURATION_SECONDS}s)..."
END_TIME=$((SECONDS + DURATION_SECONDS))

worker() {
  local id="$1"
  while [ "${SECONDS}" -lt "${END_TIME}" ]; do
    curl -s -o /dev/null -X POST "${APP_URL}/vote" \
      -H "Content-Type: application/json" \
      -d "{\"poll_id\":1,\"choice\":\"A\",\"voter_id\":\"hpa-${id}-${RANDOM}\"}" || true
  done
}

PIDS=()
for i in $(seq 1 "${CONCURRENCY}"); do
  worker "$i" &
  PIDS+=("$!")
  # Ramp up gradually every 5 workers
  if (( i % 5 == 0 )); then
    sleep 2
  fi
done

echo "[3/4] Observing HPA replica count and CPU utilization every 15 seconds..."
while [ "${SECONDS}" -lt "${END_TIME}" ]; do
  echo "--- $(date -u '+%H:%M:%S UTC') ---"
  kubectl get hpa vote-service-hpa -n "${NAMESPACE}" --no-headers || true
  kubectl top pods -n "${NAMESPACE}" -l app=vote-service 2>/dev/null || echo "(metrics-server warming up)"
  kubectl get pods -n "${NAMESPACE}" -l app=vote-service --no-headers | wc -l | xargs -I{} echo "Active vote-service pods: {}"
  sleep 15
done

for pid in "${PIDS[@]}"; do
  wait "${pid}" 2>/dev/null || true
done

echo "[4/4] Final HPA and Pod status after load test:"
kubectl get hpa -n "${NAMESPACE}"
kubectl get pods -n "${NAMESPACE}" -l app=vote-service
echo "HPA scaling demonstration complete!"
