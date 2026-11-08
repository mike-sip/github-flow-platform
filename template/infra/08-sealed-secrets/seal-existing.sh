#!/usr/bin/env bash
# Scelle un Secret qui existe déjà dans le cluster, sans jamais afficher sa valeur.
# Sortie : un SealedSecret (chiffré, commitable) sur stdout.
#
#   ./infra/08-sealed-secrets/seal-existing.sh <namespace> <nom> > infra/secrets/<namespace>-<nom>.yaml
#
# Le Secret existant est annoté "managed" pour que le contrôleur accepte d'en prendre le contrôle.
set -euo pipefail
ns="${1:?namespace manquant}"
name="${2:?nom manquant}"

kubectl -n "$ns" annotate secret "$name" sealedsecrets.bitnami.com/managed=true --overwrite >/dev/null

# On ne garde que l'essentiel (nom, namespace, labels, type, données) :
# pas de resourceVersion, uid, managedFields... dans le modèle scellé.
kubectl -n "$ns" get secret "$name" -o json \
  | jq '{apiVersion, kind, type, data,
         metadata: {name: .metadata.name, namespace: .metadata.namespace}
           + (if .metadata.labels then {labels: .metadata.labels} else {} end)}' \
  | kubeseal --format yaml
