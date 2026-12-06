# -*- coding: utf-8 -*-
"""Símbolos comunes del servicio Telegram: imports, Kurigram, TelegramError y log.
"""
import asyncio
import logging
import sqlite3
import threading
import time
import importlib.util
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Callable

from app.core.database import db
from app.core.security import security
from app.core.event_bus import event_bus
from app.core.paths import get_data_path
from app.core.errors import TelegramServiceError

log = logging.getLogger(__name__)

# Carga DIFERIDA de Kurigram (se importa como 'pyrogram'): importarlo al arrancar costaba ~1,4 s
# (pyrogram.raw genera miles de tipos) y solo hace falta al USAR Telegram. Aquí solo comprobamos
# (barato) si está instalado; el módulo se importa de verdad al crear el primer Client o acceder a
# los enums. Las funciones de login importan SessionPasswordNeeded localmente (pyrogram ya está
# cargado en ese punto, porque para llegar al login se ha creado un Client).
HAS_KURIGRAM = importlib.util.find_spec("pyrogram") is not None
if not HAS_KURIGRAM:  # pragma: no cover - depende del entorno
    log.info("Kurigram (pyrogram) no disponible. Telegram quedará deshabilitado hasta instalar dependencias.")


class _LazyEnums:
    """Proxy de `pyrogram.enums` con carga diferida (ver HAS_KURIGRAM). Mantiene el uso
    `tg_enums.ChatType`, etc., por todo el código."""
    _real = None

    def __getattr__(self, nombre):
        if _LazyEnums._real is None:
            from pyrogram import enums as _enums
            _LazyEnums._real = _enums
        return getattr(_LazyEnums._real, nombre)


tg_enums = _LazyEnums() if HAS_KURIGRAM else None  # type: ignore


_parche_bad_msg_aplicado = False


