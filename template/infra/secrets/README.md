# Secrets scellés (Sealed Secrets)

Ce dossier contient les SealedSecrets du cluster, appliqués par l'Application Argo CD `infra-secrets`.
Ils sont chiffrés avec la clé publique de **ce** cluster : ils ne sont pas livrés par le template,
ils sont générés et scellés à l'installation (voir `infra/08-sealed-secrets/seal-existing.sh`).
