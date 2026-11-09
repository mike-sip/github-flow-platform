# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "cryptography>=43",
#   "bcrypt>=4.2",
#   "pyyaml>=6",
#   "requests>=2.32",
# ]
# ///
"""Bootstrap de la plateforme : tout ce qui se prépare depuis ton poste, avant le VPS.

    uv run bootstrap/bootstrap.py all          # enchaîne les étapes ci-dessous
    uv run bootstrap/bootstrap.py init         # clés et mots de passe générés
    uv run bootstrap/bootstrap.py apps         # GitHub Apps créées par « manifest flow »
    uv run bootstrap/bootstrap.py credentials  # identifiants externes (DNS, S3, SSO, alertes)
    uv run bootstrap/bootstrap.py seal         # SealedSecrets dans infra/secrets/
    uv run bootstrap/bootstrap.py github       # secrets Actions, webhooks, ruleset
    uv run bootstrap/bootstrap.py status       # ce qui est fait, ce qui manque

Tout ce qui est secret reste dans .bootstrap/ (ignoré par Git). Garde-en une copie
chiffrée hors du poste : la clé de Sealed Secrets y est, et sans elle les fichiers de
infra/secrets/ ne peuvent plus être déchiffrés.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import getpass
import hashlib
import http.server
import json
import os
import platform
import secrets
import shutil
import string
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import bcrypt
import requests
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / ".bootstrap"
STATE_FILE = STATE_DIR / "state.json"
GITHUB_API = "https://api.github.com"

# Droits minimaux de chaque GitHub App (permissions « Repository »)
APPS = {
    "argocd": {
        "usage": "Argo CD : lecture du dépôt, détection des PR, statuts et commentaires",
        "permissions": {"contents": "read", "metadata": "read", "pull_requests": "write",
                        "statuses": "write", "deployments": "write"},
    },
    "arc": {
        "usage": "Actions Runner Controller : enregistrement des runners",
        "permissions": {"administration": "write", "metadata": "read"},
    },
    "release": {
        "usage": "release.yml : commit du tag de prod sur main",
        "permissions": {"contents": "write", "metadata": "read"},
    },
    "renovate": {
        "usage": "Renovate : PR de mise à jour des dépendances",
        "permissions": {"contents": "write", "pull_requests": "write", "issues": "write",
                        "workflows": "write", "checks": "write", "statuses": "write",
                        "administration": "read", "vulnerability_alerts": "read",
                        "metadata": "read"},
    },
}


# --- Utilitaires -------------------------------------------------------------

def info(msg: str) -> None:
    print(f"==> {msg}")


def warn(msg: str) -> None:
    print(f"/!\\ {msg}")


def die(msg: str) -> None:
    sys.exit(f"Erreur : {msg}")


def answers() -> dict:
    path = ROOT / ".copier-answers.yml"
    if not path.exists():
        die(".copier-answers.yml introuvable : lance ce script à la racine d'un dépôt généré par le template.")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"generated": {}, "apps": {}, "credentials": {}}


def save_state(state: dict) -> None:
    write_private(STATE_FILE, json.dumps(state, indent=2, ensure_ascii=False))


def write_private(path: Path, content: str | bytes) -> None:
    """Écrit un fichier lisible par son seul propriétaire (sans effet sous Windows)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode() if isinstance(content, str) else content
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def rand_hex(n: int = 24) -> str:
    return secrets.token_hex(n)


def rand_password(n: int = 32) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


def bcrypt_hash(password: str, prefix: str = "$2a$") -> str:
    """bcrypt (coût 10). $2a$, $2b$ et $2y$ désignent le même algorithme ; ntfy veut $2a$."""
    h = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=10)).decode()
    return prefix + h[4:]


def ntfy_token() -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "tk_" + "".join(secrets.choice(alphabet) for _ in range(29))


