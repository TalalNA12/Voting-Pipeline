#!/usr/bin/env bash
# Stage 6d: Deployment Management — Rolling Update Demonstration.
# Updates APP_VERSION on frontend-service and vote-service with maxUnavailable=0
# while continuously probing the application to prove zero-downtime deployment.

set -euo pipefail

NAMESPACE="${NAMESPACE:-voting-app}"
NEW_VERSION="${NEW_VERSION:-v2.0}"
MINIKUBE_IP="${MINIKUBE_IP:-$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')}"
APP_URL="${APP_URL:-http://${MINIKUBE_IP}:30080}"

echo "================================================================"
echo " Stage 6d: Zero-Downtime Rolling Update Demonstration"
echo " Updating deployments to APP_VERSION=${NEW_VERSION}"
echo " Endpoint : ${APP_URL}/health"
echo "================================================================"

echo "[1/4] Current rollout status & pods before update:"
kubectl get deployments -n "${NAMESPACE}"
curl -s "${APP_URL}/health"
echo ""

echo "[2/4] Starting live zero-downtime probe during rollout..."
ROLLOUT_LOG="/tmp/rolling_update_probe.log"
rm -f "${ROLLOUT_LOG}"
(
  for i in $(seq 1 45); do
    BODY=$(curl -s --max-time 3 -w "\n%{http_code}" "${APP_URL}/health" || printf "FAILED\n000")
    CODE=$(echo "${BODY}" | tail -n 1)
    JSON=$(echo "${BODY}" | head -n 1 | tr -d '\r\n')
    echo "$(date -u '+%H:%M:%S') #${i}: ${JSON} | HTTP ${CODE}" >> "${ROLLOUT_LOG}"
    sleep 1
  done
) &
PROBE_PID=$!

echo "[3/4] Triggering Rolling Update (APP_VERSION=${NEW_VERSION})..."
kubectl set env deployment/frontend-service -n "${NAMESPACE}" "APP_VERSION=${NEW_VERSION}"
kubectl set env deployment/vote-service -n "${NAMESPACE}" "APP_VERSION=${NEW_VERSION}"

kubectl rollout status deployment/frontend-service -n "${NAMESPACE}" --timeout=180s
kubectl rollout status deployment/vote-service -n "${NAMESPACE}" --timeout=180s

wait "${PROBE_PID}" || true

echo "[4/4] Post-rollout verification:"
kubectl rollout history deployment/frontend-service -n "${NAMESPACE}"
echo "Live /health response after update:"
curl -s "${APP_URL}/health"
echo ""

TOTAL=$(wc -l < "${ROLLOUT_LOG}")
OK=$(grep -c "HTTP 200" "${ROLLOUT_LOG}" || true)
FAILED=$((TOTAL - OK))
echo "Zero-Downtime Probe Result: ${OK}/${TOTAL} HTTP 200 responses (${FAILED} failures)."

if [ "${FAILED}" -gt 0 ]; then
  echo "Detected failed requests during rolling update:"
  grep -v "HTTP 200" "${ROLLOUT_LOG}" || true
  exit 1
fi

echo "Rolling update verified with zero downtime!"
