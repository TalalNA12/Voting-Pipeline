#!/usr/bin/env bash
# Stage 6c: Fault Tolerance & Recovery Demonstration.
# Simulates unexpected termination of an application pod, proves Kubernetes
# automatically creates a replacement pod, and verifies continuous availability.

set -euo pipefail

NAMESPACE="${NAMESPACE:-voting-app}"
TARGET_APP="${TARGET_APP:-frontend-service}"
MINIKUBE_IP="${MINIKUBE_IP:-$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')}"
APP_URL="${APP_URL:-http://${MINIKUBE_IP}:30080}"

echo "================================================================"
echo " Stage 6c: Fault Tolerance & Auto-Recovery Demonstration"
echo " Target Deployment : ${TARGET_APP} (namespace: ${NAMESPACE})"
echo " Endpoint          : ${APP_URL}/health"
echo "================================================================"

echo "[1/4] Current pods before simulated failure:"
kubectl get pods -n "${NAMESPACE}" -l "app=${TARGET_APP}" -o wide

VICTIM_POD=$(kubectl get pods -n "${NAMESPACE}" -l "app=${TARGET_APP}" \
  -o jsonpath='{.items[0].metadata.name}')

if [ -z "${VICTIM_POD}" ]; then
  echo "ERROR: No running pod found for app=${TARGET_APP}"
  exit 1
fi

echo "[2/4] Starting continuous availability probe in background..."
PROBE_LOG="/tmp/fault_tolerance_probe.log"
rm -f "${PROBE_LOG}"
(
  for i in $(seq 1 30); do
    CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 3 "${APP_URL}/health" || echo "000")
    echo "$(date -u '+%H:%M:%S') probe #${i}: HTTP ${CODE}" >> "${PROBE_LOG}"
    sleep 1
  done
) &
PROBE_PID=$!

sleep 2
echo "[3/4] Simulating unexpected crash by force-deleting pod: ${VICTIM_POD}"
kubectl delete pod "${VICTIM_POD}" -n "${NAMESPACE}" --grace-period=0 --force

echo "Waiting for Deployment/${TARGET_APP} to recover to full readiness..."
kubectl rollout status "deployment/${TARGET_APP}" -n "${NAMESPACE}" --timeout=120s

wait "${PROBE_PID}" || true

echo "[4/4] Recovered pods (notice new replacement pod name & age):"
kubectl get pods -n "${NAMESPACE}" -l "app=${TARGET_APP}" -o wide

TOTAL_PROBES=$(wc -l < "${PROBE_LOG}")
SUCCESS_PROBES=$(grep -c "HTTP 200" "${PROBE_LOG}" || true)
echo "Availability Probe Summary: ${SUCCESS_PROBES}/${TOTAL_PROBES} requests returned HTTP 200 during pod failure & recovery."

if [ "${SUCCESS_PROBES}" -lt $((TOTAL_PROBES - 2)) ]; then
  echo "WARNING: Availability dipped below threshold during recovery."
  cat "${PROBE_LOG}"
  exit 1
fi

echo "Fault tolerance and automatic pod recovery verified!"