def ensure_gitignore() -> None:
    gi = ROOT / ".gitignore"
    lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    if ".bootstrap/" not in lines:
        with gi.open("a", encoding="utf-8") as f:
            f.write("\n# Secrets du bootstrap (clés, mots de passe) : jamais dans Git\n.bootstrap/\n")
        info(".bootstrap/ ajouté au .gitignore")


# --- init : clés et mots de passe ---------------------------------------------

def generate_sealing_key() -> None:
    key_path, crt_path = STATE_DIR / "vps" / "sealed-secrets.key", STATE_DIR / "vps" / "sealed-secrets.crt"
    if key_path.exists() and crt_path.exists():
        return
    info("Clé Sealed Secrets (RSA 4096, certificat valable 10 ans)")
    key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sealed-secret"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "sealed-secret")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    write_private(key_path, key.private_bytes(serialization.Encoding.PEM,
                                              serialization.PrivateFormat.TraditionalOpenSSL,
                                              serialization.NoEncryption()))
    write_private(crt_path, cert.public_bytes(serialization.Encoding.PEM))


def cosign_binary() -> Path:
    """cosign v2, téléchargé et vérifié par somme de contrôle (même version que la CI)."""
    action = ROOT / ".github" / "actions" / "scan-and-sign" / "action.yml"
    version = next(l.split(":", 1)[1].strip() for l in action.read_text(encoding="utf-8").splitlines()
                   if l.strip().startswith("COSIGN_VERSION:"))
    system = {"Windows": "windows", "Darwin": "darwin"}.get(platform.system(), "linux")
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "amd64"
    asset = f"cosign-{system}-{arch}" + (".exe" if system == "windows" else "")
    dest = STATE_DIR / "bin" / f"{version}-{asset}"
    if dest.exists():
        return dest
    base = f"https://github.com/sigstore/cosign/releases/download/{version}"
    info(f"Téléchargement de cosign {version}")
    sums = requests.get(f"{base}/cosign_checksums.txt", timeout=60)
    sums.raise_for_status()
    expected = next(l.split()[0] for l in sums.text.splitlines() if l.split()[-1] == asset)
    blob = requests.get(f"{base}/{asset}", timeout=300)
    blob.raise_for_status()
    if hashlib.sha256(blob.content).hexdigest() != expected:
        die("somme de contrôle de cosign invalide")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(blob.content)
    dest.chmod(0o755)
    return dest


def generate_cosign_keys(state: dict) -> None:
    if (STATE_DIR / "cosign.key").exists():
        return
    password = state["generated"].setdefault("cosign_password", rand_password())
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "COSIGN_PASSWORD": password}
        subprocess.run([str(cosign_binary()), "generate-key-pair"], cwd=tmp, env=env, check=True,
                       stdout=subprocess.DEVNULL)
        write_private(STATE_DIR / "cosign.key", Path(tmp, "cosign.key").read_bytes())
        write_private(STATE_DIR / "cosign.pub", Path(tmp, "cosign.pub").read_bytes())
    info("Paire de clés cosign générée")


