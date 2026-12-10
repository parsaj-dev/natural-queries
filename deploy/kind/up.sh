#!/usr/bin/env bash
# Local Kubernetes: kind cluster + metrics-server + the Natural Queries chart.
# Needs: docker, kind, kubectl, helm. On NixOS:
#   nix shell nixpkgs#kind nixpkgs#kubectl nixpkgs#kubernetes-helm -c ./up.sh
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$(cd ../.. && pwd)
IMAGE=natural-queries-api:local

kind get clusters | grep -qx nq || kind create cluster --config kind-config.yaml --wait 90s
kubectl config use-context kind-nq

# HPA needs resource metrics. kind's kubelets use self-signed certs, so tell
# metrics-server not to verify them (fine locally, never in production).
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
kubectl -n kube-system patch deployment metrics-server --type=json \
  -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl -n kube-system rollout status deployment/metrics-server --timeout=120s

docker build -t "$IMAGE" "$ROOT/natural-queries-backend"
kind load docker-image "$IMAGE" --name nq

helm upgrade --install nq "$ROOT/deploy/helm/natural-queries" \
  --set image.repository=natural-queries-api --set image.tag=local \
  --set config.ENVIRONMENT=kind "$@"
kubectl rollout status deployment/nq --timeout=180s
helm test nq

cat <<MSG

Ready. Reach it with:
  kubectl port-forward svc/nq 8000:80   # then: curl localhost:8000/health
Watch autoscaling:  kubectl get hpa nq -w
Tear down:          ./down.sh
MSG
