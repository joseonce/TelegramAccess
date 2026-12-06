# -*- coding: utf-8 -*-
"""Paneles de preferencias: sección Telegram y Telegram Drive (mixin).
"""
import builtins
import app.core.i18n
import wx
from app.core.config_manager import config
from .accessible_controls import AccessibleTextCtrl


class _PrefTelegramMixin:
    def _panel_telegram_root(self, parent) -> wx.Panel:
        panel = wx.ScrolledWindow(parent)
        panel.SetScrollRate(0, 10)
        sizer = wx.BoxSizer(wx.VERTICAL)

        sizer.Add(wx.StaticText(panel, label=_("Intervalo de actualización de Telegram (segundos, mínimo 10):")), 0, wx.ALL, 5)
        self.txt_telegram_interval = AccessibleTextCtrl(
            panel, value=str(config.get("telegram", "update_interval", 60)),
            name=_("Intervalo actualización Telegram"),
            ayuda_texto=_("Segundos entre comprobaciones automáticas de los chats."))
        sizer.Add(self.txt_telegram_interval, 0, wx.EXPAND | wx.ALL, 5)

        from app.services.telegram.telegram_service import telegram_service

        sizer.Add(wx.StaticText(panel, label=_(
            "Para usar Telegram necesita un api_id y api_hash propios.\n"
            "Obténgalos gratis iniciando sesión en https://my.telegram.org, sección 'API development tools'."
        )), 0, wx.ALL, 5)

        api_id, api_hash = telegram_service.get_api_credentials()

        sizer.Add(wx.StaticText(panel, label=_("api_id (numérico):")), 0, wx.ALL, 5)
        self.txt_tg_api_id = AccessibleTextCtrl(
            panel,
            value=str(api_id or ""),
            name=_("api_id de Telegram"),
            ayuda_texto=_("Identificador numérico de su aplicación de Telegram obtenido en my.telegram.org.")
        )
        sizer.Add(self.txt_tg_api_id, 0, wx.EXPAND | wx.ALL, 5)

        sizer.Add(wx.StaticText(panel, label=_("api_hash:")), 0, wx.ALL, 5)
        self.txt_tg_api_hash = AccessibleTextCtrl(
            panel,
            value=api_hash or "",
            style=wx.TE_PASSWORD,
            name=_("api_hash de Telegram"),
            ayuda_texto=_("Cadena secreta de su aplicación de Telegram. Se guarda de forma segura.")
        )
        sizer.Add(self.txt_tg_api_hash, 0, wx.EXPAND | wx.ALL, 5)

        # Carpeta de descargas
        sizer.Add(wx.StaticText(panel, label=_("Carpeta de descargas de Telegram:")), 0, wx.ALL, 5)
        self.txt_tg_downloads = AccessibleTextCtrl(
            panel,
            value=config.get("telegram", "download_dir", ""),
            name=_("Carpeta de descargas de Telegram"),
            ayuda_texto=_("Ruta donde se guardarán fotos, audios y documentos descargados. Vacío usa data/downloads.")
        )
        sizer.Add(self.txt_tg_downloads, 0, wx.EXPAND | wx.ALL, 5)

        # Organizar descargas en subcarpetas
        self.cb_tg_subdirs = wx.CheckBox(panel, label=_("Organizar descargas en subcarpetas por chat y tipo"), name=_("Organizar descargas en subcarpetas"))
        self.cb_tg_subdirs.SetValue(config.get("telegram", "download_subdirs", True))
        self.cb_tg_subdirs.SetHelpText(_("Crea subcarpetas con el nombre del chat y el tipo de archivo dentro de la carpeta de descargas."))
        sizer.Add(self.cb_tg_subdirs, 0, wx.ALL, 5)

        # Anunciar mensajes nuevos
        self.cb_tg_announce = wx.CheckBox(
            panel, label=_("Anunciar por voz los mensajes nuevos (solo de usuarios, no de grupos, supergrupos ni canales)"),
            name=_("Anunciar mensajes nuevos de Telegram"))
        self.cb_tg_announce.SetValue(config.get("telegram", "announce_new", True))
        self.cb_tg_announce.SetToolTip(_(
            "Lee en voz el remitente y el texto de los mensajes directos de una persona. No se "
            "anuncian los mensajes de grupos, supergrupos ni canales."))
        sizer.Add(self.cb_tg_announce, 0, wx.ALL, 5)

        # Reproducir automáticamente las notas de voz / audios
        self.cb_tg_autoplay_voice = wx.CheckBox(
            panel, label=_("Reproducir automáticamente las notas de voz y audios que lleguen al chat abierto"),
            name=_("Reproducir automáticamente las notas de voz"))
        self.cb_tg_autoplay_voice.SetValue(bool(config.get("telegram", "autoplay_voice", False)))
        self.cb_tg_autoplay_voice.SetToolTip(_(
            "Si lo activas, las notas de voz y audios se reproducen en cadena: al terminar uno pasa "
            "solo al siguiente hasta que no quede ninguno. Pausas y reanudas con Espacio."))
        sizer.Add(self.cb_tg_autoplay_voice, 0, wx.ALL, 5)

        # Precargar mensajes de voz no leídos en segundo plano al abrir un chat
        self.cb_tg_preload_voice = wx.CheckBox(
            panel,
            label=_("Descargar en segundo plano los mensajes de voz no leídos al entrar en un chat"),
            name=_("Precargar notas de voz no leídas en segundo plano"),
        )
        self.cb_tg_preload_voice.SetValue(bool(config.get("telegram", "preload_unread_voice", True)))
        self.cb_tg_preload_voice.SetHelpText(_(
            "Cuando abres un chat con notas de voz sin leer, las descarga y prepara en segundo plano para que al pulsar Espacio empiecen al instante."
        ))
        sizer.Add(self.cb_tg_preload_voice, 0, wx.ALL, 5)

        _n_cache, _b_cache = telegram_service.obtener_tamano_cache_voces()
        self.btn_tg_clear_voice_cache = wx.Button(
            panel,
            label=_("Borrar &caché de mensajes de voz descargados ({0})...").format(
                self._formatear_bytes_cache(_b_cache)
            ),
            name=_("Borrar caché de mensajes de voz descargados"),
        )
        self.btn_tg_clear_voice_cache.SetHelpText(_(
            "Elimina los archivos de notas de voz precargados y temporales acumulados para liberar espacio en disco."
        ))
        self.btn_tg_clear_voice_cache.Bind(wx.EVT_BUTTON, self._on_borrar_cache_voces)
        sizer.Add(self.btn_tg_clear_voice_cache, 0, wx.LEFT | wx.BOTTOM, 10)

        # Marcar mensajes como leídos al pasar el foco por ellos
        self.cb_tg_mark_read = wx.CheckBox(
            panel, label=_("Marcar los mensajes como leídos al pasar por ellos"),
            name=_("Marcar leídos al navegar"))
        self.cb_tg_mark_read.SetValue(bool(config.get("telegram", "mark_read_on_focus", True)))
        self.cb_tg_mark_read.SetToolTip(_(
            "Al situarte sobre un mensaje se marca como leído, y al salir se guarda hasta dónde llegaste."))
        sizer.Add(self.cb_tg_mark_read, 0, wx.ALL, 5)

        # Señalar "(nuevo)" delante de mensajes sin leer
        self.cb_tg_unread_marker = wx.CheckBox(
            panel, label=_("Señalar con \"(nuevo)\" los mensajes sin leer"),
            name=_("Marcar los mensajes sin leer"))
        self.cb_tg_unread_marker.SetValue(bool(config.get("telegram", "show_unread_marker", True)))
        sizer.Add(self.cb_tg_unread_marker, 0, wx.ALL, 5)

        # Fila separadora "Mensajes no leídos"
        self.cb_tg_unread_divider = wx.CheckBox(
            panel, label=_("Poner una marca \"Mensajes no leídos\" antes del primero sin leer"),
            name=_("Marca de mensajes no leídos"))
        self.cb_tg_unread_divider.SetValue(bool(config.get("telegram", "show_unread_divider", True)))
        self.cb_tg_unread_divider.SetToolTip(_(
            "Al abrir un chat con mensajes sin leer, inserta una línea separadora justo antes del primero que no has leído."))
        sizer.Add(self.cb_tg_unread_divider, 0, wx.ALL, 5)

        # Sincronizar TODO el historial al abrir
        self.cb_tg_sync_todo = wx.CheckBox(
            panel, label=_("Sincronizar TODO el historial al abrir un chat (traer todo del servidor)"),
            name=_("Sincronizar todo el historial al abrir"))
        self.cb_tg_sync_todo.SetValue(bool(config.get("telegram", "sincronizar_todo_al_abrir", False)))
        self.cb_tg_sync_todo.SetToolTip(_(
            "Al abrir un chat, trae todo su historial desde el servidor de Telegram. En chats muy grandes puede tardar más."))
        sizer.Add(self.cb_tg_sync_todo, 0, wx.ALL, 5)

        # Máximo de mensajes en caché
        sizer.Add(wx.StaticText(panel, label=_("Máximo de mensajes en caché por chat (0 = sin límite):")), 0, wx.LEFT | wx.TOP, 10)
        self.spin_max_tg_msgs = wx.SpinCtrl(panel, min=0, max=100000, initial=int(config.get("telegram", "max_messages_per_chat", 0)), name=_("Máximo de mensajes por chat de Telegram"))
        sizer.Add(self.spin_max_tg_msgs, 0, wx.LEFT | wx.BOTTOM, 10)

        # Botonera de acciones bajo la lista de chats
        self.cb_tg_buttons = wx.CheckBox(panel, label=_("Mostrar la botonera de acciones bajo la lista de chats"), name=_("Mostrar botonera de acciones en Telegram"))
        self.cb_tg_buttons.SetValue(bool(config.get("telegram", "show_action_buttons", False)))
        self.cb_tg_buttons.SetHelpText(_("Muestra u oculta botones rápidos debajo de la lista principal de chats en la ventana principal."))
        sizer.Add(self.cb_tg_buttons, 0, wx.LEFT | wx.BOTTOM, 10)

        # Modo de envío / nueva línea en la caja de mensaje
        sizer.Add(wx.StaticText(panel, label=_("Al escribir un mensaje en el chat:")), 0, wx.LEFT | wx.TOP, 10)
        self._tg_send_key_valores = ["ctrl_enter", "enter"]
        self.choice_tg_send_key = wx.Choice(
            panel,
            choices=[
                _("Ctrl+Intro envía, Intro añade nueva línea"),
                _("Intro envía, Ctrl+Intro añade nueva línea"),
            ],
            name=_("Tecla para enviar mensajes"),
        )
        send_mode = config.get("telegram", "send_key_mode", "ctrl_enter")
        self.choice_tg_send_key.SetSelection(
            self._tg_send_key_valores.index(send_mode)
            if send_mode in self._tg_send_key_valores
            else 0
        )
        self.choice_tg_send_key.SetHelpText(_(
            "Elige si prefieres enviar los mensajes con Ctrl+Intro y añadir nueva línea con Intro, o al revés."
        ))
        sizer.Add(self.choice_tg_send_key, 0, wx.LEFT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)
        return panel

    @staticmethod
    def _formatear_bytes_cache(num_bytes: int) -> str:
        val = float(max(0, int(num_bytes or 0)))
        for unidad in ("B", "KB", "MB", "GB"):
            if val < 1024.0 or unidad == "GB":
                return f"{int(val)} B" if unidad == "B" else f"{val:.1f} {unidad}"
            val /= 1024.0
        return "0 B"

    def _on_borrar_cache_voces(self, event):
        from app.services.telegram.telegram_service import telegram_service
        from .accessible_controls import confirmar
        from app.core.speech import speak, notificar
        n_archivos, n_bytes = telegram_service.obtener_tamano_cache_voces()
        if n_archivos <= 0:
            self.btn_tg_clear_voice_cache.SetLabel(
                _("Borrar &caché de mensajes de voz descargados (0 B)...")
            )
            notificar(_("La caché de mensajes descargados ya está vacía."))
            return
        tam_txt = self._formatear_bytes_cache(n_bytes)
        if confirmar(
            self,
            _("Se eliminarán {0} archivos temporales y notas de voz precargadas ({1}). Los archivos que descargaste manualmente en tu carpeta de descargas no se tocarán.\n\n¿Continuar?").format(
                n_archivos, tam_txt
            ),
            _("Borrar caché de mensajes descargados"),
        ) != wx.ID_YES:
            return
        borrados, liberados = telegram_service.borrar_cache_voces()
        _cant, restante = telegram_service.obtener_tamano_cache_voces()
        self.btn_tg_clear_voice_cache.SetLabel(
            _("Borrar &caché de mensajes de voz descargados ({0})...").format(
                self._formatear_bytes_cache(restante)
            )
        )
        speak(
            _("Caché borrada: {0} archivos eliminados ({1} liberados).").format(
                borrados, self._formatear_bytes_cache(liberados)
            ),
            interrupt=True,
        )

    def _panel_telegram_drive(self, parent) -> wx.Panel:
        """Subsección de Telegram: opciones de Telegram Drive (la nube personal)."""
        panel = wx.ScrolledWindow(parent)
        panel.SetScrollRate(0, 10)
        sizer = wx.BoxSizer(wx.VERTICAL)

        sizer.Add(wx.StaticText(panel, label=_(
            "Telegram Drive guarda tus archivos en un canal privado de Telegram (solo tuyo). Se "
            "abre desde el menú Telegram → «Telegram Drive (tu nube personal)...».")), 0, wx.ALL, 8)

        sizer.Add(wx.StaticText(panel, label=_("Carpeta de descargas de la nube (vacío = carpeta por defecto):")), 0, wx.ALL, 5)
        self.txt_tgdrive_downloads = AccessibleTextCtrl(
            panel, value=config.get("telegram_drive", "carpeta_descargas", ""),
            name=_("Carpeta de descargas de Telegram Drive"))
        sizer.Add(self.txt_tgdrive_downloads, 0, wx.EXPAND | wx.ALL, 5)

        sizer.Add(wx.StaticText(panel, label=_("Transferencias simultáneas (1 = una a una; hasta 10 a la vez):")), 0, wx.ALL, 5)
        self.spin_tgdrive_simult = wx.SpinCtrl(panel, min=1, max=10,
            initial=int(config.get("telegram_drive", "max_simultaneas", 1)),
            name=_("Transferencias simultáneas de Telegram Drive"))
        sizer.Add(self.spin_tgdrive_simult, 0, wx.LEFT | wx.BOTTOM, 10)

        sizer.Add(wx.StaticText(panel, label=_("Al repetirse un nombre al subir:")), 0, wx.ALL, 5)
        self._tgdrive_conf_valores = ["preguntar", "reemplazar", "ambos", "omitir"]
        self.choice_tgdrive_conflicto = wx.Choice(panel, choices=[
            _("Preguntar siempre"), _("Reemplazar"), _("Conservar ambos"), _("Omitir")],
            name=_("Política ante nombres repetidos"))
        pol = config.get("telegram_drive", "politica_conflicto", "preguntar")
        self.choice_tgdrive_conflicto.SetSelection(
            self._tgdrive_conf_valores.index(pol) if pol in self._tgdrive_conf_valores else 0)
        sizer.Add(self.choice_tgdrive_conflicto, 0, wx.LEFT | wx.BOTTOM, 10)

        sizer.Add(wx.StaticText(panel, label=_("Días que se conservan los elementos en la papelera (0 = para siempre):")), 0, wx.ALL, 5)
        self.spin_tgdrive_papelera = wx.SpinCtrl(panel, min=0, max=3650,
            initial=int(config.get("telegram_drive", "retencion_papelera_dias", 30)),
            name=_("Días de retención de la papelera de Telegram Drive"))
        sizer.Add(self.spin_tgdrive_papelera, 0, wx.LEFT | wx.BOTTOM, 10)

        self.cb_tgdrive_confirmar = wx.CheckBox(panel, label=_("Pedir confirmación antes de enviar a la papelera"),
            name=_("Confirmar borrado en Telegram Drive"))
        self.cb_tgdrive_confirmar.SetValue(bool(config.get("telegram_drive", "confirmar_borrado", True)))
        sizer.Add(self.cb_tgdrive_confirmar, 0, wx.LEFT | wx.BOTTOM, 10)

        self.cb_tgdrive_limpiar = wx.CheckBox(panel, label=_("Limpiar los archivos temporales al terminar cada transferencia"),
            name=_("Limpiar temporales de Telegram Drive"))
        self.cb_tgdrive_limpiar.SetValue(bool(config.get("telegram_drive", "limpiar_temporales", True)))
        sizer.Add(self.cb_tgdrive_limpiar, 0, wx.LEFT | wx.BOTTOM, 10)

        sizer.Add(wx.StaticText(panel, label=_("Anunciar el progreso cada (segundos):")), 0, wx.ALL, 5)
        self.spin_tgdrive_progreso = wx.SpinCtrl(panel, min=1, max=60,
            initial=int(config.get("telegram_drive", "frecuencia_progreso_seg", 5)),
            name=_("Frecuencia de anuncio de progreso de Telegram Drive"))
        sizer.Add(self.spin_tgdrive_progreso, 0, wx.LEFT | wx.BOTTOM, 10)

        sizer.Add(wx.StaticText(panel, label=_("Mostrar la ruta actual de Telegram Drive en:")), 0, wx.ALL, 5)
        self._tgdrive_ruta_valores = ["title", "status"]
        self.choice_tgdrive_ruta = wx.Choice(
            panel,
            choices=[_("Barra de título"), _("Barra de estado")],
            name=_("Dónde mostrar la ruta de Telegram Drive"),
        )
        ruta_en = config.get("telegram_drive", "mostrar_ruta_en", "title")
        self.choice_tgdrive_ruta.SetSelection(
            self._tgdrive_ruta_valores.index(ruta_en)
            if ruta_en in self._tgdrive_ruta_valores
            else 0
        )
        self.choice_tgdrive_ruta.SetHelpText(_(
            "Elige si prefieres consultar la carpeta o vista actual de Telegram Drive en la barra de título o en la barra de estado."
        ))
        sizer.Add(self.choice_tgdrive_ruta, 0, wx.LEFT | wx.BOTTOM, 10)

        self.cb_tgdrive_cifrado = wx.CheckBox(
            panel,
            label=_("Cifrar los archivos antes de subirlos a Telegram Drive (AES-256)"),
            name=_("Cifrar archivos de Telegram Drive"),
        )
        self.cb_tgdrive_cifrado.SetValue(bool(config.get("telegram_drive", "cifrado", False)))
        self.cb_tgdrive_cifrado.SetHelpText(_(
            "Cifra localmente cada archivo antes de subirlo al canal privado de Telegram y lo descifra automáticamente al descargarlo."
        ))
        sizer.Add(self.cb_tgdrive_cifrado, 0, wx.LEFT | wx.BOTTOM, 8)

        sizer.Add(wx.StaticText(panel, label=_("Clave de cifrado de Telegram Drive (necesaria para descifrar después):")), 0, wx.ALL, 5)
        from app.core.security import security
        clave_guardada = security.obtener_credencial("telegram_drive", "encryption_key") or ""
        self.txt_tgdrive_clave = AccessibleTextCtrl(
            panel,
            value=clave_guardada,
            style=wx.TE_PASSWORD,
            name=_("Clave de cifrado de Telegram Drive"),
            ayuda_texto=_(
                "Contraseña que se usará para cifrar al subir y descifrar al descargar en Telegram Drive. "
                "Guárdala también con «Exportar copia de seguridad» o en un lugar seguro."
            ),
        )
        sizer.Add(self.txt_tgdrive_clave, 0, wx.EXPAND | wx.ALL, 5)

        panel.SetSizer(sizer)
        return panel
