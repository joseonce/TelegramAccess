# -*- coding: utf-8 -*-
"""Registro detallado de depuración para Telegram Drive (subidas, ignorados y tiempos).

Solo escribe en disco cuando la preferencia `telegram_drive.debug_log` está activada.
Guarda en `data/logs/tgdrive_debug.log` con rotación automática (10 MB x 2 respaldos)
y nunca incluye contraseñas ni claves de cifrado.
"""
import logging
import logging.handlers
import os
import threading
from pathlib import Path
from typing import Optional

from app.core.config_manager import config
from app.core.paths import get_data_path

_MAX_BYTES = 10 * 1024 * 1024
_BACKUPS = 2

_lock = threading.Lock()
_logger_inst: Optional[logging.Logger] = None
_logger_path: Optional[str] = None


def tgdrive_debug_activo() -> bool:
    """Devuelve True si el usuario activó el log detallado de depuración de Telegram Drive."""
    try:
        return bool(config.get("telegram_drive", "debug_log", False))
    except Exception:
        return False


def ruta_debug_log() -> Path:
    """Ruta del archivo de registro detallado de Telegram Drive."""
    logs_dir = get_data_path("logs")
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir / "tgdrive_debug.log"


def _obtener_logger() -> logging.Logger:
    global _logger_inst, _logger_path
    ruta = str(ruta_debug_log())
    if _logger_inst is not None and _logger_path == ruta:
        return _logger_inst
    lg = logging.getLogger("tgdrive.debug_file")
    lg.setLevel(logging.INFO)
    lg.propagate = False
    for h in list(lg.handlers):
        try:
            lg.removeHandler(h)
            h.close()
        except Exception:
            pass
    handler = logging.handlers.RotatingFileHandler(
        ruta, maxBytes=_MAX_BYTES, backupCount=_BACKUPS, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("[%(asctime)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
    lg.addHandler(handler)
    _logger_inst = lg
    _logger_path = ruta
    return lg


def formatear_bytes(num_bytes: int) -> str:
    val = float(max(0, int(num_bytes or 0)))
    for unidad in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unidad == "TB":
            return f"{int(val)} B" if unidad == "B" else f"{val:.2f} {unidad}"
        val /= 1024.0
    return "0 B"


def formatear_duracion(segundos: float) -> str:
    s = max(0.0, float(segundos or 0.0))
    if s < 1.0:
        return f"{int(round(s * 1000))} ms"
    if s < 60.0:
        return f"{s:.2f} s"
    mins, rem = divmod(s, 60.0)
    if mins < 60:
        return f"{int(mins)}m {rem:.1f}s"
    horas, mins = divmod(int(mins), 60)
    return f"{horas}h {mins}m {rem:.0f}s"


def formatear_velocidad(size_bytes: int, segundos: float) -> str:
    if not size_bytes or not segundos or segundos <= 0:
        return "-"
    mb_s = (float(size_bytes) / (1024.0 * 1024.0)) / float(segundos)
    if mb_s >= 1.0:
        return f"{mb_s:.2f} MB/s"
    kb_s = (float(size_bytes) / 1024.0) / float(segundos)
    return f"{kb_s:.1f} KB/s"


def registrar_debug(evento: str, detalle: str):
    """Escribe una línea en `tgdrive_debug.log` si la depuración de Drive está activada."""
    if not tgdrive_debug_activo():
        return
    try:
        with _lock:
            lg = _obtener_logger()
            lg.info("%s | %s", evento, detalle)
            for h in lg.handlers:
                try:
                    h.flush()
                except Exception:
                    pass
    except Exception:
        pass


def leer_debug_log(max_chars: int = 250000) -> str:
    """Lee el contenido reciente del log de depuración de Drive para mostrarlo en la UI."""
    ruta = ruta_debug_log()
    if not ruta.is_file():
        return ""
    try:
        size = os.path.getsize(ruta)
        with open(ruta, "r", encoding="utf-8", errors="replace") as fh:
            if size > max_chars * 2:
                fh.seek(max(0, size - max_chars * 2))
                fh.readline()
            contenido = fh.read()
        if len(contenido) > max_chars:
            contenido = "...\n" + contenido[-max_chars:]
        return contenido
    except Exception:
        return ""


def limpiar_debug_log() -> bool:
    """Vacía los archivos del registro de depuración de Drive."""
    global _logger_inst, _logger_path
    try:
        with _lock:
            if _logger_inst is not None:
                for h in list(_logger_inst.handlers):
                    try:
                        _logger_inst.removeHandler(h)
                        h.close()
                    except Exception:
                        pass
                _logger_inst = None
                _logger_path = None
            ruta = get_data_path("logs") / "tgdrive_debug.log"
            for p in (ruta, Path(f"{ruta}.1"), Path(f"{ruta}.2")):
                if p.exists():
                    try:
                        p.unlink()
                    except Exception:
                        if p == ruta:
                            p.write_text("", encoding="utf-8")
        return True
    except Exception:
        return False
