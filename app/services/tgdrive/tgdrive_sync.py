# -*- coding: utf-8 -*-
"""Sincronización unidireccional PC → Telegram Drive con detección de cambios por huella (CRC32 / SHA-256).

Escanea una carpeta local del ordenador y la refleja en una nube concreta de Telegram Drive:
- Comprobación rápida previa por tamaño y fecha de modificación (`mtime_ns`).
- Si cambia, calcula la huella (`sha256` o `crc32`) y solo sube cuando el contenido cambió.
- Si el archivo ya existía en la carpeta remota y su contenido cambió, sube la nueva versión y
  envía la anterior a la Papelera de Drive (sin perder versiones anteriores de golpe).
- Nunca descarga ni modifica archivos del PC (estrictamente PC → Nube).
"""
import hashlib
import logging
import os
import sys
import threading
import time as _t
import uuid
import zlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from app.core.database import db
from . import tgdrive_hash as hasher
from . import tgdrive_debug as drv_debug
from .tgdrive_models import ESTADO_NORMAL

import builtins as _bi
if not hasattr(_bi, "_"):
    _bi._ = lambda s: s

log = logging.getLogger(__name__)

_CHUNK_BYTES = 1024 * 1024  # 1 MiB
_MODOS_HASH = ("sha256", "crc32")


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class SyncPair:
    """Vínculo configurado entre una carpeta local del PC y una carpeta en Telegram Drive."""
    id: str
    account_id: int
    drive_id: str
    nombre: str
    local_dir: str
    remote_parent_id: Optional[str] = None
    enabled: bool = True
    interval_min: int = 15
    mirror_deletes: bool = False
    hash_mode: str = "sha256"
    watch_changes: bool = True
    last_sync_at: Optional[str] = None
    last_status: str = ""
    created_at: str = ""


def calcular_huella_archivo(ruta_local: str, modo: str = "sha256",
                            cancelado: Optional[Callable[[], bool]] = None,
                            on_progress: Optional[Callable[[int, int], None]] = None) -> Optional[str]:
    """Calcula la huella del archivo en streaming rápido (`sha256` o `crc32:<hex>`)."""
    try:
        total = max(0, int(os.path.getsize(ruta_local)))
    except OSError:
        total = 0
    prog_cb = (lambda leido: on_progress(leido, total)) if (on_progress and total > 0) else None
    return hasher.calcular_hash_streaming(
        ruta_local, modo=modo, progreso=prog_cb, cancelado=cancelado
    )


