#!/usr/bin/env bash
# Étape 8 — Sealed Secrets : les secrets sont chiffrés avec la clé publique du
# cluster et commités dans Git (infra/secrets/). Seul le contrôleur peut les déchiffrer.
#
#   ./infra/08-sealed-secrets/install.sh
set -euo pipefail
cd "$(dirname "$0")"

# renovate: datasource=helm depName=sealed-secrets registryUrl=https://bitnami.github.io/sealed-secrets
SEALED_SECRETS_CHART_VERSION="${SEALED_SECRETS_CHART_VERSION:-2.22.0}" # contrôleur 0.41.2
# renovate: datasource=github-releases depName=bitnami-labs/sealed-secrets
KUBESEAL_VERSION="${KUBESEAL_VERSION:-0.41.2}"

echo "==> Contrôleur Sealed Secrets"
if kubectl -n argocd get application sealed-secrets >/dev/null 2>&1; then
  echo "    géré par Argo CD (infra/platform/sealed-secrets.yaml) : pas de helm upgrade"
else
  helm repo add sealed-secrets https://bitnami.github.io/sealed-secrets --force-update
  helm upgrade --install sealed-secrets sealed-secrets/sealed-secrets \
    --namespace kube-system \
    --version "$SEALED_SECRETS_CHART_VERSION" \
    -f values.yaml \
    --wait
fi

echo "==> CLI kubeseal ${KUBESEAL_VERSION}"
if ! kubeseal --version 2>/dev/null | grep -q "$KUBESEAL_VERSION"; then
  tmp="$(mktemp -d)"
  if curl -fsSL --retry 6 --retry-all-errors --retry-delay 5 -o "$tmp/kubeseal.tar.gz" \
      "https://github.com/bitnami-labs/sealed-secrets/releases/download/v${KUBESEAL_VERSION}/kubeseal-${KUBESEAL_VERSION}-linux-amd64.tar.gz" \
    && tar -xzf "$tmp/kubeseal.tar.gz" -C "$tmp" kubeseal; then
    install -m 0755 "$tmp/kubeseal" /usr/local/bin/kubeseal
  else
    echo "!! Téléchargement de kubeseal impossible pour l'instant : relance le script plus tard." >&2
  fi
  rm -rf "$tmp"
fi

echo "==> App of apps : Argo CD prend le relais (infra/platform/)"
kubectl apply -f ../root-app.yaml

echo
echo "Clé publique (à commiter dans infra/08-sealed-secrets/pub-cert.pem, elle n'est pas secrète) :"
echo "  kubeseal --fetch-cert"
echo
echo "⚠️  Sauvegarde la clé PRIVÉE hors du cluster (gestionnaire de mots de passe) :"
echo "  kubectl -n kube-system get secret -l sealedsecrets.bitnami.com/sealed-secrets-key -o yaml"
echo "  Sans elle, impossible de déchiffrer les secrets de Git après une réinstallation."
echo
echo "✅ Sealed Secrets prêt."