def _parchear_bad_msg_notification():
    """Hace que MTProto reintente cuando el servidor responde BadMsgNotification.

    Kurigram solo reintenta ante BadServerSalt; ante un BadMsgNotification (típicamente
    error 16/17/20: el msg_id, calculado con la hora LOCAL del PC, está desincronizado con
    el servidor) se limita a registrar un warning y DEVUELVE el objeto crudo. Ese objeto sube
    hasta get_chat_history, que espera un messages.Messages con .users, y revienta con
    "'BadMsgNotification' object has no attribute 'users'".

    Al recibir el BadMsgNotification, la sesión ya llamó a _set_server_time() y corrigió el
    offset de reloj, así que basta con reintentar: el nuevo msg_id sí será válido. Esto hace
    la app inmune a un reloj de Windows desfasado (causa habitual del fallo)."""
    global _parche_bad_msg_aplicado
    if _parche_bad_msg_aplicado:
        return
    try:
        from pyrogram import raw
        from pyrogram.session.session import Session
    except Exception as e:  # pragma: no cover - depende del entorno
        log.debug("No se pudo aplicar el parche de BadMsgNotification: %s", e)
        return

    _orig_send = Session.send

    async def _send_reintentando(self, *args, **kwargs):
        # Hasta 3 reintentos: el offset de reloj ya se corrige al recibir cada BadMsgNotification.
        for intento in range(3):
            result = await _orig_send(self, *args, **kwargs)
            if isinstance(result, raw.types.BadMsgNotification):
                log.warning(
                    "BadMsgNotification(error_code=%s); reintentando con el reloj resincronizado (intento %s/3).",
                    getattr(result, "error_code", "?"), intento + 1,
                )
                await asyncio.sleep(0.2)
                continue
            return result
        return result

    Session.send = _send_reintentando
    # Kurigram usa Session.SLEEP_THRESHOLD (10 s por defecto) y además lo deja congelado en los
    # valores por defecto de Session.invoke() al definirse la clase. Subir solo el atributo no
    # bastaba: save_file() llama a session.invoke(data) sin pasar sleep_threshold y seguía usando 10 s,
    # abortando subidas >10 s de cuentas gratuitas (FLOOD_PREMIUM_WAIT_11..15) en cada bloque.
    try:
        if float(getattr(Session, "SLEEP_THRESHOLD", 10) or 10) < 60.0:
            Session.SLEEP_THRESHOLD = 60.0
    except Exception:
        pass

    _orig_invoke = getattr(Session, "invoke", None)
    if _orig_invoke is not None and not getattr(_orig_invoke, "_tg_flood_patched", False):
        from pyrogram.errors import FloodWait, FloodPremiumWait

        async def _invoke_con_espera_flood(
            self,
            query,
            retries=None,
            timeout=None,
            sleep_threshold=None,
            retry_delay=None,
        ):
            r_retries = Session.MAX_RETRIES if retries is None else retries
            r_timeout = Session.WAIT_TIMEOUT if timeout is None else timeout
            eff_threshold = Session.SLEEP_THRESHOLD if sleep_threshold is None else sleep_threshold
            r_delay = Session.RETRY_DELAY if retry_delay is None else retry_delay

            max_flood_waits = 60
            flood_waits = 0
            while True:
                # Si otro worker de esta misma sesión está esperando un FloodWait/FloodPremiumWait,
                # respetar esa ventana antes de lanzar otro bloque condenado a fallar.
                cooldown = float(getattr(self, "_tg_flood_until", 0.0) or 0.0) - time.monotonic()
                if cooldown > 0:
                    try:
                        jitter = (hash(asyncio.current_task()) % 4) * 0.15
                    except Exception:
                        jitter = 0.0
                    await asyncio.sleep(cooldown + jitter)
                try:
                    return await _orig_invoke(
                        self,
                        query,
                        retries=r_retries,
                        timeout=r_timeout,
                        # Forzar 0 solo dentro de _orig_invoke para capturar aquí FloodWait >= 1 s
                        # sin consumir los reintentos de red de Kurigram ni perder partes.
                        sleep_threshold=0 if eff_threshold >= 0 else -1,
                        retry_delay=r_delay,
                    )
                except (FloodWait, FloodPremiumWait) as e:
                    amount = next(
                        (
                            v
                            for v in (
                                getattr(e, "seconds", None),
                                getattr(e, "value", None),
                                getattr(e, "x", None),
                            )
                            if v is not None
                        ),
                        None,
                    )
                    if amount is None or eff_threshold < 0 or float(amount) > float(eff_threshold):
                        raise
                    flood_waits += 1
                    if flood_waits > max_flood_waits:
                        raise
                    espera = float(amount) + 0.5
                    ahora = time.monotonic()
                    nuevo_hasta = ahora + espera
                    prev_hasta = float(getattr(self, "_tg_flood_until", 0.0) or 0.0)
                    if nuevo_hasta > prev_hasta:
                        self._tg_flood_until = nuevo_hasta
                        log.warning(
                            "[%s] Esperando %.1f s por límite de Telegram (%s).",
                            getattr(getattr(self, "client", None), "name", "tg"),
                            espera,
                            e.__class__.__name__,
                        )
                    await asyncio.sleep(espera)

        _invoke_con_espera_flood._tg_flood_patched = True
        Session.invoke = _invoke_con_espera_flood

    _parche_bad_msg_aplicado = True
    log.info("Parche MTProto aplicado: reintento automático ante BadMsgNotification y FloodWait en sesiones.")


def Client(*args, **kwargs):  # type: ignore
    """Fábrica que crea un `pyrogram.Client` importándolo de forma diferida (ver HAS_KURIGRAM)."""
    from pyrogram import Client as _Client
    _parchear_bad_msg_notification()
    kwargs.setdefault("sleep_threshold", 60)
    return _Client(*args, **kwargs)


class TelegramError(TelegramServiceError):
    """Error específico del servicio de Telegram."""
    pass