def cmd_init(args) -> None:
    ensure_gitignore()
    state = load_state()
    gen = state["generated"]
    defaults = {
        "registry_ci_password": rand_hex,
        "registry_puller_password": rand_hex,
        "grafana_admin_password": rand_password,
        "argocd_server_secretkey": lambda: rand_password(48),
        "argocd_admin_password": rand_password,  # compte admin désactivé, secret de secours
        "github_webhook_secret": lambda: rand_hex(32),
        "cosign_password": rand_password,
        "ntfy_user_password": rand_password,
        "ntfy_alertmanager_password": rand_password,
        "ntfy_alertmanager_token": ntfy_token,
    }
    for key, fn in defaults.items():
        gen.setdefault(key, fn())
    gen.setdefault("argocd_admin_password_mtime", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    save_state(state)
    generate_sealing_key()
    if args.no_cosign:
        warn("cosign ignoré (--no-cosign) : clé de signature à générer plus tard")
    else:
        generate_cosign_keys(state)
        save_state(state)
    if args.test_fixtures:
        fill_test_fixtures(state)
        save_state(state)
    info(f"Fait. Secrets dans {STATE_DIR.relative_to(ROOT)}/ : garde-en une copie chiffrée hors de ce poste.")


def fill_test_fixtures(state: dict) -> None:
    """Valeurs factices pour tester seal sans GitHub ni fournisseurs (CI du template)."""
    warn("Valeurs FACTICES (--test-fixtures) : à n'utiliser que pour les tests")
    for i, role in enumerate(APPS, start=1):
        if role in state["apps"]:
            continue
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        write_private(STATE_DIR / "apps" / f"{role}.pem",
                      key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                        serialization.NoEncryption()))
        state["apps"][role] = {"id": 1000 + i, "slug": f"test-{role}", "installation_id": 2000 + i}
    for name in required_credentials(answers()):
        state["credentials"].setdefault(name, f"test-{name}")


# --- apps : GitHub Apps par manifest flow --------------------------------------

def app_jwt(app_id: int, pem: bytes) -> str:
    key = serialization.load_pem_private_key(pem, password=None)
    b64 = lambda d: base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).rstrip(b"=")
    now = int(time.time())
    unsigned = b64({"alg": "RS256", "typ": "JWT"}) + b"." + b64({"iat": now - 60, "exp": now + 540, "iss": app_id})
    sig = key.sign(unsigned, padding.PKCS1v15(), hashes.SHA256())
    return (unsigned + b"." + base64.urlsafe_b64encode(sig).rstrip(b"=")).decode()


def manifest_flow(role: str, a: dict) -> dict:
    owner, repo = a["github_owner"], a["github_repo"]
    owner_type = requests.get(f"{GITHUB_API}/users/{owner}", timeout=30).json().get("type", "User")
    state_token = secrets.token_urlsafe(16)
    result: dict = {}
    done = threading.Event()

    with socketserver_port() as port:
        manifest = {
            "name": f"{a['github_app_prefix']}-{role}",
            "url": f"https://github.com/{owner}/{repo}",
            "hook_attributes": {"url": f"https://github.com/{owner}/{repo}", "active": False},
            "redirect_url": f"http://127.0.0.1:{port}/callback",
            "public": False,
            "default_permissions": APPS[role]["permissions"],
            "default_events": [],
        }
        target = (f"https://github.com/organizations/{owner}/settings/apps/new" if owner_type == "Organization"
                  else "https://github.com/settings/apps/new")

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):  # pas de bruit dans le terminal
                pass

            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                if url.path == "/":
                    form = (f'<form id="f" method="post" action="{target}?state={state_token}">'
                            f'<input type="hidden" name="manifest" value="{html_escape(json.dumps(manifest))}">'
                            f'<p>Création de la GitHub App <b>{manifest["name"]}</b>…</p>'
                            '<button type="submit">Continuer sur GitHub</button></form>'
                            '<script>document.getElementById("f").submit()</script>')
                    self._reply(form)
                elif url.path == "/callback":
                    q = urllib.parse.parse_qs(url.query)
                    if q.get("state", [""])[0] != state_token:
                        self._reply("État invalide : relance la commande.", 400)
                        return
                    result["code"] = q.get("code", [""])[0]
                    self._reply("<p>GitHub App créée. Tu peux fermer cet onglet et revenir au terminal.</p>")
                    done.set()
                else:
                    self._reply("Introuvable", 404)

            def _reply(self, body: str, status: int = 200):
                data = f"<!doctype html><meta charset=utf-8><body style='font-family:sans-serif'>{body}".encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = http.server.HTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{port}/"
        info(f"App « {manifest['name']} » ({APPS[role]['usage']})")
        print(f"    Ouvre {url} si le navigateur ne s'ouvre pas, puis valide la création sur GitHub.")
        webbrowser.open(url)
        if not done.wait(timeout=900):
            server.shutdown()
            die("pas de retour de GitHub après 15 minutes")
        server.shutdown()

    r = requests.post(f"{GITHUB_API}/app-manifests/{result['code']}/conversions",
                      headers={"Accept": "application/vnd.github+json"}, timeout=30)
    if r.status_code != 201:
        die(f"conversion du manifest refusée ({r.status_code}) : {r.text}")
    return r.json()


