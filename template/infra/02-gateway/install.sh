#!/usr/bin/env bash
# Étape 2 — Gateway API (Traefik) + certificat wildcard + redirection HTTPS.
set -euo pipefail
cd "$(dirname "$0")"

# Les versions récentes de k3s embarquent déjà les CRDs Gateway API (v1.6.3 avec k3s v1.37.2) :
# ce bloc ne sert que sur un cluster qui ne les a pas.
# renovate: datasource=github-releases depName=kubernetes-sigs/gateway-api
GATEWAY_API_VERSION="${GATEWAY_API_VERSION:-v1.7.0}"

if ! kubectl get crd gateways.gateway.networking.k8s.io >/dev/null 2>&1; then
  echo "==> CRDs Gateway API ${GATEWAY_API_VERSION}"
  kubectl apply -f "https://github.com/kubernetes-sigs/gateway-api/releases/download/${GATEWAY_API_VERSION}/standard-install.yaml"
else
  echo "==> CRDs Gateway API déjà présentes"
fi

echo "==> Activation du provider Gateway API dans Traefik"
kubectl apply -f traefik-config.yaml
sleep 10
kubectl -n kube-system rollout status deployment/traefik --timeout=180s

echo "==> Gateway, certificat wildcard, redirection"
kubectl apply -f gateway.yaml

echo "==> Attente du certificat (DNS-01, 1 à 3 minutes)…"
if ! kubectl -n gateway wait --for=condition=Ready certificate/wildcard --timeout=300s; then
  echo "!! Certificat pas encore prêt. Diagnostic :" >&2
  echo "   kubectl -n gateway describe certificate wildcard" >&2
  echo "   kubectl get challenges -A" >&2
  exit 1
fi

kubectl -n gateway get gateway main
echo
echo "✅ Gateway prête. Étape suivante : infra/03-registry/install.sh"
