# -*- coding: utf-8 -*-
"""
Cifrado y descifrado por bloques en streaming (AES-256-GCM) para Telegram Drive.

Cifra archivos de cualquier tamaño usando ~1 MiB de memoria RAM:
- Cabecera: MAGIC (6 B: b'TGDRV1') + salt (16 B) + nonce_prefix (8 B)
- Clave derivada con PBKDF2-HMAC-SHA256 (200 000 iteraciones)
- Bloques de 1 MiB autenticados individualmente con AES-256-GCM (si la clave no
  coincide o un byte está corrupto, falla inmediatamente en el bloque 0).
"""

import os
import struct
from typing import Optional, Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

_MAGIC = b"TGDRV1"
_SALT_LEN = 16
_NONCE_PREFIX_LEN = 8
_ITERACIONES = 200_000
_BLOQUE = 1024 * 1024  # 1 MiB


def _derivar_clave(clave: str, salt: bytes) -> bytes:
    if not clave:
        raise ValueError(_("La clave de cifrado de Telegram Drive no puede estar vacía."))
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=_ITERACIONES,
    )
    return kdf.derive(clave.encode("utf-8"))


def cifrar_archivo(ruta_origen: str, ruta_destino: str, clave: str,
                   progreso: Optional[Callable[[int, int], None]] = None,
                   cancelado: Optional[Callable[[], bool]] = None) -> int:
    """Cifra `ruta_origen` en `ruta_destino` en streaming. Devuelve bytes escritos."""
    salt = os.urandom(_SALT_LEN)
    nonce_prefix = os.urandom(_NONCE_PREFIX_LEN)
    aesgcm = AESGCM(_derivar_clave(clave, salt))
    total = os.path.getsize(ruta_origen) if os.path.isfile(ruta_origen) else 0
    hecho = 0
    os.makedirs(os.path.dirname(os.path.abspath(ruta_destino)), exist_ok=True)
    try:
        with open(ruta_origen, "rb") as fin, open(ruta_destino, "wb") as fout:
            fout.write(_MAGIC)
            fout.write(salt)
            fout.write(nonce_prefix)
            idx = 0
            while True:
                if cancelado and cancelado():
                    raise InterruptedError("cancelled")
                chunk = fin.read(_BLOQUE)
                if not chunk and idx > 0:
                    break
                nonce = nonce_prefix + idx.to_bytes(4, "big")
                aad = idx.to_bytes(4, "big")
                ct = aesgcm.encrypt(nonce, chunk, aad)
                fout.write(struct.pack(">I", len(ct)))
                fout.write(ct)
                idx += 1
                hecho += len(chunk)
                if progreso:
                    progreso(hecho, total)
                if not chunk:
                    break
        return os.path.getsize(ruta_destino)
    except Exception:
        try:
            if os.path.exists(ruta_destino):
                os.remove(ruta_destino)
        except Exception:
            pass
        raise


def descifrar_archivo(ruta_cifrada: str, ruta_destino: str, clave: str,
                      progreso: Optional[Callable[[int, int], None]] = None,
                      cancelado: Optional[Callable[[], bool]] = None) -> int:
    """Descifra `ruta_cifrada` en `ruta_destino` en streaming. Devuelve bytes escritos."""
    total = os.path.getsize(ruta_cifrada) if os.path.isfile(ruta_cifrada) else 0
    os.makedirs(os.path.dirname(os.path.abspath(ruta_destino)), exist_ok=True)
    try:
        with open(ruta_cifrada, "rb") as fin:
            header = fin.read(len(_MAGIC) + _SALT_LEN + _NONCE_PREFIX_LEN)
            if len(header) < len(_MAGIC) + _SALT_LEN + _NONCE_PREFIX_LEN or not header.startswith(_MAGIC):
                raise ValueError(_("El archivo no tiene una cabecera válida de cifrado de Telegram Drive."))
            off = len(_MAGIC)
            salt = header[off:off + _SALT_LEN]
            off += _SALT_LEN
            nonce_prefix = header[off:off + _NONCE_PREFIX_LEN]
            aesgcm = AESGCM(_derivar_clave(clave, salt))

            with open(ruta_destino, "wb") as fout:
                idx = 0
                while True:
                    if cancelado and cancelado():
                        raise InterruptedError("cancelled")
                    len_bytes = fin.read(4)
                    if not len_bytes:
                        if idx == 0:
                            raise ValueError(_("Archivo cifrado incompleto o vacío."))
                        break
                    if len(len_bytes) < 4:
                        raise ValueError(_("Bloque cifrado truncado o dañado."))
                    (ct_len,) = struct.unpack(">I", len_bytes)
                    if ct_len <= 0 or ct_len > _BLOQUE + 1024:
                        raise ValueError(_("Tamaño de bloque cifrado inválido."))
                    ct = fin.read(ct_len)
                    if len(ct) != ct_len:
                        raise ValueError(_("Archivo cifrado incompleto."))
                    nonce = nonce_prefix + idx.to_bytes(4, "big")
                    aad = idx.to_bytes(4, "big")
                    try:
                        plain = aesgcm.decrypt(nonce, ct, aad)
                    except InvalidTag:
                        raise ValueError(_("Clave de cifrado incorrecta o archivo cifrado dañado."))
                    if plain:
                        fout.write(plain)
                    idx += 1
                    if progreso:
                        progreso(fin.tell(), total)
        return os.path.getsize(ruta_destino)
    except Exception:
        try:
            if os.path.exists(ruta_destino):
                os.remove(ruta_destino)
        except Exception:
            pass
        raise
