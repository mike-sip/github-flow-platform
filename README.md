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

## Ce que le template ne livre pas

Ces fichiers sont propres à un cluster et seront générés par le bootstrap (étape 3 de la feuille de route) :

- `infra/secrets/*.yaml` : SealedSecrets chiffrés avec la clé du cluster ;
- `infra/08-sealed-secrets/pub-cert.pem` : certificat public de Sealed Secrets ;
- `infra/12-kyverno/cosign.pub` : clé publique de signature des images.

## Feuille de route

1. ✅ **Centraliser la configuration** : `stack.yaml` et variables dans tous les fichiers concernés.
2. Rendre les fournisseurs interchangeables : DNS (Cloudflare, Route 53…), stockage S3, canal d'alerte ; profils de taille (`small`, `medium`, `existing`).
3. Écrire le bootstrap : secrets générés et scellés, GitHub Apps créées par manifest flow, clé cosign.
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
