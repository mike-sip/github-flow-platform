#!/usr/bin/env bash
# Étape 5 — Actions Runner Controller (runners GitHub Actions self-hosted).
#
# Prérequis : une GitHub App "lab-arc" installée sur le dépôt, permissions :
#   Repository > Administration : Read & write ; Metadata : Read
#
#   export ARC_APP_ID=123456 ARC_INSTALLATION_ID=7890123 ARC_PRIVATE_KEY_FILE=~/lab-arc.pem
#   ./infra/05-arc/install.sh
set -euo pipefail
cd "$(dirname "$0")"

# renovate: datasource=docker depName=ghcr.io/actions/actions-runner-controller-charts/gha-runner-scale-set-controller
ARC_CHART_VERSION="${ARC_CHART_VERSION:-0.15.1}"
CHARTS="oci://ghcr.io/actions/actions-runner-controller-charts"

# Une fois l'app of apps en place, Argo CD gère ARC (infra/platform/arc.yaml).
argo_manages() { kubectl -n argocd get application "$1" >/dev/null 2>&1; }

echo "==> Contrôleur ARC"
if argo_manages arc; then
  echo "    géré par Argo CD : pas de helm upgrade"
else
  helm upgrade --install arc "$CHARTS/gha-runner-scale-set-controller" \
    --namespace arc-systems --create-namespace \
    --version "$ARC_CHART_VERSION" \
    --wait
fi

echo "==> Secret GitHub App"
kubectl create namespace arc-runners --dry-run=client -o yaml | kubectl apply -f -
if kubectl -n arc-runners get sealedsecret arc-github-app >/dev/null 2>&1; then
  echo "    géré par Sealed Secrets (infra/secrets/) : rien à faire"
else
  : "${ARC_APP_ID:?Variable ARC_APP_ID manquante}"
  : "${ARC_INSTALLATION_ID:?Variable ARC_INSTALLATION_ID manquante}"
  : "${ARC_PRIVATE_KEY_FILE:?Variable ARC_PRIVATE_KEY_FILE manquante}"
  kubectl -n arc-runners create secret generic arc-github-app \
    --from-literal=github_app_id="$ARC_APP_ID" \
    --from-literal=github_app_installation_id="$ARC_INSTALLATION_ID" \
    --from-file=github_app_private_key="$ARC_PRIVATE_KEY_FILE" \
    --dry-run=client -o yaml | kubectl apply -f -
fi

echo "==> Runner scale set 'arc-runners'"
if argo_manages arc-runners; then
  echo "    géré par Argo CD : pas de helm upgrade"
else
  helm upgrade --install arc-runners "$CHARTS/gha-runner-scale-set" \
    --namespace arc-runners \
    --version "$ARC_CHART_VERSION" \
    -f values.yaml \
    --wait
fi

kubectl -n arc-systems get pods
echo
echo "Vérifie dans GitHub : Settings > Actions > Runners -> 'arc-runners' doit apparaître."
echo "✅ ARC prêt. Étape suivante : infra/06-argocd/install.sh"