class socketserver_port:
    """Réserve un port local libre."""

    def __enter__(self) -> int:
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        return self.port

    def __exit__(self, *_):
        return False


def html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def find_installation(app: dict, pem: bytes, owner: str, repo: str, wait: bool) -> int | None:
    headers = {"Authorization": f"Bearer {app_jwt(app['id'], pem)}", "Accept": "application/vnd.github+json"}
    deadline = time.time() + (600 if wait else 0)
    while True:
        r = requests.get(f"{GITHUB_API}/repos/{owner}/{repo}/installation", headers=headers, timeout=30)
        if r.status_code == 200:
            return r.json()["id"]
        if time.time() >= deadline:
            return None
        time.sleep(5)


def cmd_apps(args) -> None:
    a = answers()
    state = load_state()
    for role in APPS:
        app = state["apps"].get(role)
        if not app:
            data = manifest_flow(role, a)
            write_private(STATE_DIR / "apps" / f"{role}.pem", data["pem"])
            app = state["apps"][role] = {"id": data["id"], "slug": data["slug"],
                                         "client_id": data.get("client_id")}
            save_state(state)
            info(f"App créée : {data['slug']} (ID {data['id']})")
        if not app.get("installation_id"):
            pem = (STATE_DIR / "apps" / f"{role}.pem").read_bytes()
            install_url = f"https://github.com/apps/{app['slug']}/installations/new"
            print(f"    Installe « {app['slug']} » sur le dépôt {a['github_owner']}/{a['github_repo']} : {install_url}")
            webbrowser.open(install_url)
            inst = find_installation(app, pem, a["github_owner"], a["github_repo"], wait=True)
            if not inst:
                die(f"{app['slug']} n'est pas installée sur le dépôt : installe-la puis relance « apps »")
            app["installation_id"] = inst
            save_state(state)
            info(f"{app['slug']} installée (installation {inst})")
    argo = state["apps"]["argocd"]
    if str(a.get("argocd_app_id")) != str(argo["id"]) or str(a.get("argocd_installation_id")) != str(argo["installation_id"]):
        print("\n    Reporte les IDs de l'App Argo CD dans le dépôt (fichier de valeurs d'Argo CD) :")
        print(f"      uvx copier update --defaults --data argocd_app_id={argo['id']} "
              f"--data argocd_installation_id={argo['installation_id']}")


# --- credentials : identifiants externes ---------------------------------------

def required_credentials(a: dict) -> dict:
    """Identifiants à saisir, selon les choix du template : nom -> question."""
    creds = {}
    dns = a.get("dns_provider", "ovh")
    if dns == "ovh":
        creds |= {"ovh_application_key": "OVH application key", "ovh_application_secret": "OVH application secret",
                  "ovh_consumer_key": "OVH consumer key"}
    elif dns == "cloudflare":
        creds["cloudflare_api_token"] = "Token API Cloudflare (Edit zone DNS)"
    elif dns == "route53":
        creds["route53_secret_access_key"] = "Secret access key AWS (Route 53)"
    creds |= {
        "s3_access_key": "Clé d'accès S3 (sauvegardes)",
        "s3_secret_key": "Clé secrète S3 (sauvegardes)",
        "argocd_oauth_client_id": f"Client ID de l'OAuth App GitHub d'Argo CD (callback https://argocd.{a['domain']}/api/dex/callback)",
        "argocd_oauth_client_secret": "Client secret de l'OAuth App d'Argo CD",
        "grafana_oauth_client_id": f"Client ID de l'OAuth App GitHub de Grafana (callback https://grafana.{a['domain']}/login/github)",
        "grafana_oauth_client_secret": "Client secret de l'OAuth App de Grafana",
    }
    channel = a.get("alerts_channel", "ntfy")
    if channel == "telegram":
        creds["telegram_bot_token"] = "Token du bot Telegram (@BotFather)"
    elif channel in ("discord", "slack"):
        creds[f"{channel}_webhook_url"] = f"URL du webhook {channel.capitalize()}"
    return creds


