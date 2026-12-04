# -*- coding: utf-8 -*-
"""
Servicio de exportación e importación de copias de seguridad portables entre equipos.

Permite migrar toda la configuración de TelegramAccess —incluidos `api_id`, `api_hash`,
claves de IA y demás secretos protegidos por DPAPI de Windows— en un paquete `.zip` donde
las credenciales viajan cifradas con una contraseña elegida por el usuario (PBKDF2-SHA256 +
Fernet) y se recifran automáticamente con el DPAPI del ordenador destino al restaurar.
"""

import base64
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .paths import DATA_DIR, get_data_path
from .security import security
from .config_manager import config
from .version import APP_NAME, APP_VERSION

log = logging.getLogger(__name__)

_ITERACIONES_KDF = 480_000
_MANIFEST_NAME = "manifest.json"
_SECRETS_ENTRY = "secrets.tgsec"
_CONFIG_EXCLUIDOS = {"secrets.enc", "secrets.key"}


def _derivar_fernet(password: str, salt: bytes) -> Fernet:
    if not password:
        raise ValueError(_("La contraseña no puede estar vacía."))
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=_ITERACIONES_KDF,
    )
    clave = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
    return Fernet(clave)


def _cifrar_secretos(secretos: dict, password: str) -> bytes:
    salt = os.urandom(16)
    f = _derivar_fernet(password, salt)
    payload = json.dumps({"secrets": secretos}, ensure_ascii=False).encode("utf-8")
    token = f.encrypt(payload)
    envoltorio = {
        "kdf": "pbkdf2-sha256",
        "iterations": _ITERACIONES_KDF,
        "salt": base64.b64encode(salt).decode("ascii"),
        "token": token.decode("ascii"),
    }
    return json.dumps(envoltorio, ensure_ascii=False).encode("utf-8")


def _descifrar_secretos(raw: bytes, password: str) -> dict:
    try:
        env = json.loads(raw.decode("utf-8"))
        salt = base64.b64decode(env["salt"])
        iters = int(env.get("iterations", _ITERACIONES_KDF))
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=iters,
        )
        clave = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
        datos = Fernet(clave).decrypt(env["token"].encode("ascii"))
        obj = json.loads(datos.decode("utf-8"))
        sec = obj.get("secrets", {})
        if not isinstance(sec, dict):
            raise ValueError("Formato de secretos inválido")
        return sec
    except InvalidToken:
        raise ValueError(_("Contraseña incorrecta o archivo de copia dañado."))
    except ValueError:
        raise
    except Exception:
        raise ValueError(_("Contraseña incorrecta o archivo de copia no válido."))


def _nombre_config_incluible(nombre: str) -> bool:
    if not nombre or nombre in _CONFIG_EXCLUIDOS or nombre.startswith("secrets.enc.ilegible"):
        return False
    if nombre.endswith(".tmp"):
        return False
    return True


def _es_archivo_config_incluible(path: Path) -> bool:
    return path.is_file() and _nombre_config_incluible(path.name)


def _es_archivo_sesion_incluible(path: Path) -> bool:
    if not path.is_file():
        return False
    n = path.name
    if n.endswith("-journal") or n.endswith("-wal") or n.endswith("-shm") or n.endswith(".tmp"):
        return False
    return True


