# -*- coding: utf-8 -*-
"""
Publica la versión compilada de TelegramAccess en GitHub Releases.
Sube el paquete ZIP (TelegramAccess_v1.0.34.zip) y el archivo version.json
asociados al tag v1.0.34.
"""

import os
import sys
import json
import subprocess
import urllib.request
import urllib.error
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_OWNER = "joseonce"
REPO_NAME = "TelegramAccess"

def get_token() -> str:
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"].strip()
    candidatos = [
        BASE_DIR.parent / "github_token.txt",
        BASE_DIR / "github_token.txt",
    ]
    for c in candidatos:
        if c.exists():
            for line in c.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith(("ghp_", "github_pat_")):
                    return line
    return ""

TOKEN = get_token()
if not TOKEN:
    print("[ERROR] No se encontró el token de GitHub (github_token.txt).")
    sys.exit(1)

HEADERS_AUTH = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github.v3+json",
    "User-Agent": "TelegramAccessReleaseUploader/1.0"
}

def api_request(url: str, data=None, method=None, headers=None):
    hdrs = dict(HEADERS_AUTH)
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Publicar release de TelegramAccess en GitHub")
    parser.add_argument("--branch", default="main", help="Rama de Git a subir y usar como target_commitish (por defecto: main)")
    parser.add_argument("--prerelease", action="store_true", help="Publicar como Pre-release para pruebas sin activar /releases/latest")
    args = parser.parse_args()
    target_branch = args.branch
    is_prerelease = bool(args.prerelease)

    version_file = BASE_DIR / "dist" / "version.json"
    if not version_file.exists():
        print(f"[ERROR] No existe {version_file}. Ejecuta antes comprimir_build.py")
        sys.exit(1)

    with open(version_file, "r", encoding="utf-8") as f:
        v_data = json.load(f)

    version_str = v_data.get("version", "1.0.34")
    tag_name = f"v{version_str}"
    release_name = f"TelegramAccess {tag_name}"
    zip_name = v_data.get("name", f"TelegramAccess_{tag_name}.zip")
    zip_path = BASE_DIR / "dist" / zip_name
    notes = v_data.get("notes", "")

    if not zip_path.exists():
        print(f"[ERROR] No existe el paquete ZIP en: {zip_path}")
        sys.exit(1)

    print("=" * 65)
    print(f"  Publicando Release {tag_name} en https://github.com/{REPO_OWNER}/{REPO_NAME}")
    print("=" * 65)

    # 1. Comprobar / Subir cambios locales a Git
    print(f"\n[1/4] Actualizando rama {target_branch} y etiquetas en GitHub...")
    subprocess.run(["git", "add", "-u"], cwd=BASE_DIR, check=False)
    subprocess.run([
        "git", "commit", "-m",
        f"Actualización de TelegramAccess v{version_str}"
    ], cwd=BASE_DIR, check=False)
    
    # Comprobar o crear tag local
    res_tag = subprocess.run(["git", "tag", "-l", tag_name], cwd=BASE_DIR, capture_output=True, text=True)
    if tag_name not in res_tag.stdout:
        subprocess.run(["git", "tag", tag_name], cwd=BASE_DIR, check=True)
        print(f" - Etiqueta {tag_name} creada localmente.")

    # Push a remoto usando token
    remote_push_url = f"https://{TOKEN}@github.com/{REPO_OWNER}/{REPO_NAME}.git"
    clean_url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}.git"
    try:
        subprocess.run(["git", "remote", "set-url", "origin", remote_push_url], cwd=BASE_DIR, check=True)
        subprocess.run(["git", "push", "origin", target_branch], cwd=BASE_DIR, check=False)
        subprocess.run(["git", "push", "origin", tag_name], cwd=BASE_DIR, check=False)
    finally:
        subprocess.run(["git", "remote", "set-url", "origin", clean_url], cwd=BASE_DIR, check=False)

    print(" - Cambios y etiqueta sincronizados con GitHub.")

    # 2. Crear o recuperar Release en GitHub
    print(f"\n[2/4] Comprobando Release para el tag {tag_name}...")
    release = None
    try:
        release = api_request(f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/tags/{tag_name}")
        print(f" - Release existente encontrada (ID: {release.get('id')}).")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            print(f" - Creando nueva Release {tag_name} (prerelease={is_prerelease})...")
            cuerpo = (
                f"### {release_name}\n\n"
                f"Cliente accesible de Telegram para Windows.\n\n"
                f"#### Novedades y mejoras:\n{notes}\n\n"
                f"#### Instalación:\n"
                f"Descargue `{zip_name}`, descomprima en una carpeta y ejecute `TelegramAccess.exe`.\n"
                f"Si ya tiene instalada una versión anterior, el actualizador automático integrado descargará e instalará esta versión preservando su base de datos, sesiones y configuraciones."
            )
            payload = json.dumps({
                "tag_name": tag_name,
                "target_commitish": target_branch,
                "name": release_name,
                "body": cuerpo,
                "draft": False,
                "prerelease": is_prerelease
            }).encode("utf-8")
            release = api_request(
                f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases",
                data=payload,
                method="POST",
                headers={"Content-Type": "application/json"}
            )
            print(f" - Release creada: {release.get('html_url')}")
        else:
            raise

    # 3. Subir archivo ZIP
    print(f"\n[3/4] Subiendo {zip_path.name}...")
    _subir_archivo_asset(release, zip_path, "application/zip")

    # 4. Subir version.json
    print(f"\n[4/4] Subiendo version.json...")
    _subir_archivo_asset(release, version_file, "application/json")

    print("\n" + "=" * 65)
    print("           ¡RELEASE PUBLICADA CON ÉXITO EN GITHUB!")
    print(f"  URL: {release.get('html_url')}")
    print("=" * 65)


def _subir_archivo_asset(release, file_path: Path, content_type: str):
    file_name = file_path.name
    tam = file_path.stat().st_size
    tam_mb = tam / (1024 * 1024)

    # Eliminar asset previo con el mismo nombre si existía
    for asset in release.get("assets", []):
        if asset.get("name") == file_name:
            print(f" - Eliminando asset previo {file_name} (ID: {asset['id']})...")
            req = urllib.request.Request(
                f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/assets/{asset['id']}",
                headers=HEADERS_AUTH,
                method="DELETE"
            )
            with urllib.request.urlopen(req):
                pass
            print(" - Asset anterior eliminado.")
            break

    upload_url = release.get("upload_url", "").split("{")[0] + f"?name={file_name}"
    print(f" - Subiendo {file_name} ({tam_mb:.2f} MB)...")
    with open(file_path, "rb") as f:
        data = f.read()

    headers = dict(HEADERS_AUTH)
    headers["Content-Type"] = content_type
    headers["Content-Length"] = str(tam)

    req = urllib.request.Request(upload_url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        print(f" - [ÉXITO] {file_name} subido correctamente.")
        print(f" - Enlace: {res.get('browser_download_url')}")


if __name__ == "__main__":
    main()
