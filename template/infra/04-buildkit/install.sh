#!/usr/bin/env bash
# Étape 4 — Démon BuildKit rootless dans le cluster.
set -euo pipefail
cd "$(dirname "$0")"

kubectl apply -f buildkit.yaml
kubectl -n buildkit rollout status deployment/buildkitd --timeout=180s

echo
echo "✅ BuildKit prêt (tcp://buildkitd.buildkit.svc.cluster.local:1234)."
echo "   Étape suivante : infra/05-arc/install.sh"