def cmd_credentials(args) -> None:
    a = answers()
    state = load_state()
    for name, question in required_credentials(a).items():
        if state["credentials"].get(name) and not args.reset:
            continue
        env = os.environ.get("BOOTSTRAP_" + name.upper())
        if env:
            state["credentials"][name] = env
            continue
        value = getpass.getpass(f"{question} : ").strip()
        if not value:
            die(f"{name} est obligatoire")
        state["credentials"][name] = value
        save_state(state)
    save_state(state)
    info("Identifiants enregistrés dans .bootstrap/state.json")


# --- seal : SealedSecrets -----------------------------------------------------

def app_pem(role: str) -> str:
    return (STATE_DIR / "apps" / f"{role}.pem").read_text(encoding="utf-8")


def build_secrets(a: dict, state: dict) -> list[dict]:
    """Liste des Secrets du cluster (en clair, en mémoire seulement)."""
    g, c, apps = state["generated"], state["credentials"], state["apps"]
    owner = a["github_owner"]
    out = []

    def add(ns, name, data, labels=None):
        out.append({"namespace": ns, "name": name, "data": data, "labels": labels or {}})

    add("registry", "zot-secret", {"htpasswd": (
        f"ci:{bcrypt_hash(g['registry_ci_password'], '$2y$')}\n"
        f"puller:{bcrypt_hash(g['registry_puller_password'], '$2y$')}\n")},
        {"app.kubernetes.io/instance": "zot"})
    add("argocd", "argocd-secret", {
        "admin.password": bcrypt_hash(g["argocd_admin_password"]),
        "admin.passwordMtime": g["argocd_admin_password_mtime"],
        "server.secretkey": g["argocd_server_secretkey"],
        "webhook.github.secret": g["github_webhook_secret"],
    }, {"app.kubernetes.io/component": "server", "app.kubernetes.io/part-of": "argocd"})
    add("argocd", "argocd-notifications-secret", {"github-privateKey": app_pem("argocd")},
        {"app.kubernetes.io/component": "notifications-controller", "app.kubernetes.io/part-of": "argocd"})
    add("argocd", "github-app-repo-creds", {
        "type": "git", "url": f"https://github.com/{owner}",
        "githubAppID": str(apps["argocd"]["id"]),
        "githubAppInstallationID": str(apps["argocd"]["installation_id"]),
        "githubAppPrivateKey": app_pem("argocd"),
    }, {"argocd.argoproj.io/secret-type": "repo-creds"})
    add("argocd", "dex-github", {"clientID": c["argocd_oauth_client_id"],
                                 "clientSecret": c["argocd_oauth_client_secret"]},
        {"app.kubernetes.io/part-of": "argocd"})
    add("arc-runners", "arc-github-app", {
        "github_app_id": str(apps["arc"]["id"]),
        "github_app_installation_id": str(apps["arc"]["installation_id"]),
        "github_app_private_key": app_pem("arc"),
    })
    add("monitoring", "grafana-admin", {"admin-user": "admin", "admin-password": g["grafana_admin_password"]})
    add("monitoring", "grafana-github-oauth", {"GF_AUTH_GITHUB_CLIENT_ID": c["grafana_oauth_client_id"],
                                               "GF_AUTH_GITHUB_CLIENT_SECRET": c["grafana_oauth_client_secret"]})
    add("renovate", "renovate-github-app", {"app-id": str(apps["renovate"]["id"]),
                                            "private-key": app_pem("renovate")})
    add("velero", "velero-s3", {"cloud": (f"[default]\naws_access_key_id={c['s3_access_key']}\n"
                                          f"aws_secret_access_key={c['s3_secret_key']}\n")})

    dns = a.get("dns_provider", "ovh")
    if dns == "ovh":
        add("cert-manager", "ovh-credentials", {"applicationKey": c["ovh_application_key"],
                                                "applicationSecret": c["ovh_application_secret"],
                                                "consumerKey": c["ovh_consumer_key"]})
    elif dns == "cloudflare":
        add("cert-manager", "cloudflare-api-token", {"api-token": c["cloudflare_api_token"]})
    elif dns == "route53":
        add("cert-manager", "route53-credentials", {"secret-access-key": c["route53_secret_access_key"]})

    channel = a.get("alerts_channel", "ntfy")
    if channel == "ntfy":
        user = a.get("ntfy_user") or a["admin_github_login"]
        add("ntfy", "ntfy-auth", {
            "NTFY_AUTH_USERS": (f"{user}:{bcrypt_hash(g['ntfy_user_password'])}:user,"
                                f"alertmanager:{bcrypt_hash(g['ntfy_alertmanager_password'])}:user"),
            "NTFY_AUTH_ACCESS": f"{user}:alertes*:rw,alertmanager:alertes:wo",
            "NTFY_AUTH_TOKENS": f"alertmanager:{g['ntfy_alertmanager_token']}",
            f"{user}-password": g["ntfy_user_password"],
        })
        add("monitoring", "ntfy-alertmanager", {"token": g["ntfy_alertmanager_token"]})
    elif channel == "telegram":
        add("monitoring", "alertmanager-telegram", {"bot-token": c["telegram_bot_token"]})
    else:
        add("monitoring", f"alertmanager-{channel}", {"webhook-url": c[f"{channel}_webhook_url"]})
    return out


