#!/usr/bin/env bash
# Installation du cluster en une commande, après « bootstrap/bootstrap.py all » sur ton poste
# et « infra/00-vps/bootstrap.sh » sur le VPS. Remplace les scripts 01 à 08 pour une
# installation neuve : les secrets sont déjà scellés dans infra/secrets/, Argo CD installe
# tout le reste depuis Git (app of apps).
#
#   scp -r .bootstrap/vps user@vps:/root/bootstrap-vps     # depuis ton poste
#   sudo ./infra/bootstrap-cluster.sh /root/bootstrap-vps   # sur le VPS, dans le dépôt cloné
#
# Idempotent : peut être relancé.
set -euo pipefail
VPS_DIR="${1:?Usage : $0 <dossier .bootstrap/vps copié sur le VPS>}"
cd "$(dirname "$0")/.."
export KUBECONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"

for f in sealed-secrets.key sealed-secrets.crt registry.env; do
  [ -f "$VPS_DIR/$f" ] || { echo "Fichier manquant : $VPS_DIR/$f" >&2; exit 1; }
done
[ -n "$(ls infra/secrets/*.yaml 2>/dev/null)" ] || { echo "infra/secrets/ est vide : lance « bootstrap.py seal » et pousse le résultat" >&2; exit 1; }

# Versions : celles des Applications Argo CD (une seule source de vérité, suivie par Renovate)
version_of() { sed -nE 's/^ *targetRevision: *([^ #]+).*/\1/p' "infra/platform/$1" | head -1; }
SEALED_SECRETS_VERSION="$(version_of sealed-secrets.yaml)"
ARGOCD_VERSION="$(version_of argocd.yaml)"

echo "==> Identifiants de pull du registre pour k3s"
# shellcheck disable=SC1091
. "$VPS_DIR/registry.env"
umask 077
cat >/etc/rancher/k3s/registries.yaml.new <<EOF
configs:
  "${REGISTRY_HOST}":
    auth:
      username: puller
      password: "${PULLER_PASSWORD}"
EOF
if ! cmp -s /etc/rancher/k3s/registries.yaml.new /etc/rancher/k3s/registries.yaml 2>/dev/null; then
  mv /etc/rancher/k3s/registries.yaml.new /etc/rancher/k3s/registries.yaml
  systemctl restart k3s
  kubectl wait --for=condition=Ready node --all --timeout=180s
else
  rm /etc/rancher/k3s/registries.yaml.new
fi

echo "==> Clé Sealed Secrets (générée par le bootstrap, sauvegardée sur ton poste)"
kubectl -n kube-system create secret tls sealed-secrets-bootstrap-key \
  --cert="$VPS_DIR/sealed-secrets.crt" --key="$VPS_DIR/sealed-secrets.key" \
  --dry-run=client -o yaml \
  | kubectl label --local -f - sealedsecrets.bitnami.com/sealed-secrets-key=active -o yaml \
  | kubectl apply -f -

echo "==> Contrôleur Sealed Secrets ${SEALED_SECRETS_VERSION}"
helm repo add sealed-secrets https://bitnami.github.io/sealed-secrets --force-update >/dev/null
helm upgrade --install sealed-secrets sealed-secrets/sealed-secrets \
  --namespace kube-system --version "$SEALED_SECRETS_VERSION" \
  -f infra/08-sealed-secrets/values.yaml --wait

echo "==> Secrets d'Argo CD (les autres seront appliqués par Argo CD)"
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
for f in infra/secrets/argocd-*.yaml; do kubectl apply -f "$f"; done
for s in argocd-secret argocd-notifications-secret github-app-repo-creds dex-github; do
  until kubectl -n argocd get secret "$s" >/dev/null 2>&1; do sleep 2; done
done

echo "==> Argo CD (chart ${ARGOCD_VERSION})"
helm repo add argo https://argoproj.github.io/argo-helm --force-update >/dev/null
helm upgrade --install argocd argo/argo-cd --namespace argocd \
  --version "$ARGOCD_VERSION" -f infra/06-argocd/values.yaml --wait --timeout 10m

echo "==> Application racine : Argo CD installe la plateforme depuis Git"
kubectl apply -f infra/root-app.yaml

echo "==> Attente de la synchronisation (jusqu'à 20 min ; Ctrl+C n'interrompt pas l'installation)"
for _ in $(seq 1 120); do
  pending=$(kubectl -n argocd get applications -o jsonpath='{range .items[*]}{.metadata.name}={.status.sync.status}/{.status.health.status}{"\n"}{end}' \
    | grep -v '=Synced/Healthy' || true)
  [ -z "$pending" ] && break
  sleep 10
done
kubectl -n argocd get applications
if [ -n "${pending:-}" ]; then
  echo "Encore en cours : $(echo "$pending" | tr '\n' ' ')"
  echo "Suivi : kubectl -n argocd get applications -w"
else
  echo "✅ Plateforme installée."
fi
