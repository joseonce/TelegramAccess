# -*- coding: utf-8 -*-
"""Servicio de alto nivel de Telegram Drive: orquesta persistencia + almacenamiento remoto.

Reúne el repositorio SQLite, el backend de Telegram, el troceado/reconstrucción, el cálculo
de hash y la cola de transferencias. La interfaz habla SOLO con este servicio. No actualiza
widgets de wxPython: notifica el progreso mediante callbacks que la interfaz envuelve en
wx.CallAfter.
"""
from app.core.plataforma import llamar_en_ui
import json
import os
import threading
import time as _t
import uuid
from datetime import datetime
from typing import Optional, Callable, List, Dict, Any

from app.core.database import db
from app.core.config_manager import config
from app.core.paths import get_data_path

from .tgdrive_repo import tgdrive_repo
from .tgdrive_models import (ItemNube, TIPO_ARCHIVO, ESTADO_NORMAL, ESTADO_INCOMPLETO,
                             TransferenciaCancelada,
                             TR_PENDIENTE, TR_PREPARANDO, TR_HASH, TR_DIVIDIENDO, TR_SUBIENDO,
                             TR_DESCARGANDO, TR_RECONSTRUYENDO, TR_VERIFICANDO, TR_CANCELADA,
                             TR_COMPLETADA, TR_FALLIDA)
from . import tgdrive_split as split
from . import tgdrive_hash as hasher
from . import tgdrive_manifest as manifest
from . import tgdrive_crypto as crypto
from . import tgdrive_debug as drv_debug
from .tgdrive_cola import _ColaTransferenciasMixin

import builtins as _bi
if not hasattr(_bi, "_"):
    _bi._ = lambda s: s

import logging
log = logging.getLogger(__name__)

# Título por defecto del canal privado de almacenamiento.
TITULO_CANAL = "Telegram Drive"