class TgDriveSyncService:
    """Gestor y planificador de sincronizaciones unidireccionales PC → Telegram Drive."""

    _COLS = ("id, account_id, drive_id, nombre, local_dir, remote_parent_id, enabled, "
             "interval_min, mirror_deletes, hash_mode, COALESCE(watch_changes, 1), "
             "last_sync_at, last_status, created_at")

    def __init__(self, drive_service=None):
        self._svc = drive_service
        self._lock = threading.Lock()
        self._pair_locks: Dict[str, threading.Lock] = {}
        self._pair_cancels: Dict[str, threading.Event] = {}
        self._cancel_motivo: Dict[str, str] = {}
        self._pausadas_en_curso: set = set()
        self._activos: Dict[str, tuple] = {}
        self._activos_lock = threading.Lock()
        self._watchers: Dict[str, Any] = {}
        self._scheduler_active = False
        self._stop_event = threading.Event()
        self._scheduler_thread: Optional[threading.Thread] = None

    @property
    def svc(self):
        if self._svc is None:
            from .tgdrive_service import tgdrive_service
            self._svc = tgdrive_service
        return self._svc

    @property
    def repo(self):
        return self.svc.repo

    def _pair_lock(self, pair_id: str) -> threading.Lock:
        with self._lock:
            lk = self._pair_locks.get(pair_id)
            if lk is None:
                lk = threading.Lock()
                self._pair_locks[pair_id] = lk
            return lk

    def _pair_cancel_event(self, pair_id: str) -> threading.Event:
        with self._lock:
            ev = self._pair_cancels.get(pair_id)
            if ev is None:
                ev = threading.Event()
                self._pair_cancels[pair_id] = ev
            return ev

    def cancelar_par(self, pair_id: str, motivo: str = "detenida"):
        """Solicita detener de inmediato cualquier sincronización activa de `pair_id`."""
        with self._lock:
            self._cancel_motivo[pair_id] = motivo
        self._pair_cancel_event(pair_id).set()
        self._clear_progreso_activo(pair_id)

    def consumir_pausada_en_curso(self, pair_id: str) -> bool:
        with self._lock:
            if pair_id in self._pausadas_en_curso:
                self._pausadas_en_curso.discard(pair_id)
                return True
            return False

    @staticmethod
    def _fila_a_par(r) -> SyncPair:
        return SyncPair(
            id=r[0],
            account_id=r[1],
            drive_id=r[2],
            nombre=r[3],
            local_dir=r[4],
            remote_parent_id=r[5],
            enabled=bool(r[6]),
            interval_min=int(r[7] if r[7] is not None else 15),
            mirror_deletes=bool(r[8]),
            hash_mode=(r[9] or "sha256").lower(),
            watch_changes=bool(r[10] if r[10] is not None else 1),
            last_sync_at=r[11],
            last_status=r[12] or "",
            created_at=r[13] or "",
        )

    # ------------------------------------------------------------------ CRUD pares
    def listar_pares(self, account_id: Optional[int] = None,
                     drive_id: Optional[str] = None) -> List[SyncPair]:
        if account_id is not None and drive_id:
            filas = db.query(
                f"SELECT {self._COLS} FROM tgdrive_sync_pairs "
                "WHERE account_id = ? AND drive_id = ? ORDER BY created_at ASC",
                (account_id, drive_id),
            )
        elif account_id is not None:
            filas = db.query(
                f"SELECT {self._COLS} FROM tgdrive_sync_pairs "
                "WHERE account_id = ? ORDER BY created_at ASC",
                (account_id,),
            )
        else:
            filas = db.query(f"SELECT {self._COLS} FROM tgdrive_sync_pairs ORDER BY created_at ASC")
        return [self._fila_a_par(r) for r in filas]

    def obtener_par(self, pair_id: str) -> Optional[SyncPair]:
        r = db.query_one(f"SELECT {self._COLS} FROM tgdrive_sync_pairs WHERE id = ?", (pair_id,))
        return self._fila_a_par(r) if r else None

    def crear_par(self, account_id: int, drive_id: str, local_dir: str,
                  nombre: str = "", remote_parent_id: Optional[str] = None,
                  interval_min: int = 15, mirror_deletes: bool = False,
                  hash_mode: str = "sha256", enabled: bool = True,
                  watch_changes: bool = True) -> SyncPair:
        ruta = os.path.abspath((local_dir or "").strip())
        if not ruta or not os.path.isdir(ruta):
            raise ValueError(_("La carpeta local seleccionada no existe."))
        did = self.repo._resolver_drive_id(account_id, drive_id)
        if not did:
            raise ValueError(_("Configura primero una nube de Telegram Drive."))
        modo = (hash_mode or "sha256").lower()
        if modo not in _MODOS_HASH:
            modo = "sha256"
        nom = (nombre or "").strip() or os.path.basename(ruta.rstrip("\\/")) or ruta
        pid = uuid.uuid4().hex
        ahora = _ahora()
        db.execute(
            "INSERT INTO tgdrive_sync_pairs "
            "(id, account_id, drive_id, nombre, local_dir, remote_parent_id, enabled, "
            "interval_min, mirror_deletes, hash_mode, watch_changes, last_sync_at, last_status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, '', ?)",
            (pid, account_id, did, nom, ruta, remote_parent_id,
             1 if enabled else 0, max(0, int(interval_min)),
             1 if mirror_deletes else 0, modo, 1 if watch_changes else 0, ahora),
        )
        par = self.obtener_par(pid)
        if self._scheduler_active:
            self._reconciliar_vigilantes()
        return par

    def actualizar_par(self, pair_id: str, **campos) -> Optional[SyncPair]:
        p = self.obtener_par(pair_id)
        if not p:
            return None
        permitidos = {
            "nombre", "local_dir", "remote_parent_id", "enabled",
            "interval_min", "mirror_deletes", "hash_mode", "drive_id", "watch_changes",
        }
        sets = []
        params = []
        pausado_ahora = False
        reanudado_ahora = False
        for k, v in campos.items():
            if k not in permitidos:
                continue
            if k == "enabled":
                pausado_ahora = (not bool(v)) and bool(p.enabled)
                reanudado_ahora = bool(v) and (not bool(p.enabled))
                v = 1 if v else 0
            elif k in ("mirror_deletes", "watch_changes"):
                v = 1 if v else 0
            elif k == "interval_min":
                v = max(0, int(v))
            elif k == "hash_mode":
                v = str(v or "sha256").lower()
                if v not in _MODOS_HASH:
                    v = "sha256"
            elif k == "local_dir":
                v = os.path.abspath(str(v or "").strip())
                if not os.path.isdir(v):
                    raise ValueError(_("La carpeta local seleccionada no existe."))
            sets.append(f"{k} = ?")
            params.append(v)
        if sets:
            params.append(pair_id)
            db.execute(f"UPDATE tgdrive_sync_pairs SET {', '.join(sets)} WHERE id = ?", tuple(params))
        if pausado_ahora:
            en_curso = bool(self.progreso_activo(pair_id))
            if en_curso:
                with self._lock:
                    self._pausadas_en_curso.add(pair_id)
            self.cancelar_par(pair_id, motivo="pausada")
            self._registrar_resultado(pair_id, _("Pausada"))
            self.registrar_log(pair_id, p.drive_id, "", "pausada", _("Sincronización pausada por el usuario."))
        elif reanudado_ahora:
            self._pair_cancel_event(pair_id).clear()
            with self._lock:
                self._cancel_motivo.pop(pair_id, None)
            if p.last_status in (_("Pausada"), _("Detenida")):
                try:
                    db.execute(
                        "UPDATE tgdrive_sync_pairs SET last_status = '' WHERE id = ?",
                        (pair_id,),
                    )
                except Exception:
                    pass
        par = self.obtener_par(pair_id)
        if self._scheduler_active:
            self._reconciliar_vigilantes()
        if pausado_ahora or reanudado_ahora:
            try:
                self.svc._notificar_ui()
            except Exception:
                pass
        return par

    def eliminar_par(self, pair_id: str) -> bool:
        self.cancelar_par(pair_id)
        self._detener_vigilante(pair_id)
        db.execute("DELETE FROM tgdrive_sync_logs WHERE pair_id = ?", (pair_id,))
        db.execute("DELETE FROM tgdrive_sync_state WHERE pair_id = ?", (pair_id,))
        db.execute("DELETE FROM tgdrive_sync_pairs WHERE id = ?", (pair_id,))
        return True

    # ------------------------------------------------------------------ registro (log)
    @staticmethod
    def registrar_log(pair_id: str, drive_id: str, rel_path: str,
                      accion: str, detalle: str = "", es_error: bool = False):
        try:
            db.execute(
                "INSERT INTO tgdrive_sync_logs (pair_id, drive_id, timestamp, rel_path, accion, detalle, es_error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pair_id, drive_id or "", _ahora(), rel_path or "", accion, (detalle or "")[:400], 1 if es_error else 0),
            )
            db.execute(
                "DELETE FROM tgdrive_sync_logs WHERE id NOT IN "
                "(SELECT id FROM tgdrive_sync_logs ORDER BY id DESC LIMIT 1000)"
            )
        except Exception:
            pass

    @staticmethod
    def listar_logs(drive_id: Optional[str] = None, pair_id: Optional[str] = None,
                    solo_errores: bool = False, limit: int = 300) -> List[Dict[str, Any]]:
        where = []
        params: List[Any] = []
        if drive_id:
            where.append("l.drive_id = ?")
            params.append(drive_id)
        if pair_id:
            where.append("l.pair_id = ?")
            params.append(pair_id)
        if solo_errores:
            where.append("COALESCE(l.es_error, 0) = 1")
        cond = ("WHERE " + " AND ".join(where)) if where else ""
        sql = (
            "SELECT l.id, l.pair_id, COALESCE(p.nombre, ''), l.timestamp, l.rel_path, "
            "l.accion, l.detalle, COALESCE(l.es_error, 0) "
            "FROM tgdrive_sync_logs l "
            "LEFT JOIN tgdrive_sync_pairs p ON p.id = l.pair_id "
            f"{cond} ORDER BY l.id DESC LIMIT ?"
        )
        params.append(max(1, int(limit)))
        filas = db.query(sql, tuple(params))
        return [
            {
                "id": r[0], "pair_id": r[1], "pair_nombre": r[2], "timestamp": r[3],
                "rel_path": r[4], "accion": r[5], "detalle": r[6], "es_error": bool(r[7]),
            }
            for r in filas
        ]

    @staticmethod
    def limpiar_logs(drive_id: Optional[str] = None, pair_id: Optional[str] = None):
        if pair_id:
            db.execute("DELETE FROM tgdrive_sync_logs WHERE pair_id = ?", (pair_id,))
        elif drive_id:
            db.execute("DELETE FROM tgdrive_sync_logs WHERE drive_id = ?", (drive_id,))
        else:
            db.execute("DELETE FROM tgdrive_sync_logs")

    # ------------------------------------------------------------------ estado por archivo
    @staticmethod
    def _cargar_estado_par(pair_id: str) -> Dict[str, Dict[str, Any]]:
        filas = db.query(
            "SELECT rel_path, last_size, last_mtime_ns, last_hash, remote_item_id "
            "FROM tgdrive_sync_state WHERE pair_id = ?",
            (pair_id,),
        )
        return {
            r[0]: {
                "last_size": int(r[1] or 0),
                "last_mtime_ns": int(r[2] or 0),
                "last_hash": r[3] or "",
                "remote_item_id": r[4],
            }
            for r in filas
        }

    @staticmethod
    def _guardar_estado_archivo(pair_id: str, rel_path: str, size: int,
                                mtime_ns: int, huella: str, remote_item_id: str):
        db.execute(
            "INSERT INTO tgdrive_sync_state (pair_id, rel_path, last_size, last_mtime_ns, "
            "last_hash, remote_item_id, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(pair_id, rel_path) DO UPDATE SET "
            "last_size=excluded.last_size, last_mtime_ns=excluded.last_mtime_ns, "
            "last_hash=excluded.last_hash, remote_item_id=excluded.remote_item_id, "
            "updated_at=excluded.updated_at",
            (pair_id, rel_path, int(size), int(mtime_ns), huella, remote_item_id, _ahora()),
        )

    @staticmethod
    def _borrar_estado_archivo(pair_id: str, rel_path: str):
        db.execute("DELETE FROM tgdrive_sync_state WHERE pair_id = ? AND rel_path = ?",
                   (pair_id, rel_path))

    def _set_progreso_activo(self, pair_id: str, drive_id: str, texto: str):
        with self._activos_lock:
            self._activos[pair_id] = (drive_id, texto)

    def _clear_progreso_activo(self, pair_id: str):
        with self._activos_lock:
            self._activos.pop(pair_id, None)

    def progreso_activo(self, pair_id: str) -> str:
        with self._activos_lock:
            dato = self._activos.get(pair_id)
            return dato[1] if dato else ""

    def contar_activos(self, drive_id: Optional[str] = None) -> int:
        with self._activos_lock:
            if drive_id is None:
                return len(self._activos)
            return sum(1 for did, _txt in self._activos.values() if did == drive_id)

    # ------------------------------------------------------------------ motor de sincronización
    @staticmethod
    def _etiqueta_fase(fase: str) -> str:
        mapa = {
            "calculando_hash": _("Calculando hash"),
            "dividiendo": _("Dividiendo"),
            "subiendo": _("Subiendo"),
            "descargando": _("Descargando"),
            "reconstruyendo": _("Uniendo"),
            "preparando": _("Preparando"),
            "verificando": _("Verificando"),
        }
        return mapa.get(fase, _("Subiendo"))

    def sincronizar_par(self, pair_id: str,
                        on_progress: Optional[Callable[[str], None]] = None,
                        cancelado: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
        """Ejecuta una sincronización unidireccional PC → Nube para `pair_id`."""
        lk = self._pair_lock(pair_id)
        if not lk.acquire(blocking=False):
            return {"omitido": True, "motivo": _("Ya hay una sincronización en curso para esta carpeta.")}
        pair = None
        pair_cancel = self._pair_cancel_event(pair_id)
        pair_cancel.clear()

        def _cancel_total() -> bool:
            if pair_cancel.is_set():
                return True
            if cancelado and cancelado():
                return True
            return False

        try:
            pair = self.obtener_par(pair_id)
            if not pair:
                raise ValueError(_("La sincronización ya no existe."))
            if not os.path.isdir(pair.local_dir):
                msg = _("La carpeta local no está accesible: {0}").format(pair.local_dir)
                self._registrar_resultado(pair_id, msg)
                self.registrar_log(pair_id, pair.drive_id, "", "error", msg, es_error=True)
                raise FileNotFoundError(msg)

            channel_id = self.svc.obtener_channel_id(pair.account_id, drive_id=pair.drive_id)
            if channel_id is None:
                raise ValueError(_("La nube seleccionada no tiene un canal configurado."))

            if pair.remote_parent_id is not None:
                dest = self.repo.obtener_item(pair.remote_parent_id)
                if not dest or not dest.es_carpeta or dest.estado != ESTADO_NORMAL:
                    raise ValueError(_("La carpeta destino en Drive ya no existe o está en la papelera."))

            self._set_progreso_activo(pair_id, pair.drive_id, _("Preparando sincronización..."))
            try:
                self.svc._notificar_ui()
            except Exception:
                pass

            def _on_prog(texto_estado: str):
                if _cancel_total():
                    return
                self._set_progreso_activo(pair_id, pair.drive_id, texto_estado)
                if on_progress:
                    on_progress(texto_estado)

            res = self._ejecutar_sincronizacion(pair, channel_id, on_progress=_on_prog, cancelado=_cancel_total)
            if pair_cancel.is_set():
                with self._lock:
                    motivo = self._cancel_motivo.pop(pair_id, "detenida")
                if motivo == "pausada":
                    self._registrar_resultado(pair_id, _("Pausada"))
                    return {"omitido": True, "pausada": True, "motivo": _("Sincronización pausada.")}
                self._registrar_resultado(pair_id, _("Detenida"))
                self.registrar_log(pair_id, pair.drive_id, "", "detenida", _("Sincronización detenida por el usuario."))
                return {"omitido": True, "detenida": True, "motivo": _("Sincronización detenida.")}

            resumen = _(
                "Subidos: {0}, actualizados: {1}, sin cambios: {2}"
            ).format(res["subidos"], res["actualizados"], res["sin_cambios"])
            if res["borrados_nube"]:
                resumen += _(", a papelera: {0}").format(res["borrados_nube"])
            if res["omitidos_vacios"]:
                resumen += _(", vacíos omitidos: {0}").format(res["omitidos_vacios"])
            if res["errores"]:
                resumen += _(", errores: {0}").format(res["errores"])
            self._registrar_resultado(pair_id, resumen)
            self.registrar_log(
                pair_id, pair.drive_id, "", "resumen", resumen, es_error=bool(res["errores"])
            )
            return res
        except Exception as e:
            if pair is not None:
                self.registrar_log(pair_id, pair.drive_id, "", "error", str(e), es_error=True)
            self._registrar_resultado(pair_id, _("Error: {0}").format(str(e)[:180]))
            raise
        finally:
            self._clear_progreso_activo(pair_id)
            lk.release()
            if pair is not None:
                try:
                    self.svc._notificar_ui()
                except Exception:
                    pass

    @staticmethod
    def _registrar_resultado(pair_id: str, status_txt: str):
        try:
            db.execute(
                "UPDATE tgdrive_sync_pairs SET last_sync_at = ?, last_status = ? WHERE id = ?",
                (_ahora(), status_txt, pair_id),
            )
        except Exception:
            pass

    def _ejecutar_sincronizacion(self, pair: SyncPair, channel_id: int,
                                 on_progress: Optional[Callable[[str], None]] = None,
                                 cancelado: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
        cache_carpetas: Dict[str, Optional[str]] = {"": pair.remote_parent_id}
        estado_previo = self._cargar_estado_par(pair.id)
        vistos = set()
        cont = {
            "subidos": 0,
            "actualizados": 0,
            "sin_cambios": 0,
            "borrados_nube": 0,
            "omitidos_vacios": 0,
            "carpetas_creadas": 0,
            "errores": 0,
        }

        def _cancel():
            return bool(cancelado and cancelado())

        def _asegurar_carpeta(rel_dir: str) -> Optional[str]:
            if rel_dir in cache_carpetas:
                return cache_carpetas[rel_dir]
            partes = [p for p in rel_dir.split("/") if p]
            actual_rel = ""
            actual_id = pair.remote_parent_id
            for parte in partes:
                actual_rel = f"{actual_rel}/{parte}" if actual_rel else parte
                if actual_rel in cache_carpetas:
                    actual_id = cache_carpetas[actual_rel]
                    continue
                existente = self.repo.obtener_por_nombre(
                    pair.account_id, actual_id, parte, ESTADO_NORMAL, drive_id=pair.drive_id
                )
                if existente and existente.es_carpeta:
                    actual_id = existente.id
                else:
                    nombre_carp = parte
                    if existente and existente.es_archivo:
                        nombre_carp = self.repo.nombre_disponible(
                            pair.account_id, actual_id, f"{parte} (carpeta)", drive_id=pair.drive_id
                        )
                    nueva = self.repo.crear_carpeta(
                        pair.account_id, actual_id, nombre_carp, channel_id, drive_id=pair.drive_id
                    )
                    actual_id = nueva.id
                    cont["carpetas_creadas"] += 1
                cache_carpetas[actual_rel] = actual_id
            return actual_id

        raiz_real = os.path.realpath(pair.local_dir)
        t_sync_ini = _t.perf_counter()
        drv_debug.registrar_debug(
            "SYNC INICIO",
            f"par=\"{pair.nombre}\" | dir=\"{raiz_real}\" | modo={pair.hash_mode} | "
            f"tiempo_real={'sí' if pair.watch_changes else 'no'} | intervalo={pair.interval_min}m",
        )
        for dir_actual, subdirs, ficheros in os.walk(raiz_real):
            if _cancel():
                break
            subdirs.sort()
            ficheros.sort()
            rel_dir = os.path.relpath(dir_actual, raiz_real)
            rel_dir_norm = "" if rel_dir == "." else rel_dir.replace("\\", "/")

            for nombre in ficheros:
                if _cancel():
                    break
                # Ignorar temporales típicos de edición en curso
                if nombre.startswith("~$") or nombre.endswith(".tmp"):
                    continue
                abs_path = os.path.join(dir_actual, nombre)
                if os.path.islink(abs_path) or not os.path.isfile(abs_path):
                    continue
                rel_path = f"{rel_dir_norm}/{nombre}" if rel_dir_norm else nombre
                vistos.add(rel_path)
                try:
                    st = os.stat(abs_path)
                except OSError:
                    cont["errores"] += 1
                    continue
                size = int(st.st_size)
                mtime_ns = int(st.st_mtime_ns)
                if size <= 0:
                    cont["omitidos_vacios"] += 1
                    drv_debug.registrar_debug(
                        "SYNC IGNORADO",
                        f"archivo={rel_path} | tamaño=0 B | motivo=archivo vacío",
                    )
                    continue

                if on_progress:
                    try:
                        on_progress(_("Comprobando: {0}").format(rel_path))
                    except Exception:
                        pass

                carpeta_remota_id = _asegurar_carpeta(rel_dir_norm)
                remoto = self.repo.obtener_por_nombre(
                    pair.account_id, carpeta_remota_id, nombre, ESTADO_NORMAL, drive_id=pair.drive_id
                )
                prev = estado_previo.get(rel_path)

                # Comprobación rápida: mismo tamaño, misma fecha y el item remoto sigue vivo.
                if (prev and remoto and prev["remote_item_id"] == remoto.id
                        and prev["last_size"] == size and prev["last_mtime_ns"] == mtime_ns):
                    cont["sin_cambios"] += 1
                    drv_debug.registrar_debug(
                        "SYNC IGNORADO",
                        f"archivo={rel_path} | tamaño={drv_debug.formatear_bytes(size)} | "
                        f"motivo=sin cambios (tamaño y fecha iguales)",
                    )
                    continue

                # Si se modificó hace menos de 1 s, esperar brevemente por si aún se está escribiendo.
                if (_t.time() - (st.st_mtime or 0)) < 1.0:
                    _t.sleep(0.35)
                    try:
                        st2 = os.stat(abs_path)
                        if int(st2.st_size) != size or int(st2.st_mtime_ns) != mtime_ns:
                            continue  # archivo en escritura: se reintentará en la próxima pasada
                    except OSError as e_st:
                        cont["errores"] += 1
                        self.registrar_log(pair.id, pair.drive_id, rel_path, "error", str(e_st), es_error=True)
                        continue

                ultimo_pct_hash = [-1]

                def _prog_hash(leido, total_h):
                    if on_progress and total_h > 0:
                        pct = int((leido * 100) // total_h)
                        if pct != ultimo_pct_hash[0]:
                            ultimo_pct_hash[0] = pct
                            try:
                                on_progress(_("Calculando hash: {0} ({1}%)").format(rel_path, pct))
                            except Exception:
                                pass

                t_h0 = _t.perf_counter()
                try:
                    huella = calcular_huella_archivo(
                        abs_path, modo=pair.hash_mode, cancelado=_cancel, on_progress=_prog_hash
                    )
                except OSError as e_h:
                    cont["errores"] += 1
                    drv_debug.registrar_debug(
                        "SYNC ERROR",
                        f"archivo={rel_path} | fase=hash | error={e_h}",
                    )
                    self.registrar_log(pair.id, pair.drive_id, rel_path, "error", str(e_h), es_error=True)
                    continue
                t_hash_sync = _t.perf_counter() - t_h0
                if huella is None:
                    break

                # ¿Coincide la huella aunque cambiara el mtime?
                if (prev and remoto and prev["remote_item_id"] == remoto.id
                        and prev["last_hash"] and prev["last_hash"] == huella):
                    self._guardar_estado_archivo(pair.id, rel_path, size, mtime_ns, huella, remoto.id)
                    cont["sin_cambios"] += 1
                    drv_debug.registrar_debug(
                        "SYNC IGNORADO",
                        f"archivo={rel_path} | tamaño={drv_debug.formatear_bytes(size)} | "
                        f"motivo=mismo hash ({pair.hash_mode}) aunque cambió la fecha | "
                        f"hash={drv_debug.formatear_duracion(t_hash_sync)}",
                    )
                    continue

                if (remoto and remoto.es_archivo and pair.hash_mode == "sha256"
                        and remoto.sha256 and remoto.sha256 == huella):
                    self._guardar_estado_archivo(pair.id, rel_path, size, mtime_ns, huella, remoto.id)
                    cont["sin_cambios"] += 1
                    drv_debug.registrar_debug(
                        "SYNC IGNORADO",
                        f"archivo={rel_path} | tamaño={drv_debug.formatear_bytes(size)} | "
                        f"motivo=coincide hash SHA-256 remoto en Drive | "
                        f"hash={drv_debug.formatear_duracion(t_hash_sync)}",
                    )
                    continue

                # Subir archivo nuevo o versión actualizada con fase y porcentaje detallados.
                es_act = bool(remoto and remoto.es_archivo)
                item_anterior_id = remoto.id if es_act else None
                fase_actual = [_("Subiendo")]
                ultimo_pct_up = [-1]

                def _on_phase_subida(fase_clave: str):
                    fase_actual[0] = self._etiqueta_fase(fase_clave)
                    ultimo_pct_up[0] = -1
                    if on_progress:
                        try:
                            on_progress(f"{fase_actual[0]}: {rel_path}")
                        except Exception:
                            pass

                def _on_prog_subida(cur: int, tot: int):
                    if on_progress and tot > 0:
                        pct = max(0, min(100, int((cur * 100) // tot)))
                        if pct != ultimo_pct_up[0]:
                            ultimo_pct_up[0] = pct
                            try:
                                on_progress(f"{fase_actual[0]}: {rel_path} ({pct}%)")
                            except Exception:
                                pass

                t_up0 = _t.perf_counter()
                try:
                    nuevo = self.svc.subir_archivo(
                        pair.account_id,
                        carpeta_remota_id,
                        abs_path,
                        nombre=nombre,
                        reusar_duplicado=True,
                        on_progress=_on_prog_subida,
                        cancelado=_cancel,
                        drive_id=pair.drive_id,
                        on_phase=_on_phase_subida,
                        sha256_precalculado=(huella if pair.hash_mode == "sha256" else None),
                    )
                except Exception as e:
                    log.warning("Drive sync: error al subir %s: %s", rel_path, e)
                    cont["errores"] += 1
                    drv_debug.registrar_debug(
                        "SYNC ERROR",
                        f"archivo={rel_path} | tamaño={drv_debug.formatear_bytes(size)} | "
                        f"tiempo={drv_debug.formatear_duracion(_t.perf_counter() - t_up0)} | error={e}",
                    )
                    self.registrar_log(pair.id, pair.drive_id, rel_path, "error", str(e), es_error=True)
                    continue
                t_up_sync = _t.perf_counter() - t_up0

                if nuevo is None:
                    break
                if es_act and item_anterior_id and item_anterior_id != nuevo.id:
                    try:
                        self.repo.a_papelera(item_anterior_id)
                    except Exception:
                        pass
                self._guardar_estado_archivo(pair.id, rel_path, size, mtime_ns, huella, nuevo.id)
                t_tot_archivo = t_hash_sync + t_up_sync
                etq_sync = "SYNC ACTUALIZADO" if es_act else "SYNC SUBIDO"
                drv_debug.registrar_debug(
                    etq_sync,
                    f"archivo={rel_path} | tamaño={drv_debug.formatear_bytes(size)} | "
                    f"hash_sync={drv_debug.formatear_duracion(t_hash_sync)} | "
                    f"subida_total={drv_debug.formatear_duracion(t_up_sync)} | "
                    f"total={drv_debug.formatear_duracion(t_tot_archivo)} | "
                    f"vel={drv_debug.formatear_velocidad(size, t_up_sync or t_tot_archivo)}",
                )
                if es_act:
                    cont["actualizados"] += 1
                    self.registrar_log(pair.id, pair.drive_id, rel_path, "actualizado",
                                       _("Nueva versión subida (anterior a Papelera)"))
                else:
                    cont["subidos"] += 1
                    self.registrar_log(pair.id, pair.drive_id, rel_path, "subido", _("Archivo subido a Drive"))

        # Archivos que desaparecieron del PC (solo al completar recorrido sin cancelar).
        if not _cancel():
            for rel_obsoleto, prev_info in estado_previo.items():
                if rel_obsoleto in vistos:
                    continue
                rid = prev_info.get("remote_item_id")
                if pair.mirror_deletes and rid:
                    it_rem = self.repo.obtener_item(rid)
                    if it_rem and it_rem.estado == ESTADO_NORMAL:
                        if self.repo.a_papelera(rid):
                            cont["borrados_nube"] += 1
                            self.registrar_log(pair.id, pair.drive_id, rel_obsoleto, "papelera",
                                               _("Eliminado localmente; movido a la Papelera de Drive"))
                self._borrar_estado_archivo(pair.id, rel_obsoleto)

        if (cont["subidos"] or cont["actualizados"] or cont["carpetas_creadas"] or cont["borrados_nube"]):
            try:
                self.svc.exportar_indice(pair.account_id, drive_id=pair.drive_id)
            except Exception as e:
                log.debug("Drive sync: no se pudo exportar índice tras sincronizar: %s", e)
            try:
                self.svc._notificar_ui()
            except Exception:
                pass
        drv_debug.registrar_debug(
            "SYNC FIN",
            f"par=\"{pair.nombre}\" | subidos={cont['subidos']} | actualizados={cont['actualizados']} | "
            f"sin_cambios={cont['sin_cambios']} | vacíos={cont['omitidos_vacios']} | "
            f"papelera={cont['borrados_nube']} | errores={cont['errores']} | "
            f"duración={drv_debug.formatear_duracion(_t.perf_counter() - t_sync_ini)}",
        )
        return cont

    # ------------------------------------------------------------------ planificador y vigilante en tiempo real
    def iniciar_planificador(self):
        with self._lock:
            self._scheduler_active = True
            if self._scheduler_thread and self._scheduler_thread.is_alive():
                pass
            else:
                self._stop_event.clear()
                t = threading.Thread(target=self._bucle_planificador, name="tgdrive-sync", daemon=True)
                self._scheduler_thread = t
                t.start()
        self._reconciliar_vigilantes()

    def detener_planificador(self):
        with self._lock:
            self._scheduler_active = False
        self._stop_event.set()
        self._detener_todos_vigilantes()
        t = self._scheduler_thread
        if t and t.is_alive():
            try:
                t.join(timeout=2.0)
            except Exception:
                pass

    def _reconciliar_vigilantes(self):
        """Asegura un vigilante activo por cada par habilitado con `watch_changes=True`."""
        try:
            pares = self.listar_pares()
        except Exception:
            return
        deseados = {
            p.id: p for p in pares
            if p.enabled and p.watch_changes and os.path.isdir(p.local_dir)
        }
        with self._lock:
            activos = dict(self._watchers)
        for pid, vig in activos.items():
            par = deseados.get(pid)
            if par is None or vig.local_dir != par.local_dir or not vig.is_alive():
                self._detener_vigilante(pid)
        for pid, par in deseados.items():
            with self._lock:
                ya = self._watchers.get(pid)
            if ya is None or not ya.is_alive():
                vig = _VigilarCarpetaThread(self, par.id, par.local_dir)
                with self._lock:
                    self._watchers[pid] = vig
                vig.start()

    def _detener_vigilante(self, pair_id: str):
        with self._lock:
            vig = self._watchers.pop(pair_id, None)
        if vig is not None:
            vig.stop()

    def _detener_todos_vigilantes(self):
        with self._lock:
            lista = list(self._watchers.values())
            self._watchers.clear()
        for vig in lista:
            vig.stop()

    def _disparar_sync_vigilante(self, pair_id: str):
        par = self.obtener_par(pair_id)
        if not par or not par.enabled:
            return
        fila = db.query_one("SELECT active FROM accounts WHERE id = ?", (par.account_id,))
        if not fila or not fila[0]:
            return
        try:
            res = self.sincronizar_par(pair_id, cancelado=self._stop_event.is_set)
            if res and (res.get("subidos") or res.get("actualizados") or res.get("borrados_nube")):
                log.info("Drive sync (tiempo real) %s: %s", par.nombre, res)
        except Exception as e:
            log.debug("Drive sync (tiempo real) falló para %s: %s", par.nombre, e)

    def _bucle_planificador(self):
        while not self._stop_event.wait(30.0):
            try:
                self._reconciliar_vigilantes()
                self._ejecutar_pendientes_programadas()
            except Exception as e:
                log.debug("Drive sync planificador: %s", e)

    def _ejecutar_pendientes_programadas(self):
        ahora_dt = datetime.now()
        for pair in self.listar_pares():
            if self._stop_event.is_set():
                return
            if not pair.enabled or pair.interval_min <= 0:
                continue
            if not os.path.isdir(pair.local_dir):
                continue
            toca = False
            if not pair.last_sync_at:
                toca = True
            else:
                try:
                    prev_dt = datetime.fromisoformat(pair.last_sync_at)
                    toca = (ahora_dt - prev_dt).total_seconds() >= (pair.interval_min * 60)
                except Exception:
                    toca = True
            if not toca:
                continue
            # Verificar que la cuenta esté activa en Telegram antes de intentar subir.
            fila = db.query_one("SELECT active FROM accounts WHERE id = ?", (pair.account_id,))
            if not fila or not fila[0]:
                continue
            try:
                self.sincronizar_par(pair.id, cancelado=self._stop_event.is_set)
            except Exception as e:
                log.debug("Drive sync automático falló para %s: %s", pair.nombre, e)


class _VigilarCarpetaThread(threading.Thread):
    """Vigilante en tiempo real de una carpeta del PC (`ReadDirectoryChangesW` en Windows)."""

    _DEBOUNCE_MS = 2000

    def __init__(self, sync_svc: TgDriveSyncService, pair_id: str, local_dir: str):
        super().__init__(name=f"tgdrive-watch-{pair_id[:8]}", daemon=True)
        self.sync_svc = sync_svc
        self.pair_id = pair_id
        self.local_dir = local_dir
        self._stop_flag = threading.Event()
        self._stop_evt_win = None

    def stop(self):
        self._stop_flag.set()
        if sys.platform == "win32" and self._stop_evt_win:
            try:
                import ctypes
                from ctypes import wintypes
                k32 = ctypes.windll.kernel32
                k32.SetEvent.argtypes = [wintypes.HANDLE]
                k32.SetEvent.restype = wintypes.BOOL
                k32.SetEvent(self._stop_evt_win)
            except Exception:
                pass
        if self.is_alive() and threading.current_thread() is not self:
            try:
                self.join(timeout=2.0)
            except Exception:
                pass

    def run(self):
        if sys.platform == "win32":
            self._run_windows()
        else:
            self._run_polling()

    def _run_windows(self):
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.windll.kernel32
        INVALID_HANDLE = ctypes.c_void_p(-1).value
        WAIT_OBJECT_0 = 0x00000000
        WAIT_TIMEOUT = 0x00000102
        INFINITE = 0xFFFFFFFF

        class OVERLAPPED(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.c_void_p),
                ("InternalHigh", ctypes.c_void_p),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        k32.CreateEventW.restype = wintypes.HANDLE
        k32.ResetEvent.argtypes = [wintypes.HANDLE]
        k32.ResetEvent.restype = wintypes.BOOL
        k32.ReadDirectoryChangesW.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL,
            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED), ctypes.c_void_p,
        ]
        k32.ReadDirectoryChangesW.restype = wintypes.BOOL
        k32.GetOverlappedResult.argtypes = [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED),
                                            ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]
        k32.GetOverlappedResult.restype = wintypes.BOOL
        k32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k32.CancelIoEx.restype = wintypes.BOOL
        k32.WaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
                                              wintypes.BOOL, wintypes.DWORD]
        k32.WaitForMultipleObjects.restype = wintypes.DWORD
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        h_dir = k32.CreateFileW(
            self.local_dir,
            0x0001,       # FILE_LIST_DIRECTORY
            0x07,         # SHARE READ|WRITE|DELETE
            None,
            3,            # OPEN_EXISTING
            0x42000000,   # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED
            None,
        )
        if not h_dir or h_dir == INVALID_HANDLE:
            self._run_polling()
            return

        io_evt = k32.CreateEventW(None, True, False, None)
        stop_evt = k32.CreateEventW(None, True, False, None)
        self._stop_evt_win = stop_evt
        if self._stop_flag.is_set() and stop_evt:
            k32.SetEvent(stop_evt)

        buf = ctypes.create_string_buffer(32768)
        bytes_ret = wintypes.DWORD(0)
        ov = OVERLAPPED()
        ov.hEvent = io_evt
        handles = (wintypes.HANDLE * 2)(stop_evt, io_evt)
        NOTIFY_FLAGS = 0x01 | 0x02 | 0x08 | 0x10  # FILE_NAME | DIR_NAME | SIZE | LAST_WRITE

        try:
            pendiente = False
            while not self._stop_flag.is_set():
                k32.ResetEvent(io_evt)
                ok = k32.ReadDirectoryChangesW(
                    h_dir, buf, len(buf), True, NOTIFY_FLAGS,
                    ctypes.byref(bytes_ret), ctypes.byref(ov), None,
                )
                if not ok:
                    break
                timeout_ms = self._DEBOUNCE_MS if pendiente else INFINITE
                rc = k32.WaitForMultipleObjects(2, handles, False, timeout_ms)
                if rc == WAIT_OBJECT_0 or self._stop_flag.is_set():
                    break
                if rc == WAIT_OBJECT_0 + 1:
                    transferred = wintypes.DWORD(0)
                    k32.GetOverlappedResult(h_dir, ctypes.byref(ov), ctypes.byref(transferred), False)
                    pendiente = True
                elif rc == WAIT_TIMEOUT and pendiente:
                    k32.CancelIoEx(h_dir, ctypes.byref(ov))
                    pendiente = False
                    self.sync_svc._disparar_sync_vigilante(self.pair_id)
        except Exception as e:
            log.debug("Drive vigilante (%s) detenido: %s", self.local_dir, e)
        finally:
            try:
                k32.CancelIoEx(h_dir, None)
            except Exception:
                pass
            for h in (io_evt, stop_evt, h_dir):
                if h and h != INVALID_HANDLE:
                    try:
                        k32.CloseHandle(h)
                    except Exception:
                        pass
            self._stop_evt_win = None

    def _run_polling(self):
        snap = self._snapshot()
        while not self._stop_flag.wait(5.0):
            nuevo = self._snapshot()
            if nuevo != snap:
                snap = nuevo
                self.sync_svc._disparar_sync_vigilante(self.pair_id)

    def _snapshot(self):
        res = {}
        try:
            for d, _sd, fs in os.walk(self.local_dir):
                for f in fs:
                    p = os.path.join(d, f)
                    try:
                        st = os.stat(p)
                        res[p] = (st.st_size, st.st_mtime_ns)
                    except OSError:
                        pass
        except OSError:
            pass
        return res


tgdrive_sync = TgDriveSyncService()
