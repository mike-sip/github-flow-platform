# Secrets scellés (Sealed Secrets)

Ce dossier contient les SealedSecrets du cluster, appliqués par l'Application Argo CD `infra-secrets`.
Ils sont chiffrés avec la clé publique de **ce** cluster : ils ne sont pas livrés par le template,
ils sont générés et scellés par `uv run bootstrap/bootstrap.py seal` (ou, pour un secret qui existe
déjà dans le cluster, par `infra/08-sealed-secrets/seal-existing.sh`).