class TgDriveService(_ColaTransferenciasMixin):
    """Servicio principal de la nube. Se inyecta un backend (Telegram real o un doble)."""

    def __init__(self, backend=None, repo=None):
        self.repo = repo or tgdrive_repo
        self._backend = backend
        self._lock = threading.Lock()
        self._worker = None
        self._cancelados = set()          # ids de transferencias canceladas en vuelo
        self._on_update = None            # callback de la UI para refrescar (opcional)
        self._ultimo_subido_seq = 0
        self._ultimo_subido = None        # (account_id, drive_id, parent_id, item_id, seq)
        self._ultimos_tiempos_subida = {}

    # ------------------------------------------------------------- backend/canal
    def _get_backend(self):
        """Devuelve el backend; si no se inyectó uno, usa el de Telegram real (perezoso)."""
        if self._backend is None:
            from app.services.telegram.telegram_service import telegram_service
            from .tgdrive_backend import BackendTelegram
            self._backend = BackendTelegram(telegram_service)
        return self._backend

    def set_backend(self, backend):
        self._backend = backend

    def set_callback_ui(self, cb: Optional[Callable]):
        """Registra un callback (sin args) que la UI usa para refrescar la lista de
        transferencias. El servicio lo invoca en el hilo de la interfaz si hay una disponible."""
        self._on_update = cb

    def _notificar_ui(self):
        if self._on_update is None:
            return
        if not llamar_en_ui(self._on_update):
            try:
                self._on_update()
            except Exception:
                pass

    def _registrar_subida_completada(self, item: Optional[ItemNube]):
        if item is None:
            return
        with self._lock:
            self._ultimo_subido_seq += 1
            self._ultimo_subido = (
                item.account_id, item.drive_id, item.parent_id, item.id, self._ultimo_subido_seq
            )
        self._notificar_ui()

    def _nube_activa(self, account_id: int, drive_id: Optional[str] = None):
        if drive_id:
            return self.repo.obtener_nube(drive_id)
        return self.repo.asegurar_nube_por_defecto(account_id)

    def _sincronizar_cfg_predeterminada(self, account_id: int):
        nube = self.repo.obtener_nube_por_defecto(account_id)
        if nube and nube.channel_id:
            config.set("telegram_drive", str(account_id), {
                "channel_id": int(nube.channel_id),
                "titulo": nube.name or TITULO_CANAL,
                "manifest_msg_id": int(nube.manifest_msg_id) if nube.manifest_msg_id else None,
            })
        else:
            config.set("telegram_drive", str(account_id), {})

    def obtener_channel_id(self, account_id: int, drive_id: Optional[str] = None) -> Optional[int]:
        """Canal de almacenamiento configurado para una nube/cuenta, o None."""
        nube = self._nube_activa(account_id, drive_id)
        if nube and nube.channel_id:
            return int(nube.channel_id)
        if drive_id is None:
            cfg = config.get("telegram_drive", str(account_id), {}) or {}
            cid = cfg.get("channel_id") if isinstance(cfg, dict) else None
            return int(cid) if cid else None
        return None

    def guardar_channel_id(self, account_id: int, channel_id: int, titulo: str = "",
                           drive_id: Optional[str] = None):
        nube = self._nube_activa(account_id, drive_id)
        if nube is not None:
            self.repo.actualizar_canal_nube(nube.id, channel_id)
            if titulo:
                self.repo.renombrar_nube(nube.id, titulo)
        else:
            nube = self.repo.crear_nube_registro(
                account_id, titulo or TITULO_CANAL, channel_id=channel_id,
                is_default=True, drive_id=drive_id,
            )
        self._sincronizar_cfg_predeterminada(account_id)
        return nube

    def _manifest_msg_id(self, account_id: int, drive_id: Optional[str] = None) -> Optional[int]:
        nube = self._nube_activa(account_id, drive_id)
        if nube and nube.manifest_msg_id:
            return int(nube.manifest_msg_id)
        if drive_id is None:
            cfg = config.get("telegram_drive", str(account_id), {}) or {}
            mid = cfg.get("manifest_msg_id") if isinstance(cfg, dict) else None
            return int(mid) if mid else None
        return None

    def _guardar_manifest_msg_id(self, account_id: int, mid: Optional[int],
                                 drive_id: Optional[str] = None):
        nube = self._nube_activa(account_id, drive_id)
        if nube is not None:
            self.repo.actualizar_canal_nube(nube.id, nube.channel_id, manifest_msg_id=mid)
        self._sincronizar_cfg_predeterminada(account_id)

    def crear_canal(self, account_id: int, titulo: str = TITULO_CANAL,
                    drive_id: Optional[str] = None) -> int:
        """Crea el canal privado de almacenamiento y lo recuerda para la nube/cuenta."""
        channel_id = self._get_backend().crear_canal(account_id, titulo)
        self.guardar_channel_id(account_id, channel_id, titulo, drive_id=drive_id)
        return channel_id

    def resolver_cifrado_nube(self, account_id: int, drive_id: Optional[str] = None) -> tuple:
        """Devuelve `(cifrar: bool, clave: str)` teniendo en cuenta el ajuste propio de la nube
        (`global`, `none`, `custom`) y el global de Preferencias."""
        from app.core.security import security
        did = self.repo._resolver_drive_id(account_id, drive_id)
        nube = self.repo.obtener_nube(did) if did else None
        modo = (getattr(nube, "enc_mode", None) or "global") if nube else "global"
        if modo == "none":
            return False, ""
        if modo == "custom" and nube is not None:
            clave = security.obtener_credencial("telegram_drive", f"drive_key_{nube.id}") or ""
            return True, clave
        cifrar = bool(config.get("telegram_drive", "cifrado", False))
        clave = (security.obtener_credencial("telegram_drive", "encryption_key") or "") if cifrar else ""
        return cifrar, clave

    def tiene_clave_nube(self, drive_id: str) -> bool:
        from app.core.security import security
        if not drive_id:
            return False
        return bool(security.obtener_credencial("telegram_drive", f"drive_key_{drive_id}"))

    def configurar_cifrado_nube(self, drive_id: str, enc_mode: str, clave: str = "") -> bool:
        """Configura si esta nube concreta usa la clave global, va sin cifrar o usa contraseña propia."""
        from app.core.security import security
        nube = self.repo.obtener_nube(drive_id)
        if not nube:
            return False
        modo = enc_mode if enc_mode in ("global", "none", "custom") else "global"
        if modo == "custom":
            if clave:
                security.guardar_credencial("telegram_drive", f"drive_key_{nube.id}", clave)
            elif not self.tiene_clave_nube(nube.id):
                raise ValueError(_("Introduce una contraseña para cifrar esta nube."))
        return self.repo.actualizar_cifrado_nube(nube.id, modo)

    def crear_nube(self, account_id: int, nombre: str,
                   hacer_predeterminada: bool = False,
                   enc_mode: str = "global",
                   clave_cifrado: str = ""):
        """Crea una nueva nube independiente respaldada por su propio canal privado."""
        modo = enc_mode if enc_mode in ("global", "none", "custom") else "global"
        if modo == "custom" and not clave_cifrado:
            raise ValueError(_("Introduce una contraseña para la nube cifrada."))
        titulo = (nombre or "").strip() or TITULO_CANAL
        channel_id = self._get_backend().crear_canal(account_id, titulo)
        nube = self.repo.crear_nube_registro(
            account_id, titulo, channel_id=channel_id, is_default=hacer_predeterminada,
            enc_mode=modo, role_status="owner",
        )
        if modo == "custom" and clave_cifrado:
            from app.core.security import security
            security.guardar_credencial("telegram_drive", f"drive_key_{nube.id}", clave_cifrado)
        self._sincronizar_cfg_predeterminada(account_id)
        return nube

    def vincular_canal_nube(self, account_id: int, canal_o_enlace, nombre: str = "",
                            hacer_predeterminada: bool = False,
                            enc_mode: str = "global",
                            clave_cifrado: str = ""):
        """Vincula un canal privado existente (por ID numérico `-100...` o enlace `https://t.me/+...`)
        como una nube independiente."""
        raw = str(canal_o_enlace or "").strip()
        if not raw:
            raise ValueError(_("Indica el ID del canal o un enlace de invitación."))
        if "t.me/" in raw.lower() or raw.lower().startswith("http"):
            cid = int(self._get_backend().unirse_por_enlace(account_id, raw))
        else:
            cid = int(raw)
        modo = enc_mode if enc_mode in ("global", "none", "custom") else "global"
        for ex in self.repo.listar_nubes(account_id):
            if ex.channel_id and int(ex.channel_id) == cid:
                if enc_mode in ("global", "none", "custom") and (clave_cifrado or enc_mode != "global"):
                    self.configurar_cifrado_nube(ex.id, modo, clave=clave_cifrado)
                return self.repo.obtener_nube(ex.id) or ex
        if not self._get_backend().canal_existe(account_id, cid):
            raise ValueError(_("No se pudo acceder al canal indicado."))
        if modo == "custom" and not clave_cifrado:
            raise ValueError(_("Introduce la contraseña de cifrado de esta nube."))
        titulo = (nombre or "").strip() or _("Nube {0}").format(len(self.repo.listar_nubes(account_id)) + 1)
        rol_ini = "read"
        tg_ref = getattr(self._get_backend(), "tg", None)
        if tg_ref is not None and hasattr(tg_ref, "obtener_mi_rol_canal"):
            try:
                r_srv = tg_ref.obtener_mi_rol_canal(account_id, cid)
                if r_srv in ("owner", "write", "read"):
                    rol_ini = r_srv
            except Exception:
                pass
        nube = self.repo.crear_nube_registro(
            account_id, titulo, channel_id=cid, is_default=hacer_predeterminada,
            enc_mode=modo, role_status=rol_ini,
        )
        if modo == "custom" and clave_cifrado:
            from app.core.security import security
            security.guardar_credencial("telegram_drive", f"drive_key_{nube.id}", clave_cifrado)
        self._sincronizar_cfg_predeterminada(account_id)
        return nube

    def canales_disponibles_para_nube(self, account_id: int, tg_svc=None) -> list:
        """Devuelve los canales propios o administrados que aún no están asignados a ninguna nube."""
        asignados = {
            int(n.channel_id) for n in self.repo.listar_nubes(account_id)
            if getattr(n, "channel_id", None) is not None
        }
        tg_ref = tg_svc or getattr(self._get_backend(), "tg", None)
        if tg_ref is None:
            try:
                from app.services.telegram.telegram_service import telegram_service
                tg_ref = telegram_service
            except Exception:
                tg_ref = None
        canales = []
        if tg_ref is not None and hasattr(tg_ref, "obtener_mis_canales"):
            try:
                canales = tg_ref.obtener_mis_canales(account_id) or []
            except Exception:
                canales = []
        if not canales:
            try:
                filas = db.query(
                    "SELECT chat_id, title, COALESCE(username, '') FROM telegram_chats "
                    "WHERE account_id = ? AND chat_type = 'channel' ORDER BY title COLLATE NOCASE",
                    (account_id,),
                ) or []
                canales = [
                    {
                        "id": int(cid),
                        "titulo": (tit or str(cid)).strip(),
                        "username": (usr or "").strip(),
                        "es_creador": False,
                        "es_admin": False,
                    }
                    for cid, tit, usr in filas
                ]
            except Exception:
                canales = []
        return [c for c in canales if int(c["id"]) not in asignados]

    def _carpeta_temp(self) -> str:
        ruta = get_data_path("temp") / "tgdrive"
        ruta.mkdir(parents=True, exist_ok=True)
        return str(ruta)

    def carpeta_descargas(self) -> str:
        """Carpeta local de descargas de la nube (configurable)."""
        personal = config.get("telegram_drive", "carpeta_descargas", "")
        if personal and os.path.isdir(personal):
            return personal
        ruta = get_data_path("downloads") / "tgdrive"
        ruta.mkdir(parents=True, exist_ok=True)
        return str(ruta)

    # ------------------------------------------------------------- subida
    def subir_archivo(self, account_id: int, parent_id: Optional[str], ruta_local: str,
                      nombre: Optional[str] = None, reusar_duplicado: bool = True,
                      on_progress: Optional[Callable[[int, int], None]] = None,
                      cancelado: Optional[Callable[[], bool]] = None,
                      descripcion: str = "", reanudar_item_id: Optional[str] = None,
                      on_item: Optional[Callable[[str], None]] = None,
                      drive_id: Optional[str] = None,
                      on_phase: Optional[Callable[[str], None]] = None,
                      sha256_precalculado: Optional[str] = None) -> Optional[ItemNube]:
        """Sube un archivo local a la nube: calcula su hash, deduplica si procede, lo divide
        en partes si supera el límite, sube cada parte y solo entonces lo marca COMPLETO
        (atómico). Devuelve el ItemNube, o None si se canceló.

        REANUDACIÓN: si `reanudar_item_id` apunta a un archivo INCOMPLETO cuyo contenido coincide
        (mismo SHA y tamaño), NO se empieza de cero: se saltan las partes ya subidas al canal y
        solo se suben las que faltan. `on_item(item_id)` se llama en cuanto se conoce el item (para
        que la cola lo enlace a la transferencia y pueda reanudar tras cerrar la app)."""
        backend = self._get_backend()
        did = self.repo._resolver_drive_id(account_id, drive_id)
        channel_id = self.obtener_channel_id(account_id, drive_id=did)
        if channel_id is None:
            raise ValueError(_("No hay un canal de almacenamiento configurado."))
        if not os.path.isfile(ruta_local):
            raise FileNotFoundError(ruta_local)
        nombre = nombre or os.path.basename(ruta_local)
        size = os.path.getsize(ruta_local)
        mime = self._adivinar_mime(nombre)

        def _cancel():
            return bool(cancelado and cancelado())

        t_inicio = _t.perf_counter()
        t_hash = 0.0
        t_cifrado = 0.0
        t_division = 0.0
        t_subida = 0.0

        # 1) Hash del contenido completo original (reutiliza si ya lo calculó la sincronización).
        if sha256_precalculado:
            sha = sha256_precalculado
        else:
            if on_phase:
                on_phase(TR_HASH)
            _t0 = _t.perf_counter()
            sha = hasher.sha256_archivo(
                ruta_local,
                progreso=(lambda leido: on_progress(leido, size)) if on_progress else None,
                cancelado=_cancel,
            )
            t_hash = _t.perf_counter() - _t0
            if sha is None:
                return None

        cifrar, clave_nube = self.resolver_cifrado_nube(account_id, did)
        # 2) ¿Reanudar un incompleto anterior (mismo contenido)? Si el candidato no cuadra (el
        # archivo cambió), se descarta con sus mensajes huérfanos y se empieza de cero.
        item = None
        if reanudar_item_id:
            cand = self.repo.obtener_item(reanudar_item_id)
            if cand and cand.estado == ESTADO_INCOMPLETO:
                if cand.sha256 == sha and cand.size == size:
                    item = cand
                    cifrar = bool(cand.encrypted)
                    log.info("Drive: reanudando subida de %s (partes ya subidas: %d).", nombre,
                             sum(1 for p in self.repo.obtener_partes(item.id) if p.estado == "uploaded"))
                else:
                    self._cancelar_incompleto_con_canal(account_id, cand.id)

        # 3) Deduplicación (solo si NO estamos reanudando): si ya existe el mismo contenido
        # COMPLETO (con el mismo estado de cifrado), referenciar sus partes en vez de re-subir.
        if item is None and reusar_duplicado:
            gemelo = self.repo.buscar_por_sha256(account_id, sha, encrypted=cifrar, drive_id=did)
            if gemelo is not None:
                copia = self.repo.copiar(gemelo.id, parent_id,
                                         self.repo.nombre_disponible(account_id, parent_id, nombre, drive_id=did))
                if descripcion and copia is not None:
                    self.repo.establecer_descripcion(copia.id, descripcion)
                    copia = self.repo.obtener_item(copia.id)
                if on_progress:
                    on_progress(size, size)
                t_tot = _t.perf_counter() - t_inicio
                drv_debug.registrar_debug(
                    "DRIVE IGNORADO",
                    f"archivo={nombre} | tamaño={drv_debug.formatear_bytes(size)} | "
                    f"motivo=duplicado ya existente en la nube (copiado por referencia) | "
                    f"hash={drv_debug.formatear_duracion(t_hash)} | total={drv_debug.formatear_duracion(t_tot)}",
                )
                self._registrar_subida_completada(copia)
                return copia

        ruta_subida = ruta_local
        enc_tmp = None
        sha_subida = sha
        if cifrar:
            clave = clave_nube
            if not clave:
                raise ValueError(_(
                    "El cifrado de esta nube está activado, pero no hay clave configurada. "
                    "Configúrala en Nube → Cifrado de esta nube o en Preferencias → Telegram Drive."))
            enc_tmp = os.path.join(self._carpeta_temp(), f"enc_{uuid.uuid4().hex}.tgd")
            if on_phase:
                on_phase(TR_PREPARANDO)
            _t0 = _t.perf_counter()
            try:
                crypto.cifrar_archivo(
                    ruta_local, enc_tmp, clave,
                    progreso=(lambda h_c, t_c: on_progress(h_c, t_c)) if on_progress else None,
                    cancelado=_cancel,
                )
            except InterruptedError:
                split._borrar_si_existe(enc_tmp)
                return None
            t_cifrado = _t.perf_counter() - _t0
            # Si reanudábamos un cifrado multi-parte, el nuevo stream cifrado cambia de nonce: reiniciar partes.
            if item is not None:
                self._cancelar_incompleto_con_canal(account_id, item.id)
                item = None
            if on_phase:
                on_phase(TR_HASH)
            enc_size = os.path.getsize(enc_tmp) if os.path.isfile(enc_tmp) else size
            _t0 = _t.perf_counter()
            sha_subida = hasher.sha256_archivo(
                enc_tmp,
                progreso=(lambda leido: on_progress(leido, enc_size)) if on_progress else None,
                cancelado=_cancel,
            )
            t_hash += (_t.perf_counter() - _t0)
            if sha_subida is None:
                split._borrar_si_existe(enc_tmp)
                return None
            ruta_subida = enc_tmp

        size_subida = os.path.getsize(ruta_subida)
        limite = backend.limite_tamano(account_id)
        dividir = split.hace_falta_dividir(size_subida, limite)
        num_parts = (max(1, -(-size_subida // limite)) if dividir else 1)

        # 4) Fila de archivo INCOMPLETO (nueva o la que se reanuda).
        if item is None:
            item = self.repo.crear_archivo_incompleto(account_id, parent_id, nombre, size, mime,
                                                       sha, num_parts, channel_id,
                                                       encrypted=cifrar,
                                                       descripcion=descripcion or "",
                                                       drive_id=did)
        if on_item:
            try:
                on_item(item.id)   # la cola enlaza el item a la transferencia (para reanudar)
            except Exception:
                pass

        # Partes ya subidas (para saltarlas al reanudar).
        subidas = {p.orden for p in self.repo.obtener_partes(item.id) if p.estado == "uploaded"}
        subido_total = [min(size, len(subidas) * limite) if dividir else 0]

        def _prog_parte(cur, tot, base):
            if on_progress:
                on_progress(min(size, base + cur), size)

        try:
            if not dividir:
                if 0 not in subidas:
                    if _cancel():
                        self._limpiar_item_incompleto(item.id)
                        return None
                    if on_phase:
                        on_phase(TR_SUBIENDO)
                    _t0 = _t.perf_counter()
                    info = backend.subir(account_id, channel_id, ruta_subida,
                                         caption=self._caption(item.id, 0),
                                         progreso=lambda c, t: _prog_parte(c, t, 0),
                                         cancelado=_cancel)
                    t_subida += (_t.perf_counter() - _t0)
                    if not info or not info.get("message_id") or not info.get("file_id"):
                        raise RuntimeError(_("Falta confirmación de Telegram tras subir el archivo."))
                    self.repo.registrar_parte(item.id, 0, size_subida, sha_subida, info.get("message_id"),
                                              info.get("file_id"), info.get("unique_id"), "uploaded")
            else:
                for orden in range(num_parts):
                    if orden in subidas:
                        continue   # ya estaba subida: reanudar sin repetir
                    if _cancel():
                        self._cancelar_incompleto_con_canal(account_id, item.id)
                        return None
                    base = subido_total[0]
                    if on_phase:
                        on_phase(TR_DIVIDIENDO)
                    _t0_div = _t.perf_counter()
                    parte = split.extraer_parte(
                        ruta_subida, orden, limite, self._carpeta_temp(),
                        cancelado=_cancel,
                        progreso=(lambda c, _t, b=base: _prog_parte(c, size_subida, b)) if on_progress else None,
                    )
                    t_division += (_t.perf_counter() - _t0_div)
                    if parte is None:
                        return None   # cancelado durante la extracción (se conserva para reanudar)
                    if on_phase:
                        on_phase(TR_SUBIENDO)
                    _t0_up = _t.perf_counter()
                    try:
                        info = backend.subir(account_id, channel_id, parte["ruta"],
                                             caption=self._caption(item.id, orden),
                                             progreso=lambda c, t, b=base: _prog_parte(c, t, b),
                                             cancelado=_cancel)
                    finally:
                        t_subida += (_t.perf_counter() - _t0_up)
                        split._borrar_si_existe(parte["ruta"])
                    if not info or not info.get("message_id") or not info.get("file_id"):
                        raise RuntimeError(_("Falta confirmación de Telegram tras subir la parte {0}.").format(orden + 1))
                    self.repo.registrar_parte(item.id, orden, parte["size"], parte["sha256"],
                                              info.get("message_id"), info.get("file_id"),
                                              info.get("unique_id"), "uploaded")
                    subido_total[0] += parte["size"]
            # 5) Finalizar de forma ATÓMICA (solo si todas las partes están subidas).
            if not self.repo.finalizar_archivo(item.id):
                raise RuntimeError(_("La subida quedó incompleta."))
            if on_progress:
                on_progress(size, size)
            final = self.repo.obtener_item(item.id)
            t_total = _t.perf_counter() - t_inicio
            if getattr(self, "_ultimos_tiempos_subida", None) is not None and final is not None:
                if len(self._ultimos_tiempos_subida) > 200:
                    self._ultimos_tiempos_subida.clear()
                self._ultimos_tiempos_subida[final.id] = {
                    "hash": t_hash, "cifrado": t_cifrado,
                    "division": t_division, "subida": t_subida, "total": t_total,
                }
            drv_debug.registrar_debug(
                "DRIVE SUBIDA",
                f"archivo={nombre} | tamaño={drv_debug.formatear_bytes(size)} | "
                f"cifrado={'sí' if cifrar else 'no'} | partes={num_parts} | "
                f"hash={drv_debug.formatear_duracion(t_hash)} | "
                f"cifrado_t={drv_debug.formatear_duracion(t_cifrado)} | "
                f"división={drv_debug.formatear_duracion(t_division)} | "
                f"subida={drv_debug.formatear_duracion(t_subida)} | "
                f"total={drv_debug.formatear_duracion(t_total)} | "
                f"vel={drv_debug.formatear_velocidad(size, t_subida or t_total)}",
            )
            self._registrar_subida_completada(final)
            return final
        except TransferenciaCancelada:
            # Cancelación explícita en mitad de la subida: quitar el incompleto y sus mensajes.
            self._cancelar_incompleto_con_canal(account_id, item.id)
            return None
        except Exception:
            # Fallo (red, etc.): NO se borra el incompleto; sus partes subidas se CONSERVAN para
            # poder REANUDAR en el siguiente intento sin empezar de cero.
            log.exception("Fallo al subir %s (se conserva lo subido para reanudar)", nombre)
            raise
        finally:
            if enc_tmp:
                split._borrar_si_existe(enc_tmp)

    def _cancelar_incompleto_con_canal(self, account_id: int, item_id: str):
        """Descarta un archivo incompleto Y borra del canal los mensajes de sus partes ya subidas
        (para no dejar basura al cancelar o al descartar un incompleto que no cuadra)."""
        try:
            mensajes = self.repo.mensajes_de_subarbol(item_id)
            por_canal = {}
            for m in mensajes:
                if m.get("message_id"):
                    por_canal.setdefault(m.get("channel_id"), []).append(m["message_id"])
            backend = self._get_backend()
            for canal, ids in por_canal.items():
                if canal is None:
                    continue
                try:
                    backend.borrar_mensajes(account_id, canal, ids)
                except Exception as e:
                    log.debug("Drive: no se pudieron borrar mensajes del incompleto: %s", e)
        except Exception as e:
            log.debug("Drive: fallo al limpiar el incompleto en el canal: %s", e)
        self._limpiar_item_incompleto(item_id)

    def _limpiar_item_incompleto(self, item_id: str):
        """Borra un item incompleto y sus partes (no toca Telegram: las partes subidas se
        limpian aparte si es necesario). Se usa al cancelar/fallar."""
        try:
            self.repo.borrar_definitivo(item_id)
        except Exception as e:
            log.debug("No se pudo limpiar el item incompleto %s: %s", item_id, e)

    # ------------------------------------------------------------- descarga
    def descargar_item(self, account_id: int, item_id: str, carpeta_destino: Optional[str] = None,
                       on_progress: Optional[Callable[[int, int], None]] = None,
                       cancelado: Optional[Callable[[], bool]] = None,
                       on_phase: Optional[Callable[[str], None]] = None) -> Optional[str]:
        """Descarga un archivo de la nube: baja cada parte, las reconstruye en orden, verifica
        el SHA-256 final y borra el reconstruido si no cuadra. Devuelve la ruta final o None
        si se canceló."""
        item = self.repo.obtener_item(item_id)
        if not item or item.es_carpeta:
            raise ValueError(_("Solo se pueden descargar archivos."))
        backend = self._get_backend()
        destino_dir = carpeta_destino or self.carpeta_descargas()
        os.makedirs(destino_dir, exist_ok=True)
        partes = self.repo.obtener_partes(item_id)
        if not partes:
            raise ValueError(_("El archivo no tiene partes registradas."))

        def _cancel():
            return bool(cancelado and cancelado())

        # SEGURIDAD (TG-005): el nombre del archivo puede venir de un manifiesto NO confiable con
        # '..', ruta absoluta o nombres reservados. Se confina SIEMPRE dentro de la carpeta elegida.
        destino_final = self._destino_no_colisiona(self._ruta_confinada(destino_dir, item.name))
        temp = self._carpeta_temp()
        rutas_parte = []
        base_bytes = [0]
        cifrado = bool(getattr(item, "encrypted", False))
        clave_cif = ""
        if cifrado:
            from app.core.security import security
            if getattr(item, "drive_id", None):
                clave_cif = security.obtener_credencial("telegram_drive", f"drive_key_{item.drive_id}") or ""
            if not clave_cif:
                _cif_n, clave_n = self.resolver_cifrado_nube(account_id, getattr(item, "drive_id", None))
                clave_cif = clave_n or (security.obtener_credencial("telegram_drive", "encryption_key") or "")
            if not clave_cif:
                raise ValueError(_(
                    "Este archivo está cifrado. Configura la contraseña en Nube → Cifrado de esta nube "
                    "o en Preferencias → Telegram Drive para poder descifrarlo."))
        ruta_bajada = os.path.join(temp, f"dl_enc_{uuid.uuid4().hex}.tgd") if cifrado else destino_final
        try:
            if len(partes) == 1:
                p = partes[0]
                ruta = backend.descargar(account_id, item.channel_id, p.message_id,
                                         ruta_bajada, file_id=p.tg_file_id,
                                         progreso=(lambda c, t: on_progress(c, t)) if on_progress else None,
                                         cancelado=_cancel)
                if _cancel() or not ruta:
                    split._borrar_si_existe(ruta)
                    split._borrar_si_existe(ruta_bajada)
                    return None
                if cifrado:
                    try:
                        crypto.descifrar_archivo(ruta, destino_final, clave_cif, cancelado=_cancel)
                    except InterruptedError:
                        split._borrar_si_existe(destino_final)
                        return None
                    finally:
                        split._borrar_si_existe(ruta)
                # Verificar integridad (del archivo final descifrado).
                if item.sha256:
                    real = hasher.sha256_archivo(destino_final, cancelado=_cancel)
                    if real is None:
                        split._borrar_si_existe(destino_final)
                        return None
                    if real != item.sha256:
                        split._borrar_si_existe(destino_final)
                        raise ValueError(_("La verificación de integridad falló: el archivo está dañado."))
                return destino_final
            # Varias partes: descargar cada una a un temporal, luego reconstruir.
            for p in partes:
                if _cancel():
                    split._borrar_partes([{"ruta": r} for r in rutas_parte])
                    return None
                ruta_p = os.path.join(temp, f"dl_{item.id}.part{p.orden:04d}")
                base = base_bytes[0]
                if on_phase:
                    on_phase(TR_DESCARGANDO)
                ruta_dl = backend.descargar(account_id, item.channel_id, p.message_id, ruta_p,
                                            file_id=p.tg_file_id,
                                            progreso=(lambda c, t, b=base: on_progress(b + c, item.size)) if on_progress else None,
                                            cancelado=_cancel)
                if _cancel() or not ruta_dl:
                    split._borrar_si_existe(ruta_p)
                    split._borrar_partes([{"ruta": r} for r in rutas_parte])
                    return None
                rutas_parte.append(ruta_p)
                base_bytes[0] += p.size
            total_union = sum(max(0, int(p.size or 0)) for p in partes) or max(1, int(item.size or 0))
            if on_phase:
                on_phase(TR_RECONSTRUYENDO)
            sha_rec = split.reconstruir(
                rutas_parte,
                ruta_bajada,
                progreso=(lambda hecho: on_progress(hecho, total_union)) if on_progress else None,
                cancelado=_cancel,
            )
            if sha_rec is None:
                return None
            if cifrado:
                try:
                    crypto.descifrar_archivo(ruta_bajada, destino_final, clave_cif, cancelado=_cancel)
                except InterruptedError:
                    split._borrar_si_existe(destino_final)
                    return None
                finally:
                    split._borrar_si_existe(ruta_bajada)
                if item.sha256:
                    sha_final = hasher.sha256_archivo(destino_final, cancelado=_cancel)
                    if sha_final is None:
                        split._borrar_si_existe(destino_final)
                        return None
                    if sha_final != item.sha256:
                        split._borrar_si_existe(destino_final)
                        raise ValueError(_("La verificación de integridad falló: el archivo está dañado."))
            elif item.sha256 and sha_rec != item.sha256:
                split._borrar_si_existe(destino_final)
                raise ValueError(_("La verificación de integridad falló: el archivo está dañado."))
            return destino_final
        except TransferenciaCancelada:
            # Cancelación en mitad de la descarga: limpiar el destino a medias y devolver None.
            split._borrar_si_existe(destino_final)
            return None
        finally:
            if cifrado:
                split._borrar_si_existe(ruta_bajada)
            split._borrar_partes([{"ruta": r} for r in rutas_parte])

    @staticmethod
    def _nombre_archivo_seguro(nombre: str) -> str:
        """Basename saneado y confinable: sin separadores ni rutas, sin nombres reservados de Windows
        ni caracteres inválidos. Neutraliza el path traversal de un manifiesto malicioso (TG-005)."""
        import re
        n = os.path.basename((nombre or "").replace("\\", "/").rstrip("/. "))
        n = n.split("/")[-1]
        n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", n).strip().rstrip(". ")
        if not n or n in (".", ".."):
            return "archivo"
        reservados = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6",
                      "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6",
                      "LPT7", "LPT8", "LPT9"}
        if os.path.splitext(n)[0].upper() in reservados:
            n = "_" + n
        return n[:200]

    def _ruta_confinada(self, destino_dir: str, nombre: str) -> str:
        """Ruta de destino SEGURA dentro de destino_dir para un nombre no confiable: toma el basename
        saneado y verifica que la ruta resuelta no se salga de la carpeta elegida (TG-005)."""
        seguro = self._nombre_archivo_seguro(nombre)
        raiz = os.path.realpath(destino_dir)
        ruta = os.path.realpath(os.path.join(raiz, seguro))
        if raiz != ruta and os.path.commonpath([raiz, ruta]) != raiz:
            raise ValueError(_("Nombre de archivo no permitido (intento de salir de la carpeta)."))
        return ruta

    def _destino_no_colisiona(self, ruta: str) -> str:
        """Evita sobrescribir un archivo local ya existente al descargar."""
        if not os.path.exists(ruta):
            return ruta
        base, ext = os.path.splitext(ruta)
        n = 2
        while os.path.exists(f"{base} ({n}){ext}"):
            n += 1
        return f"{base} ({n}){ext}"

    # ------------------------------------------------------------- borrado remoto
    def eliminar_definitivo(self, account_id: int, item_id: str, drive_id: Optional[str] = None):
        """Borra un elemento (y su subárbol) de la nube: quita sus mensajes de Telegram y
        luego la fila local. Si Telegram falla, registra la eliminación como pendiente."""
        backend = self._get_backend()
        it_obj = self.repo.obtener_item(item_id)
        did = drive_id or (it_obj.drive_id if it_obj else None)
        canal_defecto = self.obtener_channel_id(account_id, drive_id=did)
        mensajes = self.repo.mensajes_de_subarbol(item_id)
        self.repo.marcar_eliminado(item_id)
        # Agrupar por canal. Si algún item no guardó su channel_id, se usa el canal configurado
        # de la cuenta (para que el mensaje se borre igualmente).
        por_canal = {}
        for m in mensajes:
            mid = m.get("message_id")
            if not mid:
                continue
            # TG-004: no borrar de Telegram un mensaje que OTRA copia deduplicada aún referencia
            # (rompería esa copia). El subárbol ya está en estado 'deleted' (marcar_eliminado), así
            # que el refcount solo cuenta referencias vivas fuera de lo que se está borrando.
            if self.repo.message_referenciado_vivo(m.get("channel_id"), mid):
                log.info("Drive: mensaje %s conservado en Telegram (aún referenciado por otra copia).",
                         mid)
                continue
            canal = m.get("channel_id") or canal_defecto
            por_canal.setdefault(canal, []).append(mid)
        for canal, ids in por_canal.items():
            if canal is None:
                continue
            try:
                backend.borrar_mensajes(account_id, canal, ids)
            except Exception as e:
                log.warning("Drive: fallo al borrar mensajes; se reintentará. %s", e)
                for mid in ids:
                    self.repo.registrar_eliminacion_pendiente(account_id, canal, mid, drive_id=did)
        self.repo.borrar_definitivo(item_id)

    def reintentar_eliminaciones(self, account_id: int, drive_id: Optional[str] = None) -> int:
        """Reintenta las eliminaciones de mensajes que quedaron pendientes. Devuelve cuántas
        se resolvieron."""
        backend = self._get_backend()
        pendientes = self.repo.eliminaciones_pendientes(account_id, drive_id=drive_id)
        resueltas = 0
        por_canal = {}
        for p in pendientes:
            por_canal.setdefault(p["channel_id"], []).append(p)
        for canal, lista in por_canal.items():
            if canal is None:
                continue
            ids = [p["message_id"] for p in lista]
            try:
                backend.borrar_mensajes(account_id, canal, ids)
                for p in lista:
                    self.repo.quitar_eliminacion_pendiente(p["id"])
                    resueltas += 1
            except Exception as e:
                log.debug("Drive: sigue fallando la eliminación pendiente: %s", e)
        return resueltas

    def vaciar_papelera(self, account_id: int, drive_id: Optional[str] = None) -> int:
        """Elimina definitivamente todos los elementos de la papelera. Devuelve cuántos."""
        n = 0
        for it in self.repo.listar_papelera(account_id, drive_id=drive_id):
            self.eliminar_definitivo(account_id, it.id, drive_id=drive_id)
            n += 1
        return n

    def purgar_papelera_caducada(self, account_id: int, dias: Optional[int] = None,
                                 drive_id: Optional[str] = None) -> int:
        """Aplica la retención de la papelera: elimina definitivamente los elementos que llevan
        más de `dias` días en ella (0 = no caduca nunca). Devuelve cuántos se purgaron. Best-effort:
        si Telegram falla en alguno, su eliminación queda pendiente de reintento."""
        if dias is None:
            try:
                dias = int(config.get("telegram_drive", "retencion_papelera_dias", 30))
            except (TypeError, ValueError):
                dias = 30
        n = 0
        for it in self.repo.papelera_caducada(account_id, dias, drive_id=drive_id):
            try:
                self.eliminar_definitivo(account_id, it.id, drive_id=drive_id)
                n += 1
            except Exception as e:
                log.warning("Drive: no se pudo purgar el elemento caducado %s: %s", it.id, e)
        if n:
            log.info("Drive: purgados %d elementos caducados de la papelera.", n)
        return n

    def revisar_canal(self, account_id: int, drive_id: Optional[str] = None) -> Dict[str, Any]:
        """Cruza el CANAL con el ÍNDICE local y detecta lo que no cuadra:
          - huérfanos: documentos en el canal que no le corresponden a ningún archivo del índice
            (basura de subidas a medias, cancelaciones, etc.). Se pueden borrar del canal.
          - items_rotos: archivos del índice con alguna PARTE cuyo mensaje ya no está en el canal
            (no se podrían descargar enteros). Se pueden quitar del índice.
        No borra nada: solo informa. Devuelve el recuento y las listas."""
        did = self.repo._resolver_drive_id(account_id, drive_id)
        channel_id = self.obtener_channel_id(account_id, drive_id=did)
        if channel_id is None:
            raise ValueError(_("No hay un canal configurado para revisar."))
        backend = self._get_backend()
        docs = backend.listar_documentos_canal(account_id, channel_id) or []
        ids_canal = {d["message_id"] for d in docs if d.get("message_id")}
        # Mensajes que el índice espera encontrar en el canal (partes de items vivos).
        referenciados = {}
        cond_d = " AND i.drive_id = ?" if did else ""
        params_d = (account_id, did) if did else (account_id,)
        for r in db.query(
                "SELECT p.message_id, p.item_id FROM tgdrive_parts p "
                "JOIN tgdrive_items i ON i.id = p.item_id "
                f"WHERE i.account_id = ?{cond_d} AND i.estado IN ('normal','incomplete','trash') "
                "AND p.message_id IS NOT NULL", params_d):
            referenciados[r[0]] = r[1]
        ref_ids = set(referenciados.keys())
        # Manifiestos: en el canal debe quedar SOLO el más reciente (mayor message_id). Los
        # demás son basura acumulada de subidas anteriores y se pueden borrar.
        manifiestos = sorted(d["message_id"] for d in docs
                             if d.get("message_id") and d.get("file_name") in getattr(manifest, "NOMBRES_MANIFIESTO", {manifest.NOMBRE_MANIFIESTO}))
        manifiestos_viejos = manifiestos[:-1]   # todos menos el más nuevo
        # Huérfanos: documentos no referenciados y que NO son el manifiesto vigente, más los
        # manifiestos viejos sobrantes.
        orfanos = [d["message_id"] for d in docs
                   if d.get("message_id") and d["message_id"] not in ref_ids
                   and d.get("file_name") not in getattr(manifest, "NOMBRES_MANIFIESTO", {manifest.NOMBRE_MANIFIESTO})]
        orfanos += manifiestos_viejos
        # Faltantes: partes referenciadas cuyo mensaje ya no está en el canal.
        faltantes = [mid for mid in ref_ids if mid not in ids_canal]
        items_rotos = sorted({referenciados[mid] for mid in faltantes})
        return {
            "total_canal": len(docs),
            "referenciados": len(ref_ids),
            "orfanos": orfanos,
            "faltantes": faltantes,
            "items_rotos": items_rotos,
        }

    def listar_canal_detallado(self, account_id: int, drive_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Lista TODOS los documentos del canal con su relación con el índice, para el diálogo
        avanzado de purga. Cada elemento: {message_id, file_name, es_manifiesto, referenciado,
        item (nombre del archivo del índice al que pertenece, si lo hay)}."""
        did = self.repo._resolver_drive_id(account_id, drive_id)
        channel_id = self.obtener_channel_id(account_id, drive_id=did)
        if channel_id is None:
            raise ValueError(_("No hay un canal configurado."))
        docs = self._get_backend().listar_documentos_canal(account_id, channel_id) or []
        ref = {}
        cond_d = " AND i.drive_id = ?" if did else ""
        params_d = (account_id, did) if did else (account_id,)
        for r in db.query("SELECT p.message_id, i.name FROM tgdrive_parts p "
                          "JOIN tgdrive_items i ON i.id = p.item_id "
                          f"WHERE i.account_id = ?{cond_d} AND p.message_id IS NOT NULL", params_d):
            ref[r[0]] = r[1]
        salida = []
        for d in docs:
            mid = d.get("message_id")
            salida.append({
                "message_id": mid,
                "file_name": d.get("file_name", "") or "",
                "es_manifiesto": d.get("file_name") in getattr(manifest, "NOMBRES_MANIFIESTO", {manifest.NOMBRE_MANIFIESTO}),
                "referenciado": mid in ref,
                "item": ref.get(mid, ""),
            })
        return salida

    def purgar_mensajes_canal(self, account_id: int, message_ids: List[int],
                              drive_id: Optional[str] = None) -> int:
        """AVANZADO: borra DIRECTAMENTE del canal los mensajes indicados (sin papelera) y limpia
        del índice local los archivos que dependieran de ellos (quedarían rotos). Devuelve cuántos
        mensajes se pidieron borrar."""
        if not message_ids:
            return 0
        did = self.repo._resolver_drive_id(account_id, drive_id)
        channel_id = self.obtener_channel_id(account_id, drive_id=did)
        if channel_id is None:
            return 0
        ids = [int(m) for m in message_ids]
        # 1) Quitar del ÍNDICE local los items cuyas partes apuntan a esos mensajes (evita dejar
        #    archivos rotos que no se podrían descargar).
        afectados = set()
        for j in range(0, len(ids), 900):
            trozo = ids[j:j + 900]
            marcadores = ",".join("?" * len(trozo))
            for r in db.query("SELECT DISTINCT item_id FROM tgdrive_parts WHERE message_id IN (%s)"
                              % marcadores, tuple(trozo)):
                afectados.add(r[0])
        for iid in afectados:
            self._limpiar_item_incompleto(iid)   # borra el item y sus partes del índice local
        # 2) Si se purga el manifiesto vigente, olvidarlo (se recreará al exportar).
        if self._manifest_msg_id(account_id, drive_id=did) in ids:
            self._guardar_manifest_msg_id(account_id, None, drive_id=did)
        # 3) Borrar los mensajes del canal.
        self._get_backend().borrar_mensajes(account_id, channel_id, ids)
        log.info("Drive: purga avanzada, %d mensajes borrados del canal.", len(ids))
        return len(ids)

    def limpiar_orfanos_canal(self, account_id: int, message_ids: List[int],
                              drive_id: Optional[str] = None) -> int:
        """Borra del canal los mensajes huérfanos indicados (los que revisar_canal detectó como
        que no le corresponden a ningún archivo). Devuelve cuántos se borraron."""
        if not message_ids:
            return 0
        channel_id = self.obtener_channel_id(account_id, drive_id=drive_id)
        if channel_id is None:
            return 0
        self._get_backend().borrar_mensajes(account_id, channel_id, list(message_ids))
        log.info("Drive: borrados %d mensajes huérfanos del canal.", len(message_ids))
        return len(message_ids)

    def quitar_items_rotos(self, account_id: int, item_ids: List[str]) -> int:
        """Quita del índice los archivos rotos (con partes que faltan en el canal). Devuelve
        cuántos. Best-effort: también borra del canal los mensajes que aún les queden."""
        n = 0
        for iid in item_ids:
            try:
                self._cancelar_incompleto_con_canal(account_id, iid)  # borra restos + fila local
                n += 1
            except Exception as e:
                log.warning("Drive: no se pudo quitar el item roto %s: %s", iid, e)
        return n

    def eliminar_drive_completo(self, account_id: int, borrar_canal: bool = True,
                                drive_id: Optional[str] = None) -> bool:
        """Elimina POR COMPLETO una nube (o la única nube de la cuenta): borra el canal privado,
        vacía su índice local (items, partes, transferencias, vínculos de sincronización y
        eliminaciones pendientes) y elimina el registro de la nube. Es IRREVERSIBLE."""
        did = self.repo._resolver_drive_id(account_id, drive_id)
        channel_id = self.obtener_channel_id(account_id, drive_id=did)
        if borrar_canal and channel_id is not None:
            try:
                self._get_backend().borrar_canal(account_id, channel_id)
            except Exception as e:
                log.warning("Drive: no se pudo borrar el canal %s: %s", channel_id, e)
                raise
        if did:
            db.execute("DELETE FROM tgdrive_parts WHERE item_id IN "
                       "(SELECT id FROM tgdrive_items WHERE account_id = ? AND drive_id = ?)",
                       (account_id, did))
            db.execute("DELETE FROM tgdrive_items WHERE account_id = ? AND drive_id = ?",
                       (account_id, did))
            db.execute("DELETE FROM tgdrive_transfers WHERE account_id = ? AND drive_id = ?",
                       (account_id, did))
            db.execute("DELETE FROM tgdrive_pending_deletes WHERE account_id = ? AND drive_id = ?",
                       (account_id, did))
            db.execute("DELETE FROM tgdrive_sync_pairs WHERE account_id = ? AND drive_id = ?",
                       (account_id, did))
            self.repo.eliminar_registro_nube(did)
            try:
                db.execute("DELETE FROM tgdrive_share_pending WHERE account_id = ? AND drive_id = ?", (account_id, did))
            except Exception:
                pass
            try:
                from app.core.security import security
                security.eliminar_credencial("telegram_drive", f"drive_key_{did}")
            except Exception:
                pass
        else:
            db.execute("DELETE FROM tgdrive_parts WHERE item_id IN "
                       "(SELECT id FROM tgdrive_items WHERE account_id = ?)", (account_id,))
            db.execute("DELETE FROM tgdrive_items WHERE account_id = ?", (account_id,))
            db.execute("DELETE FROM tgdrive_transfers WHERE account_id = ?", (account_id,))
            db.execute("DELETE FROM tgdrive_pending_deletes WHERE account_id = ?", (account_id,))
            db.execute("DELETE FROM tgdrive_sync_pairs WHERE account_id = ?", (account_id,))
        self._sincronizar_cfg_predeterminada(account_id)
        return True

    # ------------------------------------------------------------- índice remoto
    def exportar_indice(self, account_id: int, drive_id: Optional[str] = None) -> Optional[int]:
        """Sube al canal una copia recuperable del índice (manifiesto versionado) y BORRA el
        manifiesto anterior, para que en el canal quede SOLO EL MÁS RECIENTE (antes se acumulaba
        uno por cada subida). Devuelve el message_id del nuevo manifiesto, o None."""
        did = self.repo._resolver_drive_id(account_id, drive_id)
        nube = self._nube_activa(account_id, did)
        channel_id = self.obtener_channel_id(account_id, drive_id=did)
        if channel_id is None:
            return None
        backend = self._get_backend()
        anterior = self._manifest_msg_id(account_id, drive_id=did)
        cif_nube, _clv = self.resolver_cifrado_nube(account_id, did)
        m = manifest.construir_manifiesto(account_id, channel_id, drive_id=did,
                                          drive_name=(nube.name if nube else ""),
                                          cloud_encrypted=cif_nube)
        datos = manifest.volcar_json(m)
        ruta = os.path.join(self._carpeta_temp(), manifest.NOMBRE_MANIFIESTO)
        with open(ruta, "wb") as fh:
            fh.write(datos)
        try:
            info = backend.subir(account_id, channel_id, ruta, caption="Telegram Drive index")
            nuevo = info.get("message_id")
            # Borrar el manifiesto anterior (dejar solo el nuevo).
            if anterior and nuevo and anterior != nuevo:
                try:
                    backend.borrar_mensajes(account_id, channel_id, [anterior])
                except Exception as e:
                    log.debug("Drive: no se pudo borrar el manifiesto anterior: %s", e)
            self._guardar_manifest_msg_id(account_id, nuevo, drive_id=did)
            return nuevo
        finally:
            split._borrar_si_existe(ruta)

    def reconstruir_indice(self, account_id: int, channel_id: Optional[int] = None,
                           drive_id: Optional[str] = None, nombre_nube: str = "") -> Dict[str, Any]:
        """Reconstruye la base local desde el manifiesto guardado en el canal. Útil tras
        reinstalar, borrar la base o usar la cuenta en otro equipo."""
        backend = self._get_backend()
        did = drive_id or (None if channel_id else self.repo._resolver_drive_id(account_id, None))
        channel_id = channel_id or self.obtener_channel_id(account_id, drive_id=did)
        if channel_id is None:
            # No conocemos el canal (reinstalación, base borrada, otro equipo): intentar
            # LOCALIZARLO por su título entre los chats de la cuenta.
            channel_id = backend.buscar_canal(account_id, TITULO_CANAL)
            if channel_id is None:
                channel_id = backend.buscar_canal(account_id, "SocialRSS Telegram Drive")
            if channel_id is None:
                channel_id = backend.buscar_canal(account_id, "Social RSS Telegram Drive")
            if channel_id is None:
                raise ValueError(_(
                    "No hay ningún canal de Telegram Drive en esta cuenta para reconstruir. "
                    "Si es la primera vez, crea un canal nuevo."))
        ref = backend.buscar_manifiesto(account_id, channel_id, manifest.NOMBRE_MANIFIESTO)
        if not ref and hasattr(manifest, "NOMBRE_MANIFIESTO_LEGACY"):
            ref = backend.buscar_manifiesto(account_id, channel_id, manifest.NOMBRE_MANIFIESTO_LEGACY)
        if not ref:
            raise ValueError(_("No se encontró el índice en el canal."))
        ruta = os.path.join(self._carpeta_temp(), "indice_descargado.json")
        try:
            backend.descargar(account_id, channel_id, ref["message_id"], ruta,
                             file_id=ref.get("file_id"))
            with open(ruta, "rb") as fh:
                datos = fh.read()
            m = manifest.cargar_json(datos)
            titulo = (nombre_nube or "").strip() or (m.get("drive_name") or "").strip() or TITULO_CANAL
            nube = self.guardar_channel_id(account_id, channel_id, titulo=titulo, drive_id=did)
            res = manifest.reconstruir_base(account_id, m, drive_id=nube.id)
            self._guardar_manifest_msg_id(account_id, ref.get("message_id"), drive_id=nube.id)
            res["drive_id"] = nube.id
            res["drive_name"] = nube.name
            res["cloud_encrypted"] = bool(
                m.get("cloud_encrypted") or any(bool(it.get("encrypted")) for it in (m.get("items") or []))
            )
            return res
        finally:
            split._borrar_si_existe(ruta)

    def sincronizar_indice_si_hay_cambios(self, account_id: int,
                                          drive_id: Optional[str] = None) -> Dict[str, Any]:
        """Comprueba si en el canal remoto existe un manifiesto más reciente que el local y,
        de ser así (y sin transferencias activas en esa nube), reconstruye el índice local."""
        did = self.repo._resolver_drive_id(account_id, drive_id)
        nube = self._nube_activa(account_id, did)
        channel_id = self.obtener_channel_id(account_id, drive_id=did)
        if not nube or channel_id is None:
            return {"actualizado": False}
        act = db.query_one(
            "SELECT COUNT(*) FROM tgdrive_transfers WHERE account_id = ? AND drive_id = ? "
            "AND estado IN ('pendiente','preparando','calculando_hash','dividiendo','subiendo','descargando','reconstruyendo','verificando','cancelando')",
            (account_id, did),
        )
        if act and act[0]:
            return {"actualizado": False, "motivo": "transferencias_activas"}
        backend = self._get_backend()
        ref = backend.buscar_manifiesto(account_id, channel_id, manifest.NOMBRE_MANIFIESTO)
        if not ref and hasattr(manifest, "NOMBRE_MANIFIESTO_LEGACY"):
            ref = backend.buscar_manifiesto(account_id, channel_id, manifest.NOMBRE_MANIFIESTO_LEGACY)
        if not ref:
            return {"actualizado": False}
        remoto_mid = int(ref.get("message_id") or 0)
        local_mid = int(getattr(nube, "manifest_msg_id", 0) or 0)
        if remoto_mid <= local_mid:
            return {"actualizado": False}
        res = self.reconstruir_indice(account_id, channel_id=channel_id, drive_id=did, nombre_nube=nube.name)
        return {"actualizado": True, **res}

    # ------------------------------------------------------------- compartir / promociones automáticas
    _PRIVILEGIOS_ESCRITURA = {
        "can_manage_chat": True,
        "can_post_messages": True,
        "can_edit_messages": True,
        "can_delete_messages": True,
    }

    def registrar_promocion_pendiente(
        self,
        account_id: int,
        drive_id: str,
        channel_id: int,
        target_user_id: Optional[int] = None,
        target_username: str = "",
        target_name: str = "",
        invite_link: str = "",
    ):
        """Guarda una promoción automática a lectura/escritura para cuando el usuario entre por enlace."""
        if not drive_id or not channel_id:
            return
        usr_norm = (target_username or "").strip().lstrip("@").lower()
        link_norm = (invite_link or "").strip().rstrip("/")
        uid_val = int(target_user_id) if target_user_id is not None else None
        if uid_val is None and not usr_norm and not link_norm:
            return
        ahora = datetime.now().isoformat(timespec="seconds")
        # Evitar duplicados para el mismo usuario/enlace en la misma nube.
        if uid_val is not None:
            db.execute(
                "DELETE FROM tgdrive_share_pending WHERE account_id = ? AND drive_id = ? AND target_user_id = ?",
                (account_id, drive_id, uid_val),
            )
        elif link_norm:
            db.execute(
                "DELETE FROM tgdrive_share_pending WHERE account_id = ? AND drive_id = ? AND invite_link = ? AND target_user_id IS NULL",
                (account_id, drive_id, link_norm),
            )
        db.execute(
            "INSERT INTO tgdrive_share_pending "
            "(id, account_id, drive_id, channel_id, target_user_id, target_username, target_name, invite_link, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, account_id, drive_id, int(channel_id), uid_val,
             usr_norm, (target_name or "").strip(), link_norm, ahora),
        )

    def listar_promociones_pendientes(self, account_id: int, drive_id: str) -> List[Dict[str, Any]]:
        try:
            filas = db.query(
                "SELECT id, target_user_id, target_username, target_name, invite_link, created_at "
                "FROM tgdrive_share_pending WHERE account_id = ? AND drive_id = ? ORDER BY created_at DESC",
                (account_id, drive_id),
            )
        except Exception:
            return []
        return [
            {
                "id": r[0], "target_user_id": r[1], "target_username": r[2] or "",
                "target_name": r[3] or "", "invite_link": r[4] or "", "created_at": r[5] or "",
            }
            for r in (filas or [])
        ]

    def procesar_promociones_pendientes(
        self,
        account_id: int,
        drive_id: Optional[str] = None,
        tg_svc=None,
    ) -> List[Dict[str, Any]]:
        """Comprueba si los usuarios pendientes de escritura ya entraron al canal y los promociona."""
        if tg_svc is None:
            from app.services.telegram.telegram_service import telegram_service
            tg_svc = telegram_service
        try:
            if drive_id:
                filas = db.query(
                    "SELECT id, drive_id, channel_id, target_user_id, target_username, target_name, invite_link, created_at "
                    "FROM tgdrive_share_pending WHERE account_id = ? AND drive_id = ?",
                    (account_id, drive_id),
                )
            else:
                filas = db.query(
                    "SELECT id, drive_id, channel_id, target_user_id, target_username, target_name, invite_link, created_at "
                    "FROM tgdrive_share_pending WHERE account_id = ?",
                    (account_id,),
                )
        except Exception:
            return []
        if not filas:
            return []

        # Limpiar enlaces genéricos antiguos (> 7 días) para no acumular basura.
        ahora_dt = datetime.now()
        activas = []
        for r in filas:
            pid, did, cid, uid, usr, nom, link, created = r
            if uid is None and not usr and created:
                try:
                    if (ahora_dt - datetime.fromisoformat(created)).days >= 7:
                        db.execute("DELETE FROM tgdrive_share_pending WHERE id = ?", (pid,))
                        continue
                except Exception:
                    pass
            activas.append(r)
        if not activas:
            return []

        por_canal = {}
        for r in activas:
            por_canal.setdefault(int(r[2]), []).append(r)

        promocionados = []
        for cid, lista in por_canal.items():
            try:
                miembros = tg_svc.obtener_miembros(account_id, cid, limit=200) or []
            except Exception as e:
                log.debug("Drive share: no se pudieron consultar miembros de %s: %s", cid, e)
                continue
            por_uid = {}
            por_usr = {}
            for m in miembros:
                rol = str(m.get("rol") or "").lower()
                if rol in ("left", "banned"):
                    continue
                if m.get("id") is not None:
                    por_uid[int(m["id"])] = m
                u_norm = str(m.get("username") or "").strip().lstrip("@").lower()
                if u_norm:
                    por_usr[u_norm] = m

            for pid, did, _cid, uid, usr, nom, link, _created in lista:
                candidatos = []
                if uid is not None:
                    m_u = por_uid.get(int(uid))
                    if m_u:
                        candidatos.append((m_u, True))
                elif (usr or "").strip():
                    m_u = por_usr.get(usr.strip().lstrip("@").lower())
                    if m_u:
                        candidatos.append((m_u, True))
                elif (link or "").strip() and hasattr(tg_svc, "obtener_unidos_por_enlace"):
                    try:
                        unidos = tg_svc.obtener_unidos_por_enlace(account_id, cid, link, limit=100) or []
                    except Exception:
                        unidos = []
                    for u in unidos:
                        m_u = por_uid.get(int(u["id"])) if u.get("id") is not None else None
                        if m_u:
                            candidatos.append((m_u, False))

                for m, borrar_fila in candidatos:
                    rol = str(m.get("rol") or "").lower()
                    if rol in ("owner", "administrator"):
                        if borrar_fila:
                            db.execute("DELETE FROM tgdrive_share_pending WHERE id = ?", (pid,))
                        continue
                    try:
                        tg_svc.promover_admin(
                            account_id, cid, int(m["id"]),
                            privilegios=dict(self._PRIVILEGIOS_ESCRITURA),
                        )
                        if borrar_fila:
                            db.execute("DELETE FROM tgdrive_share_pending WHERE id = ?", (pid,))
                        nube = self.repo.obtener_nube(did)
                        promocionados.append({
                            "drive_id": did,
                            "drive_name": (nube.name if nube else ""),
                            "user_id": int(m["id"]),
                            "nombre": m.get("nombre") or nom or str(m["id"]),
                        })
                    except Exception as e:
                        log.debug("Drive share: fallo al promocionar %s en %s: %s", m.get("id"), cid, e)
        return promocionados

    def manejar_miembro_unido(
        self,
        account_id: int,
        channel_id: int,
        user_id: int,
        username: str = "",
        nombre: str = "",
        invite_link: str = "",
        tg_svc=None,
    ) -> Optional[Dict[str, Any]]:
        """Llamado en tiempo real al unirse un usuario a un canal: si había una promoción a
        escritura pendiente para él o para ese enlace, la aplica al instante."""
        try:
            filas = db.query(
                "SELECT id, drive_id, target_user_id, target_username, target_name, invite_link "
                "FROM tgdrive_share_pending WHERE account_id = ? AND channel_id = ?",
                (account_id, int(channel_id)),
            )
        except Exception:
            return None
        if not filas:
            return None

        usr_norm = (username or "").strip().lstrip("@").lower()
        link_norm = (invite_link or "").strip().rstrip("/")
        coincidente = None
        es_por_usuario = False
        for r in filas:
            pid, did, p_uid, p_usr, p_nom, p_link = r
            if p_uid is not None and int(p_uid) == int(user_id):
                coincidente = r
                es_por_usuario = True
                break
            if p_usr and usr_norm and p_usr.strip().lstrip("@").lower() == usr_norm:
                coincidente = r
                es_por_usuario = True
                break
            if p_link and link_norm and p_link.strip().rstrip("/") == link_norm:
                coincidente = r
                es_por_usuario = bool(p_uid is not None or p_usr)
                break
        if coincidente is None:
            return None

        pid, did, _p_uid, _p_usr, p_nom, _p_link = coincidente
        if tg_svc is None:
            from app.services.telegram.telegram_service import telegram_service
            tg_svc = telegram_service
        tg_svc.promover_admin(
            account_id,
            int(channel_id),
            int(user_id),
            privilegios=dict(self._PRIVILEGIOS_ESCRITURA),
        )
        if es_por_usuario:
            db.execute("DELETE FROM tgdrive_share_pending WHERE id = ?", (pid,))
        nube = self.repo.obtener_nube(did)
        info = {
            "drive_id": did,
            "drive_name": (nube.name if nube else ""),
            "user_id": int(user_id),
            "nombre": (nombre or p_nom or (f"@{usr_norm}" if usr_norm else str(user_id))),
        }
        try:
            from app.core.event_bus import event_bus
            event_bus.emit("tgdrive_share_promoted", account_id, did, info["nombre"])
        except Exception:
            pass
        return info

    def verificar_permisos_nubes_compartidas(
        self,
        account_id: int,
        drive_id: Optional[str] = None,
        tg_svc=None,
    ) -> List[Dict[str, Any]]:
        """En el lado del invitado: revisa nubes vinculadas que estaban en 'read' y comprueba si
        el propietario ya concedió permisos de escritura ('write' / 'owner')."""
        if tg_svc is None:
            tg_svc = getattr(self._get_backend(), "tg", None)
        if tg_svc is None:
            from app.services.telegram.telegram_service import telegram_service
            tg_svc = telegram_service
        if not hasattr(tg_svc, "obtener_mi_rol_canal"):
            return []

        nubes = [self.repo.obtener_nube(drive_id)] if drive_id else self.repo.listar_nubes(account_id)
        concedidas = []
        for nube in (nubes or []):
            if not nube or not nube.channel_id:
                continue
            if getattr(nube, "role_status", "owner") != "read":
                continue
            try:
                rol = tg_svc.obtener_mi_rol_canal(account_id, int(nube.channel_id))
            except Exception:
                continue
            if rol in ("write", "owner"):
                self.repo.actualizar_rol_nube(nube.id, rol)
                concedidas.append({"drive_id": nube.id, "drive_name": nube.name, "role": rol})
                try:
                    from app.core.event_bus import event_bus
                    event_bus.emit("tgdrive_write_granted", account_id, nube.id, nube.name)
                except Exception:
                    pass
        return concedidas

    # ------------------------------------------------------------- utilidades
    @staticmethod
    def _adivinar_mime(nombre: str) -> str:
        import mimetypes
        return mimetypes.guess_type(nombre)[0] or "application/octet-stream"

    @staticmethod
    def _caption(item_id: str, orden: int) -> str:
        """Cabecera compacta en el mensaje: identifica el archivo y la parte, para poder
        reconstruir el índice escaneando el canal aunque se pierda el manifiesto."""
        return json.dumps({"drive": 1, "item": item_id, "part": orden},
                          separators=(",", ":"))


# Instancia compartida del servicio.
tgdrive_service = TgDriveService()