def exportar_copia_seguridad(ruta_zip: str, password: str, incluir_db: bool = True) -> Dict[str, Any]:
    """Exporta configuración, credenciales cifradas con `password`, sesiones y (opcionalmente)
    una instantánea consistente de `telegram.db` a `ruta_zip`."""
    if not password or len(password) < 4:
        raise ValueError(_("Introduce una contraseña de al menos 4 caracteres para proteger tus credenciales."))

    destino = Path(ruta_zip)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = destino.with_name(f".{destino.name}.{os.getpid()}.tmp")

    # Asegurar que la configuración en memoria está volcada en disco antes de empaquetar.
    try:
        config.save()
    except Exception:
        pass

    secretos = security.exportar_secretos()
    datos_secretos = _cifrar_secretos(secretos, password)

    config_dir = get_data_path("config")
    sessions_dir = get_data_path("sessions")
    db_src = get_data_path("database/telegram.db")

    archivos_config = []
    if config_dir.exists():
        archivos_config = [p for p in sorted(config_dir.iterdir()) if _es_archivo_config_incluible(p)]

    archivos_sesion = []
    if sessions_dir.exists():
        archivos_sesion = [p for p in sorted(sessions_dir.iterdir()) if _es_archivo_sesion_incluible(p)]

    tmp_dir = Path(tempfile.mkdtemp(prefix="tgaccess_bak_"))
    try:
        db_tmp = tmp_dir / "telegram.db"
        tiene_db = False
        if incluir_db and db_src.exists():
            # Backup en caliente de SQLite: funciona aunque la app esté abierta en modo WAL.
            src_conn = sqlite3.connect(str(db_src), timeout=30.0)
            try:
                dst_conn = sqlite3.connect(str(db_tmp))
                try:
                    src_conn.backup(dst_conn)
                    tiene_db = True
                finally:
                    dst_conn.close()
            finally:
                src_conn.close()

        manifest = {
            "app": APP_NAME,
            "version": APP_VERSION,
            "format": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "secrets_count": len(secretos),
            "has_api_credentials": bool(secretos.get("telegram:api_id") and secretos.get("telegram:api_hash")),
            "has_db": tiene_db,
            "config_files": [p.name for p in archivos_config],
            "session_files": [p.name for p in archivos_sesion],
        }

        with zipfile.ZipFile(str(tmp_zip), "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(_MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.writestr(_SECRETS_ENTRY, datos_secretos)
            for p in archivos_config:
                zf.write(str(p), f"config/{p.name}")
            for p in archivos_sesion:
                zf.write(str(p), f"sessions/{p.name}")
            if tiene_db and db_tmp.exists():
                zf.write(str(db_tmp), "database/telegram.db")

        os.replace(str(tmp_zip), str(destino))
        return {
            "ruta": str(destino),
            "size_bytes": destino.stat().st_size,
            "secrets_count": len(secretos),
            "has_api_credentials": manifest["has_api_credentials"],
            "config_count": len(archivos_config),
            "session_count": len(archivos_sesion),
            "has_db": tiene_db,
        }
    except Exception:
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except Exception:
                pass
        raise
    finally:
        shutil.rmtree(str(tmp_dir), ignore_errors=True)


def inspeccionar_copia_seguridad(ruta_zip: str, password: str) -> Dict[str, Any]:
    """Valida la contraseña y devuelve el resumen del contenido sin modificar archivos locales."""
    origen = Path(ruta_zip)
    if not origen.is_file():
        raise FileNotFoundError(_("No se encuentra el archivo de copia seleccionado."))
    if not password:
        raise ValueError(_("Introduce la contraseña con la que protegiste la copia."))

    try:
        with zipfile.ZipFile(str(origen), "r") as zf:
            nombres = set(zf.namelist())
            if _MANIFEST_NAME not in nombres or _SECRETS_ENTRY not in nombres:
                raise ValueError(_("El archivo seleccionado no es una copia de seguridad válida de TelegramAccess."))
            manifest = json.loads(zf.read(_MANIFEST_NAME).decode("utf-8"))
            secretos = _descifrar_secretos(zf.read(_SECRETS_ENTRY), password)
    except zipfile.BadZipFile:
        raise ValueError(_("El archivo seleccionado no es un ZIP válido o está dañado."))

    return {
        "app": manifest.get("app", APP_NAME),
        "version": manifest.get("version", "?"),
        "created_at": manifest.get("created_at", ""),
        "secrets_count": len(secretos),
        "has_api_credentials": bool(secretos.get("telegram:api_id") and secretos.get("telegram:api_hash")),
        "config_count": len(manifest.get("config_files") or []),
        "session_count": len(manifest.get("session_files") or []),
        "has_db": bool(manifest.get("has_db")),
    }


def _sanear_nombre_relativo(nombre: str, prefijo: str) -> str:
    if not nombre.startswith(prefijo):
        return ""
    rel = nombre[len(prefijo):]
    if not rel or "/" in rel or "\\" in rel or rel in (".", ".."):
        return ""
    return rel


def importar_copia_seguridad(ruta_zip: str, password: str,
                             detener_servicios_cb=None) -> Dict[str, Any]:
    """Valida e importa configuración, credenciales (recifrándolas para este PC), sesiones
    y base de datos desde `ruta_zip`."""
    origen = Path(ruta_zip)
    if not origen.is_file():
        raise FileNotFoundError(_("No se encuentra el archivo de copia seleccionado."))
    if not password:
        raise ValueError(_("Introduce la contraseña con la que protegiste la copia."))

    tmp_dir = Path(tempfile.mkdtemp(prefix="tgaccess_imp_"))
    try:
        with zipfile.ZipFile(str(origen), "r") as zf:
            nombres = set(zf.namelist())
            if _MANIFEST_NAME not in nombres or _SECRETS_ENTRY not in nombres:
                raise ValueError(_("El archivo seleccionado no es una copia de seguridad válida de TelegramAccess."))
            manifest = json.loads(zf.read(_MANIFEST_NAME).decode("utf-8"))
            secretos = _descifrar_secretos(zf.read(_SECRETS_ENTRY), password)

            # Extraer de forma segura a carpeta temporal antes de tocar DATA_DIR.
            for miembro in zf.infolist():
                if miembro.is_dir():
                    continue
                if miembro.filename == "database/telegram.db":
                    (tmp_dir / "telegram.db").write_bytes(zf.read(miembro.filename))
                    continue
                cfg_name = _sanear_nombre_relativo(miembro.filename, "config/")
                if cfg_name and _nombre_config_incluible(cfg_name):
                    d = tmp_dir / "config"
                    d.mkdir(exist_ok=True)
                    (d / cfg_name).write_bytes(zf.read(miembro.filename))
                    continue
                ses_name = _sanear_nombre_relativo(miembro.filename, "sessions/")
                if ses_name and not ses_name.endswith(".tmp"):
                    d = tmp_dir / "sessions"
                    d.mkdir(exist_ok=True)
                    (d / ses_name).write_bytes(zf.read(miembro.filename))

        # Detener clientes activos (Telegram / reproductor) para liberar bloqueos antes de sustituir.
        if detener_servicios_cb:
            try:
                detener_servicios_cb()
            except Exception as e:
                log.debug("Aviso al detener servicios antes de restaurar: %s", e)

        # Respaldo rápido por seguridad de settings/db actuales antes de sobrescribir.
        respaldo_dir = DATA_DIR / "backups" / f"antes_de_importar_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        respaldo_dir.mkdir(parents=True, exist_ok=True)

        cfg_dest = get_data_path("config")
        cfg_dest.mkdir(parents=True, exist_ok=True)
        cfg_stage = tmp_dir / "config"
        cfg_restaurados = 0
        if cfg_stage.exists():
            for f in cfg_stage.iterdir():
                actual = cfg_dest / f.name
                if actual.exists():
                    try:
                        shutil.copy2(str(actual), str(respaldo_dir / f.name))
                    except Exception:
                        pass
                shutil.copy2(str(f), str(actual))
                cfg_restaurados += 1

        ses_dest = get_data_path("sessions")
        ses_dest.mkdir(parents=True, exist_ok=True)
        ses_stage = tmp_dir / "sessions"
        ses_restaurados = 0
        if ses_stage.exists():
            for f in ses_stage.iterdir():
                shutil.copy2(str(f), str(ses_dest / f.name))
                ses_restaurados += 1

        db_restaurada = False
        db_stage = tmp_dir / "telegram.db"
        if db_stage.exists():
            from .database import db
            from .migrations import ejecutar_migraciones
            db_dest = get_data_path("database/telegram.db")
            db_dest.parent.mkdir(parents=True, exist_ok=True)
            db.close()
            try:
                if db_dest.exists():
                    try:
                        shutil.copy2(str(db_dest), str(respaldo_dir / "telegram.db"))
                    except Exception:
                        pass
                for suf in ("-wal", "-shm"):
                    aux = Path(str(db_dest) + suf)
                    if aux.exists():
                        try:
                            aux.unlink()
                        except Exception:
                            pass
                shutil.copy2(str(db_stage), str(db_dest))
                db_restaurada = True
            finally:
                db.connect()
                try:
                    ejecutar_migraciones()
                except Exception as e:
                    log.debug("Aviso ejecutando migraciones tras importar: %s", e)

        # Recargar configuración en memoria desde disco e importar secretos con DPAPI de ESTE PC.
        config.load()
        n_sec = security.importar_secretos(secretos, reemplazar=True)

        return {
            "version": manifest.get("version", "?"),
            "secrets_count": n_sec,
            "has_api_credentials": bool(secretos.get("telegram:api_id") and secretos.get("telegram:api_hash")),
            "config_count": cfg_restaurados,
            "session_count": ses_restaurados,
            "has_db": db_restaurada,
            "backup_previo": str(respaldo_dir),
        }
    finally:
        shutil.rmtree(str(tmp_dir), ignore_errors=True)
