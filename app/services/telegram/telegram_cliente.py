# -*- coding: utf-8 -*-
"""Cliente, handlers, carga de chats, historial y mensajes.

Mixin de TelegramService (parte de la refactorización modular).
"""
from app.services.telegram.telegram_common import (
    Optional, datetime, db, event_bus, log, tg_enums)
import time


class _ClienteMixin:
    async def _cliente(self, account_id: int):
        """
        Versión ASÍNCRONA: devuelve (o crea+arranca) el Client. DEBE usarse dentro
        de las corrutinas (con await), porque ya se ejecuta en el bucle de eventos.
        Llamar aquí a self._run() provocaría un interbloqueo del bucle.
        """
        cli = self._clients.get(account_id)
        if cli is not None:
            return cli
        # Serializar la creación por cuenta: si dos corrutinas llegan a la vez, solo una crea y
        # arranca el cliente (la otra espera y reutiliza el ya creado). Evita clientes duplicados
        # con handlers en tiempo real repetidos. _aio_locks solo se toca en el bucle de Telegram.
        import asyncio as _asyncio
        lock = self._aio_locks.get(account_id)
        if lock is None:
            lock = _asyncio.Lock()
            self._aio_locks[account_id] = lock
        async with lock:
            cli = self._clients.get(account_id)
            if cli is not None:
                return cli
            client = self._nuevo_cliente(account_id)
            await client.start()
            self._registrar_handlers(client, account_id)
            with self._lock:
                self._clients[account_id] = client

            return client

    def obtener_cliente(self, account_id: int):
        """
        Versión SÍNCRONA para llamar desde un hilo worker (no desde el bucle).
        Internamente programa la creación del cliente en el bucle de Telegram.
        """
        with self._lock:
            if account_id in self._clients:
                return self._clients[account_id]
        return self._run(self._cliente(account_id))

    def _registrar_handlers(self, client, account_id: int):
        """Registra manejadores en tiempo real: mensajes nuevos, editados y borrados,
        estado en línea y 'escribiendo…'."""
        from pyrogram.handlers import (
            MessageHandler, EditedMessageHandler, DeletedMessagesHandler,
            UserStatusHandler, RawUpdateHandler, ChatMemberUpdatedHandler)

        async def _on_message(_, message):
            try:
                self._guardar_mensaje(account_id, message)
                # TG-006: además del mensaje, ACTUALIZAR la lista de chats (vista previa, fecha y no
                # leídos) y crear el chat si es desconocido; antes un mensaje nuevo no movía el diálogo.
                self._actualizar_chat_por_mensaje(account_id, message)
                chat_id_msg = getattr(getattr(message, "chat", None), "id", None)
                # El sonido solo para mensajes ENTRANTES de chats NO silenciados.
                if not getattr(message, "outgoing", False):
                    chat_silenciado = False
                    if chat_id_msg is not None:
                        try:
                            fila_m = db.query_one(
                                "SELECT COALESCE(muted, 0) FROM telegram_chats WHERE id = ?",
                                (f"{account_id}:{chat_id_msg}",))
                            chat_silenciado = bool(fila_m and fila_m[0])
                        except Exception:
                            chat_silenciado = False
                    if not chat_silenciado:
                        event_bus.emit("sound_trigger", "telegram_new_message")
                event_bus.emit("telegram_new_message", account_id, chat_id_msg)
            except Exception as e:
                log.debug(f"Error al procesar mensaje entrante de Telegram: {e}")

        async def _on_edited(_, message):
            try:
                self._guardar_mensaje(account_id, message)
                event_bus.emit("telegram_message_edited", account_id, getattr(message.chat, "id", None), message.id)
            except Exception as e:
                log.debug(f"Error al procesar mensaje editado de Telegram: {e}")

        async def _on_deleted(_, messages):
            try:
                por_chat = {}
                for m in messages:
                    cid = getattr(getattr(m, "chat", None), "id", None)
                    self._borrar_mensaje_cache(account_id, cid, m.id)
                    por_chat.setdefault(cid, []).append(m.id)
                for cid, ids in por_chat.items():
                    event_bus.emit("telegram_messages_deleted", account_id, cid, ids)
            except Exception as e:
                log.debug(f"Error al procesar mensajes borrados de Telegram: {e}")

        async def _on_user_status(_, user):
            try:
                estado = self._descripcion_estado(user)
                if estado:
                    event_bus.emit("telegram_user_status", account_id, user.id, estado)
            except Exception as e:
                log.debug(f"Error al procesar estado de usuario: {e}")

        async def _on_raw(_, update, users, chats):
            # Detectar acción "escribiendo…" / "grabando audio…" (UpdateUserTyping)
            try:
                tipo = update.__class__.__name__
                if tipo in ("UpdateUserTyping", "UpdateChatUserTyping", "UpdateChannelUserTyping"):
                    # TG-016: convertir el peer RAW al chat_id de Pyrogram para que coincida con la
                    # conversación abierta. En grupos básicos es -chat_id y en canales/supergrupos es
                    # -100…; usar el id crudo hacía que el "escribiendo…" no llegara a la vista.
                    from pyrogram import utils as _pyutils
                    if tipo == "UpdateChannelUserTyping":
                        chat_id = _pyutils.get_channel_id(getattr(update, "channel_id", 0))
                    elif tipo == "UpdateChatUserTyping":
                        chat_id = -abs(int(getattr(update, "chat_id", 0) or 0))
                    else:
                        chat_id = getattr(update, "user_id", None)
                    act = getattr(update, "action", None)
                    descripcion = self._descripcion_accion(act)
                    event_bus.emit("telegram_typing", account_id, chat_id, descripcion)
                elif tipo == "UpdateNotifySettings":
                    peer_obj = getattr(update, "peer", None)
                    ns = getattr(update, "notify_settings", None)
                    if peer_obj is not None:
                        p_name = peer_obj.__class__.__name__
                        if p_name == "NotifyPeer" and getattr(peer_obj, "peer", None) is not None:
                            from pyrogram import utils as _pyutils
                            chat_id = _pyutils.get_peer_id(peer_obj.peer)
                            estado = self._evaluar_peer_notify(ns)
                            if estado is None:
                                defaults = await self._obtener_defaults_notificaciones(client)
                                fila_t = db.query_one(
                                    "SELECT chat_type FROM telegram_chats WHERE id = ?",
                                    (f"{account_id}:{chat_id}",))
                                ctype = fila_t[0] if fila_t else "private"
                                estado = bool(defaults.get(ctype, False))
                            db.execute(
                                "UPDATE telegram_chats SET muted = ? WHERE id = ?",
                                (1 if estado else 0, f"{account_id}:{chat_id}"))
                            event_bus.emit("telegram_chat_updated", account_id, chat_id)
                        elif p_name in ("NotifyUsers", "NotifyChats", "NotifyBroadcasts"):
                            import threading
                            def _resync_mute():
                                try:
                                    self.cargar_chats(account_id)
                                    event_bus.emit("telegram_chat_updated", account_id, None)
                                except Exception as ex:
                                    log.debug(f"No se pudo resincronizar mute global: {ex}")
                            threading.Thread(target=_resync_mute, daemon=True).start()
                elif tipo in ("UpdateReadHistoryInbox", "UpdateReadChannelInbox"):
                    from pyrogram import utils as _pyutils
                    if tipo == "UpdateReadChannelInbox":
                        chat_id = _pyutils.get_channel_id(getattr(update, "channel_id", 0))
                    else:
                        peer = getattr(update, "peer", None)
                        chat_id = _pyutils.get_peer_id(peer) if peer is not None else None
                    if chat_id is not None:
                        unread = max(0, int(getattr(update, "still_unread_count", 0) or 0))
                        max_id = int(getattr(update, "max_id", 0) or 0)
                        _es_f = False
                        try:
                            _rf = db.query_one(
                                "SELECT COALESCE(is_forum, 0) FROM telegram_chats WHERE id = ?",
                                (f"{account_id}:{chat_id}",),
                            )
                            _es_f = bool(_rf and _rf[0])
                        except Exception:
                            pass
                        if _es_f and unread > 0:
                            # En foros el conteo real viene de la suma por tema, no del puntero inbox global.
                            db.execute(
                                "UPDATE telegram_chats SET "
                                "last_read_message_id = CASE WHEN ? > COALESCE(last_read_message_id, 0) THEN ? ELSE last_read_message_id END "
                                "WHERE id = ?",
                                (max_id, max_id, f"{account_id}:{chat_id}"))
                        else:
                            db.execute(
                                "UPDATE telegram_chats SET unread_count = ?, "
                                "last_read_message_id = CASE WHEN ? > COALESCE(last_read_message_id, 0) THEN ? ELSE last_read_message_id END "
                                "WHERE id = ?",
                                (unread, max_id, max_id, f"{account_id}:{chat_id}"))
                        event_bus.emit("telegram_chat_updated", account_id, chat_id)
            except Exception as e:
                log.debug(f"Error al procesar acción de chat: {e}")

        async def _on_chat_member(_, update):
            try:
                chat_id = getattr(getattr(update, "chat", None), "id", None)
                nuevo = getattr(update, "new_chat_member", None)
                if chat_id is None or nuevo is None or getattr(nuevo, "user", None) is None:
                    return
                rol = str(getattr(getattr(nuevo, "status", None), "value", getattr(nuevo, "status", "")) or "").lower()
                if rol not in ("member", "restricted"):
                    return
                u = nuevo.user
                if getattr(u, "is_self", False):
                    return
                nombre = " ".join(filter(None, [getattr(u, "first_name", None), getattr(u, "last_name", None)])).strip()
                usr = getattr(u, "username", "") or ""
                inv_obj = getattr(update, "invite_link", None)
                enlace = getattr(inv_obj, "invite_link", "") or ""

                def _auto_promover():
                    try:
                        from app.services.tgdrive.tgdrive_service import tgdrive_service
                        tgdrive_service.manejar_miembro_unido(
                            account_id, int(chat_id), int(u.id),
                            username=usr, nombre=nombre, invite_link=enlace, tg_svc=self,
                        )
                    except Exception as ex_p:
                        log.debug(f"Error en auto-promoción de nube compartida: {ex_p}")

                import threading
                threading.Thread(target=_auto_promover, daemon=True).start()
            except Exception as e:
                log.debug(f"Error al procesar cambio de miembro en Telegram: {e}")

        client.add_handler(MessageHandler(_on_message))
        client.add_handler(EditedMessageHandler(_on_edited))
        client.add_handler(DeletedMessagesHandler(_on_deleted))
        client.add_handler(UserStatusHandler(_on_user_status))
        client.add_handler(RawUpdateHandler(_on_raw))
        client.add_handler(ChatMemberUpdatedHandler(_on_chat_member))

    def _borrar_mensaje_cache(self, account_id: int, chat_id, message_id: int):
        """Quita un mensaje de la caché al recibir un borrado en tiempo real. En chats
        privados/grupos el chat puede venir vacío (el id de mensaje es único por cuenta);
        en canales/supergrupos sí llega el chat y se acota el borrado a ese chat."""
        try:
            if chat_id is not None:
                db.execute(
                    "DELETE FROM telegram_messages WHERE account_id = ? AND chat_id = ? AND message_id = ?",
                    (account_id, chat_id, message_id))
            else:
                db.execute(
                    "DELETE FROM telegram_messages WHERE account_id = ? AND message_id = ?",
                    (account_id, message_id))
        except Exception as e:
            log.debug(f"No se pudo borrar mensaje {message_id} de la caché: {e}")

    @staticmethod
    def _descripcion_accion(accion) -> str:
        """Traduce una acción de chat (typing) a texto."""
        nombre = accion.__class__.__name__ if accion is not None else ""
        mapa = {
            "SendMessageTypingAction": _("escribiendo"),
            "SendMessageRecordAudioAction": _("grabando un audio"),
            "SendMessageRecordRoundAction": _("grabando un videomensaje"),
            "SendMessageUploadAudioAction": _("enviando un audio"),
            "SendMessageUploadPhotoAction": _("enviando una foto"),
            "SendMessageUploadVideoAction": _("enviando un vídeo"),
            "SendMessageUploadDocumentAction": _("enviando un archivo"),
            "SendMessageGeoLocationAction": _("compartiendo ubicación"),
            "SendMessageChooseStickerAction": _("eligiendo un sticker"),
        }
        return mapa.get(nombre, _("escribiendo"))

    def podar_mensajes_antiguos(self, account_id: int, max_por_chat: int = 0):
        """Mantenimiento (Fase 6): recorta la caché de mensajes a los 'max_por_chat'
        más recientes por chat, para que telegram_messages no crezca sin fin. Con 0
        (por defecto) NO se poda nada (se mantienen todos). Los mensajes borrados se
        vuelven a pedir al servidor si abres una conversación antigua; no se borra
        ningún archivo descargado."""
        if not max_por_chat or max_por_chat <= 0:
            return
        try:
            db.execute("""
                DELETE FROM telegram_messages WHERE id IN (
                    SELECT id FROM (
                        SELECT id, ROW_NUMBER() OVER (
                            PARTITION BY chat_id ORDER BY date DESC) AS rn
                        FROM telegram_messages WHERE account_id = ?
                    ) WHERE rn > ?
                )
            """, (account_id, max_por_chat))
        except Exception as e:
            log.debug(f"No se pudo podar la caché de mensajes de Telegram (cuenta {account_id}): {e}")

    # --- CHATS / DIÁLOGOS ---
    def cargar_chats(self, account_id: int, limit: int = 0) -> int:
        """Descarga la lista de chats (activos y archivados) y los cachea. Devuelve el total."""
        async def _coro():
            client = await self._cliente(account_id)
            notif_defaults = await self._obtener_defaults_notificaciones(client)
            chats = []
            vistas = set()
            for es_archivo in (False, True):
                try:
                    async for dialog in client.get_dialogs(limit=limit, from_archive=es_archivo):
                        cid = getattr(getattr(dialog, "chat", None), "id", None)
                        if cid is not None and cid in vistas:
                            continue
                        if cid is not None:
                            vistas.add(cid)
                        chats.append((dialog, 1 if es_archivo else 0))
                except Exception as e:
                    log.debug(f"Error al cargar diálogos (from_archive={es_archivo}): {e}")
            return chats, notif_defaults

        dialogs, notif_defaults = self._run(_coro(), timeout=90)
        ahora_ts = int(time.time())
        ids_vivos = set()
        # Tombstones: chats que el usuario borró o de los que salió. El servidor a veces sigue
        # devolviendo su diálogo (típico de canales/supergrupos), lo que hacía que "reaparecieran" al
        # actualizar. No se reinsertan mientras no llegue un mensaje MÁS NUEVO que el borrado (señal de
        # que el usuario volvió a entrar), en cuyo caso se limpia el tombstone y el chat vuelve.
        try:
            tombstones = {row[0]: (row[1] or "") for row in db.query(
                "SELECT chat_id, deleted_at FROM telegram_deleted_chats WHERE account_id = ?", (account_id,))}
        except Exception:
            tombstones = {}
        # Snapshot previo para detectar foros con actividad/no leídos y sincronizar su suma real de temas.
        prev_forums = {}
        try:
            for r_pf in db.query(
                "SELECT chat_id, COALESCE(unread_count, 0), COALESCE(last_message_date, '') "
                "FROM telegram_chats WHERE account_id = ? AND COALESCE(is_forum, 0) = 1",
                (account_id,),
            ):
                prev_forums[r_pf[0]] = (int(r_pf[1] or 0), r_pf[2] or "")
        except Exception:
            pass
        foros_a_sinc = []

        # Toda la lista de chats en UNA transacción (un commit en vez de uno por chat). Con el
        # auto-join por hilo, los db.execute de _guardar_chat se unen solos a esta transacción.
        forum_enum = getattr(tg_enums.ChatType, "FORUM", None)
        with db.transaccion():
            for dialog, arch_flag in dialogs:
                chat_obj = getattr(dialog, "chat", None)
                cid = getattr(chat_obj, "id", None)
                if cid is None:
                    continue
                last_date = ""
                try:
                    if dialog.top_message and dialog.top_message.date:
                        last_date = self._fecha_iso(dialog.top_message.date)
                except Exception:
                    last_date = ""
                if cid in tombstones:
                    if last_date and last_date > tombstones[cid]:
                        # Reactivado (mensaje nuevo tras el borrado): quitar el tombstone y guardar.
                        db.execute("DELETE FROM telegram_deleted_chats WHERE id = ?",
                                   (f"{account_id}:{cid}",))
                    else:
                        # Sigue borrado: NO reinsertar (así no reaparece al actualizar).
                        continue
                self._guardar_chat(account_id, dialog, archivado=arch_flag,
                                   notif_defaults=notif_defaults, ahora_ts=ahora_ts)
                ids_vivos.add(cid)
                es_foro = bool(
                    getattr(chat_obj, "is_forum", False)
                    or (forum_enum is not None and getattr(chat_obj, "type", None) == forum_enum)
                )
                if es_foro:
                    srv_unr = int(getattr(dialog, "unread_messages_count", 0) or 0)
                    prev_unr, prev_dt = prev_forums.get(cid, (0, ""))
                    if srv_unr > 0 or prev_unr > 0 or (last_date and last_date != prev_dt) or cid not in prev_forums:
                        if cid not in foros_a_sinc:
                            foros_a_sinc.append(cid)
        # PODA: quitar de la caché los chats que ya NO están en tu lista de diálogos (los que has
        # ABANDONADO o CERRADO/ELIMINADO siendo administrador, o que han desaparecido). Sin esto,
        # como guardar solo INSERTA/actualiza, esos chats seguían apareciendo. Solo se poda si la
        # descarga NO se truncó (devolvió menos que el límite => son TODOS tus chats); si se truncó,
        # no se poda para no borrar chats que sí existen más allá del límite.
        if ids_vivos and (limit == 0 or len(dialogs) < limit):
            try:
                marcadores = ",".join("?" * len(ids_vivos))
                db.execute(
                    f"DELETE FROM telegram_chats WHERE account_id = ? AND chat_id NOT IN ({marcadores})",
                    (account_id, *ids_vivos))
            except Exception as e:
                log.debug(f"No se pudo podar la caché de chats de Telegram: {e}")
        # Sincronizar los no leídos reales de cada foro como suma de sus temas (evita desfase entre get_dialogs y temas).
        for fid in foros_a_sinc[:12]:
            try:
                self.obtener_temas(account_id, fid)
            except Exception as e:
                log.debug(f"No se pudo sincronizar suma de temas del foro {fid}: {e}")
        # Actualizar también las carpetas (no crítico si falla)
        try:
            self._guardar_carpetas(account_id)
        except Exception as e:
            log.debug(f"No se pudieron actualizar las carpetas de Telegram: {e}")
        # Marcar quién está bloqueado, para que el menú alterne Bloquear/Desbloquear (no crítico).
        try:
            self.refrescar_bloqueados(account_id)
        except Exception as e:
            log.debug(f"No se pudo refrescar la lista de bloqueados de Telegram: {e}")
        return len(dialogs)

    def _guardar_carpetas(self, account_id: int):
        """Descarga las carpetas y resuelve sus chat_ids (incluidos, fijados y filtros por tipo)."""
        import json

        async def _coro():
            client = await self._cliente(account_id)
            carpetas = []
            for f in await client.get_folders():
                inc = [c.id for c in (getattr(f, "included_chats", None) or []) if getattr(c, "id", None) is not None]
                pin = [c.id for c in (getattr(f, "pinned_chats", None) or []) if getattr(c, "id", None) is not None]
                exc = {c.id for c in (getattr(f, "excluded_chats", None) or []) if getattr(c, "id", None) is not None}
                carpetas.append({
                    "id": getattr(f, "id", 0),
                    "title": getattr(f, "name", "") or getattr(f, "title", "") or "",
                    "emoticon": getattr(f, "icon", "") or "",
                    "inc": inc,
                    "pin": pin,
                    "exc": exc,
                    "include_contacts": bool(getattr(f, "include_contacts", False)),
                    "include_non_contacts": bool(getattr(f, "include_non_contacts", False)),
                    "include_bots": bool(getattr(f, "include_bots", False)),
                    "include_groups": bool(getattr(f, "include_groups", False)),
                    "include_channels": bool(getattr(f, "include_channels", False)),
                    "exclude_muted": bool(getattr(f, "exclude_muted", False)),
                    "exclude_read": bool(getattr(f, "exclude_read", False)),
                })
            return carpetas

        carpetas = self._run(_coro(), timeout=60)
        # Datos cacheados para resolver filtros automáticos (contactos, grupos, canales, bots, no leídos...)
        chats_cache = db.query(
            "SELECT chat_id, chat_type, COALESCE(muted,0), COALESCE(unread_count,0) FROM telegram_chats WHERE account_id = ?",
            (account_id,)
        )
        contactos_ids = {
            r[0] for r in db.query("SELECT user_id FROM telegram_contacts WHERE account_id = ?", (account_id,))
        }

        db.execute("DELETE FROM telegram_folders WHERE account_id = ?", (account_id,))
        for c in carpetas:
            chat_ids = list(dict.fromkeys(c["pin"] + c["inc"]))
            exc = c["exc"]
            tiene_filtro = any((
                c["include_contacts"], c["include_non_contacts"],
                c["include_bots"], c["include_groups"], c["include_channels"]
            ))
            if tiene_filtro:
                explicitos = set(chat_ids)
                for cid, ctype, muted, unread in chats_cache:
                    if cid in explicitos or cid in exc:
                        continue
                    coincide = (
                        (ctype == "bot" and c["include_bots"]) or
                        (ctype in ("group", "supergroup") and c["include_groups"]) or
                        (ctype == "channel" and c["include_channels"]) or
                        (ctype == "private" and (
                            (cid in contactos_ids and c["include_contacts"]) or
                            (cid not in contactos_ids and c["include_non_contacts"])
                        ))
                    )
                    if not coincide:
                        continue
                    if c["exclude_muted"] and muted:
                        continue
                    if c["exclude_read"] and (unread or 0) <= 0:
                        continue
                    chat_ids.append(cid)
            elif exc:
                chat_ids = [cid for cid in chat_ids if cid not in exc]

            db.execute(
                "INSERT INTO telegram_folders (id, account_id, folder_id, title, emoticon, chat_ids_json) VALUES (?, ?, ?, ?, ?, ?)",
                (f"{account_id}:{c['id']}", account_id, c["id"], c["title"], c["emoticon"], json.dumps(chat_ids))
            )

    @staticmethod
    def _chat_verificado(chat) -> bool:
        """Indica si el chat está verificado, usando la API nueva sin avisos."""
        vs = getattr(chat, "verification_status", None)
        if vs is not None:
            return bool(getattr(vs, "is_verified", False))
        try:
            return bool(chat.is_verified)
        except Exception:
            return False

    def _tipo_chat(self, chat) -> str:
        try:
            t = chat.type
            mapa = {
                tg_enums.ChatType.PRIVATE: "private",
                tg_enums.ChatType.BOT: "bot",
                tg_enums.ChatType.GROUP: "group",
                tg_enums.ChatType.SUPERGROUP: "supergroup",
                tg_enums.ChatType.CHANNEL: "channel",
            }
            forum_enum = getattr(tg_enums.ChatType, "FORUM", None)
            if forum_enum is not None:
                mapa[forum_enum] = "supergroup"
            if t in mapa:
                return mapa[t]
            if getattr(chat, "is_forum", False):
                return "supergroup"
            return "private"
        except Exception:
            return "supergroup" if getattr(chat, "is_forum", False) else "private"

    @staticmethod
    def _evaluar_peer_notify(notify_settings, ahora_ts: Optional[int] = None) -> Optional[bool]:
        """Interpreta `PeerNotifySettings` de Telegram. Devuelve True/False si este peer tiene
        regla explícita (mute_until o silent) o None si hereda la configuración global."""
        if notify_settings is None:
            return None
        if ahora_ts is None:
            ahora_ts = int(time.time())
        mute_until = getattr(notify_settings, "mute_until", None)
        if mute_until is not None:
            try:
                return int(mute_until) > int(ahora_ts)
            except Exception:
                pass
        silent = getattr(notify_settings, "silent", None)
        if silent is not None:
            return bool(silent)
        return None

    async def _obtener_defaults_notificaciones(self, client) -> dict:
        """Lee los valores globales de notificaciones (privados, grupos, canales) del servidor."""
        defaults = {}
        try:
            from pyrogram import raw
            ahora_ts = int(time.time())
            specs = (
                (("private", "bot"), raw.types.InputNotifyUsers()),
                (("group", "supergroup"), raw.types.InputNotifyChats()),
                (("channel",), raw.types.InputNotifyBroadcasts()),
            )
            for ctypes_keys, peer_in in specs:
                try:
                    ns = await client.invoke(raw.functions.account.GetNotifySettings(peer=peer_in))
                    est = self._evaluar_peer_notify(ns, ahora_ts=ahora_ts)
                    if est is not None:
                        for k in ctypes_keys:
                            defaults[k] = est
                except Exception:
                    pass
        except Exception:
            pass
        return defaults

    def _esta_silenciado_dialog(self, dialog, notif_defaults=None, ahora_ts: Optional[int] = None) -> bool:
        """Determina si un diálogo está silenciado leyendo `dialog.raw.notify_settings` y
        heredando los ajustes globales si no tiene excepción propia."""
        ns = getattr(getattr(dialog, "raw", None), "notify_settings", None)
        estado = self._evaluar_peer_notify(ns, ahora_ts=ahora_ts)
        if estado is not None:
            return estado
        if notif_defaults:
            chat = getattr(dialog, "chat", None)
            if chat is not None:
                ctype = self._tipo_chat(chat)
                if ctype in notif_defaults:
                    return bool(notif_defaults[ctype])
        return bool(getattr(dialog, "is_muted", False))

    def _guardar_chat(self, account_id: int, dialog, archivado: Optional[int] = None,
                      notif_defaults=None, ahora_ts: Optional[int] = None):
        chat = dialog.chat
        chat_id = chat.id
        is_self = getattr(chat, "is_self", False)
        if not is_self:
            try:
                cli = self._clients.get(account_id)
                if cli and getattr(cli, "me", None) and cli.me.id == chat_id:
                    is_self = True
            except Exception:
                pass
        if is_self:
            title = _("Mensajes guardados")
        else:
            title = chat.title or " ".join(filter(None, [getattr(chat, "first_name", None), getattr(chat, "last_name", None)])) or (chat.username or str(chat_id))
        last_msg = ""
        last_date = ""
        last_media = ""
        if dialog.top_message:
            last_msg = self._extraer_texto_mensaje(dialog.top_message)
            if dialog.top_message.date:
                last_date = self._fecha_iso(dialog.top_message.date)
            media = getattr(dialog.top_message, "media", None)
            if media:
                last_media = getattr(media, "value", str(media))

        protegido = 1 if getattr(chat, "has_protected_content", False) else 0
        forum_enum = getattr(tg_enums.ChatType, "FORUM", None)
        es_foro = 1 if (
            getattr(chat, "is_forum", False)
            or (forum_enum is not None and getattr(chat, "type", None) == forum_enum)
        ) else 0
        es_archivado = archivado if archivado is not None else (1 if getattr(dialog, "folder_id", None) == 1 else 0)
        es_silenciado = 1 if self._esta_silenciado_dialog(dialog, notif_defaults=notif_defaults, ahora_ts=ahora_ts) else 0
        last_read_id = max(0, int(getattr(dialog, "last_read_inbox_message_id", 0) or 0))
        db.execute("""
            INSERT INTO telegram_chats (id, account_id, chat_id, title, chat_type, username, unread_count, last_message, last_message_date, pinned, muted, verified, last_media_type, protected, is_forum, archived, last_read_message_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title, chat_type=excluded.chat_type, username=excluded.username,
                unread_count=excluded.unread_count, last_message=excluded.last_message,
                last_message_date=excluded.last_message_date, pinned=excluded.pinned, muted=excluded.muted,
                last_media_type=excluded.last_media_type, protected=excluded.protected, is_forum=excluded.is_forum,
                archived=excluded.archived,
                last_read_message_id=CASE
                    WHEN excluded.last_read_message_id > 0 THEN excluded.last_read_message_id
                    ELSE telegram_chats.last_read_message_id
                END
        """, (
            f"{account_id}:{chat_id}", account_id, chat_id, title, self._tipo_chat(chat),
            getattr(chat, "username", None), dialog.unread_messages_count or 0,
            (last_msg or "").replace("\n", " ")[:200], last_date,
            1 if dialog.is_pinned else 0, es_silenciado,
            1 if self._chat_verificado(chat) else 0, last_media, protegido, es_foro, es_archivado,
            last_read_id
        ))

    # --- MENSAJES ---
    def cargar_historial(self, account_id: int, chat_id: int, limit: int = 50,
                         thread_id: Optional[int] = None) -> int:
        """Descarga los últimos mensajes de un chat (o de un tema de foro concreto si se indica
        `thread_id`) y los cachea en SQLite."""
        async def _coro():
            client = await self._cliente(account_id)
            mensajes = []
            desde_replies = False
            if thread_id:
                try:
                    async for msg in client.get_discussion_replies(chat_id, int(thread_id), limit=limit):
                        mensajes.append(msg)
                    if mensajes:
                        desde_replies = True
                except Exception as e:
                    log.debug(f"get_discussion_replies({chat_id}, {thread_id}) falló, respaldo historial: {e}")
            if not mensajes:
                async for msg in client.get_chat_history(chat_id, limit=limit):
                    mensajes.append(msg)
            return mensajes, desde_replies

        mensajes, desde_replies = self._run(_coro(), timeout=90)
        # Guardado por LOTES: con "sincronizar todo" un chat grande trae miles de
        # mensajes; una única transacción gigante retenía el lock de escritura (y el
        # WAL crecía de golpe). En lotes de 500 el resto de la app sigue fluida.
        for i in range(0, len(mensajes), 500):
            with db.transaccion():
                for msg in mensajes[i:i + 500]:
                    self._guardar_mensaje(
                        account_id, msg,
                        forced_thread_id=thread_id if (desde_replies and thread_id) else None,
                    )
        return len(mensajes)

    def cargar_mas_antiguos(self, account_id: int, chat_id: int, before_message_id: int,
                            limit: int = 100) -> int:
        """Trae al caché mensajes MÁS ANTIGUOS que 'before_message_id' (paginación hacia atrás con
        offset_id), para poder recuperar TODO el historial de un chat/grupo/canal por tandas.
        limit=0 = todo lo que quede hasta el principio. Devuelve cuántos se trajeron."""
        async def _coro():
            client = await self._cliente(account_id)
            mensajes = []
            async for msg in client.get_chat_history(chat_id, offset_id=int(before_message_id or 0),
                                                      limit=int(limit) or 0):
                mensajes.append(msg)
            return mensajes

        mensajes = self._run(_coro(), timeout=600)
        # Lotes de 500 (ver cargar_historial): no retener el lock de escritura minutos.
        for i in range(0, len(mensajes), 500):
            with db.transaccion():
                for msg in mensajes[i:i + 500]:
                    self._guardar_mensaje(account_id, msg)
        return len(mensajes)

    @staticmethod
    def _fecha_iso(valor) -> str:
        """
        Normaliza una fecha de Telegram a ISO.

        Kurigram convierte las marcas de tiempo con datetime.fromtimestamp(), que
        devuelve la hora LOCAL (naive). Por tanto NO hay que forzar UTC: se guarda
        tal cual (hora local naive) y formatear_tiempo_relativo la interpreta como
        local. Forzar UTC sumaba el desfase horario y mostraba "en el futuro".
        """
        if isinstance(valor, datetime):
            # Normalizar a hora local naive de forma robusta usando el epoch:
            # .timestamp() da el instante correcto sea naive-local o aware, y
            # fromtimestamp lo devuelve en hora local.
            try:
                return datetime.fromtimestamp(valor.timestamp()).isoformat()
            except (OverflowError, OSError, ValueError):
                if valor.tzinfo is not None:
                    valor = valor.astimezone().replace(tzinfo=None)
                return valor.isoformat()
        return str(valor or "")

    @staticmethod
    def _nombre_visible_obj(obj) -> str:
        """Nombre legible de un usuario o chat para componer textos de mensajes de servicio."""
        if obj is None:
            return ""
        tit = str(getattr(obj, "title", None) or "").strip()
        if tit:
            return tit
        nom = " ".join(p for p in (getattr(obj, "first_name", None), getattr(obj, "last_name", None)) if p).strip()
        if nom:
            return nom
        usr = str(getattr(obj, "username", None) or "").strip()
        if usr:
            return f"@{usr.lstrip('@')}"
        uid = getattr(obj, "id", None)
        return str(uid) if uid is not None else ""

    @staticmethod
    def _extraer_texto_mensaje(msg) -> str:
        """Extrae el texto legible de un mensaje de Telegram, incluyendo encuestas,
        listas de tareas y mensajes de servicio (p. ej. contacto que se unió a Telegram)."""
        if msg is None:
            return ""
        texto_msg = str(getattr(msg, "text", None) or getattr(msg, "caption", None) or "")
        if texto_msg:
            return texto_msg
        poll = getattr(msg, "poll", None)
        if poll is not None:
            preg = getattr(poll, "question", "") or ""
            txt_p = str(getattr(preg, "text", preg) or "").strip()
            if txt_p:
                return txt_p
        chk = getattr(msg, "checklist", None)
        if chk is not None:
            txt_c = str(getattr(chk, "title", "") or "").strip()
            if txt_c:
                return txt_c
        return _ClienteMixin._texto_servicio_mensaje(msg)

    @staticmethod
    def _texto_servicio_mensaje(msg) -> str:
        """Traduce a texto legible un mensaje de servicio de Telegram (cuando text/caption están vacíos)."""
        srv = getattr(msg, "service", None)
        if srv is None and getattr(msg, "contact_registered", None) is None:
            return ""
        srv_name = str(getattr(srv, "name", None) or getattr(srv, "value", None) or srv or "").upper()
        if srv_name == "CONTACT_REGISTERED" or getattr(msg, "contact_registered", None) is not None:
            nom = _ClienteMixin._nombre_visible_obj(getattr(msg, "from_user", None) or getattr(msg, "chat", None))
            return _("{0} se unió a Telegram.").format(nom) if nom else _("Se unió a Telegram.")
        if srv_name == "NEW_CHAT_MEMBERS":
            miembros = getattr(msg, "new_chat_members", None) or []
            noms = ", ".join(filter(None, (_ClienteMixin._nombre_visible_obj(u) for u in miembros)))
            if noms:
                return _("{0} se unió al chat.").format(noms) if len(miembros) == 1 else _("Se unieron al chat: {0}.").format(noms)
            return _("Se unió un nuevo miembro al chat.")
        if srv_name == "LEFT_CHAT_MEMBER":
            nom = _ClienteMixin._nombre_visible_obj(getattr(msg, "left_chat_member", None))
            return _("{0} salió del chat.").format(nom) if nom else _("Un miembro salió del chat.")
        if srv_name == "NEW_CHAT_TITLE":
            tit = str(getattr(msg, "new_chat_title", None) or "").strip()
            return _("Nombre del chat cambiado a «{0}».").format(tit) if tit else _("Se cambió el nombre del chat.")
        if srv_name == "PINNED_MESSAGE":
            pm = getattr(msg, "pinned_message", None)
            prev = str(getattr(pm, "text", None) or getattr(pm, "caption", None) or "").replace("\n", " ").strip() if pm else ""
            return _("Mensaje fijado: {0}").format(prev[:80]) if prev else _("Se fijó un mensaje.")
        if srv_name in ("VIDEO_CHAT_ENDED", "PHONE_CALL_ENDED"):
            obj = getattr(msg, "video_chat_ended", None) or getattr(msg, "phone_call_ended", None)
            dur = int(getattr(obj, "duration", 0) or 0)
            etq = _("Chat de vídeo finalizado") if srv_name == "VIDEO_CHAT_ENDED" else _("Llamada finalizada")
            if dur > 0:
                mins, segs = divmod(dur, 60)
                dur_txt = f"{mins}m {segs}s" if mins else f"{segs}s"
                return f"{etq} ({dur_txt})."
            return f"{etq}."
        if srv_name == "FORUM_TOPIC_CREATED":
            ft = getattr(msg, "forum_topic_created", None)
            tit = str(getattr(ft, "title", None) or "").strip()
            return _("Tema creado: «{0}».").format(tit) if tit else _("Se creó un tema.")
        if srv_name == "SET_MESSAGE_AUTO_DELETE_TIME":
            ttl = int(getattr(msg, "set_message_auto_delete_time", 0) or 0)
            return _("Autoeliminación de mensajes desactivada.") if ttl <= 0 else _("Autoeliminación de mensajes activada ({0} s).").format(ttl)
        estaticos = {
            "NEW_CHAT_PHOTO": _("Se cambió la foto del chat."),
            "DELETE_CHAT_PHOTO": _("Se eliminó la foto del chat."),
            "GROUP_CHAT_CREATED": _("Se creó el grupo."),
            "CHANNEL_CHAT_CREATED": _("Se creó el canal."),
            "SUPERGROUP_CHAT_CREATED": _("Se creó el supergrupo."),
            "VIDEO_CHAT_STARTED": _("Se inició un chat de vídeo."),
            "VIDEO_CHAT_SCHEDULED": _("Se programó un chat de vídeo."),
            "VIDEO_CHAT_MEMBERS_INVITED": _("Se invitó a miembros al chat de vídeo."),
            "PHONE_CALL_STARTED": _("Llamada iniciada."),
            "SCREENSHOT_TAKEN": _("Se hizo una captura de pantalla."),
            "HISTORY_CLEARED": _("Se borró el historial del chat."),
            "CHAT_BOOST": _("Se impulsó el chat."),
            "FORUM_TOPIC_CLOSED": _("Se cerró el tema."),
            "FORUM_TOPIC_REOPENED": _("Se reabrió el tema."),
            "FORUM_TOPIC_EDITED": _("Se editó el tema."),
            "GENERAL_FORUM_TOPIC_HIDDEN": _("Se ocultó el tema General."),
            "GENERAL_FORUM_TOPIC_UNHIDDEN": _("Se mostró el tema General."),
            "MIGRATE_TO_CHAT_ID": _("El grupo se convirtió en supergrupo."),
            "MIGRATE_FROM_CHAT_ID": _("Supergrupo migrado desde grupo."),
            "CONNECTED_WEBSITE": _("Sitio web conectado."),
            "WRITE_ACCESS_ALLOWED": _("Permiso de escritura concedido."),
            "CHAT_HAS_PROTECTED_CONTENT_TOGGLED": _("Se cambió la protección de contenido del chat."),
        }
        if srv_name in estaticos:
            return estaticos[srv_name]
        if srv_name and srv_name != "UNSUPPORTED":
            return _("Mensaje de servicio ({0}).").format(srv_name.lower().replace("_", " "))
        return _("Mensaje de servicio.")

    def _guardar_mensaje(self, account_id: int, msg, forced_thread_id=None):
        chat_id = getattr(msg.chat, "id", None)
        if chat_id is None:
            return
        sender_name = ""
        sender_username = ""
        sender_id = None
        if msg.from_user:
            sender_id = msg.from_user.id
            # Nombre MOSTRADO: nombre + apellido. Para los contactos que tengas guardados, Telegram
            # devuelve aquí el nombre con el que TÚ los renombraste. Así el lector dice "Pedro Pérez"
            # (o "Pedro el buyanguero") en vez de "@pedroperez24". El @usuario se guarda aparte para
            # quien prefiera mostrarlo con el campo {username} de la plantilla.
            nombre = " ".join(p for p in (msg.from_user.first_name, msg.from_user.last_name) if p).strip()
            if msg.from_user.username:
                sender_username = f"@{msg.from_user.username}"
            sender_name = nombre or sender_username or str(sender_id)
        elif msg.sender_chat:
            sender_id = msg.sender_chat.id
            sender_name = msg.sender_chat.title or ""
            if getattr(msg.sender_chat, "username", None):
                sender_username = f"@{msg.sender_chat.username}"

        media_type = ""
        duration = 0
        file_name = ""
        if msg.media:
            try:
                media_type = msg.media.value if hasattr(msg.media, "value") else str(msg.media)
            except Exception:
                media_type = "media"
            # Extraer duración (voz/audio/vídeo) y nombre de archivo (documento/audio)
            for attr in ("voice", "audio", "video", "video_note"):
                obj = getattr(msg, attr, None)
                if obj is not None:
                    duration = getattr(obj, "duration", 0) or 0
                    file_name = getattr(obj, "file_name", "") or ""
                    break
            if not file_name and getattr(msg, "document", None) is not None:
                file_name = getattr(msg.document, "file_name", "") or ""

        # Una LISTA DE TAREAS (checklist) no llega como media normal: marcarla como tal para que la
        # lista la etiquete bien y su menú ofrezca "Lista de tareas" (y no acciones de descarga).
        if getattr(msg, "checklist", None) is not None:
            media_type = "checklist"

        # Texto del mensaje (incluye encuestas, listas de tareas y mensajes de servicio).
        texto_msg = self._extraer_texto_mensaje(msg)

        # Reenvío: nombre del autor original (usuario, canal o remitente oculto). Vistas: solo en
        # publicaciones de canal. Sirven para los campos {reenviado} y {vistas} de la plantilla.
        forward_from = ""
        ff = getattr(msg, "forward_from", None)
        if ff is not None:
            forward_from = " ".join(p for p in (getattr(ff, "first_name", None),
                                                getattr(ff, "last_name", None)) if p).strip() \
                or (ff.username and f"@{ff.username}") or str(ff.id)
        elif getattr(msg, "forward_from_chat", None) is not None:
            forward_from = getattr(msg.forward_from_chat, "title", "") or ""
        elif getattr(msg, "forward_sender_name", None):
            forward_from = msg.forward_sender_name
        views = getattr(msg, "views", 0) or 0
        # Identificador de álbum: agrupa los mensajes que se enviaron juntos como un solo envío
        # con varios adjuntos (fotos/vídeos). Permite reconstruir todos los adjuntos de ese envío.
        media_group_id = getattr(msg, "media_group_id", None)
        # Teclado del mensaje (botones de bot): se serializa a JSON para mostrarlo sin volver a la red.
        reply_markup = self._serializar_reply_markup(msg)
        # Reacciones del mensaje: se guarda un texto ya legible ("👍 3 · ❤ 1") para mostrarlo en la
        # fila sin volver a la red. Cada Reaction tiene emoji y count (los premium, custom, salen ⭐).
        reactions = self._reacciones_texto(msg)
        # Tema (topic) del foro al que pertenece el mensaje, para poder filtrar la vista por tema.
        thread_id = (
            getattr(msg, "message_thread_id", None)
            or getattr(getattr(msg, "topic", None), "id", None)
            or forced_thread_id
        )
        # Enlaces del mensaje: se extraen de las entidades (hipervínculos con texto visible distinto de
        # la URL, p. ej. "Descargar aquí"), de las URLs sueltas del texto y de la vista previa web
        # (web_page). Se guardan como JSON para poder abrirlos sin volver a la red y sin depender de
        # que la URL aparezca literalmente en el texto (que es lo que fallaba con los canales).
        urls = self._extraer_urls(msg)

        fecha = self._fecha_iso(msg.date)

        db.execute("""
            INSERT INTO telegram_messages (id, account_id, chat_id, message_id, sender_name, sender_username, sender_id, text, media_type, date, outgoing, reply_to, edited, duration, file_name, forward_from, views, media_group_id, reply_markup, reactions, thread_id, urls)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                text=excluded.text, media_type=excluded.media_type, edited=excluded.edited,
                duration=excluded.duration, file_name=excluded.file_name, date=excluded.date,
                sender_name=excluded.sender_name, sender_username=excluded.sender_username,
                forward_from=excluded.forward_from, views=excluded.views,
                media_group_id=excluded.media_group_id, reply_markup=excluded.reply_markup,
                reactions=excluded.reactions, thread_id=excluded.thread_id, urls=excluded.urls
        """, (
            f"{account_id}:{chat_id}:{msg.id}", account_id, chat_id, msg.id,
            sender_name, sender_username, sender_id, texto_msg, media_type, fecha,
            1 if msg.outgoing else 0,
            msg.reply_to_message_id if getattr(msg, "reply_to_message_id", None) else None,
            1 if getattr(msg, "edit_date", None) else 0,
            duration, file_name, forward_from, views, media_group_id, reply_markup, reactions, thread_id, urls
        ))

    def _actualizar_chat_por_mensaje(self, account_id: int, msg):
        """(TG-006) Mantiene la lista de chats al día con un mensaje NUEVO: actualiza la vista previa,
        la fecha y el contador de no leídos; si el chat no existe todavía (desconocido), lo crea. Solo
        para mensajes en vivo (no para el historial): incrementar no leídos aquí sería incorrecto en
        una carga masiva. Un mensaje propio (outgoing) actualiza la vista previa pero no suma no leídos."""
        try:
            chat = getattr(msg, "chat", None)
            chat_id = getattr(chat, "id", None)
            if chat is None or chat_id is None:
                return
            inc = 0 if getattr(msg, "outgoing", False) else 1
            texto = self._extraer_texto_mensaje(msg)
            last_media = ""
            media = getattr(msg, "media", None)
            if media:
                last_media = getattr(media, "value", str(media))
                if not texto:
                    texto = f"[{last_media}]"
            fecha = self._fecha_iso(msg.date) if getattr(msg, "date", None) else ""
            title = (getattr(chat, "title", None)
                     or " ".join(filter(None, [getattr(chat, "first_name", None),
                                               getattr(chat, "last_name", None)]))
                     or getattr(chat, "username", None) or str(chat_id))
            forum_enum = getattr(tg_enums.ChatType, "FORUM", None)
            es_foro = 1 if (
                getattr(chat, "is_forum", False)
                or (forum_enum is not None and getattr(chat, "type", None) == forum_enum)
            ) else 0
            db.execute("""
                INSERT INTO telegram_chats (id, account_id, chat_id, title, chat_type, username,
                                            unread_count, last_message, last_message_date, last_media_type, is_forum)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    last_message = excluded.last_message,
                    last_message_date = excluded.last_message_date,
                    last_media_type = excluded.last_media_type,
                    title = excluded.title,
                    chat_type = excluded.chat_type,
                    is_forum = MAX(COALESCE(telegram_chats.is_forum, 0), excluded.is_forum),
                    unread_count = unread_count + ?
            """, (f"{account_id}:{chat_id}", account_id, chat_id, title, self._tipo_chat(chat),
                  getattr(chat, "username", None), inc, texto.replace("\n", " ")[:200], fecha,
                  last_media, es_foro, inc))
        except Exception as e:
            log.debug(f"TG: no se pudo actualizar el chat por mensaje nuevo: {e}")

    @staticmethod
    def _extraer_urls_list(msg) -> list:
        """Lista (ordenada y sin repetidos) de TODAS las URLs de un mensaje. Fuentes:
        1. Entidades TEXT_LINK: hipervínculos cuyo texto visible NO es la URL (ent.url).
        2. Entidades URL: URLs escritas en el texto (el fragmento del texto, con offset/longitud en
           UTF-16, como los da Telegram).
        3. Vista previa web (web_page): la página enlazada que genera la tarjeta.
        4. Respaldo: URLs http(s) sueltas encontradas por expresión regular en el texto/pie.
        Así se recuperan los enlaces aunque no aparezcan literalmente escritos (el caso típico de los
        canales, donde los enlaces van como "Descargar aquí")."""
        import re
        urls = []
        def add(u):
            u = (u or "").strip()
            if u and u not in urls:
                urls.append(u)

        def de_entidades(base_str, entidades):
            if not base_str or not entidades:
                return
            u16 = base_str.encode("utf-16-le")
            for ent in entidades:
                url_ent = getattr(ent, "url", None)
                if url_ent:                      # TEXT_LINK: la URL viene aparte
                    add(url_ent)
                    continue
                tipo = getattr(ent, "type", None)
                nombre = str(getattr(tipo, "name", "") or getattr(tipo, "value", "") or tipo).lower()
                if nombre.endswith("url"):        # URL: la URL es el propio fragmento de texto
                    try:
                        off = int(getattr(ent, "offset", 0)); length = int(getattr(ent, "length", 0))
                        frag = u16[off * 2:(off + length) * 2].decode("utf-16-le", "ignore")
                        add(frag)
                    except Exception:
                        pass

        for campo_txt, campo_ent in (("text", "entities"), ("caption", "caption_entities")):
            de_entidades(str(getattr(msg, campo_txt, None) or ""), getattr(msg, campo_ent, None) or [])
        wp = getattr(msg, "web_page", None)
        if wp is not None:
            add(getattr(wp, "url", None) or getattr(wp, "display_url", None))
        base = str(getattr(msg, "text", None) or getattr(msg, "caption", None) or "")
        for u in re.findall(r'(?:https?://|tg://)[^\s\)\]\}<>"]+', base):
            add(u)
        return urls

    @staticmethod
    def _extraer_urls(msg) -> str:
        """Igual que _extraer_urls_list pero serializado a JSON para guardarlo (o "" si no hay)."""
        import json
        urls = _ClienteMixin._extraer_urls_list(msg)
        return json.dumps(urls, ensure_ascii=False) if urls else ""

    @staticmethod
    def _reacciones_texto(msg) -> str:
        """Texto legible de las reacciones de un mensaje: "👍 3 · ❤ 1" (o "" si no tiene)."""
        mr = getattr(msg, "reactions", None)
        if not mr:
            return ""
        partes = []
        for r in (getattr(mr, "reactions", None) or []):
            emoji = getattr(r, "emoji", None) or ("⭐" if getattr(r, "custom_emoji_id", None) else "")
            cnt = getattr(r, "count", 0) or 0
            if emoji and cnt:
                partes.append(f"{emoji} {cnt}")
        return " · ".join(partes)
