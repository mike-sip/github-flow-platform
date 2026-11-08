#!/usr/bin/env bash
# Étape 0 — Durcissement du VPS + installation de k3s et Helm.
# À exécuter en root sur le VPS (Ubuntu 24.04 LTS ou Debian 12) :
#   sudo ./infra/00-vps/bootstrap.sh
set -euo pipefail

# Versions figées : k3s (Kubernetes + Traefik + CRDs Gateway API) et Helm
# renovate: datasource=github-releases depName=k3s-io/k3s versioning=regex:^v(?<major>\d+)\.(?<minor>\d+)\.(?<patch>\d+)\+k3s(?<build>\d+)$
K3S_VERSION="${K3S_VERSION:-v1.37.2+k3s1}"
# renovate: datasource=github-releases depName=helm/helm
HELM_VERSION="${HELM_VERSION:-v3.22.1}"

if [[ $EUID -ne 0 ]]; then
  echo "Ce script doit être lancé en root (sudo)." >&2
  exit 1
fi

echo "==> Mises à jour système"
export DEBIAN_FRONTEND=noninteractive
# Ubuntu 24.04 : évite que needrestart bloque le script avec une fenêtre interactive
export NEEDRESTART_MODE=a
apt-get update
apt-get -y upgrade
apt-get install -y ufw fail2ban curl git apache2-utils openssl unattended-upgrades
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "==> Pare-feu (ufw) : seuls 22, 80 et 443 sont ouverts"
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
# Réseaux internes de k3s (pods / services), sinon ufw casse le réseau du cluster
ufw allow from 10.42.0.0/16
ufw allow from 10.43.0.0/16
ufw --force enable
# NB : l'API Kubernetes (6443) reste FERMÉE. Accès distant par tunnel SSH :
#   ssh -N -L 6443:127.0.0.1:6443 user@vps

echo "==> SSH : authentification par clé uniquement"
if compgen -G "/root/.ssh/authorized_keys" >/dev/null || compgen -G "/home/*/.ssh/authorized_keys" >/dev/null; then
  cat >/etc/ssh/sshd_config.d/99-hardening.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
EOF
  systemctl reload ssh 2>/dev/null || systemctl reload sshd
else
  echo "!! Aucune clé SSH trouvée : mots de passe SSH laissés actifs." >&2
  echo "!! Ajoute ta clé publique puis relance ce script." >&2
fi
systemctl enable --now fail2ban

echo "==> Installation de k3s ${K3S_VERSION}"
# k3s embarque : containerd, Traefik (ingress/Gateway API), CoreDNS,
# local-path (stockage), ServiceLB (bind 80/443 sur l'IP du VPS) et NetworkPolicies.
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION="$K3S_VERSION" sh -s - server \
  --write-kubeconfig-mode 600 \
  --secrets-encryption

echo "==> Installation de Helm"
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | DESIRED_VERSION="$HELM_VERSION" bash

mkdir -p /root/.kube
cp /etc/rancher/k3s/k3s.yaml /root/.kube/config
chmod 600 /root/.kube/config

echo "==> Attente du nœud"
kubectl wait --for=condition=Ready node --all --timeout=180s
kubectl get nodes -o wide

echo
echo "✅ VPS prêt. Étape suivante : infra/01-cert-manager/install.sh"
