# -*- coding: utf-8 -*-
"""Cálculo de SHA-256 y CRC32 de alto rendimiento en streaming para Telegram Drive.

Usa bloques grandes adaptados a la memoria física disponible con lectura directa (`readinto`)
sobre un búfer reutilizable, evitando lecturas redundantes o cargas completas de decenas de GB
en RAM mientras maximiza el rendimiento de disco y CPU.
"""
import hashlib
import os
import sys
import zlib
from typing import Callable, Optional

# Tamaño de bloque base (8 MiB) y máximo adaptativo (32 MiB) para lectura secuencial rápida.
BLOQUE_DEFECTO = 8 * 1024 * 1024
_BLOQUE_MAX = 32 * 1024 * 1024
_BLOQUE_MIN = 1024 * 1024


def memoria_fisica_disponible() -> int:
    """Devuelve bytes de RAM física libre estimados (o 0 si no se puede consultar)."""
    if sys.platform == "win32":
        try:
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            st = _MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return int(st.ullAvailPhys)
        except Exception:
            pass
    return 0


def _tamano_buffer(total_archivo: int, solicitado: Optional[int] = None) -> int:
    if solicitado and solicitado > 0:
        tam = int(solicitado)
    else:
        ram_libre = memoria_fisica_disponible()
        if ram_libre >= 2 * 1024 * 1024 * 1024:
            tam = _BLOQUE_MAX       # 32 MiB si hay >= 2 GiB libres
        elif ram_libre >= 512 * 1024 * 1024:
            tam = 16 * 1024 * 1024  # 16 MiB si hay >= 512 MiB libres
        else:
            tam = BLOQUE_DEFECTO if ram_libre == 0 else 4 * 1024 * 1024
    if total_archivo > 0:
        tam = min(tam, max(_BLOQUE_MIN, total_archivo))
    return max(_BLOQUE_MIN, tam)


def calcular_hash_streaming(ruta: str, modo: str = "sha256",
                            bloque: Optional[int] = None,
                            progreso: Optional[Callable[[int], None]] = None,
                            cancelado: Optional[Callable[[], bool]] = None) -> Optional[str]:
    """Calcula `sha256` o `crc32` leyendo por bloques reutilizables con `readinto`."""
    modo_n = (modo or "sha256").lower()
    try:
        total = os.path.getsize(ruta)
    except OSError:
        total = 0
    tam_buf = _tamano_buffer(total, bloque)
    buf = bytearray(tam_buf)
    mv = memoryview(buf)
    leido = 0

    if modo_n == "crc32":
        crc = 0
        with open(ruta, "rb", buffering=0) as fh:
            while True:
                if cancelado is not None and cancelado():
                    return None
                n = fh.readinto(buf)
                if not n:
                    break
                crc = zlib.crc32(mv[:n], crc)
                leido += n
                if progreso is not None:
                    progreso(leido)
        return f"crc32:{crc & 0xFFFFFFFF:08x}"

    h = hashlib.sha256()
    with open(ruta, "rb", buffering=0) as fh:
        while True:
            if cancelado is not None and cancelado():
                return None
            n = fh.readinto(buf)
            if not n:
                break
            h.update(mv[:n])
            leido += n
            if progreso is not None:
                progreso(leido)
    return h.hexdigest()


def sha256_archivo(ruta: str, bloque: Optional[int] = None,
                   progreso: Optional[Callable[[int], None]] = None,
                   cancelado: Optional[Callable[[], bool]] = None) -> Optional[str]:
    """Calcula el SHA-256 de un archivo en streaming rápido (`readinto`). Devuelve hex o None."""
    return calcular_hash_streaming(
        ruta, modo="sha256", bloque=bloque, progreso=progreso, cancelado=cancelado
    )


def sha256_bytes(datos: bytes) -> str:
    """SHA-256 de un bloque de bytes ya en memoria (para partes pequeñas)."""
    return hashlib.sha256(datos).hexdigest()