def seal_value(public_key, namespace: str, name: str, value: bytes) -> str:
    """Chiffrement hybride de Sealed Secrets (portée « strict », comme kubeseal) :
    clé de session AES-256 chiffrée en RSA-OAEP-SHA256 (label « namespace/nom »),
    valeur chiffrée en AES-GCM avec un nonce nul (clé de session à usage unique)."""
    session = os.urandom(32)
    rsa_ct = public_key.encrypt(session, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                      algorithm=hashes.SHA256(),
                                                      label=f"{namespace}/{name}".encode()))
    aes_ct = AESGCM(session).encrypt(b"\x00" * 12, value, None)
    return base64.b64encode(struct.pack(">H", len(rsa_ct)) + rsa_ct + aes_ct).decode()


def cmd_seal(args) -> None:
    a = answers()
    state = load_state()
    missing = [r for r in APPS if not state["apps"].get(r, {}).get("installation_id")]
    missing += [n for n in required_credentials(a) if not state["credentials"].get(n)]
    if missing:
        die(f"il manque : {', '.join(missing)} (lance « apps » et « credentials »)")
    crt_pem = (STATE_DIR / "vps" / "sealed-secrets.crt").read_bytes()
    public_key = x509.load_pem_x509_certificate(crt_pem).public_key()

    out_dir = ROOT / "infra" / "secrets"
    out_dir.mkdir(parents=True, exist_ok=True)
    fingerprints = {}
    for s in build_secrets(a, state):
        ns, name = s["namespace"], s["name"]
        encrypted = {k: seal_value(public_key, ns, name, v.encode()) for k, v in s["data"].items()}
        template_meta = {"name": name, "namespace": ns}
        if s["labels"]:
            template_meta["labels"] = s["labels"]
        doc = {"apiVersion": "bitnami.com/v1alpha1", "kind": "SealedSecret",
               "metadata": {"name": name, "namespace": ns},
               "spec": {"encryptedData": encrypted, "template": {"metadata": template_meta, "type": "Opaque"}}}
        header = "# Généré par bootstrap/bootstrap.py seal : chiffré, sans danger dans Git.\n"
        (out_dir / f"{ns}-{name}.yaml").write_text(header + yaml.safe_dump(doc, sort_keys=False, width=1000),
                                                    encoding="utf-8")
        fingerprints[f"{ns}/{name}"] = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in s["data"].items()}
    info(f"{len(fingerprints)} SealedSecrets écrits dans infra/secrets/")

    (ROOT / "infra" / "08-sealed-secrets" / "pub-cert.pem").write_bytes(crt_pem)
    if (STATE_DIR / "cosign.pub").exists():
        dest = ROOT / "infra" / "12-kyverno" / "cosign.pub"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(STATE_DIR / "cosign.pub", dest)
    write_private(STATE_DIR / "sealed-fingerprints.json", json.dumps(fingerprints, indent=2))
    write_private(STATE_DIR / "vps" / "registry.env",
                  f"REGISTRY_HOST=registry.{a['domain']}\nPULLER_PASSWORD={state['generated']['registry_puller_password']}\n")
    info("Certificat public et clé cosign publique copiés dans le dépôt ; fichiers du VPS dans .bootstrap/vps/")


