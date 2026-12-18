# -*- coding: utf-8 -*-
"""Diálogo de conversación de Telegram: clase base (init y construcción de UI).
"""
import builtins
import app.core.i18n
import wx

from app.core.event_bus import event_bus
from app.core.database import db
from app.core.config_manager import config
from app.core.speech import speak
from .accessible_controls import AccessibleListCtrl, AccessibleTextCtrl
from .telegram_conv_mensajes import _ConvMensajesMixin
from .telegram_conv_acciones import _ConvAccionesMixin
from .telegram_conv_extras import _ConvExtrasMixin
from .telegram_conv_bots import _ConvBotsMixin
from .telegram_conv_compartir import _ConvCompartirMixin


class TelegramConversationDialog(_ConvCompartirMixin, _ConvMensajesMixin, _ConvAccionesMixin, _ConvExtrasMixin,
                                 _ConvBotsMixin, wx.Dialog):
    def __init__(self, parent, account_id: int, chat_id: int, chat_title: str, chat_type: str = "private",
                 tema_inicial=None, tema_titulo_inicial: str = "", temas_iniciales=None,
                 on_cerrar_cb=None):
        estilo = wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER
        if parent is None:
            estilo |= wx.MINIMIZE_BOX | wx.MAXIMIZE_BOX
        super().__init__(
            parent,
            title=_("Conversación: {0}").format(chat_title),
            size=(700, 560),
            style=estilo,
            name=_("Ventana de conversación de Telegram")
        )
        self._on_cerrar_cb = on_cerrar_cb
        self.account_id = account_id
        if chat_id == "me" or str(chat_id).lower() in ("me", "saved"):
            try:
                from app.services.telegram.telegram_service import telegram_service
                me_id = telegram_service.obtener_id_guardados(account_id)
                self.chat_id = me_id if me_id else chat_id
            except Exception as e:
                log.warning(f"No se pudo resolver chat_id 'me': {e}")
                self.chat_id = chat_id
        else:
            try:
                self.chat_id = int(chat_id)
            except Exception:
                self.chat_id = chat_id
        self.chat_title = chat_title
        self.chat_type = chat_type
        self._reply_to = None
        # Permisos de la cuenta EN ESTE chat, para que el menú del mensaje sea dinámico (no ofrecer
        # responder/borrar/fijar donde no se puede). Se confirman en segundo plano al abrir
        # (`_comprobar_es_admin` / `_comprobar_permiso_publicar`); aquí se inicializan de forma
        # optimista salvo en canales, donde por defecto solo publican/moderan los administradores.
        self._es_admin = False
        self._puedo_publicar = (chat_type != "channel")
        # Caché en memoria de los miembros del grupo para el autocompletado de @menciones (se carga una
        # sola vez, bajo demanda, al primer Ctrl+Espacio). None = aún no cargada.
        self._miembros_cache = None
        # Tema (topic) de foro por el que está filtrada la vista, o None = todos los temas.
        self._tema_filtro = tema_inicial
        self._tema_titulo = tema_titulo_inicial or ""
        self._temas_map = {t["id"]: (t.get("title") or "") for t in (temas_iniciales or []) if t.get("id")}
        # Contenido protegido (noforwards) y si es un supergrupo con temas (foro).
        try:
            _fp = db.query_one(
                "SELECT COALESCE(protected, 0), COALESCE(is_forum, 0) FROM telegram_chats WHERE id = ?",
                (f"{account_id}:{chat_id}",))
            self._protegido = bool(_fp[0]) if _fp and _fp[0] else False
            self._es_foro = bool(_fp[1]) if _fp and _fp[1] else bool(temas_iniciales or tema_inicial is not None)
        except Exception:
            self._protegido = False
            self._es_foro = bool(temas_iniciales or tema_inicial is not None)
        # Estado de presencia mostrado en el título (En línea / Última conexión…) y
        # acción transitoria (escribiendo… / grabando un audio…).
        self._conv_cerrada = False
        self._limpieza_cierre_hecha = False
        self._aviso_envio_dicho = False
        self._historial_sincronizado = False
        self._lectura_inicializada = False
        self._voces_precargadas_ids = set()
        self._estado_presencia = ""
        self._accion_transitoria = ""
        self._init_ui()
        if self._tema_filtro is not None:
            self._refrescar_titulo()
        self.Bind(wx.EVT_CLOSE, self._on_cerrar_conv)
        self.Bind(wx.EVT_ACTIVATE, self._on_activar_conv)
        self.CenterOnParent()
        self._restaurar_borrador()
        self._cargar_mensajes_cache()
        self._descargar_historial()
        # Estados en tiempo real: en línea, escribiendo, grabando voz, última conexión.
        # Llegan por el bus de eventos desde el hilo de Telegram, así que se aplican al
        # título con wx.CallAfter. El frame principal también los muestra en su barra de
        # estado, pero al ser esta ventana modal queda oculta; por eso van en el título.
        event_bus.subscribe("telegram_user_status", self._on_presencia_estado)
        event_bus.subscribe("telegram_typing", self._on_presencia_typing)
        # TIEMPO REAL: los mensajes nuevos de ESTE chat se añaden al instante a la lista, sin
        # reconstruir ni mover el foco (los entrega el handler del cliente de Telegram).
        event_bus.subscribe("telegram_new_message", self._on_mensaje_tiempo_real)
        # TIEMPO REAL: ediciones y borrados de mensajes de ESTE chat se reflejan al instante.
        event_bus.subscribe("telegram_message_edited", self._on_mensaje_editado_tr)
        event_bus.subscribe("telegram_messages_deleted", self._on_mensajes_borrados_tr)
        event_bus.subscribe("plantillas_actualizadas", self._on_plantillas_actualizadas)
        event_bus.subscribe("player_state_changed", self._on_player_state_changed)
        self._cargar_estado_inicial()
        self._comprobar_es_admin()
        self._comprobar_permiso_publicar()
        try:
            _es_neg = int(self.chat_id) < 0
        except Exception:
            _es_neg = False
        if self.chat_type in ("group", "supergroup") or self._es_foro or (_es_neg and self.chat_type != "channel"):
            self._cargar_temas_si_foro()

    def _on_plantillas_actualizadas(self):
        """Si el usuario cambió las plantillas en Herramientas, regenerar columnas y lectura."""
        try:
            wx.CallAfter(self._recargar_plantilla_mensajes)
        except Exception:
            pass

    def _recargar_plantilla_mensajes(self):
        try:
            self._construir_columnas_msgs()
            self._cargar_mensajes_cache()
        except Exception:
            pass

    def _on_mensaje_tiempo_real(self, account_id, chat_id):
        """(Hilo de Telegram) Llega un mensaje nuevo; si es de este chat, refrescar la lista."""
        try:
            if account_id == self.account_id and chat_id == self.chat_id:
                import wx as _wx
                _wx.CallAfter(self._insertar_mensajes_nuevos)
        except Exception:
            pass

    def _enfocar_mensaje_lista(self, idx: int, activar_lista: bool = False):
        """Selecciona y enfoca la fila `idx` en `lista_msgs`, y opcionalmente mueve ahí el foco."""
        if not (0 <= idx < self.lista_msgs.GetItemCount()):
            return
        self.lista_msgs.Select(idx)
        self.lista_msgs.Focus(idx)
        self.lista_msgs.EnsureVisible(idx)
        if activar_lista:
            self.lista_msgs.SetFocus()

    def _texto_anuncio_mensaje(self, meta: dict) -> str:
        """Compone el texto de voz para anunciar un mensaje entrante en la conversación."""
        cuerpo_voz = (
            (meta.get("_contenido_base") or "").strip()
            or (meta.get("adjunto") or "").strip()
            or (meta.get("file_name") or "").strip()
        )
        if not cuerpo_voz:
            return ""
        if getattr(self, "chat_type", "") == "channel":
            return cuerpo_voz
        nom_rem = (meta.get("sender_name") or "").strip()
        return f"{nom_rem}: {cuerpo_voz}" if nom_rem else cuerpo_voz

    def _insertar_mensajes_nuevos(self):
        """Añade al final los mensajes nuevos en tiempo real, los anuncia si procede
        y enfoca las respuestas de bots que incluyan botones."""
        try:
            ids_actuales = {m["message_id"] for m in self.msg_rows}
            rows = db.query("""
                SELECT message_id, sender_name, sender_username, text, date, outgoing, media_type, media_path, duration, file_name, COALESCE(edited, 0), reply_to, COALESCE(forward_from, ''), COALESCE(views, 0), COALESCE(reply_markup, ''), media_group_id, COALESCE(reactions, ''), COALESCE(urls, ''), COALESCE(thread_id, 0)
                FROM telegram_messages WHERE account_id = ? AND chat_id = ? ORDER BY message_id ASC
            """, (self.account_id, self.chat_id))
            tema = getattr(self, "_tema_filtro", None)
            def _pasa_tema(r):
                if tema is None:
                    return True
                tid = r[18] if len(r) >= 19 else 0
                if tema == 1:
                    return not tid or tid == 1
                return tid == tema
            nuevos = [r for r in rows if r[0] not in ids_actuales and _pasa_tema(r)]
            if not nuevos:
                return
            n = self.lista_msgs.GetItemCount()
            foco_al_final = (n == 0) or (self.lista_msgs.GetFocusedItem() == n - 1)
            col_content = self._col_msg("content")
            marcar_nuevo = config.get("telegram", "show_unread_marker", True)
            idx_autoplay = None  # índice de la PRIMERA nota de voz/audio entrante nueva (la cola sigue)
            idx_bot_botones = None
            anuncios_entrantes = []
            self.lista_msgs.Freeze()
            nuevos_para_traducir = []
            try:
                for r in nuevos:
                    idx = self.lista_msgs.GetItemCount()
                    valores, meta, _rep = self._valores_msg(r, idx + 1)
                    # Los mensajes que llegan en vivo entran como NO leídos (con su aviso "(nuevo)"),
                    # salvo los tuyos. Se marcarán leídos cuando pases el foco por ellos.
                    es_no_leido = not meta.get("outgoing", False)
                    meta["leido"] = not es_no_leido
                    meta["_contenido_base"] = valores.get("content", "")
                    if es_no_leido and marcar_nuevo and col_content is not None:
                        valores["content"] = _("(nuevo) ") + (valores.get("content", "") or "")
                    meta["valores_base"] = dict(valores)
                    self._volcar_fila_msg(idx, valores)
                    self.msg_rows.append(meta)
                    if es_no_leido:
                        txt_voz = self._texto_anuncio_mensaje(meta)
                        if txt_voz:
                            anuncios_entrantes.append(txt_voz)
                        if self._es_bot() and meta.get("tiene_botones"):
                            idx_bot_botones = idx
                    if es_no_leido and (meta.get("text") or "").strip():
                        nuevos_para_traducir.append((meta["message_id"], meta["text"]))
                    if (idx_autoplay is None and es_no_leido and meta.get("reproducible")
                            and meta.get("media_type") in ("voice", "audio")):
                        idx_autoplay = idx
            finally:
                self.lista_msgs.Thaw()
            if nuevos_para_traducir and self._chat_auto_traducir_activo():
                self._traducir_lote_mensajes(nuevos_para_traducir, silencioso=True)

            ventana_activa = bool(self.IsShown() and self.IsActive())
            enfocar_bot = bool(
                idx_bot_botones is not None
                and ventana_activa
                and config.get("telegram", "focus_bot_buttons_on_new", True)
            )
            if enfocar_bot:
                self._enfocar_mensaje_lista(idx_bot_botones, activar_lista=True)
            elif foco_al_final:
                ult = self.lista_msgs.GetItemCount() - 1
                self.lista_msgs.Focus(ult)
                self.lista_msgs.EnsureVisible(ult)

            if (not enfocar_bot) and anuncios_entrantes and config.get("telegram", "announce_new_in_chat", True):
                if len(anuncios_entrantes) <= 3:
                    for txt_voz in anuncios_entrantes:
                        speak(txt_voz, interrupt=False)
                else:
                    speak(
                        _("{0} mensajes nuevos. Último: {1}").format(
                            len(anuncios_entrantes), anuncios_entrantes[-1]
                        ),
                        interrupt=False,
                    )
            # Reproducción automática de la última nota de voz/audio entrante (si está activada). Si ya
            # hay un audio de este chat sonando (cola en curso), NO lo interrumpimos: la cola lo
            # alcanzará al terminar lo que está reproduciendo.
            if (idx_autoplay is not None and config.get("telegram", "autoplay_voice", False)
                    and not self._hay_audio_tg_en_curso()):
                try:
                    self._reproducir_o_pausar_audio(idx_autoplay)
                except Exception as e:
                    import logging
                    logging.getLogger(__name__).debug(f"No se pudo autorreproducir la nota de voz: {e}")
            self._precargar_voces_no_leidas()
        except Exception as e:
            import logging
            logging.getLogger(__name__).debug(f"No se pudieron insertar mensajes en vivo: {e}")

    def _on_mensaje_editado_tr(self, account_id, chat_id, message_id):
        """(Hilo de Telegram) Un mensaje de este chat se editó: actualizar su texto en la lista."""
        try:
            if account_id == self.account_id and chat_id == self.chat_id:
                import wx as _wx
                _wx.CallAfter(self._actualizar_mensaje_editado, message_id)
        except Exception:
            pass

    def _actualizar_mensaje_editado(self, message_id):
        """Reescribe en la lista el texto y botones del mensaje editado; si es bot con botones nuevos, lo enfoca."""
        try:
            row = db.query_one(
                "SELECT text, media_type, duration, file_name, COALESCE(reply_markup, '') FROM telegram_messages "
                "WHERE account_id = ? AND chat_id = ? AND message_id = ?",
                (self.account_id, self.chat_id, message_id))
            if not row:
                return
            text, media_type, duration, file_name, reply_markup = row
            col_content = self._col_msg("content")
            col_media = self._col_msg("media")
            col_botones = self._col_msg("botones")
            tiene_col_media = col_media is not None
            tiene_botones = bool(reply_markup)
            for i, m in enumerate(self.msg_rows):
                if m.get("message_id") != message_id:
                    continue
                tenia_botones = bool(m.get("tiene_botones", False))
                cuerpo = (text or "").replace("\n", " ")
                adjunto = ""
                if media_type:
                    adjunto = self._etiqueta_media(media_type, duration, file_name)
                    if media_type in ("voice", "audio", "video", "video_note"):
                        adjunto += " " + _("(Espacio para reproducir)")
                if not cuerpo and adjunto and not tiene_col_media:
                    cuerpo = adjunto
                if tiene_botones and col_botones is None:
                    cuerpo = (cuerpo + " " + _("(con botones)")).strip()
                etiqueta = cuerpo + " " + _("(editado)") if cuerpo else cuerpo
                if col_content is not None:
                    self.lista_msgs.SetItem(i, col_content, etiqueta or "")
                if tiene_col_media:
                    self.lista_msgs.SetItem(i, col_media, adjunto or "")
                if col_botones is not None:
                    self.lista_msgs.SetItem(i, col_botones, _("Con botones") if tiene_botones else "")
                m["text"] = text or ""
                m["translated_text"] = ""
                m["base_text"] = cuerpo or ""
                m["_contenido_base"] = cuerpo or ""
                m["tiene_botones"] = tiene_botones
                if isinstance(m.get("valores_base"), dict):
                    vb = dict(m["valores_base"])
                    if col_content is not None:
                        vb["content"] = etiqueta or ""
                    if tiene_col_media:
                        vb["media"] = adjunto or ""
                    vb["botones"] = _("Con botones") if tiene_botones else ""
                    m["valores_base"] = vb
                    self._aplicar_lectura_fila(i, vb)
                if getattr(self, "_traducciones_sesion", None):
                    self._traducciones_sesion.pop(message_id, None)
                try:
                    db.execute(
                        "DELETE FROM telegram_message_translations WHERE account_id = ? AND chat_id = ? AND message_id = ?",
                        (self.account_id, self.chat_id, message_id),
                    )
                except Exception:
                    pass
                if (
                    self._es_bot()
                    and not m.get("outgoing", False)
                    and tiene_botones
                    and not tenia_botones
                    and self.IsShown()
                    and self.IsActive()
                    and config.get("telegram", "focus_bot_buttons_on_new", True)
                ):
                    self._enfocar_mensaje_lista(i, activar_lista=True)
                break
        except Exception as e:
            import logging
            logging.getLogger(__name__).debug(f"No se pudo actualizar el mensaje editado: {e}")

    def _on_mensajes_borrados_tr(self, account_id, chat_id, ids):
        """(Hilo de Telegram) Mensajes borrados en este chat: marcarlos como eliminados."""
        try:
            mismo = (account_id == self.account_id and (chat_id == self.chat_id or chat_id is None))
            if mismo:
                import wx as _wx
                _wx.CallAfter(self._marcar_mensajes_borrados, set(ids))
        except Exception:
            pass

    def _marcar_mensajes_borrados(self, ids):
        """Marca como '[Mensaje eliminado]' los mensajes borrados, sin quitarlos de la lista
        (quitar filas descolocaría el foco y haría releer a NVDA toda la conversación)."""
        try:
            col_content = self._col_msg("content")
            col_media = self._col_msg("media")
            for i, m in enumerate(self.msg_rows):
                if m.get("message_id") in ids:
                    if col_content is not None:
                        self.lista_msgs.SetItem(i, col_content, _("[Mensaje eliminado]"))
                    if col_media is not None:
                        self.lista_msgs.SetItem(i, col_media, "")
                    m["text"] = ""
                    m["base_text"] = _("[Mensaje eliminado]")
                    m["media_type"] = ""
                    m["reproducible"] = False
        except Exception as e:
            import logging
            logging.getLogger(__name__).debug(f"No se pudieron marcar mensajes borrados: {e}")

    def _init_ui(self):
        sizer = wx.BoxSizer(wx.VERTICAL)

        sizer.Add(wx.StaticText(self, label=_("Mensajes (los más recientes al final):")), 0, wx.ALL, 5)
        # Paginación local: la conversación carga una VENTANA de mensajes (no todo el
        # historial). Este botón amplía la ventana hacia atrás; solo se muestra si hay más.
        self.btn_anteriores = wx.Button(self, label=_("Cargar mensajes an&teriores"),
                                        name=_("Cargar mensajes anteriores de la conversación"))
        self.btn_anteriores.SetHelpText(_("Descarga del servidor un lote de mensajes anteriores al primero que aparece en la lista."))
        self.btn_anteriores.Bind(wx.EVT_BUTTON, self._on_cargar_anteriores)
        self.btn_anteriores.Hide()
        sizer.Add(self.btn_anteriores, 0, wx.LEFT | wx.RIGHT, 5)
        self.lista_msgs = AccessibleListCtrl(
            self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
            name=_("Lista de mensajes de la conversación"),
            ayuda_texto=_(
                "Lista de mensajes. Flechas arriba y abajo para leer mensajes, F5 o Alt+Z para actualizar, Espacio para audio o botones de bot, Supr para borrar, Ctrl+I para describir imagen con IA, Ctrl+T para traducir, Ctrl+C para copiar y Aplicaciones, Mayús+F10 o Ctrl+M para el menú de acciones."
            )
        )
        # Lista tipo buffer con columnas. La plantilla "telegram_message" define qué
        # columnas tiene y en qué orden (el lector anuncia la fila por columnas).
        self._construir_columnas_msgs()
        self.lista_msgs.Bind(wx.EVT_CONTEXT_MENU, self._on_context_menu)
        self.lista_msgs.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self._on_context_menu)
        self.lista_msgs.Bind(wx.EVT_KEY_DOWN, self._on_msg_key)
        self.lista_msgs.Bind(wx.EVT_CHAR, self._on_msg_char)
        self.lista_msgs.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_msg_selected)
        self.lista_msgs.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_msg_activado)
        sizer.Add(self.lista_msgs, 1, wx.EXPAND | wx.ALL, 5)

        # Metadatos por fila para las acciones (responder, borrar, descargar...)
        self.msg_rows = []
        # Estado de reproducción de audio dentro de la conversación
        self._audio_msg_actual = None
        self._audio_ruta_actual = None

        self.lbl_escribir = wx.StaticText(self, label=_("Escribir mensaje:"))
        sizer.Add(self.lbl_escribir, 0, wx.ALL, 5)
        modo_envio = config.get("telegram", "send_key_mode", "ctrl_enter")
        ayuda_envio = (
            _("Escriba su mensaje. Intro para enviar, Ctrl+Intro para nueva línea, Ctrl+Mayús+E para insertar emoji, Ctrl+Shift+R para mejorar redacción con IA, Ctrl+Shift+T para traducir.")
            if modo_envio == "enter" else
            _("Escriba su mensaje. Ctrl+Intro para enviar, Intro para nueva línea, Ctrl+Mayús+E para insertar emoji, Ctrl+Shift+R para mejorar redacción con IA, Ctrl+Shift+T para traducir.")
        )
        self.txt_mensaje = AccessibleTextCtrl(
            self, style=wx.TE_MULTILINE, name=_("Campo de redacción de mensaje"),
            ayuda_texto=ayuda_envio,
        )
        self.txt_mensaje.Bind(wx.EVT_KEY_DOWN, self._on_key_down)
        self.txt_mensaje.Bind(wx.EVT_SET_FOCUS, self._on_txt_focus)
        self.txt_mensaje.Bind(wx.EVT_TEXT, self._on_escribiendo)
        self._ultima_accion_typing = 0.0
        from .traductor_redaccion import instalar_traductor_redaccion
        instalar_traductor_redaccion(self.txt_mensaje)
        from .snippets import instalar_snippets
        instalar_snippets(self.txt_mensaje)
        from .asistente_redaccion_ia import instalar_asistente_redaccion, mejorar_redaccion_campo
        instalar_asistente_redaccion(self.txt_mensaje)
        from .emoji_picker import instalar_selector_emoji
        instalar_selector_emoji(self.txt_mensaje)
        sizer.Add(self.txt_mensaje, 0, wx.EXPAND | wx.ALL, 5)

        # Botonera con aceleradores (&) únicos: Alt+letra ejecuta cada acción.
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_enviar = wx.Button(self, label=_("&Enviar"), name=_("Enviar mensaje"))
        self.btn_enviar.SetHelpText(
            _("Envía el texto escrito en el cuadro de mensaje (atajo: Intro en el cuadro de texto).")
            if modo_envio == "enter" else
            _("Envía el texto escrito en el cuadro de mensaje (atajo: Ctrl+Intro en el cuadro de texto).")
        )
        self.btn_enviar.Bind(wx.EVT_BUTTON, self._on_enviar)
        btn_sizer.Add(self.btn_enviar, 0, wx.ALL, 5)

        self.btn_mejorar_redaccion = wx.Button(
            self, label=_("&Mejorar redacción"),
            name=_("Mejorar la redacción del mensaje con IA (Ctrl+Shift+R)")
        )
        self.btn_mejorar_redaccion.SetHelpText(_("Usa la IA configurada para corregir ortografía, claridad o tono del borrador actual antes de enviarlo (atajo: Ctrl+Shift+R)."))
        self.btn_mejorar_redaccion.Bind(wx.EVT_BUTTON, lambda e: mejorar_redaccion_campo(self.txt_mensaje))
        btn_sizer.Add(self.btn_mejorar_redaccion, 0, wx.ALL, 5)

        self.btn_adjuntar = wx.Button(self, label=_("Ad&juntar archivo..."), name=_("Adjuntar y enviar archivo"))
        self.btn_adjuntar.SetHelpText(_("Abre un selector de archivos para enviar documentos, imágenes, audio o vídeo con comentario opcional."))
        self.btn_adjuntar.Bind(wx.EVT_BUTTON, self._on_adjuntar)
        btn_sizer.Add(self.btn_adjuntar, 0, wx.ALL, 5)

        self.btn_album = wx.Button(self, label=_("Enviar á&lbum..."), name=_("Enviar varias fotos o vídeos como álbum"))
        self.btn_album.SetHelpText(_("Permite seleccionar varias fotos o vídeos a la vez para enviarlos agrupados en un único álbum."))
        self.btn_album.Bind(wx.EVT_BUTTON, self._on_album)
        btn_sizer.Add(self.btn_album, 0, wx.ALL, 5)

        self._grabando = False
        self.btn_grabar = wx.Button(self, label=_("&Grabar nota de voz"), name=_("Grabar y enviar una nota de voz"))
        self.btn_grabar.SetHelpText(_("Inicia o detiene la grabación de una nota de voz desde el micrófono para enviarla al chat (atajo configurable: Alt+R)."))
        self.btn_grabar.Bind(wx.EVT_BUTTON, self._on_grabar_voz)
        btn_sizer.Add(self.btn_grabar, 0, wx.ALL, 5)

        # Descartar la nota de voz que estás grabando SIN enviarla (solo activo mientras grabas).
        self.btn_cancelar_voz = wx.Button(self, label=_("Cancelar &grabación"), name=_("Cancelar la nota de voz que estás grabando"))
        self.btn_cancelar_voz.SetHelpText(_("Descarta inmediatamente la nota de voz que estás grabando sin enviarla al chat (solo activo durante una grabación)."))
        self.btn_cancelar_voz.Bind(wx.EVT_BUTTON, self._on_cancelar_voz)
        self.btn_cancelar_voz.Disable()
        btn_sizer.Add(self.btn_cancelar_voz, 0, wx.ALL, 5)

        # El botón "Administrar" solo debe aparecer si eres administrador o dueño del chat. Se crea
        # OCULTO y se muestra después (en segundo plano) si la comprobación lo confirma. Antes salía
        # para cualquier grupo/supergrupo/canal aunque no fueras admin.
        self.btn_admin = None
        if self.chat_type != "bot":
            self.btn_admin = wx.Button(self, label=_("A&dministrar..."), name=_("Administrar grupo o canal"))
            self.btn_admin.SetHelpText(_("Abre las herramientas de administración del grupo o canal: miembros, permisos, enlaces de invitación y ajustes."))
            self.btn_admin.Bind(wx.EVT_BUTTON, self._on_administrar)
            self.btn_admin.Hide()
            btn_sizer.Add(self.btn_admin, 0, wx.ALL, 5)

        self.btn_temas = None
        if self.chat_type not in ("bot", "channel"):
            self.btn_temas = wx.Button(self, label=_("Tem&as..."), name=_("Temas del foro"))
            self.btn_temas.SetHelpText(_("Abre la lista de temas del foro para leer o escribir dentro de un tema concreto, o gestionar los temas."))
            self.btn_temas.Bind(wx.EVT_BUTTON, self._on_temas_foro)
            if not self._es_foro:
                self.btn_temas.Hide()
            btn_sizer.Add(self.btn_temas, 0, wx.ALL, 5)

        self.btn_buscar = wx.Button(self, label=_("&Buscar..."), name=_("Buscar en la conversación"))
        self.btn_buscar.SetHelpText(_("Abre el buscador de mensajes dentro de esta conversación para localizar texto o filtros concretos (atajo: Ctrl+F)."))
        self.btn_buscar.Bind(wx.EVT_BUTTON, self._on_buscar)
        btn_sizer.Add(self.btn_buscar, 0, wx.ALL, 5)

        self.btn_props = wx.Button(self, label=_("&Propiedades..."), name=_("Ver propiedades, perfil y multimedia"))
        self.btn_props.SetHelpText(_("Muestra la ficha de información del contacto, grupo o canal, miembros, archivos compartidos y opciones del chat."))
        self.btn_props.Bind(wx.EVT_BUTTON, self._on_propiedades)
        btn_sizer.Add(self.btn_props, 0, wx.ALL, 5)

        self.btn_actualizar = wx.Button(self, label=_("Actuali&zar"), name=_("Actualizar mensajes (F5 o Alt+Z)"))
        self.btn_actualizar.SetHelpText(_("Descarga los mensajes más recientes del chat desde el servidor (atajo: F5 o Alt+Z)."))
        self.btn_actualizar.Bind(wx.EVT_BUTTON, lambda e: self._descargar_historial())
        btn_sizer.Add(self.btn_actualizar, 0, wx.ALL, 5)

        self.btn_exportar = wx.Button(self, label=_("E&xportar..."), name=_("Exportar conversación"))
        self.btn_exportar.SetHelpText(_("Guarda el historial de la conversación actual en un archivo de texto, HTML o JSON en tu equipo."))
        self.btn_exportar.Bind(wx.EVT_BUTTON, self._on_exportar)
        btn_sizer.Add(self.btn_exportar, 0, wx.ALL, 5)

        # Navegación por los mensajes
        self.btn_primer_no_leido = wx.Button(self, label=_("Ir al primer &no leído"), name=_("Ir al primer mensaje no leído"))
        self.btn_primer_no_leido.SetHelpText(_("Salta automáticamente al primer mensaje sin leer de la conversación (descargando historial previo si hace falta)."))
        self.btn_primer_no_leido.Bind(wx.EVT_BUTTON, self._on_ir_primer_no_leido)
        btn_sizer.Add(self.btn_primer_no_leido, 0, wx.ALL, 5)

        self.btn_final = wx.Button(self, label=_("Ir al &final"), name=_("Ir al último mensaje"))
        self.btn_final.SetHelpText(_("Mueve el foco directamente al mensaje más reciente al final de la conversación."))
        self.btn_final.Bind(wx.EVT_BUTTON, self._on_ir_final)
        btn_sizer.Add(self.btn_final, 0, wx.ALL, 5)

        self.btn_mas = wx.Button(self, label=_("Más acci&ones..."), name=_("Más acciones: encuesta, ubicación, programar, bloquear..."))
        self.btn_mas.SetHelpText(_("Abre un menú adicional para crear encuestas, enviar ubicación o mensajes programados, silenciar, vaciar o bloquear el chat."))
        self.btn_mas.Bind(wx.EVT_BUTTON, self._on_mas_acciones)
        btn_sizer.Add(self.btn_mas, 0, wx.ALL, 5)

        btn_sizer.AddStretchSpacer()
        btn_cerrar = wx.Button(self, wx.ID_CANCEL, _("&Cerrar"))
        btn_cerrar.SetHelpText(_("Cierra esta ventana de conversación y vuelve a la lista principal de chats (atajo: Escape)."))
        self.Bind(wx.EVT_BUTTON, self._on_cancel_conv, id=wx.ID_CANCEL)
        btn_sizer.Add(btn_cerrar, 0, wx.ALL, 5)
        sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 8)

        self.SetSizer(sizer)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook_conv)

    def _on_activar_conv(self, event):
        event.Skip()
        if event.GetActive():
            wx.CallAfter(self._restaurar_foco_conv)

    def _restaurar_foco_conv(self):
        if not self or not self.IsEnabled() or not self.IsActive():
            return
        foco = wx.Window.FindFocus()
        if foco is None or foco is self:
            txt = getattr(self, "txt_mensaje", None)
            if getattr(self, "_foco_inicial_borrador", False) and txt and txt.IsShown() and txt.IsEnabled():
                txt.SetFocus()
                txt.SetInsertionPointEnd()
                return
            if getattr(self, "lista_msgs", None):
                self.lista_msgs.SetFocus()

    def _on_cancel_conv(self, event):
        """Asegura guardar el borrador y limpiar antes de cerrar vía botón Cancelar o Escape."""
        self._finalizar_cierre()
        if self.IsModal():
            event.Skip()
        else:
            self.Destroy()

    def EndModal(self, retCode):
        """Asegura limpieza y guardado de borrador aunque se cierre con Escape o botón Cancelar."""
        self._finalizar_cierre()
        return super().EndModal(retCode)

    def _on_char_hook_conv(self, event):
        """Atajos de ayuda y multimedia directos dentro de la ventana de conversación."""
        code = event.GetKeyCode()
        mods = event.GetModifiers()
        if code == wx.WXK_ESCAPE and mods == wx.MOD_NONE:
            if getattr(self, "_es_foro", False) and getattr(self, "_tema_filtro", None) is not None:
                self._on_temas_foro(desde_escape=True)
                return
            if wx.Window.FindFocus() is not getattr(self, "txt_mensaje", None):
                self._finalizar_cierre()
                if self.IsModal():
                    self.EndModal(wx.ID_CANCEL)
                else:
                    self.Destroy()
                return
        if code == wx.WXK_F1 and mods == wx.MOD_NONE:
            from app.core.html_utils import abrir_ayuda_html
            abrir_ayuda_html("manual_es", "TelegramAccess — Manual de Usuario", self)
            return
        if code == wx.WXK_F1 and mods == wx.MOD_CONTROL:
            from app.core.html_utils import abrir_ayuda_html
            abrir_ayuda_html("teclas_es", "TelegramAccess — Atajos de Teclado", self)
            return
        if code == wx.WXK_F5 and mods == wx.MOD_NONE:
            self._descargar_historial()
            return
        if code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and mods == wx.MOD_ALT:
            self._on_propiedades(None)
            return
        if mods == wx.MOD_CONTROL and code in (ord('M'), ord('m')):
            self._on_context_menu(None)
            return
        if mods == wx.MOD_CONTROL and code in (ord('V'), ord('v')):
            if self._intentar_pegar_archivo_o_imagen():
                return
        if code in (wx.WXK_LEFT, wx.WXK_RIGHT) and (mods & wx.MOD_ALT) == 0:
            foco = wx.Window.FindFocus()
            if not isinstance(foco, wx.TextCtrl):
                from app.services.media_player.player_service import player_service
                if player_service.manejar_flecha_audio(
                    es_derecha=(code == wx.WXK_RIGHT),
                    ctrl=bool(mods & wx.MOD_CONTROL),
                    shift=bool(mods & wx.MOD_SHIFT),
                ):
                    return
        if self._manejar_atajo_audio(code, mods):
            return
        event.Skip()
