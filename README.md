# github-flow-platform

Template [Copier](https://copier.readthedocs.io) d'une plateforme GitHub Flow auto-hébergée sur Kubernetes :
une preview par Pull Request, la production déployée par GitOps (Argo CD), un registre, des runners CI,
l'observabilité, les alertes push, les sauvegardes et les mises à jour automatiques.

Il est extrait du lab `mike-sip/github-flow-sandbox`, qui sert d'instance de référence : générer ce template
avec les valeurs du lab redonne exactement ce dépôt, aux fichiers propres à son cluster près.

## Utilisation

Seul prérequis : [uv](https://docs.astral.sh/uv/) (`winget install astral-sh.uv`, `brew install uv` ou le script d'installation officiel).

```bash
cp stack.example.yaml stack.yaml        # puis adapter les valeurs
uvx copier copy --data-file stack.yaml <chemin-ou-url-du-template> mon-depot
```

Le dépôt généré contient un `README.md` complet (installation du VPS, accès GitHub, flux au quotidien) et un
`.copier-answers.yml` qui permet, depuis ce dépôt, de :

- changer une valeur : `uvx copier update --data domain=nouveau-domaine.fr`
- récupérer les évolutions du template : `uvx copier update`

## Structure

| Chemin | Rôle |
|---|---|
| `copier.yml` | Questions du template, c'est-à-dire le schéma de `stack.yaml` |
| `stack.example.yaml` | Exemple de configuration |
| `template/` | Contenu du dépôt généré. Les fichiers `*.jinja` contiennent des variables |

Les variables utilisent les délimiteurs `[@ … @]` (blocs `[% … %]`), car les fichiers contiennent déjà des
`{{ … }}` destinés à Helm, GitHub Actions, l'ApplicationSet et les règles d'alerte.

## Options

| Clé | Valeurs | Effet |
|---|---|---|
| `dns_provider` | `ovh`, `cloudflare`, `route53` | Solveur DNS-01 de cert-manager. OVH ajoute le webhook `cert-manager-webhook-ovh` ; Cloudflare et Route 53 utilisent les solveurs natifs (Application `cert-manager-issuers`). |
| `alerts_channel` | `ntfy`, `telegram`, `discord`, `slack` | Récepteur d'Alertmanager. `ntfy` déploie aussi le serveur ntfy (`infra/11-ntfy`) ; les autres n'ajoutent rien au cluster. |
| `backup_s3_provider` | `ovh`, `scaleway`, `aws`, `backblaze`, `r2`, `other` | Région et endpoint S3 par défaut de Velero. |
| `profile` | `small` (8 Go), `medium` (16 Go) | Runners CI simultanés (1 ou 3), rétention et mémoire de VictoriaMetrics et VictoriaLogs. |

La CI du template (`.github/workflows/template.yml`) génère une combinaison par fichier de `tests/stacks/` et vérifie le résultat : variables toutes remplacées, YAML valide, scripts bash (`bash -n`, shellcheck), manifestes (kubeconform), chart Helm.

## Mises à jour des dépendances

Le Renovate du lab suit aussi ce dépôt (option `renovate_extra_repositories` du lab). `renovate.json` à la racine reprend les règles de `template/renovate.json` (preset local) et les applique aux chemins `template/…`, fichiers `.jinja` compris. Une fois une PR Renovate mergée ici, publier un tag puis lancer `uvx copier update` dans les dépôts générés.

Renovate ne lit pas les fichiers dont le YAML n'est valide qu'après rendu (blocs `[% if %]`) : leurs versions éventuelles sont à suivre à la main. Aujourd'hui, aucun ne contient de version figée.

## Ce que le template ne livre pas

Ces fichiers sont propres à un cluster : `uv run bootstrap/bootstrap.py seal` les génère dans le dépôt généré.

- `infra/secrets/*.yaml` : SealedSecrets chiffrés avec la clé du cluster ;
- `infra/08-sealed-secrets/pub-cert.pem` : certificat public de Sealed Secrets ;
- `infra/12-kyverno/cosign.pub` : clé publique de signature des images.

## Feuille de route

1. ✅ **Centraliser la configuration** : `stack.yaml` et variables dans tous les fichiers concernés.
2. ✅ **Fournisseurs interchangeables** : DNS (OVH, Cloudflare, Route 53), stockage S3, canal d'alerte (ntfy, Telegram, Discord, Slack), profils `small` et `medium`. Reste à faire : un profil « cluster existant » (sans k3s) et Kyverno pour `medium`.
3. ✅ **Bootstrap** (`bootstrap/bootstrap.py` + `infra/bootstrap-cluster.sh`) : clé Sealed Secrets générée sur le poste, mots de passe et clé cosign, GitHub Apps par manifest flow, secrets scellés, dépôt GitHub configuré, cluster installé en une commande. Le scellement est testé en CI contre un vrai contrôleur (kind) ; le parcours complet sur un VPS neuf reste à valider (étape 4).
4. Tester une reconstruction complète sur un VPS jetable, idéalement chaque semaine.
5. Documenter un démarrage en 15 minutes.
6. Publier le template.

## Vérifier le template

```bash
# Le rendu avec les valeurs du lab doit être identique au dépôt du lab (hors fichiers d'instance)
uvx copier copy --defaults --data-file stack-lab.yaml . /tmp/rendu
git -C ../github-flow-sandbox archive HEAD | tar -x -C /tmp/ref
diff -rq /tmp/ref /tmp/rendu -x secrets -x pub-cert.pem -x 12-kyverno -x scripts
```