def cmd_verify(args) -> None:
    """Compare les Secrets déchiffrés par le contrôleur aux empreintes de « seal » (tests)."""
    fingerprints = json.loads((STATE_DIR / "sealed-fingerprints.json").read_text(encoding="utf-8"))
    bad = 0
    for ref, keys in fingerprints.items():
        ns, name = ref.split("/")
        out = subprocess.run(["kubectl", "-n", ns, "get", "secret", name, "-o", "json"],
                             capture_output=True, text=True)
        if out.returncode != 0:
            print(f"MANQUANT  {ref}")
            bad += 1
            continue
        data = json.loads(out.stdout).get("data", {})
        wrong = [k for k, digest in keys.items()
                 if hashlib.sha256(base64.b64decode(data.get(k, ""))).hexdigest() != digest]
        for k in wrong:
            print(f"DIFFÉRENT {ref} [{k}]")
        bad += len(wrong)
        if not wrong:
            print(f"OK        {ref}")
    if bad:
        die(f"{bad} écart(s)")
    info("Tous les Secrets sont déchiffrés à l'identique")


# --- github : configuration du dépôt -------------------------------------------

def gh(*args, input_text: str | None = None, check: bool = True) -> subprocess.CompletedProcess:
    if not shutil.which("gh"):
        die("GitHub CLI (gh) introuvable : https://cli.github.com puis « gh auth login »")
    return subprocess.run(["gh", *args], input=input_text, capture_output=True, text=True, check=check)


def cmd_github(args) -> None:
    a = answers()
    state = load_state()
    repo = f"{a['github_owner']}/{a['github_repo']}"
    g, apps = state["generated"], state["apps"]

    info("Secrets et variables GitHub Actions")
    values = {"REGISTRY_USERNAME": "ci", "REGISTRY_PASSWORD": g["registry_ci_password"],
              "RELEASE_APP_PRIVATE_KEY": app_pem("release")}
    if (STATE_DIR / "cosign.key").exists():
        values |= {"COSIGN_PRIVATE_KEY": (STATE_DIR / "cosign.key").read_text(encoding="utf-8"),
                   "COSIGN_PASSWORD": g["cosign_password"]}
    for name, value in values.items():
        gh("secret", "set", name, "--repo", repo, input_text=value)
        print(f"    secret {name}")
    gh("variable", "set", "RELEASE_APP_ID", "--repo", repo, "--body", str(apps["release"]["id"]))
    print("    variable RELEASE_APP_ID")

    info("Webhooks Argo CD (synchronisation et previews immédiates)")
    existing = {h["config"].get("url") for h in json.loads(gh("api", f"repos/{repo}/hooks").stdout)}
    for url, event in ((f"https://argocd.{a['domain']}/api/webhook", "push"),
                       (f"https://argocd-appset.{a['domain']}/api/webhook", "pull_request")):
        if url in existing:
            print(f"    déjà présent : {url}")
            continue
        gh("api", f"repos/{repo}/hooks", "-X", "POST", "-f", "name=web", "-F", "active=true",
           "-f", f"config[url]={url}", "-f", "config[content_type]=json",
           "-f", f"config[secret]={g['github_webhook_secret']}", "-f", f"events[]={event}")
        print(f"    créé : {url} ({event})")

    info("Ruleset de main (PR obligatoire, seule l'App release passe outre)")
    ruleset = {"name": "main", "target": "branch", "enforcement": "active",
               "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
               "rules": [{"type": "deletion"}, {"type": "non_fast_forward"},
                         {"type": "pull_request", "parameters": {
                             "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": False,
                             "require_code_owner_review": False, "require_last_push_approval": False,
                             "required_review_thread_resolution": False}}],
               "bypass_actors": [{"actor_id": apps["release"]["id"], "actor_type": "Integration",
                                  "bypass_mode": "always"}]}
    r = gh("api", f"repos/{repo}/rulesets", "-X", "POST", "--input", "-",
           input_text=json.dumps(ruleset), check=False)
    if r.returncode == 0:
        print("    ruleset créé")
    elif "already exists" in r.stdout + r.stderr or "Name must be unique" in r.stdout + r.stderr:
        print("    ruleset déjà présent")
    else:
        warn("ruleset non créé (dépôt privé sans GitHub Pro ?) : main n'est pas protégée par GitHub.")


# --- status / all ---------------------------------------------------------------

def cmd_status(args) -> None:
    a = answers()
    state = load_state()
    check = lambda ok: "OK " if ok else "-- "
    print(check((STATE_DIR / "vps" / "sealed-secrets.key").exists()) + "clé Sealed Secrets")
    print(check((STATE_DIR / "cosign.key").exists()) + "clé cosign")
    for role in APPS:
        app = state["apps"].get(role, {})
        print(check(app.get("installation_id")) + f"GitHub App {role}" + (f" ({app['slug']})" if app else ""))
    for name in required_credentials(a):
        print(check(state["credentials"].get(name)) + f"identifiant {name}")
    print(check((STATE_DIR / "sealed-fingerprints.json").exists()) + "SealedSecrets écrits (seal)")


def cmd_all(args) -> None:
    cmd_init(args)
    cmd_apps(args)
    cmd_credentials(args)
    cmd_seal(args)
    cmd_github(args)
    print("""
Étapes suivantes :
  1. git add infra/ && git commit -m "chore: secrets du cluster" && git push
  2. Sur le VPS : sudo ./infra/00-vps/bootstrap.sh
  3. Copie .bootstrap/vps/ sur le VPS (scp -r .bootstrap/vps user@vps:/root/bootstrap-vps)
  4. Sur le VPS : sudo ./infra/bootstrap-cluster.sh /root/bootstrap-vps""")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in [("init", cmd_init), ("apps", cmd_apps), ("credentials", cmd_credentials),
                     ("seal", cmd_seal), ("github", cmd_github), ("status", cmd_status),
                     ("verify", cmd_verify), ("all", cmd_all)]:
        sp = sub.add_parser(name)
        sp.set_defaults(fn=fn)
        if name in ("init", "all"):
            sp.add_argument("--no-cosign", action="store_true", help="ne pas générer la clé cosign")
            sp.add_argument("--test-fixtures", action="store_true", help=argparse.SUPPRESS)
        if name in ("credentials", "all"):
            sp.add_argument("--reset", action="store_true", help="redemander les identifiants déjà saisis")
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
