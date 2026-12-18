# -*- coding: utf-8 -*-
"""
Ventana principal de TelegramAccess.
Diseñada al 100% para el manejo ágil por teclado y lectores de pantalla (NVDA / JAWS).
"""

import os
import logging
import json
from pathlib import Path
import webbrowser
import wx
import wx.adv
from datetime import datetime

from app.core.version import APP_VERSION, APP_NAME
from app.core.config_manager import config, limite_render
from app.core.database import db
from app.core.speech import speak, notificar, notificar_inclusivo
from app.core.event_bus import event_bus
from app.core.task_manager import task_manager
from app.core.privacy import abrir_url
from app.core.plantillas import definicion, pulir_lectura
from .ui_helpers import formatear_tiempo_relativo, evento_sonido_media, normalizar_para_letra, navegar_por_letra_lista
from app.services.telegram.telegram_service import telegram_service
from app.services.media_player.player_service import player_service

from .accessible_controls import (
    AccessibleListCtrl, CustomTextEntryDialog,
    mostrar_info, mostrar_error, confirmar
)
from .shortcut_manager import shortcut_manager
from .preferences_dialog import PreferencesDialog
from .shortcuts_editor import ShortcutsEditorDialog
from .sound_test_dialog import SoundTestDialog
from .tgdrive_window import TelegramDriveFrame
from .telegram_views import (
    TelegramLoginDialog, TelegramConversationDialog,
    TelegramProfileDialog, TelegramSessionsDialog,
    TelegramCarpetasDialog, TelegramHistoriasDialog,
    TelegramChatsSugeridosDialog, TelegramPrivacidadGlobalDialog,
    TelegramAjustesCuentaDialog, TelegramMediosChatDialog,
    TelegramAdminDialog, TelegramPropiedadesDialog
)

log = logging.getLogger(__name__)


class MainFrame(wx.Frame):
    def __init__(self):
        super().__init__(None, title=f"{APP_NAME} {APP_VERSION}", size=(980, 680))
        self.Center()

        self.active_account_id = None
        self.active_timeline_type = "all"
        self.lista_items_db_ids = []
        self._chats_cache = {}
        self._carpetas_cache = []
        self._tb_icon = None
        self._convs_abiertas = {}
        self._drive_frames = {}
        self._pendiente_refresco_arbol = False
        self._pendiente_refresco_lista = False
        self._pendiente_chat_objetivo = None
        self._tree_estructura = None
        self._tree_nodes = {}

        self._init_ui()
        self._crear_menus()
        self._aplicar_atajos()
        self._suscribir_eventos()
        self._iniciar_servicios()

        # Limpiar cualquier residuo de bloqueo de actualización previa
        try:
            from app.core.paths import ROOT_DIR
            lock_p = Path(ROOT_DIR) / "_actualizando.lock"
            if lock_p.exists():
                lock_p.unlink()
        except Exception:
            pass

        # Comprobar actualizaciones al inicio si está habilitado
        if config.get("general", "check_updates_on_start", True):
            wx.CallLater(4000, lambda: self._on_buscar_actualizaciones(silencioso=True))

        # Asegurar que la ventana tome primer plano y foco inicial en los chats
        wx.CallLater(150, self.poner_foco_inicial)
        wx.CallLater(500, self.poner_foco_inicial)

        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_ACTIVATE, self._on_activar_main)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_main_char_hook)

    def _puede_refrescar_ui_ahora(self) -> bool:
        """Indica si la ventana principal está activa al frente y puede repintar árbol/lista sin
        perturbar al lector de pantalla en una conversación abierta, Drive u otra ventana."""
        if not self:
            return False
        try:
            if not self.IsShownOnScreen() or not self.IsEnabled() or not self.IsActive():
                return False
            win_fg = wx.GetActiveWindow()
            if win_fg is not None and win_fg is not self:
                return False
        except Exception:
            return False
        return True

    def _solicitar_refresco_ui(self, arbol: bool = True, lista: bool = True, chat_id_objetivo=None):
        """Refresca árbol y lista si MainFrame está al frente; si no, pospone hasta que vuelva el foco."""
        if not self:
            return
        if chat_id_objetivo is not None:
            self._pendiente_chat_objetivo = chat_id_objetivo
        if not self._puede_refrescar_ui_ahora():
            if arbol:
                self._pendiente_refresco_arbol = True
            if lista:
                self._pendiente_refresco_lista = True
            return
        obj = self._pendiente_chat_objetivo if chat_id_objetivo is None else chat_id_objetivo
        self._pendiente_refresco_arbol = False
        self._pendiente_refresco_lista = False
        self._pendiente_chat_objetivo = None
        if arbol:
            self._construir_arbol(preservar_seleccion=True)
        if lista:
            self._cargar_listado_chats(preservar_foco=True, chat_id_objetivo=obj, silencioso=True)

    def _aplicar_refresco_pendiente(self):
        if not self or not self._puede_refrescar_ui_ahora():
            return
        arbol = getattr(self, "_pendiente_refresco_arbol", False)
        lista = getattr(self, "_pendiente_refresco_lista", False)
        obj = getattr(self, "_pendiente_chat_objetivo", None)
        if not arbol and not lista:
            return
        self._pendiente_refresco_arbol = False
        self._pendiente_refresco_lista = False
        self._pendiente_chat_objetivo = None
        if arbol:
            self._construir_arbol(preservar_seleccion=True)
        if lista:
            self._cargar_listado_chats(preservar_foco=True, chat_id_objetivo=obj, silencioso=True)

    def _on_activar_main(self, event):
        event.Skip()
        if event.GetActive():
            wx.CallAfter(self._restaurar_foco_main)
            wx.CallAfter(self._aplicar_refresco_pendiente)

    def _restaurar_foco_main(self):
        if not self or not self.IsEnabled() or not self.IsActive():
            return
        foco = wx.Window.FindFocus()
        if foco is None or foco is self:
            if getattr(self, "lista_items", None):
                self.lista_items.SetFocus()

    def _on_main_char_hook(self, event):
        code = event.GetKeyCode()
        mods = event.GetModifiers()
        if code == wx.WXK_F1 and mods == wx.MOD_NONE:
            self._on_ver_manual(None)
            return
        if code == wx.WXK_F1 and mods == wx.MOD_CONTROL:
            self._on_ver_teclas(None)
            return
        if code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and mods == wx.MOD_ALT:
            if wx.Window.FindFocus() is self.lista_items:
                self._abrir_propiedades_seleccionado()
                return
        if code in (wx.WXK_LEFT, wx.WXK_RIGHT) and (mods & wx.MOD_ALT) == 0:
            foco = wx.Window.FindFocus()
            if not isinstance(foco, wx.TextCtrl):
                if player_service.manejar_flecha_audio(
                    es_derecha=(code == wx.WXK_RIGHT),
                    ctrl=bool(mods & wx.MOD_CONTROL),
                    shift=bool(mods & wx.MOD_SHIFT),
                ):
                    return
        event.Skip()

    def poner_foco_inicial(self):
        """Asigna el foco y pasa la aplicación al primer plano."""
        if not self:
            return
        if (any(bool(c) for c in getattr(self, "_convs_abiertas", {}).values())
                or any(bool(d) for d in getattr(self, "_drive_frames", {}).values())):
            return
        win_fg = wx.GetActiveWindow()
        if win_fg is not None and win_fg is not self:
            return
        try:
            from app.ui.wx_plataforma import forzar_primer_plano
            forzar_primer_plano(self)
        except Exception:
            pass

        if hasattr(self, "lista_items") and self.lista_items:
            self.lista_items.SetFocus()
            if self.lista_items.GetItemCount() > 0:
                if self.lista_items.GetSelectedItemCount() == 0:
                    self.lista_items.Select(0)
                    self.lista_items.Focus(0)
        elif hasattr(self, "tree_nav") and self.tree_nav:
            self.tree_nav.SetFocus()

    def _init_ui(self):
        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        # Splitter principal: Árbol a la izquierda, Lista de chats al centro
        splitter = wx.SplitterWindow(panel, style=wx.SP_LIVE_UPDATE | wx.SP_3D)

        # 1. Panel de navegación (Árbol)
        panel_nav = wx.Panel(splitter)
        sizer_nav = wx.BoxSizer(wx.VERTICAL)
        lbl_nav = wx.StaticText(panel_nav, label=_("Árbol de navegación (Alt+1):"))
        self.tree_nav = wx.TreeCtrl(
            panel_nav,
            style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT | wx.TR_SINGLE,
            name=_("Árbol de navegación de Telegram")
        )
        self.tree_nav.ayuda_texto = _(
            "Árbol de cuentas, categorías y carpetas. Muévete con flechas arriba y abajo para filtrar la lista de chats. Pulsa Alt+2 para pasar a los chats y F5 para sincronizar."
        )
        sizer_nav.Add(lbl_nav, 0, wx.ALL, 4)
        sizer_nav.Add(self.tree_nav, 1, wx.EXPAND)
        panel_nav.SetSizer(sizer_nav)

        # 2. Panel central (Lista de chats)
        panel_lista = wx.Panel(splitter)
        sizer_lista = wx.BoxSizer(wx.VERTICAL)
        self.lbl_lista = wx.StaticText(panel_lista, label=_("Chats de Telegram (Alt+2):"))
        self.lista_items = AccessibleListCtrl(
            panel_lista,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL,
            name=_("Lista de chats"),
            ayuda_texto=_(
                "Lista de chats. Escribe una letra para saltar a un chat por su nombre, pulsa Intro para abrir la conversación, Alt+Intro para ver sus propiedades, F5 para actualizar desde Telegram, Ctrl+M para marcar leído/no leído, Ctrl+B para fijar, Supr para salir o borrar, y Aplicaciones o Mayús+F10 para ver todas las acciones."
            )
        )
        sizer_lista.Add(self.lbl_lista, 0, wx.ALL, 4)
        sizer_lista.Add(self.lista_items, 1, wx.EXPAND)
        panel_lista.SetSizer(sizer_lista)

        splitter.SplitVertically(panel_nav, panel_lista, 280)
        main_sizer.Add(splitter, 1, wx.EXPAND)

        # Barra de estado
        self.status_bar = self.CreateStatusBar(2)
        self.status_bar.SetStatusWidths([-3, -1])
        self.status_bar.SetStatusText(_("Listo."), 0)

        panel.SetSizer(main_sizer)

        # Eventos de controles
        self.tree_nav.Bind(wx.EVT_TREE_SEL_CHANGED, self._on_tree_selection)
        self.lista_items.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_chat_activated)
        self.lista_items.Bind(wx.EVT_CONTEXT_MENU, self._on_context_menu)
        self.lista_items.Bind(wx.EVT_KEY_DOWN, self._on_list_key_down)
        self.lista_items.Bind(wx.EVT_CHAR, self._on_list_char)

        # Temporizador para refresco periódico
        self.timer_sync = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_timer_sync, self.timer_sync)
        intervalo = max(10, int(config.get("telegram", "update_interval", 60))) * 1000
        self.timer_sync.Start(intervalo)

    def _crear_menus(self):
        menubar = wx.MenuBar()

        # --- ARCHIVO ---
        menu_archivo = wx.Menu()
        item_login = menu_archivo.Append(wx.ID_ANY, _("Iniciar sesión en Telegram...\tCtrl+Shift+L"), _("Conectar una cuenta de Telegram"))
        self.Bind(wx.EVT_MENU, self._on_login, item_login)

        item_cuentas = menu_archivo.Append(wx.ID_ANY, _("Gestionar cuentas..."), _("Ver o eliminar cuentas guardadas"))
        self.Bind(wx.EVT_MENU, self._on_gestionar_cuentas, item_cuentas)

        item_logout = menu_archivo.Append(wx.ID_ANY, _("Cerrar sesión de la cuenta activa..."), _("Cerrar sesión de Telegram"))
        self.Bind(wx.EVT_MENU, self._on_logout, item_logout)

        menu_archivo.AppendSeparator()
        item_exportar_cfg = menu_archivo.Append(wx.ID_ANY, _("Exportar copia de seguridad (migración)..."), _("Exportar configuración, api_id, api_hash y sesiones a otro ordenador"))
        self.Bind(wx.EVT_MENU, self._on_exportar_copia, item_exportar_cfg)
        item_importar_cfg = menu_archivo.Append(wx.ID_ANY, _("Importar copia de seguridad..."), _("Restaurar configuración y credenciales desde una copia"))
        self.Bind(wx.EVT_MENU, self._on_importar_copia, item_importar_cfg)

        menu_archivo.AppendSeparator()
        item_salir = menu_archivo.Append(wx.ID_EXIT, _("Salir\tAlt+F4"), _("Cerrar la aplicación"))
        self.Bind(wx.EVT_MENU, self._on_menu_salir, item_salir)

        menubar.Append(menu_archivo, _("&Archivo"))

        # --- EDICIÓN ---
        menu_edicion = wx.Menu()
        item_prefs = menu_edicion.Append(wx.ID_PREFERENCES, _("Preferencias...\tCtrl+P"), _("Configurar TelegramAccess"))
        self.Bind(wx.EVT_MENU, self._on_preferencias, item_prefs)

        menubar.Append(menu_edicion, _("&Edición"))

        # --- VER ---
        menu_ver = wx.Menu()
        item_refrescar = menu_ver.Append(wx.ID_REFRESH, _("Actualizar lista de chats\tF5"), _("Recargar chats del servidor"))
        self.Bind(wx.EVT_MENU, self._on_refrescar_chats, item_refrescar)

        item_marcar_todo = menu_ver.Append(wx.ID_ANY, _("Marcar todos los chats como leídos"), _("Poner el contador de no leídos a cero"))
        self.Bind(wx.EVT_MENU, self._on_marcar_todos_leidos, item_marcar_todo)

        menu_ver.AppendSeparator()
        item_ir_arbol = menu_ver.Append(wx.ID_ANY, _("Ir al árbol de navegación\tAlt+1"), _("Enfocar el árbol"))
        self.Bind(wx.EVT_MENU, lambda e: self.tree_nav.SetFocus(), item_ir_arbol)

        item_ir_lista = menu_ver.Append(wx.ID_ANY, _("Ir a la lista de chats\tAlt+2"), _("Enfocar la lista de chats"))
        self.Bind(wx.EVT_MENU, lambda e: self.lista_items.SetFocus(), item_ir_lista)

        menu_ver.AppendSeparator()

        # Submenú Modelo de lectura de chats
        self._sub_modelos_chats = wx.Menu()
        self._poblar_submenu_modelos(self._sub_modelos_chats, "telegram_chat", self._aplicar_preset_chat)
        menu_ver.AppendSubMenu(self._sub_modelos_chats, _("Modelo de lectura de chats"))

        # Submenú Modelo de lectura de mensajes
        self._sub_modelos_msgs = wx.Menu()
        self._poblar_submenu_modelos(self._sub_modelos_msgs, "telegram_message", self._aplicar_preset_msg)
        menu_ver.AppendSubMenu(self._sub_modelos_msgs, _("Modelo de lectura de mensajes"))

        menubar.Append(menu_ver, _("&Ver"))

        # --- TELEGRAM ---
        menu_tg = wx.Menu()
        item_perfil = menu_tg.Append(wx.ID_ANY, _("Mi perfil..."), _("Ver y editar tu perfil de Telegram"))
        self.Bind(wx.EVT_MENU, self._on_tg_perfil, item_perfil)

        item_sesiones = menu_tg.Append(wx.ID_ANY, _("Sesiones activas..."), _("Ver y cerrar sesiones de Telegram"))
        self.Bind(wx.EVT_MENU, self._on_tg_sesiones, item_sesiones)

        item_buscar_chats = menu_tg.Append(wx.ID_ANY, _("Buscar usuarios, grupos y canales...\tCtrl+Shift+S"), _("Buscar por nombre o @usuario"))
        self.Bind(wx.EVT_MENU, self._on_tg_buscar_chats, item_buscar_chats)

        item_buscar_msg = menu_tg.Append(wx.ID_ANY, _("Búsqueda global de mensajes...\tCtrl+Shift+F"), _("Buscar mensajes en todos los chats"))
        self.Bind(wx.EVT_MENU, self._on_tg_buscar_global, item_buscar_msg)

        item_buscar_canales = menu_tg.Append(wx.ID_ANY, _("Buscar publicaciones de canales por hashtag...\tCtrl+Shift+K"), _("Buscar en canales públicos"))
        self.Bind(wx.EVT_MENU, self._on_tg_buscar_canales, item_buscar_canales)

        item_guardados = menu_tg.Append(wx.ID_ANY, _("Mensajes guardados...\tCtrl+Shift+G"), _("Abrir tu chat de Mensajes guardados"))
        self.Bind(wx.EVT_MENU, self._on_tg_guardados, item_guardados)

        item_priv = menu_tg.Append(wx.ID_ANY, _("Privacidad..."), _("Ajustar quién ve tu información"))
        self.Bind(wx.EVT_MENU, self._on_tg_privacidad, item_priv)

        item_priv_glob = menu_tg.Append(wx.ID_ANY, _("Privacidad global..."), _("Archivar chats nuevos, hora de lectura..."))
        self.Bind(wx.EVT_MENU, self._on_tg_privacidad_global, item_priv_glob)

        item_ajustes = menu_tg.Append(wx.ID_ANY, _("Ajustes de cuenta..."), _("Autodestrucción por inactividad, número..."))
        self.Bind(wx.EVT_MENU, self._on_tg_ajustes_cuenta, item_ajustes)

        item_block = menu_tg.Append(wx.ID_ANY, _("Usuarios bloqueados..."), _("Ver y desbloquear contactos"))
        self.Bind(wx.EVT_MENU, self._on_tg_bloqueados, item_block)

        item_carpetas = menu_tg.Append(wx.ID_ANY, _("Carpetas..."), _("Gestionar carpetas de chats"))
        self.Bind(wx.EVT_MENU, self._on_tg_carpetas, item_carpetas)

        item_frecuentes = menu_tg.Append(wx.ID_ANY, _("Chats frecuentes..."), _("Tus chats más usados"))
        self.Bind(wx.EVT_MENU, self._on_tg_frecuentes, item_frecuentes)

        item_resumen = menu_tg.Append(wx.ID_ANY, _("Resumen de Telegram\tCtrl+Shift+T"), _("Total de chats y contactos"))
        self.Bind(wx.EVT_MENU, self._on_tg_resumen, item_resumen)

        item_historias = menu_tg.Append(wx.ID_ANY, _("Historias..."), _("Ver y publicar historias"))
        self.Bind(wx.EVT_MENU, self._on_tg_historias, item_historias)

        item_2fa = menu_tg.Append(wx.ID_ANY, _("Verificación en dos pasos (2FA)..."), _("Contraseña en la nube"))
        self.Bind(wx.EVT_MENU, self._on_tg_2fa, item_2fa)

        menu_tg.AppendSeparator()

        item_unir = menu_tg.Append(
            wx.ID_ANY,
            _("Abrir chat o unirse por enlace..."),
            _("Abrir una conversación o unirse a un grupo, canal o carpeta mediante enlace o @usuario"),
        )
        self.Bind(wx.EVT_MENU, self._on_tg_unirse, item_unir)

        item_crear_grupo = menu_tg.Append(wx.ID_ANY, _("Crear grupo..."), _("Crear un nuevo grupo"))
        self.Bind(wx.EVT_MENU, self._on_tg_crear_grupo, item_crear_grupo)

        item_crear_super = menu_tg.Append(wx.ID_ANY, _("Crear supergrupo..."), _("Crear supergrupo con temas/foros"))
        self.Bind(wx.EVT_MENU, self._on_tg_crear_supergrupo, item_crear_super)

        item_crear_canal = menu_tg.Append(wx.ID_ANY, _("Crear canal..."), _("Crear un canal de difusión"))
        self.Bind(wx.EVT_MENU, self._on_tg_crear_canal, item_crear_canal)

        menu_tg.AppendSeparator()
        item_drive_m = menu_tg.Append(wx.ID_ANY, _("Telegram Drive (tu nube personal)...\tCtrl+Shift+U"), _("Abrir el explorador de archivos en la nube"))
        self.Bind(wx.EVT_MENU, self._on_tg_drive, item_drive_m)

        menubar.Append(menu_tg, _("&Telegram"))

        # --- HERRAMIENTAS ---
        menu_herramientas = wx.Menu()

        item_teclas_h = menu_herramientas.Append(wx.ID_ANY, _("Personalizar atajos de teclado..."), _("Editar los atajos de teclado de la aplicación"))
        self.Bind(wx.EVT_MENU, self._on_personalizar_teclas, item_teclas_h)

        item_snippets = menu_herramientas.Append(wx.ID_ANY, _("Fragmentos de texto (snippets)...\tCtrl+Shift+J"), _("Gestionar fragmentos de texto reutilizables"))
        self.Bind(wx.EVT_MENU, self._on_snippets, item_snippets)

        item_plantillas = menu_herramientas.Append(wx.ID_ANY, _("Plantillas de lectura y columnas..."), _("Personalizar columnas y formato de lectura de mensajes y chats"))
        self.Bind(wx.EVT_MENU, self._on_plantillas, item_plantillas)

        menu_herramientas.AppendSeparator()

        item_sonidos = menu_herramientas.Append(wx.ID_ANY, _("Probar efectos de sonido..."), _("Comprobar sonidos del sistema"))
        self.Bind(wx.EVT_MENU, lambda e: SoundTestDialog(self).ShowModal(), item_sonidos)

        menu_herramientas.AppendSeparator()

        item_descargas = menu_herramientas.Append(wx.ID_ANY, _("Abrir carpeta de descargas..."), _("Abrir la carpeta donde se descargan los archivos"))
        self.Bind(wx.EVT_MENU, self._on_abrir_carpeta_descargas, item_descargas)

        item_data = menu_herramientas.Append(wx.ID_ANY, _("Abrir carpeta de datos de la aplicación..."), _("Abrir la carpeta con la configuración y base de datos"))
        self.Bind(wx.EVT_MENU, self._on_abrir_carpeta_datos, item_data)

        item_logs = menu_herramientas.Append(wx.ID_ANY, _("Abrir carpeta de registros (logs)..."), _("Ver los archivos de registro y diagnóstico de la aplicación"))
        self.Bind(wx.EVT_MENU, self._on_abrir_carpeta_logs, item_logs)

        menubar.Append(menu_herramientas, _("&Herramientas"))

        # --- AYUDA ---
        menu_ayuda = wx.Menu()
        item_manual = menu_ayuda.Append(wx.ID_HELP, _("Manual de usuario\tF1"), _("Abrir el manual completo"))
        self.Bind(wx.EVT_MENU, self._on_ver_manual, item_manual)

        item_ver_teclas = menu_ayuda.Append(wx.ID_ANY, _("Teclas de la aplicación\tCtrl+F1"), _("Listado de atajos"))
        self.Bind(wx.EVT_MENU, self._on_ver_teclas, item_ver_teclas)

        menu_ayuda.AppendSeparator()
        item_actualizaciones = menu_ayuda.Append(wx.ID_ANY, _("Buscar actualizaciones..."), _("Comprobar si hay una nueva versión de TelegramAccess"))
        self.Bind(wx.EVT_MENU, self._on_buscar_actualizaciones, item_actualizaciones)

        menu_ayuda.AppendSeparator()
        item_cafe = menu_ayuda.Append(wx.ID_ANY, _("Invitar a un café (Donaciones)..."), _("Apoyar el desarrollo del software libre"))
        self.Bind(wx.EVT_MENU, lambda e: abrir_url("https://www.paypal.com/paypalme/hjbcdonaciones?country.x=ES&locale.x=es_ES"), item_cafe)

        item_acerca = menu_ayuda.Append(wx.ID_ABOUT, _("Acerca de Telegram Accesible..."), _("Créditos y versión"))
        self.Bind(wx.EVT_MENU, self._on_acerca_de, item_acerca)

        menubar.Append(menu_ayuda, _("A&yuda"))

        self.SetMenuBar(menubar)

    def _aplicar_atajos(self):
        mapa = {
            "actualizar_buffer": self._on_refrescar_chats,
            "buscar_global": self._on_tg_buscar_global,
            "leer_barra_estado": lambda e: speak(self.status_bar.GetStatusText(0), interrupt=True),
            "cuenta_siguiente": self._on_cuenta_siguiente,
            "cuenta_anterior": self._on_cuenta_anterior,
            "preferencias": self._on_preferencias,
            "tg_abrir_chat": self._on_abrir_chat_actual,
            "tg_marcar_leido": self._on_toggle_leido,
            "tg_fijar_chat": self._on_toggle_fijar,
            "tg_drive": self._on_tg_drive,
            "tg_buscar_chats": self._on_tg_buscar_chats,
            "tg_buscar_canales": self._on_tg_buscar_canales,
            "tg_guardados": self._on_tg_guardados,
            "tg_mi_perfil": self._on_tg_perfil,
            "tg_resumen": self._on_tg_resumen,
            # Reproductores
            "media_play_pausa": lambda e: player_service.alternar_pausa(),
            "media_detener": lambda e: player_service.detener_con_aviso(),
            "media_avanzar": lambda e: player_service.avanzar(),
            "media_retroceder": lambda e: player_service.retroceder(),
            "media_subir_volumen": lambda e: player_service.subir_volumen(),
            "media_bajar_volumen": lambda e: player_service.bajar_volumen(),
            "media_subir_velocidad": lambda e: player_service.subir_velocidad(),
            "media_bajar_velocidad": lambda e: player_service.bajar_velocidad(),
            "media_velocidad_rapida": lambda e: player_service.alternar_velocidad_rapida(),
            "media_velocidad_15": lambda e: player_service.alternar_velocidad_preset(1.5),
            "media_velocidad_20": lambda e: player_service.alternar_velocidad_preset(2.0),
        }
        self.SetAcceleratorTable(shortcut_manager.construir_tabla(self, mapa))

    def _suscribir_eventos(self):
        event_bus.subscribe("telegram_new_message", self._on_tg_evt_nuevo_mensaje)
        event_bus.subscribe("telegram_message_edited", self._on_tg_evt_mensaje_editado)
        event_bus.subscribe("telegram_messages_deleted", self._on_tg_evt_mensajes_borrados)
        event_bus.subscribe("telegram_chat_updated", self._on_tg_evt_chat_actualizado)
        event_bus.subscribe("telegram_typing", self._on_tg_evt_typing)
        event_bus.subscribe("telegram_user_status", self._on_tg_evt_user_status)
        event_bus.subscribe("tgdrive_share_promoted", self._on_tg_evt_share_promoted)

    def _iniciar_servicios(self):
        # Cargar cuentas de Telegram desde la base de datos
        self._construir_arbol()
        if not self.active_account_id:
            # Si no hay cuentas, avisar amablemente
            wx.CallLater(600, lambda: notificar(_("No hay cuentas de Telegram conectadas. Vaya al menú Archivo para Iniciar sesión.")))
        else:
            self._sincronizar_en_segundo_plano(self.active_account_id, manual=False)
            try:
                from app.services.tgdrive.tgdrive_sync import tgdrive_sync
                tgdrive_sync.iniciar_planificador()
            except Exception:
                pass

    def _sincronizar_en_segundo_plano(self, account_id: int, manual: bool = False):
        if not account_id:
            return

        def _worker():
            try:
                if manual:
                    wx.CallAfter(lambda: self.status_bar.SetStatusText(_("Sincronizando chats de Telegram..."), 0))
                telegram_service.obtener_cliente(account_id)
                n = telegram_service.cargar_chats(account_id, limit=0)
                log.info(f"Sincronizados {n} chats para la cuenta {account_id}.")
                try:
                    if db.query_one("SELECT 1 FROM tgdrive_share_pending WHERE account_id = ? LIMIT 1", (account_id,)):
                        from app.services.tgdrive.tgdrive_service import tgdrive_service
                        promos = tgdrive_service.procesar_promociones_pendientes(account_id, tg_svc=telegram_service)
                        if promos:
                            noms = ", ".join(x.get("nombre") or str(x.get("user_id")) for x in promos)
                            wx.CallAfter(
                                notificar_inclusivo,
                                _("Permisos de escritura en nube concedidos automáticamente a: {0}.").format(noms),
                                titulo=_("Permisos de nube compartida"),
                                sonido="tgdrive_share_promoted",
                            )
                except Exception:
                    pass
                try:
                    if db.query_one("SELECT 1 FROM tgdrive_drives WHERE account_id = ? AND role_status = 'read' LIMIT 1", (account_id,)):
                        from app.services.tgdrive.tgdrive_service import tgdrive_service
                        concedidas = tgdrive_service.verificar_permisos_nubes_compartidas(account_id, tg_svc=telegram_service)
                        if concedidas:
                            noms_n = ", ".join(f"«{x.get('drive_name') or ''}»" for x in concedidas)
                            wx.CallAfter(
                                notificar_inclusivo,
                                _("Ya tienes permisos de lectura y escritura (subir y eliminar archivos) en {0}.").format(noms_n),
                                titulo=_("Permisos de nube compartida"),
                                sonido="tgdrive_write_granted",
                            )
                except Exception:
                    pass

                def _ui():
                    if not self:
                        return
                    self._solicitar_refresco_ui(arbol=True, lista=True)
                    if self._puede_refrescar_ui_ahora():
                        self.status_bar.SetStatusText(_("Listo. {0} chats sincronizados.").format(n), 0)
                    if manual:
                        speak(_("{0} chats actualizados.").format(n), interrupt=False)
                wx.CallAfter(_ui)
            except Exception as e:
                log.error(f"Error sincronizando chats: {e}")
                wx.CallAfter(
                    lambda: self.status_bar.SetStatusText(_("Error al sincronizar chats."), 0)
                    if self and self._puede_refrescar_ui_ahora() else None
                )

        import threading
        threading.Thread(target=_worker, daemon=True, name=f"SyncChats-{account_id}").start()

    def _on_refrescar_chats(self, event=None):
        if self.active_account_id:
            speak(_("Actualizando chats..."), interrupt=True)
            self._sincronizar_en_segundo_plano(self.active_account_id, manual=True)
        else:
            self._cargar_listado_chats()
            speak(_("Sin cuentas conectadas."), interrupt=True)

    # --- NAVEGACIÓN Y ÁRBOL ---
    def _construir_arbol(self, preservar_seleccion: bool = False):
        acc_prev = self.active_account_id if preservar_seleccion else None
        buf_prev = self.active_timeline_type if preservar_seleccion else None

        cuentas = db.query("SELECT id, name FROM accounts WHERE service_id = 'telegram' AND active = 1 ORDER BY position, id")

        buffer_labels = [
            ("all", _("Todos los chats")),
            ("unread", _("No leídos")),
            ("private", _("Usuarios")),
            ("bot", _("Bots")),
            ("group", _("Grupos")),
            ("supergroup", _("Supergrupos")),
            ("channel", _("Canales")),
            ("archived", _("Archivados")),
            ("contacts", _("Contactos")),
        ]

        modelo_cuentas = []
        estructura = []
        for acc_id, acc_name in cuentas:
            fila = db.query_one(
                "SELECT COALESCE(SUM(unread_count), 0) FROM telegram_chats WHERE account_id = ? AND COALESCE(archived, 0) = 0",
                (acc_id,),
            )
            no_leidos = fila[0] if fila else 0
            badge = _(" ({0} sin leer)").format(no_leidos) if no_leidos > 0 else ""
            acc_txt = f"{acc_name}{badge}"

            buffers_acc = []
            for b_id, b_label in buffer_labels:
                extra_cond = " AND COALESCE(archived, 0) = 0"
                params = [acc_id]
                if b_id == "unread":
                    extra_cond += " AND unread_count > 0"
                elif b_id == "archived":
                    extra_cond = " AND COALESCE(archived, 0) = 1"
                elif b_id in ("private", "bot", "group", "supergroup", "channel"):
                    extra_cond += " AND chat_type = ?"
                    params.append(b_id)

                if b_id == "contacts":
                    f_c = db.query_one("SELECT COUNT(*) FROM telegram_contacts WHERE account_id = ?", (acc_id,))
                    tot = f_c[0] if f_c else 0
                    b_txt = f"{b_label} ({tot})" if tot > 0 else b_label
                elif b_id == "unread":
                    f_c = db.query_one(
                        "SELECT COUNT(*), COALESCE(SUM(unread_count), 0) FROM telegram_chats WHERE account_id = ? AND COALESCE(archived, 0) = 0 AND unread_count > 0",
                        (acc_id,),
                    )
                    tot_chats, tot_msgs = f_c if f_c else (0, 0)
                    if tot_msgs > 0:
                        b_txt = _("{0} ({1} chats, {2} sin leer)").format(b_label, tot_chats, tot_msgs)
                    elif tot_chats > 0:
                        b_txt = f"{b_label} ({tot_chats})"
                    else:
                        b_txt = b_label
                else:
                    f_c = db.query_one(
                        f"SELECT COUNT(*), COALESCE(SUM(unread_count), 0) FROM telegram_chats WHERE account_id = ?{extra_cond}",
                        tuple(params)
                    )
                    tot_chats, tot_msgs = f_c if f_c else (0, 0)
                    if tot_msgs > 0:
                        b_txt = _("{0} ({1} chats, {2} sin leer)").format(b_label, tot_chats, tot_msgs)
                    elif tot_chats > 0:
                        b_txt = f"{b_label} ({tot_chats})"
                    else:
                        b_txt = b_label
                buffers_acc.append((b_id, b_txt))

            carpetas = db.query("SELECT folder_id, title FROM telegram_folders WHERE account_id = ? ORDER BY folder_id", (acc_id,))
            carpetas_acc = [(f"folder:{f_id}", _("Carpeta: {0}").format(f_title)) for f_id, f_title in carpetas]
            estructura.append((acc_id, tuple(f_id for f_id, _ft in carpetas)))
            modelo_cuentas.append((acc_id, acc_txt, buffers_acc, carpetas_acc))

        estructura_actual = tuple(estructura)
        # Si solo cambiaron contadores/etiquetas manteniendo cuentas y carpetas intactas,
        # actualizar textos en el sitio evita DeleteAllItems() + SelectItem() y los saltos de foco.
        if (preservar_seleccion
                and estructura_actual == getattr(self, "_tree_estructura", None)
                and getattr(self, "_tree_nodes", None)
                and (not cuentas or ("buffer", acc_prev, buf_prev) in self._tree_nodes)):
            nodos = self._tree_nodes
            if all(it.IsOk() for it in nodos.values()):
                for acc_id, acc_txt, buffers_acc, carpetas_acc in modelo_cuentas:
                    it_acc = nodos.get(("account", acc_id))
                    if it_acc and self.tree_nav.GetItemText(it_acc) != acc_txt:
                        self.tree_nav.SetItemText(it_acc, acc_txt)
                    for b_id, b_txt in buffers_acc + carpetas_acc:
                        it_b = nodos.get(("buffer", acc_id, b_id))
                        if it_b and self.tree_nav.GetItemText(it_b) != b_txt:
                            self.tree_nav.SetItemText(it_b, b_txt)
                return

        self._construyendo_arbol = True
        self.tree_nav.Freeze()
        self.tree_nav.DeleteAllItems()
        root = self.tree_nav.AddRoot("Root")

        primer_item = None
        item_objetivo = None
        nuevos_nodos = {}

        for acc_id, acc_txt, buffers_acc, carpetas_acc in modelo_cuentas:
            acc_node = self.tree_nav.AppendItem(root, acc_txt, data={"type": "account", "account_id": acc_id})
            nuevos_nodos[("account", acc_id)] = acc_node

            for b_id, b_txt in buffers_acc:
                item = self.tree_nav.AppendItem(acc_node, b_txt, data={"type": "buffer", "account_id": acc_id, "buffer": b_id})
                nuevos_nodos[("buffer", acc_id, b_id)] = item
                if primer_item is None:
                    primer_item = item
                if preservar_seleccion and acc_id == acc_prev and b_id == buf_prev:
                    item_objetivo = item

            for buf_folder, f_label in carpetas_acc:
                it_f = self.tree_nav.AppendItem(acc_node, f_label, data={"type": "buffer", "account_id": acc_id, "buffer": buf_folder})
                nuevos_nodos[("buffer", acc_id, buf_folder)] = it_f
                if preservar_seleccion and acc_id == acc_prev and buf_folder == buf_prev:
                    item_objetivo = it_f

            self.tree_nav.Expand(acc_node)

        self._tree_estructura = estructura_actual
        self._tree_nodes = nuevos_nodos
        self.tree_nav.Thaw()

        try:
            elegido = item_objetivo or primer_item
            if elegido:
                self.tree_nav.SelectItem(elegido)
            elif not cuentas:
                self.active_account_id = None
                self.lista_items.DeleteAllItems()
                self.status_bar.SetStatusText(_("Sin cuentas configuradas."), 0)
        finally:
            self._construyendo_arbol = False

        # En Windows wx.TreeCtrl.SelectItem dispara EVT_TREE_SEL_CHANGED de forma síncrona
        # mientras _construyendo_arbol es True; sincronizamos el estado al terminar la carga.
        if elegido:
            self._aplicar_datos_nodo_arbol(
                self.tree_nav.GetItemData(elegido),
                cargar_si_sin_cambio=not preservar_seleccion,
            )

    def _aplicar_datos_nodo_arbol(self, data, cargar_si_sin_cambio: bool = True):
        """Aplica los datos del nodo seleccionado en el árbol y recarga el listado si procede."""
        if not data:
            return
        acc_id = data.get("account_id")
        tipo = data.get("type")
        if tipo == "buffer":
            nuevo_buf = data.get("buffer", "all")
        elif tipo == "account":
            nuevo_buf = "all"
        else:
            return

        cambio = (acc_id != self.active_account_id) or (nuevo_buf != self.active_timeline_type)
        self.active_account_id = acc_id
        self.active_timeline_type = nuevo_buf
        if cambio or cargar_si_sin_cambio:
            self._cargar_listado_chats(preservar_foco=not cambio)

    def _on_tree_selection(self, event):
        if getattr(self, "_construyendo_arbol", False):
            return
        item = event.GetItem()
        if not item.IsOk():
            return
        self._aplicar_datos_nodo_arbol(self.tree_nav.GetItemData(item), cargar_si_sin_cambio=True)

    # --- LISTADO DE CHATS ---
    def _refrescar_carpetas_cache(self):
        """Pre-carga las carpetas de la cuenta en memoria para que el menú contextual y los filtros
        tengan acceso instantáneo sin tocar SQLite ni parsear JSON en el hilo de la interfaz."""
        self._carpetas_cache = []
        if not self.active_account_id:
            return
        rows = db.query(
            "SELECT folder_id, title, COALESCE(chat_ids_json, '[]') FROM telegram_folders WHERE account_id = ?",
            (self.active_account_id,)
        )
        for f_id, f_title, ids_json in rows:
            try:
                c_ids = {str(x) for x in json.loads(ids_json or "[]")}
            except Exception:
                c_ids = set()
            self._carpetas_cache.append((f_id, f_title, c_ids))

    def _enfocar_fila_lista_silencioso(self, idx: int):
        """Enfoca y selecciona `idx` en `lista_items` silenciando el anuncio automático de NVDA."""
        try:
            self.lista_items._silencioso = True
            self.lista_items._marcar_movimiento_silencioso(True)
            self.lista_items.Select(idx)
            self.lista_items.Focus(idx)
            self.lista_items.EnsureVisible(idx)
            wx.CallAfter(lambda: setattr(self.lista_items, "_silencioso", False) if getattr(self, "lista_items", None) else None)
            wx.CallLater(150, lambda: self.lista_items._marcar_movimiento_silencioso(False) if getattr(self, "lista_items", None) else None)
        except Exception:
            self.lista_items.Select(idx)
            self.lista_items.Focus(idx)
            self.lista_items.EnsureVisible(idx)

    def _cargar_listado_chats(self, preservar_foco: bool = True, chat_id_objetivo=None, silencioso: bool = False):
        idx_prev = self.lista_items.GetFocusedItem()
        if idx_prev == -1:
            idx_prev = self.lista_items.GetFirstSelected()
        chat_prev = str(chat_id_objetivo) if chat_id_objetivo is not None else None
        if chat_prev is None and preservar_foco and 0 <= idx_prev < len(self.lista_items_db_ids):
            try:
                chat_prev = self.lista_items_db_ids[idx_prev].split("|", 2)[1]
            except Exception:
                chat_prev = None

        if not self.active_account_id:
            self.lista_items.DeleteAllItems()
            self.lista_items.ClearAll()
            self.lista_items_db_ids.clear()
            self._chats_cache.clear()
            self._chats_cols_firma = None
            self._chats_plantilla_firma = None
            self._chats_render_cache = []
            return

        self._refrescar_carpetas_cache()

        # Si el buffer es contactos
        if self.active_timeline_type == "contacts":
            self.lista_items.Freeze()
            try:
                self.lista_items.DeleteAllItems()
                self.lista_items.ClearAll()
                self.lista_items_db_ids.clear()
                self._chats_cache.clear()
                self._chats_cols_firma = None
                self._chats_plantilla_firma = None
                self._chats_render_cache = []
                while self.lista_items.GetColumnCount() > 0:
                    self.lista_items.DeleteColumn(0)
                self.lista_items.InsertColumn(0, _("Contacto"), width=220)
                self.lista_items.InsertColumn(1, _("Tipo"), width=100)
                self.lista_items.InsertColumn(2, "", width=50)
                self.lista_items.InsertColumn(3, _("Usuario"), width=150)
                self.lista_items.InsertColumn(4, _("Teléfono"), width=150)
                self.lista_items.InsertColumn(5, "", width=50)
                self._cargar_contactos()
            finally:
                self.lista_items.Thaw()
            return

        # Columnas según la plantilla configurada para telegram_chat
        from app.core.plantillas import columnas_de_plantilla, definicion, pulir_lectura
        from collections import defaultdict

        _ANCHOS_CHAT = {
            "chat": 220, "type": 100, "unread": 90, "content": 300,
            "date": 120, "silenciado": 90, "fijado": 80, "verificado": 90, "protegido": 90
        }

        plantilla_chat = config.get("accessibility", "telegram_chat", "") or definicion("telegram_chat")["default"]
        cols_chat = columnas_de_plantilla(plantilla_chat)
        if not cols_chat:
            cols_chat = columnas_de_plantilla(definicion("telegram_chat")["default"])

        sql = """
        SELECT id, chat_id, title, chat_type, unread_count, last_message, last_message_date,
               COALESCE(muted,0), COALESCE(pinned,0), COALESCE(verified,0), COALESCE(protected,0), COALESCE(blocked,0), COALESCE(archived,0)
        FROM telegram_chats WHERE account_id = ?
        """
        params = [self.active_account_id]

        if self.active_timeline_type == "archived":
            sql += " AND COALESCE(archived, 0) = 1"
        elif self.active_timeline_type == "unread":
            sql += " AND COALESCE(archived, 0) = 0 AND unread_count > 0"
        elif self.active_timeline_type in ("private", "bot", "group", "supergroup", "channel"):
            sql += " AND COALESCE(archived, 0) = 0 AND chat_type = ?"
            params.append(self.active_timeline_type)
        elif str(self.active_timeline_type).startswith("folder:"):
            folder_id = self.active_timeline_type.split(":", 1)[1]
            ids = []
            for f_id, _f_title, c_ids in self._carpetas_cache:
                if str(f_id) == str(folder_id):
                    ids = list(c_ids)
                    break
            if ids:
                placeholders = ",".join("?" for _ in ids)
                sql += f" AND chat_id IN ({placeholders})"
                params.extend(ids)
            else:
                sql += " AND 0"
        else:
            sql += " AND COALESCE(archived, 0) = 0"

        sql += " ORDER BY pinned DESC, last_message_date DESC LIMIT 500"
        rows = db.query(sql, tuple(params))

        tipo_labels = {
            "private": _("Privado"), "bot": _("Bot"), "group": _("Grupo"),
            "supergroup": _("Supergrupo"), "channel": _("Canal")
        }

        filas_preparadas = []
        nuevos_db_ids = []
        nuevo_cache = {}
        nuevos_render = []
        for r in rows:
            db_id, chat_id, title, chat_type, unread, last_msg, last_date, muted, pinned, verified, protected, blocked, archived = r
            tipo_txt = tipo_labels.get(chat_type, chat_type or _("Chat"))
            fecha_rel = formatear_tiempo_relativo(str(last_date)) if last_date else ""

            valores = {
                "chat": title or _("Sin título"),
                "type": tipo_txt,
                "unread": _("{0} sin leer").format(unread) if unread > 0 else "",
                "content": (last_msg or "").replace("\n", " "),
                "date": fecha_rel,
                "silenciado": _("Silenciado") if muted else "",
                "fijado": _("Fijado") if pinned else "",
                "verificado": _("Verificado") if verified else "",
                "protegido": _("Protegido") if protected else "",
            }
            col_vals = tuple(valores.get(campo, "") for campo, _enc in cols_chat)
            try:
                lectura = pulir_lectura(plantilla_chat.format_map(defaultdict(str, valores)))
            except Exception:
                lectura = f"{title}. {tipo_txt}."

            filas_preparadas.append((chat_id, col_vals, lectura))
            nuevos_db_ids.append(f"{self.active_account_id}|{chat_id}|{title or ''}")
            nuevos_render.append((col_vals, lectura))
            nuevo_cache[chat_id] = {
                "unread": unread or 0,
                "muted": bool(muted),
                "pinned": bool(pinned),
                "tipo": chat_type or "private",
                "blocked": bool(blocked),
                "title": title or "",
                "verified": bool(verified),
                "protected": bool(protected),
                "archived": bool(archived),
            }

        cols_firma = [(c, str(enc)) for c, enc in cols_chat]
        prev_ids = []
        for entry in self.lista_items_db_ids:
            partes_id = entry.split("|", 2)
            prev_ids.append((partes_id[0], partes_id[1]) if len(partes_id) >= 2 else ("", ""))
        nuevos_ids = [(str(self.active_account_id), str(r[1])) for r in rows]

        misma_estructura = (
            getattr(self, "_chats_cols_firma", None) == cols_firma
            and getattr(self, "_chats_plantilla_firma", None) == plantilla_chat
            and prev_ids == nuevos_ids
            and self.lista_items.GetItemCount() == len(rows)
        )

        if misma_estructura:
            prev_render = getattr(self, "_chats_render_cache", [])
            for idx, (_cid, col_vals, lectura) in enumerate(filas_preparadas):
                prev_row = prev_render[idx] if idx < len(prev_render) else None
                if prev_row != (col_vals, lectura):
                    prev_cols = prev_row[0] if prev_row else None
                    for col_idx, val in enumerate(col_vals):
                        if prev_cols is None or col_idx >= len(prev_cols) or prev_cols[col_idx] != val:
                            self.lista_items.SetItem(idx, col_idx, val)
                    self.lista_items.establecer_lectura(idx, lectura)
            self.lista_items_db_ids = nuevos_db_ids
            self._chats_cache = nuevo_cache
            self._chats_render_cache = nuevos_render
            if not silencioso:
                self.status_bar.SetStatusText(_("Mostrando {0} chats.").format(len(rows)), 0)
                self.status_bar.SetStatusText(_("Cuenta ID: {0}").format(self.active_account_id), 1)
            if rows and chat_id_objetivo is not None:
                for i, (cid, _cv, _lec) in enumerate(filas_preparadas):
                    if str(cid) == str(chat_id_objetivo):
                        if i != idx_prev:
                            self._enfocar_fila_lista_silencioso(i) if silencioso else (
                                self.lista_items.Select(i), self.lista_items.Focus(i), self.lista_items.EnsureVisible(i)
                            )
                        break
            return

        self.lista_items.Freeze()
        try:
            self.lista_items.DeleteAllItems()
            self.lista_items.ClearAll()
            self.lista_items_db_ids = nuevos_db_ids
            self._chats_cache = nuevo_cache

            while self.lista_items.GetColumnCount() > 0:
                self.lista_items.DeleteColumn(0)
            for i, (campo, enc) in enumerate(cols_chat):
                self.lista_items.InsertColumn(i, enc, width=_ANCHOS_CHAT.get(campo, 120))

            for idx, (_cid, col_vals, lectura) in enumerate(filas_preparadas):
                for col_idx, val in enumerate(col_vals):
                    if col_idx == 0:
                        self.lista_items.InsertItem(idx, val)
                    else:
                        self.lista_items.SetItem(idx, col_idx, val)
                self.lista_items.establecer_lectura(idx, lectura)

            self._chats_cols_firma = cols_firma
            self._chats_plantilla_firma = plantilla_chat
            self._chats_render_cache = nuevos_render

            total_chats = len(rows)
            self.status_bar.SetStatusText(_("Mostrando {0} chats.").format(total_chats), 0)
            self.status_bar.SetStatusText(_("Cuenta ID: {0}").format(self.active_account_id), 1)

            if total_chats > 0:
                nuevo_idx = 0
                if preservar_foco:
                    encontrado = None
                    if chat_prev is not None:
                        for i, entry in enumerate(self.lista_items_db_ids):
                            try:
                                if entry.split("|", 2)[1] == chat_prev:
                                    encontrado = i
                                    break
                            except Exception:
                                pass
                    if encontrado is not None:
                        nuevo_idx = encontrado
                    elif idx_prev >= 0:
                        nuevo_idx = min(idx_prev, total_chats - 1)
                if silencioso and chat_id_objetivo is None:
                    self._enfocar_fila_lista_silencioso(nuevo_idx)
                else:
                    self.lista_items.Select(nuevo_idx)
                    self.lista_items.Focus(nuevo_idx)
                    self.lista_items.EnsureVisible(nuevo_idx)
        finally:
            self.lista_items.Thaw()

    def _cargar_contactos(self):
        rows = db.query(
            "SELECT user_id, first_name, last_name, username, phone FROM telegram_contacts WHERE account_id = ? ORDER BY first_name, last_name",
            (self.active_account_id,)
        )
        for idx, (uid, fn, ln, uname, phone) in enumerate(rows):
            nombre = f"{fn or ''} {ln or ''}".strip() or uname or _("Usuario {0}").format(uid)
            uname_txt = f"@{uname}" if uname else ""
            self.lista_items.InsertItem(idx, nombre)
            self.lista_items.SetItem(idx, 1, _("Contacto"))
            self.lista_items.SetItem(idx, 2, "")
            self.lista_items.SetItem(idx, 3, uname_txt)
            self.lista_items.SetItem(idx, 4, phone or "")
            self.lista_items.SetItem(idx, 5, "")

            self.lista_items.establecer_lectura(idx, _("Contacto: {0}. {1}. Teléfono: {2}.").format(nombre, uname_txt, phone or _("No disponible")))
            self.lista_items_db_ids.append(f"{self.active_account_id}|{uid}|{nombre}")

        self.status_bar.SetStatusText(_("Mostrando {0} contactos.").format(len(rows)), 0)

    # --- ACCIONES SOBRE CHAT ---
    def _on_chat_activated(self, event):
        idx = event.GetIndex()
        self._abrir_conversacion(idx)

    def _on_abrir_chat_actual(self, event):
        idx = self.lista_items.GetFirstSelected()
        if idx != -1:
            self._abrir_conversacion(idx)

    def _abrir_conversacion(self, idx: int):
        if idx < 0 or idx >= len(self.lista_items_db_ids):
            return
        entry = self.lista_items_db_ids[idx]
        parts = entry.split("|", 2)
        if len(parts) < 3:
            return
        acc_id, chat_id_str, title = int(parts[0]), int(parts[1]), parts[2]

        fila = db.query_one("SELECT chat_type, COALESCE(is_forum, 0) FROM telegram_chats WHERE id = ?",
                            (f"{acc_id}:{chat_id_str}",))
        chat_type = fila[0] if fila else "private"
        es_foro = bool(fila[1]) if fila else False

        tema_inicial = None
        tema_titulo = ""
        temas_lista = None
        if es_foro:
            from .telegram_temas_dialog import TelegramTemasDialog
            dlg_t = TelegramTemasDialog(self, acc_id, chat_id_str, title, tema_actual=None, es_admin=False)
            ok = (dlg_t.ShowModal() == wx.ID_OK and dlg_t.elegido)
            tema_inicial = dlg_t.selected_topic_id
            tema_titulo = dlg_t.selected_topic_title or ""
            temas_lista = list(dlg_t.temas or [])
            dlg_t.Destroy()
            if not ok:
                return

        self._abrir_conversacion_ventana(
            acc_id,
            chat_id_str,
            title,
            chat_type=chat_type,
            tema_inicial=tema_inicial,
            tema_titulo=tema_titulo,
            temas_lista=temas_lista,
        )

    def _clave_conv_abierta(self, acc_id, chat_id):
        try:
            return (int(acc_id), int(chat_id))
        except Exception:
            return (acc_id, str(chat_id))

    def _abrir_conversacion_ventana(self, acc_id, chat_id, title, chat_type="private",
                                    tema_inicial=None, tema_titulo="", temas_lista=None):
        """Abre la conversación de forma independiente (no modal) para no bloquear Telegram Drive."""
        clave = self._clave_conv_abierta(acc_id, chat_id)
        existente = self._convs_abiertas.get(clave)
        if existente is not None:
            try:
                if bool(existente):
                    if tema_inicial is not None and getattr(existente, "_tema_filtro", None) != tema_inicial:
                        if hasattr(existente, "_guardar_borrador"):
                            existente._guardar_borrador(sincronizar_servidor=False)
                        existente._tema_filtro = tema_inicial
                        existente._tema_titulo = tema_titulo or ""
                        if getattr(existente, "txt_mensaje", None):
                            existente.txt_mensaje.ChangeValue("")
                        if hasattr(existente, "_restaurar_borrador"):
                            existente._restaurar_borrador(anunciar=False)
                        existente._lectura_inicializada = False
                        existente._refrescar_titulo()
                        existente._cargar_mensajes_cache()
                        existente._descargar_historial()
                    existente.Raise()
                    if existente.IsEnabled():
                        txt_ex = getattr(existente, "txt_mensaje", None)
                        if (getattr(existente, "_foco_inicial_borrador", False)
                                and txt_ex and txt_ex.IsShown() and txt_ex.IsEnabled()):
                            txt_ex.SetFocus()
                            txt_ex.SetInsertionPointEnd()
                        elif getattr(existente, "lista_msgs", None):
                            existente.lista_msgs.SetFocus()
                    return
            except Exception:
                pass
            self._convs_abiertas.pop(clave, None)

        dlg = None

        def _refrescar_tras_cerrar(cid=None):
            if not self:
                return
            self._solicitar_refresco_ui(arbol=True, lista=True, chat_id_objetivo=cid)

        def _sinc_silenciosa_tras_cerrar(acc=acc_id, cid=str(chat_id)):
            def _worker():
                try:
                    telegram_service.cargar_chats(acc, limit=40)
                except Exception:
                    return
                if self:
                    wx.CallAfter(
                        lambda: (_construir_y_cargar() if self else None)
                    )
            def _construir_y_cargar():
                if not self or self.active_account_id != acc:
                    return
                self._solicitar_refresco_ui(arbol=True, lista=True, chat_id_objetivo=cid)
            import threading
            threading.Thread(target=_worker, daemon=True, name=f"SyncExit-{acc}-{cid}").start()

        def _al_cerrar(estaba_activa=False):
            if self._convs_abiertas.get(clave) is dlg:
                self._convs_abiertas.pop(clave, None)
            if not self:
                return
            cid_obj = str(chat_id)
            wx.CallLater(150, lambda cid=cid_obj: _refrescar_tras_cerrar(cid))
            wx.CallLater(450, lambda acc=acc_id, cid=cid_obj: _sinc_silenciosa_tras_cerrar(acc, cid) if self else None)
            if estaba_activa and self.IsEnabled():
                try:
                    self.Raise()
                    if getattr(self, "lista_items", None):
                        self.lista_items.SetFocus()
                except Exception:
                    pass

        dlg = TelegramConversationDialog(
            None,
            acc_id,
            chat_id,
            title,
            chat_type=chat_type,
            tema_inicial=tema_inicial,
            tema_titulo_inicial=tema_titulo,
            temas_iniciales=temas_lista,
            on_cerrar_cb=_al_cerrar,
        )
        self._convs_abiertas[clave] = dlg
        dlg.Show()
        dlg.Raise()

    def _on_context_menu(self, event):
        idx = self.lista_items.GetFirstSelected()
        if idx == -1 or idx >= len(self.lista_items_db_ids):
            return

        parts = self.lista_items_db_ids[idx].split("|", 2)
        chat_id = int(parts[1])

        # 1. Obtener metadatos desde la memoria RAM (instantáneo, sin tocar SQLite ni bloquear UI)
        est = self._chats_cache.get(chat_id)
        if not est:
            fila = db.query_one(
                "SELECT unread_count, muted, pinned, chat_type, COALESCE(blocked,0), title, COALESCE(archived,0) FROM telegram_chats WHERE id = ?",
                (f"{self.active_account_id}:{chat_id}",)
            )
            if not fila:
                return
            est = {
                "unread": fila[0] or 0,
                "muted": bool(fila[1]),
                "pinned": bool(fila[2]),
                "tipo": fila[3] or "private",
                "blocked": bool(fila[4]),
                "title": fila[5] or "",
                "archived": bool(fila[6]),
            }

        unread = est["unread"]
        muted = est["muted"]
        pinned = est["pinned"]
        tipo = est["tipo"]
        blocked = est["blocked"]
        title = est["title"]
        archived = bool(est.get("archived", False))

        menu = wx.Menu()

        item_abrir = menu.Append(wx.ID_ANY, _("Abrir conversación (Enter)"))
        self.Bind(wx.EVT_MENU, lambda e, i=idx: self._abrir_conversacion(i), item_abrir)

        if unread > 0:
            item_leido = menu.Append(wx.ID_ANY, _("Marcar como leído ({0} sin leer)").format(unread))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "leido"), item_leido)
        else:
            item_no_leido = menu.Append(wx.ID_ANY, _("Marcar como no leído"))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "no_leido"), item_no_leido)

        item_pin = menu.Append(wx.ID_ANY, _("Desfijar de la lista") if pinned else _("Fijar en la lista"))
        self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "fijar"), item_pin)

        # Archivar / Desarchivar (dinámico según si el chat ya está archivado o no)
        if archived:
            item_arch = menu.Append(wx.ID_ANY, _("Desarchivar este chat"))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "desarchivar"), item_arch)
        else:
            item_arch = menu.Append(wx.ID_ANY, _("Archivar este chat"))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "archivar"), item_arch)

        # Silenciar
        if muted:
            item_mute = menu.Append(wx.ID_ANY, _("Reactivar notificaciones (ahora silenciado)"))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "reactivar"), item_mute)
        else:
            sub_mute = wx.Menu()
            for etiqueta, accion in (
                (_("1 hora"), "silenciar_min:60"),
                (_("8 horas"), "silenciar_min:480"),
                (_("2 días"), "silenciar_min:2880"),
                (_("Para siempre"), "silenciar_siempre")
            ):
                it = sub_mute.Append(wx.ID_ANY, etiqueta)
                self.Bind(wx.EVT_MENU, lambda e, c=chat_id, a=accion: self._chat_accion(c, a), it)
            menu.AppendSubMenu(sub_mute, _("Silenciar notificaciones"))

        menu.AppendSeparator()

        # Carpetas desde la memoria RAM (sin llamadas SQL ni json.loads al abrir el menú)
        sub_carp = wx.Menu()
        if self._carpetas_cache:
            str_chat_id = str(chat_id)
            for f_id, f_title, c_ids in self._carpetas_cache:
                if str_chat_id in c_ids:
                    s_del = sub_carp.Append(wx.ID_ANY, _("Quitar de «{0}»").format(f_title))
                    self.Bind(wx.EVT_MENU, lambda e, c=chat_id, fi=f_id: self._chat_carpeta(c, fi, False), s_del)
                else:
                    s_add = sub_carp.Append(wx.ID_ANY, _("Añadir a «{0}»").format(f_title))
                    self.Bind(wx.EVT_MENU, lambda e, c=chat_id, fi=f_id: self._chat_carpeta(c, fi, True), s_add)
            sub_carp.AppendSeparator()
        s_gest = sub_carp.Append(wx.ID_ANY, _("Gestionar carpetas..."))
        self.Bind(wx.EVT_MENU, self._on_tg_carpetas, s_gest)
        menu.AppendSubMenu(sub_carp, _("Carpetas"))

        # Acciones según tipo
        if tipo in ("private", "bot"):
            if blocked:
                it_bl = menu.Append(wx.ID_ANY, _("Desbloquear usuario"))
                self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "desbloquear"), it_bl)
            else:
                it_bl = menu.Append(wx.ID_ANY, _("Bloquear usuario"))
                self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "bloquear"), it_bl)
            it_del = menu.Append(wx.ID_ANY, _("Borrar este chat..."))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "borrar"), it_del)
        elif tipo in ("group", "supergroup"):
            it_mb = menu.Append(wx.ID_ANY, _("Ver miembros..."))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._on_ver_miembros(c), it_mb)
            it_out = menu.Append(wx.ID_ANY, _("Salir del grupo..."))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "salir"), it_out)
        elif tipo == "channel":
            it_sim = menu.Append(wx.ID_ANY, _("Canales similares..."))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id, t=title: self._on_canales_similares(c, t), it_sim)
            it_hist = menu.Append(wx.ID_ANY, _("Historias del canal..."))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id, t=title: self._on_historias_canal(c, t), it_hist)
            it_out = menu.Append(wx.ID_ANY, _("Dejar de seguir el canal..."))
            self.Bind(wx.EVT_MENU, lambda e, c=chat_id: self._chat_accion(c, "salir"), it_out)

        menu.AppendSeparator()

        # Submenú Modelo de lectura de chats
        sub_modelos_chats = wx.Menu()
        self._poblar_submenu_modelos(sub_modelos_chats, "telegram_chat", self._aplicar_preset_chat)
        menu.AppendSubMenu(sub_modelos_chats, _("Modelo de lectura de chats"))

        it_prop = menu.Append(wx.ID_ANY, _("Propiedades del chat...\tAlt+Intro"))
        self.Bind(wx.EVT_MENU, lambda e, c=chat_id, t=title: self._on_chat_propiedades(c, t), it_prop)

        self.PopupMenu(menu)
        menu.Destroy()

    def _chat_accion(self, chat_id: int, accion: str):
        cuenta = self.active_account_id
        if not cuenta:
            return

        def _bg():
            try:
                if accion == "leido":
                    telegram_service.marcar_chat_leido(cuenta, chat_id)
                elif accion == "no_leido":
                    telegram_service.marcar_chat_no_leido(cuenta, chat_id)
                elif accion == "fijar":
                    fila = db.query_one("SELECT COALESCE(pinned, 0) FROM telegram_chats WHERE id = ?", (f"{cuenta}:{chat_id}",))
                    p = bool(fila[0]) if fila else False
                    telegram_service.fijar_chat(cuenta, chat_id, fijar=not p)
                elif accion == "archivar":
                    telegram_service.archivar_chat(cuenta, chat_id, archivar=True)
                elif accion == "desarchivar":
                    telegram_service.archivar_chat(cuenta, chat_id, archivar=False)
                elif accion == "reactivar":
                    telegram_service.silenciar_chat(cuenta, chat_id, silenciar=False)
                elif accion == "silenciar_siempre":
                    telegram_service.silenciar_chat(cuenta, chat_id, silenciar=True)
                elif accion.startswith("silenciar_min:"):
                    mins = int(accion.split(":", 1)[1])
                    telegram_service.silenciar_chat(cuenta, chat_id, silenciar=True, minutos=mins)
                elif accion == "bloquear":
                    telegram_service.bloquear_usuario(cuenta, chat_id)
                elif accion == "desbloquear":
                    telegram_service.desbloquear_usuario(cuenta, chat_id)
                elif accion == "borrar":
                    tipo_c = (self._chats_cache.get(chat_id) or {}).get("tipo")
                    telegram_service.salir_chat(cuenta, chat_id, eliminar=True, tipo=tipo_c)
                elif accion == "salir":
                    tipo_c = (self._chats_cache.get(chat_id) or {}).get("tipo")
                    telegram_service.salir_chat(cuenta, chat_id, eliminar=False, tipo=tipo_c)
                wx.CallAfter(self._cargar_listado_chats)
            except Exception as e:
                wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error en Telegram")))

        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _chat_carpeta(self, chat_id: int, folder_id: int, anadir: bool):
        cuenta = self.active_account_id
        def _bg():
            try:
                telegram_service.modificar_chat_carpeta(cuenta, chat_id, folder_id, anadir)
                def _ok():
                    self._cargar_listado_chats()
                    notificar(_("Chat añadido a la carpeta.") if anadir else _("Chat quitado de la carpeta."))
                wx.CallAfter(_ok)
            except Exception as e:
                err_txt = str(e)
                wx.CallAfter(lambda msg=err_txt: mostrar_error(self, msg, _("Error en carpetas")))
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _abrir_propiedades_seleccionado(self):
        """Abre el diálogo de propiedades del chat seleccionado en la lista principal."""
        idx = self.lista_items.GetFirstSelected()
        if idx == -1:
            idx = self.lista_items.GetFocusedItem()
        if idx < 0 or idx >= len(self.lista_items_db_ids) or not self.active_account_id:
            return
        parts = self.lista_items_db_ids[idx].split("|", 2)
        if len(parts) < 3:
            return
        self._on_chat_propiedades(int(parts[1]), parts[2])

    def _on_list_key_down(self, event):
        kc = event.GetKeyCode()
        mods = event.GetModifiers()
        if kc in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and mods == wx.MOD_ALT:
            self._abrir_propiedades_seleccionado()
        elif kc in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and mods == wx.MOD_NONE:
            idx = self.lista_items.GetFirstSelected()
            if idx != -1:
                self._abrir_conversacion(idx)
        elif kc in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE) and mods == wx.MOD_NONE:
            idx = self.lista_items.GetFirstSelected()
            if idx != -1 and confirmar(self, _("¿Desea eliminar o salir de este chat?")):
                parts = self.lista_items_db_ids[idx].split("|", 2)
                self._chat_accion(int(parts[1]), "borrar")
        else:
            event.Skip()

    @staticmethod
    def _normalizar_para_letra(texto: str) -> str:
        """Normaliza un título para navegación por inicial."""
        return normalizar_para_letra(texto)

    def _on_list_char(self, event):
        """Navegación rápida por letra inicial o prefijo (p. ej. pulsar J para José o L para Luis)."""
        total = min(self.lista_items.GetItemCount(), len(self.lista_items_db_ids))
        if not hasattr(self, "_busqueda_estado"):
            self._busqueda_estado = {"prefijo": "", "ts": 0.0}

        def _nombre_fila(idx: int) -> str:
            parts = self.lista_items_db_ids[idx].split("|", 2)
            titulo = parts[2] if len(parts) >= 3 else ""
            if not titulo:
                titulo = self.lista_items.GetItemText(idx)
            return titulo

        navegar_por_letra_lista(
            self.lista_items,
            event,
            total,
            _nombre_fila,
            self._busqueda_estado,
            msg_no_encontrado=_("No hay ningún chat que empiece por «{0}»."),
        )

    def _on_toggle_leido(self, event):
        idx = self.lista_items.GetFirstSelected()
        if idx != -1:
            parts = self.lista_items_db_ids[idx].split("|", 2)
            chat_id = int(parts[1])
            fila = db.query_one("SELECT unread_count FROM telegram_chats WHERE id = ?", (f"{self.active_account_id}:{chat_id}",))
            unread = (fila[0] if fila else 0) or 0
            self._chat_accion(chat_id, "no_leido" if unread == 0 else "leido")

    def _on_toggle_fijar(self, event):
        idx = self.lista_items.GetFirstSelected()
        if idx != -1:
            parts = self.lista_items_db_ids[idx].split("|", 2)
            self._chat_accion(int(parts[1]), "fijar")

    def _on_cuenta_siguiente(self, event):
        cuentas = db.query("SELECT id FROM accounts WHERE service_id = 'telegram' AND active = 1 ORDER BY position, id")
        if len(cuentas) <= 1:
            return
        ids = [c[0] for c in cuentas]
        try:
            curr_i = ids.index(self.active_account_id)
            sig = ids[(curr_i + 1) % len(ids)]
        except Exception:
            sig = ids[0]
        self.active_account_id = sig
        self._construir_arbol(preservar_seleccion=True)

    def _on_cuenta_anterior(self, event):
        cuentas = db.query("SELECT id FROM accounts WHERE service_id = 'telegram' AND active = 1 ORDER BY position, id")
        if len(cuentas) <= 1:
            return
        ids = [c[0] for c in cuentas]
        try:
            curr_i = ids.index(self.active_account_id)
            ant = ids[(curr_i - 1) % len(ids)]
        except Exception:
            ant = ids[0]
        self.active_account_id = ant
        self._construir_arbol(preservar_seleccion=True)

    # --- DIÁLOGOS Y GESTIÓN DE TELEGRAM ---
    def _on_login(self, event):
        dlg = TelegramLoginDialog(self)
        if dlg.ShowModal() == wx.ID_OK:
            self._construir_arbol()
            if self.active_account_id:
                self._sincronizar_en_segundo_plano(self.active_account_id, manual=True)
        dlg.Destroy()

    def _on_gestionar_cuentas(self, event):
        cuentas = db.query("SELECT id, name FROM accounts WHERE service_id = 'telegram'")
        if not cuentas:
            mostrar_info(self, _("No hay cuentas registradas."))
            return
        msg = _("Cuentas de Telegram registradas:") + "\n\n"
        for cid, cname in cuentas:
            msg += f"• ID {cid}: {cname}\n"
        mostrar_info(self, msg, _("Gestionar Cuentas"))

    def _on_logout(self, event):
        if not self.active_account_id:
            return
        if confirmar(self, _("¿Seguro que desea cerrar la sesión de esta cuenta de Telegram?")):
            try:
                telegram_service.logout(self.active_account_id)
                db.execute("DELETE FROM accounts WHERE id = ?", (self.active_account_id,))
                self.active_account_id = None
                self._construir_arbol()
                notificar(_("Sesión cerrada correctamente."))
            except Exception as e:
                mostrar_error(self, str(e), _("Error al cerrar sesión"))

    def _on_tg_drive(self, event):
        if not self.active_account_id:
            mostrar_error(self, _("Inicie sesión en Telegram para usar Telegram Drive."))
            return
        acc_id = self.active_account_id
        existente = self._drive_frames.get(acc_id)
        if existente is not None:
            try:
                if bool(existente):
                    existente.Raise()
                    if existente.IsEnabled() and getattr(existente, "lista", None):
                        existente.lista.SetFocus()
                    return
            except Exception:
                pass
            self._drive_frames.pop(acc_id, None)

        frame = None

        def _al_cerrar_drive(estaba_activa=False):
            if self._drive_frames.get(acc_id) is frame:
                self._drive_frames.pop(acc_id, None)
            if estaba_activa and self and self.IsEnabled():
                try:
                    self.Raise()
                    if getattr(self, "lista_items", None):
                        self.lista_items.SetFocus()
                except Exception:
                    pass

        frame = TelegramDriveFrame(None, acc_id, on_cerrar_cb=_al_cerrar_drive)
        self._drive_frames[acc_id] = frame
        frame.Show()
        frame.Raise()

    def _on_marcar_todos_leidos(self, event):
        if not self.active_account_id:
            return
        def _bg():
            telegram_service.marcar_todos_leidos(self.active_account_id)
            wx.CallAfter(self._construir_arbol)
            wx.CallAfter(lambda: notificar(_("Todos los chats se han marcado como leídos.")))
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _on_tg_perfil(self, event):
        if not self.active_account_id:
            return
        speak(_("Cargando perfil..."), interrupt=True)
        def _bg():
            try:
                res = telegram_service.obtener_mi_perfil(self.active_account_id)
                def _abrir():
                    if not res:
                        notificar(_("No se pudo obtener el perfil."))
                        return
                    dlg = TelegramProfileDialog(self, self.active_account_id, res)
                    dlg.ShowModal()
                    dlg.Destroy()
                wx.CallAfter(_abrir)
            except Exception as e:
                wx.CallAfter(lambda: notificar(_("Error al cargar el perfil: {0}").format(e)))
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _on_tg_sesiones(self, event):
        if self.active_account_id:
            TelegramSessionsDialog(self, self.active_account_id).ShowModal()

    def _on_tg_buscar_chats(self, event):
        if not self.active_account_id:
            return
        dlg = CustomTextEntryDialog(self, _("Nombre o @usuario de la persona, grupo o canal a buscar:"),
                                    _("Buscar en Telegram"), ok_label=_("&Buscar"))
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        query = dlg.GetValue().strip()
        dlg.Destroy()
        if not query:
            return

        def _bg():
            try:
                res = telegram_service.buscar_contactos(self.active_account_id, query)
                if not res:
                    wx.CallAfter(lambda: speak(_("Sin resultados."), interrupt=True))
                    return
                tipo_label = {"private": _("Usuario"), "bot": _("Bot"), "group": _("Grupo"), "supergroup": _("Supergrupo"), "channel": _("Canal")}
                opciones = []
                for r in res:
                    etiqueta = tipo_label.get(r.get("tipo"), "")
                    usuario = r.get("username") or ""
                    opciones.append(" — ".join(p for p in [r.get("nombre", ""), etiqueta, usuario] if p))

                def _mostrar_res():
                    sel = wx.SingleChoiceDialog(self, _("Resultados (Aceptar abre la conversación):"), _("Buscar en Telegram"), opciones)
                    if sel.ShowModal() == wx.ID_OK:
                        r = res[sel.GetSelection()]
                        sel.Destroy()
                        self._abrir_conversacion_ventana(self.active_account_id, r["id"], r["nombre"], chat_type=r.get("tipo", "private"))
                    else:
                        sel.Destroy()
                wx.CallAfter(_mostrar_res)
            except Exception as e:
                wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error")))

        speak(_("Buscando..."), interrupt=True)
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _on_tg_buscar_global(self, event):
        if not self.active_account_id:
            return
        dlg = CustomTextEntryDialog(self, _("Texto a buscar en todos los chats:"),
                                    _("Búsqueda global en Telegram"), ok_label=_("&Buscar"))
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        query = dlg.GetValue().strip()
        dlg.Destroy()
        if not query:
            return

        def _bg():
            try:
                res = telegram_service.buscar_global(self.active_account_id, query)
                if not res:
                    wx.CallAfter(lambda: speak(_("Sin resultados."), interrupt=True))
                    return
                opciones = [f"{r.get('chat_title', '')}: {r.get('text', '')}" for r in res]

                def _mostrar_res():
                    sel = wx.SingleChoiceDialog(self, _("Resultados (Aceptar abre la conversación):"), _("Resultados"), opciones)
                    if sel.ShowModal() == wx.ID_OK:
                        r = res[sel.GetSelection()]
                        sel.Destroy()
                        self._abrir_conversacion_ventana(self.active_account_id, r["chat_id"], r["chat_title"])
                    else:
                        sel.Destroy()
                wx.CallAfter(_mostrar_res)
            except Exception as e:
                wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error")))

        speak(_("Buscando..."), interrupt=True)
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _on_tg_buscar_canales(self, event):
        if not self.active_account_id:
            return
        dlg = CustomTextEntryDialog(self, _("Hashtag a buscar en canales públicos (con o sin #):"),
                                    _("Buscar publicaciones de canales"), ok_label=_("&Buscar"))
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        query = dlg.GetValue().strip()
        dlg.Destroy()
        if not query:
            return

        def _bg():
            try:
                res = telegram_service.buscar_publicaciones_canales(self.active_account_id, query)
                if not res:
                    wx.CallAfter(lambda: speak(_("Sin resultados."), interrupt=True))
                    return
                opciones = [f"{r.get('chat_title', '')}: {r.get('text', '')[:120]}" for r in res]

                def _mostrar_res():
                    sel = wx.SingleChoiceDialog(self, _("Publicaciones de canales (Aceptar abre el canal):"), _("Resultados"), opciones)
                    if sel.ShowModal() == wx.ID_OK:
                        r = res[sel.GetSelection()]
                        sel.Destroy()
                        self._abrir_conversacion_ventana(self.active_account_id, r["chat_id"], r.get("chat_title", ""))
                    else:
                        sel.Destroy()
                wx.CallAfter(_mostrar_res)
            except Exception as e:
                wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error")))

        speak(_("Buscando en canales públicos..."), interrupt=True)
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _on_tg_guardados(self, event):
        if not self.active_account_id:
            return
        cuenta = self.active_account_id

        def _bg(ctx):
            return telegram_service.obtener_id_guardados(cuenta)

        def _finish(res, err):
            if not self:
                return
            if err or not res:
                notificar(_("No se pudo abrir Mensajes guardados: {0}").format(err or ""))
                return
            self._abrir_conversacion_ventana(cuenta, res, _("Mensajes guardados"), chat_type="private")

        speak(_("Abriendo Mensajes guardados..."), interrupt=True)
        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_tg_privacidad(self, event):
        if self.active_account_id:
            mostrar_info(self, _("Los ajustes de privacidad se configuran en el diálogo de Ajustes de Cuenta o desde Telegram."))

    def _on_tg_privacidad_global(self, event):
        if self.active_account_id:
            TelegramPrivacidadGlobalDialog(self, self.active_account_id).ShowModal()

    def _on_tg_ajustes_cuenta(self, event):
        if self.active_account_id:
            TelegramAjustesCuentaDialog(self, self.active_account_id).ShowModal()

    def _on_tg_bloqueados(self, event):
        if not self.active_account_id:
            return
        def _bg():
            try:
                bloqs = telegram_service.obtener_bloqueados(self.active_account_id)
                msg = _("Usuarios bloqueados ({0}):").format(len(bloqs)) + "\n\n"
                for u in bloqs:
                    msg += f"• {u.get('name', _('Usuario'))} (@{u.get('username', '')})\n"
                wx.CallAfter(lambda: mostrar_info(self, msg, _("Bloqueados")))
            except Exception as e:
                wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error")))
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _on_tg_carpetas(self, event):
        if self.active_account_id:
            TelegramCarpetasDialog(self, self.active_account_id).ShowModal()
            self._construir_arbol()
            self._cargar_listado_chats()

    def _on_tg_frecuentes(self, event):
        if self.active_account_id:
            TelegramChatsSugeridosDialog(self, self.active_account_id).ShowModal()

    def _on_tg_resumen(self, event):
        if not self.active_account_id:
            return
        n_chats = db.query_one("SELECT COUNT(1) FROM telegram_chats WHERE account_id = ?", (self.active_account_id,))[0]
        n_cont = db.query_one("SELECT COUNT(1) FROM telegram_contacts WHERE account_id = ?", (self.active_account_id,))[0]
        n_unread = db.query_one("SELECT COALESCE(SUM(unread_count), 0) FROM telegram_chats WHERE account_id = ?", (self.active_account_id,))[0]
        msg = (
            _("Resumen de su cuenta de Telegram:") + "\n\n"
            + _("• Total de chats en caché: {0}").format(n_chats) + "\n"
            + _("• Mensajes sin leer: {0}").format(n_unread) + "\n"
            + _("• Contactos sincronizados: {0}").format(n_cont)
        )
        mostrar_info(self, msg, _("Resumen de Telegram"))

    def _on_tg_historias(self, event):
        if self.active_account_id:
            TelegramHistoriasDialog(self, self.active_account_id).ShowModal()

    def _on_tg_2fa(self, event):
        if not self.active_account_id:
            return
        dlg = CustomTextEntryDialog(self, _("Nueva contraseña 2FA en la nube:"), _("Verificación en dos pasos"), password=True)
        if dlg.ShowModal() == wx.ID_OK:
            pwd = dlg.GetValue()
            if pwd:
                def _bg():
                    try:
                        telegram_service.activar_2fa(self.active_account_id, pwd)
                        wx.CallAfter(lambda: notificar(_("Contraseña 2FA configurada con éxito.")))
                    except Exception as e:
                        wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error 2FA")))
                import threading
                threading.Thread(target=_bg, daemon=True).start()
        dlg.Destroy()

    def _on_tg_unirse(self, event):
        if not self.active_account_id:
            return
        dlg = CustomTextEntryDialog(
            self,
            _("Enlace de chat, grupo, canal, carpeta o @usuario:"),
            _("Abrir chat o unirse por enlace"),
            ok_label=_("&Abrir / Unirse"),
        )
        if dlg.ShowModal() == wx.ID_OK:
            link = dlg.GetValue().strip()
            if link:
                acc = self.active_account_id

                def _bg():
                    try:
                        res = telegram_service.unirse_por_enlace(acc, link)

                        def _done():
                            self._cargar_listado_chats()
                            kind = (res or {}).get("kind")
                            if kind == "request_sent":
                                notificar(_("Solicitud de unión enviada. Un administrador deberá aceptarla."))
                            elif kind == "folder":
                                notificar(_("Te has unido a la carpeta compartida."))
                            elif kind == "chat":
                                from .telegram_link_helper import abrir_chat_resuelto
                                notificar(_("Conectado con «{0}».").format(res.get("title") or ""))
                                abrir_chat_resuelto(self, acc, res)
                            else:
                                notificar(_("Se ha unido correctamente."))

                        wx.CallAfter(_done)
                    except Exception as e:
                        err_txt = str(e)
                        wx.CallAfter(lambda msg=err_txt: mostrar_error(self, msg, _("Error al unirse")))

                import threading
                threading.Thread(target=_bg, daemon=True).start()
        dlg.Destroy()

    def _on_tg_crear_grupo(self, event):
        if not self.active_account_id:
            return
        dlg = CustomTextEntryDialog(self, _("Nombre del nuevo grupo:"), _("Crear Grupo de Telegram"))
        if dlg.ShowModal() == wx.ID_OK:
            titulo = dlg.GetValue().strip()
            if titulo:
                def _bg():
                    try:
                        telegram_service.crear_grupo(self.active_account_id, titulo, [])
                        wx.CallAfter(lambda: notificar(_("Grupo creado exitosamente.")))
                        wx.CallAfter(self._cargar_listado_chats)
                    except Exception as e:
                        wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error creando grupo")))
                import threading
                threading.Thread(target=_bg, daemon=True).start()
        dlg.Destroy()

    def _on_tg_crear_supergrupo(self, event):
        if not self.active_account_id:
            return
        dlg = CustomTextEntryDialog(self, _("Nombre del nuevo supergrupo:"), _("Crear Supergrupo"))
        if dlg.ShowModal() == wx.ID_OK:
            titulo = dlg.GetValue().strip()
            if titulo:
                def _bg():
                    try:
                        telegram_service.crear_supergrupo(self.active_account_id, titulo, "", es_foro=False)
                        wx.CallAfter(lambda: notificar(_("Supergrupo creado.")))
                        wx.CallAfter(self._cargar_listado_chats)
                    except Exception as e:
                        wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error")))
                import threading
                threading.Thread(target=_bg, daemon=True).start()
        dlg.Destroy()

    def _on_tg_crear_canal(self, event):
        if not self.active_account_id:
            return
        dlg = CustomTextEntryDialog(self, _("Nombre del nuevo canal de difusión:"), _("Crear Canal"))
        if dlg.ShowModal() == wx.ID_OK:
            titulo = dlg.GetValue().strip()
            if titulo:
                def _bg():
                    try:
                        telegram_service.crear_canal(self.active_account_id, titulo)
                        wx.CallAfter(lambda: notificar(_("Canal creado con éxito.")))
                        wx.CallAfter(self._cargar_listado_chats)
                    except Exception as e:
                        wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error")))
                import threading
                threading.Thread(target=_bg, daemon=True).start()
        dlg.Destroy()

    def _on_ver_miembros(self, chat_id: int):
        def _bg():
            try:
                miembros = telegram_service.obtener_miembros(self.active_account_id, chat_id)
                msg = _("Miembros del grupo ({0}):").format(len(miembros)) + "\n\n"
                for m in miembros:
                    msg += f"• {m.get('name', '')} (@{m.get('username', '')}) - {m.get('role', _('miembro'))}\n"
                wx.CallAfter(lambda: mostrar_info(self, msg, _("Miembros")))
            except Exception as e:
                wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error")))
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _on_canales_similares(self, chat_id: int, titulo: str):
        def _bg():
            try:
                canales = telegram_service.obtener_canales_similares(self.active_account_id, chat_id)
                msg = _("Canales similares a {0} ({1}):").format(titulo, len(canales)) + "\n\n"
                for c in canales:
                    msg += f"• {c.get('title', '')} (@{c.get('username', '')})\n"
                wx.CallAfter(lambda: mostrar_info(self, msg, _("Canales similares")))
            except Exception as e:
                wx.CallAfter(lambda: mostrar_error(self, str(e), _("Error")))
        import threading
        threading.Thread(target=_bg, daemon=True).start()

    def _on_historias_canal(self, chat_id: int, titulo: str):
        mostrar_info(self, _("Historias del canal {0}: Sin historias recientes.").format(titulo))

    def _on_chat_propiedades(self, chat_id: int, chat_title: str = ""):
        if not chat_title:
            chat_title = self._chats_cache.get(chat_id, {}).get("title", "")
        dlg = TelegramPropiedadesDialog(self, self.active_account_id, chat_id, chat_title)
        dlg.ShowModal()
        dlg.Destroy()

    # --- EVENTOS EN TIEMPO REAL ---
    def _on_tg_evt_nuevo_mensaje(self, *args, **kwargs):
        acc_id = args[0] if len(args) > 0 and isinstance(args[0], int) else kwargs.get("account_id")
        chat_id = args[1] if len(args) > 1 and isinstance(args[1], int) else kwargs.get("chat_id")
        if not acc_id and args and isinstance(args[0], dict):
            acc_id = args[0].get("account_id")
            chat_id = args[0].get("chat_id", chat_id)
        if acc_id is None or acc_id == self.active_account_id:
            wx.CallAfter(lambda: self._solicitar_refresco_ui(arbol=True, lista=True) if self else None)
        if acc_id and chat_id and config.get("telegram", "announce_new", True):
            wx.CallAfter(self._anunciar_mensaje_privado_si_procede, acc_id, chat_id)

    def _anunciar_mensaje_privado_si_procede(self, account_id: int, chat_id: int):
        """Anuncia por voz mensajes nuevos de chats privados cuando no se anuncian ya dentro de esa conversación."""
        try:
            conv = getattr(self, "_convs_abiertas", {}).get(self._clave_conv_abierta(account_id, chat_id))
            if conv and bool(conv) and conv.IsShown() and config.get("telegram", "announce_new_in_chat", True):
                return
            fila_c = db.query_one(
                "SELECT chat_type, COALESCE(muted, 0), title FROM telegram_chats WHERE id = ?",
                (f"{account_id}:{chat_id}",),
            )
            if not fila_c:
                return
            chat_type, muted, title = fila_c
            if chat_type != "private" or muted:
                return
            fila_m = db.query_one(
                "SELECT message_id, text, media_type, COALESCE(outgoing, 0) FROM telegram_messages "
                "WHERE account_id = ? AND chat_id = ? ORDER BY message_id DESC LIMIT 1",
                (account_id, chat_id),
            )
            if not fila_m or fila_m[3]:
                return
            mid, txt, mtype, _out = fila_m
            clave_an = (account_id, chat_id, mid)
            if getattr(self, "_ultimo_msg_anunciado", None) == clave_an:
                return
            self._ultimo_msg_anunciado = clave_an
            cuerpo = (txt or "").replace("\n", " ").strip() or (f"[{mtype}]" if mtype else "")
            if cuerpo:
                nom = (title or str(chat_id)).strip()
                speak(f"{nom}: {cuerpo}", interrupt=False)
        except Exception:
            pass

    def _on_tg_evt_mensaje_editado(self, *args, **kwargs):
        wx.CallAfter(lambda: self._solicitar_refresco_ui(arbol=False, lista=True) if self else None)

    def _on_tg_evt_mensajes_borrados(self, *args, **kwargs):
        wx.CallAfter(lambda: self._solicitar_refresco_ui(arbol=False, lista=True) if self else None)

    def _on_tg_evt_chat_actualizado(self, *args, **kwargs):
        acc_id = args[0] if len(args) > 0 and isinstance(args[0], int) else kwargs.get("account_id")
        if acc_id is None or acc_id == self.active_account_id:
            wx.CallAfter(lambda: self._solicitar_refresco_ui(arbol=True, lista=True) if self else None)

    def _on_tg_evt_typing(self, *args, **kwargs):
        desc = ""
        if len(args) >= 3:
            desc = str(args[2] or "")
        elif args and isinstance(args[0], dict):
            desc = args[0].get("descripcion", "")
        elif "descripcion" in kwargs:
            desc = kwargs["descripcion"]
        if desc:
            def _aplicar():
                if not self or not getattr(self, "status_bar", None) or not self._puede_refrescar_ui_ahora():
                    return
                self.status_bar.SetStatusText(desc, 0)
                t_prev = getattr(self, "_typing_status_timer", None)
                if t_prev:
                    try:
                        t_prev.Stop()
                    except Exception:
                        pass
                self._typing_status_timer = wx.CallLater(
                    3000,
                    lambda: self.status_bar.SetStatusText(_("Listo."), 0)
                    if self and self._puede_refrescar_ui_ahora() else None,
                )
            wx.CallAfter(_aplicar)

    def _on_tg_evt_user_status(self, *args, **kwargs):
        pass

    def _on_tg_evt_share_promoted(self, *args, **kwargs):
        acc = args[0] if len(args) > 0 else kwargs.get("account_id")
        did = args[1] if len(args) > 1 else kwargs.get("drive_id")
        nombre = args[2] if len(args) > 2 else kwargs.get("nombre", "")
        if self.active_account_id and acc != self.active_account_id:
            return
        nube_nom = _("Telegram Drive")
        if did:
            try:
                from app.services.tgdrive.tgdrive_service import tgdrive_service
                nube = tgdrive_service.repo.obtener_nube(did)
                if nube and getattr(nube, "name", None):
                    nube_nom = nube.name
            except Exception:
                pass
        wx.CallAfter(
            notificar_inclusivo,
            _("{0} se unió a «{1}» y recibió permisos de lectura y escritura automáticamente.").format(
                nombre or _("El invitado"), nube_nom
            ),
            titulo=_("Permisos de nube compartida"),
            sonido="tgdrive_share_promoted",
        )

    def _on_timer_sync(self, event):
        # Sincronización en segundo plano periódica
        if self.active_account_id:
            self._sincronizar_en_segundo_plano(self.active_account_id, manual=False)

    # --- AYUDA Y ACERCA DE ---
    def _on_ver_manual(self, event):
        from app.core.html_utils import abrir_ayuda_html
        abrir_ayuda_html("manual_es", _("TelegramAccess — Manual de Usuario"), self)

    def _on_ver_teclas(self, event):
        from app.core.html_utils import abrir_ayuda_html
        abrir_ayuda_html("teclas_es", _("TelegramAccess — Atajos de Teclado"), self)

    def _on_acerca_de(self, event):
        texto = _(
            "TelegramAccess\n"
            "Versión: {0}\n"
            "Desarrollador / Adaptador: José Manuel Fernández Cortés\n"
            "Autor original de Social RSS: Héctor J. Benítez Corredera (xebolax)\n"
            "Licencia: GPL (Licencia Pública General de GNU)\n\n"
            "Este programa es la parte referente a Telegram extraída y ampliada a partir de Social RSS, "
            "creada y programada originalmente por su autor Héctor J. Benítez Corredera (xebolax).\n\n"
            "Social RSS gestiona de forma accesible múltiples redes sociales y fuentes de información:\n"
            "• Mastodon\n"
            "• Bluesky\n"
            "• RSS / Atom / Feeds de noticias\n"
            "• X (Twitter)\n"
            "• IRC\n"
            "• Matrix\n"
            "• Reddit\n"
            "• PeerTube / Canales de vídeo y podcast\n\n"
            "Última versión oficial (Latest Release) de Social RSS por xebolax:\n"
            "https://github.com/hxebolax/SocialRSS/releases/latest\n\n"
            "Mejoras e implementaciones de TelegramAccess:\n"
            "• Telegram Drive: almacenamiento ilimitado en tu nube privada personal con carpetas y papelera.\n"
            "• Totalmente optimizado para lectores de pantalla (NVDA, JAWS) y control 100 % por teclado."
        ).format(APP_VERSION)
        mostrar_info(self, texto, _("Acerca de TelegramAccess"))

    def _on_buscar_actualizaciones(self, event=None, silencioso=False):
        """Comprueba en GitHub Releases si hay una versión nueva."""
        from app.services.updater import update_service as upd
        from app.ui.update_dialog import DialogoActualizacion
        import threading

        if not silencioso:
            speak(_("Comprobando actualizaciones de TelegramAccess..."), interrupt=True)

        def _hilo():
            try:
                info = upd.obtener_info_remota()
                if not info:
                    if not silencioso:
                        wx.CallAfter(
                            mostrar_info,
                            self,
                            _("No se pudo comprobar si hay actualizaciones en este momento.\n\n"
                              "Comprueba tu conexión a Internet o inténtalo más tarde."),
                            _("Actualizaciones")
                        )
                    return

                v_remota = info.get("version", "").strip()
                if upd.hay_actualizacion(v_remota):
                    notas = info.get("notes", "")
                    def _mostrar_dlg():
                        dlg = DialogoActualizacion(self, v_remota, notas)
                        dlg.ShowModal()
                        dlg.Destroy()
                    wx.CallAfter(_mostrar_dlg)
                else:
                    if not silencioso:
                        msg = _("TelegramAccess está actualizado.\n\nTienes instalada la versión más reciente ({0}).").format(APP_VERSION)
                        wx.CallAfter(mostrar_info, self, msg, _("Actualizaciones"))
                        speak(msg, interrupt=True)
            except Exception as e:
                log.error(f"Error comprobando actualizaciones: {e}")
                if not silencioso:
                    wx.CallAfter(
                        mostrar_info,
                        self,
                        _("Ocurrió un error al consultar las actualizaciones:\n\n{0}").format(e),
                        _("Error")
                    )

        threading.Thread(target=_hilo, daemon=True).start()

    def _lanzar_y_salir_actualizacion(self, script_path):
        """Guarda configuraciones, lanza el script de actualización y cierra el proceso."""
        import sys as _sys, os as _os
        try:
            config.save()
        except Exception:
            pass
        try:
            from app.core.database import db
            db.close()
        except Exception:
            pass
        try:
            self._lanzar_script_desacoplado(script_path)
        except Exception as e:
            log.error(f"No se pudo lanzar el script de actualización: {e}")
            mostrar_info(self, _("No se pudo iniciar la actualización automáticamente."))
            return

        log.info("Lanzado el script de actualización; cerrando aplicación.")
        try:
            from app.core.logger import vaciar
            vaciar()
            _sys.stdout.flush()
            _sys.stderr.flush()
        except Exception:
            pass
        _os._exit(0)

    def _lanzar_script_desacoplado(self, script_path):
        """Lanza el archivo .bat desacoplado para que sobreviva al cierre del proceso."""
        import subprocess
        CREATE_NO_WINDOW = 0x08000000
        subprocess.Popen(
            ["cmd", "/c", script_path],
            creationflags=CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )

    def _on_preferencias(self, event):
        dlg = PreferencesDialog(self)
        if dlg.ShowModal() == wx.ID_OK:
            self._aplicar_atajos()
            self._cargar_listado_chats()
        dlg.Destroy()

    def _on_personalizar_teclas(self, event):
        dlg = ShortcutsEditorDialog(self)
        if dlg.ShowModal() == wx.ID_OK:
            self._aplicar_atajos()
        dlg.Destroy()

    def _on_mapa_invisible(self, event):
        from .invisible_keymap_editor import InvisibleKeymapEditor
        dlg = InvisibleKeymapEditor(self, frame=self)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_snippets(self, event):
        from .snippets import SnippetsDialog
        dlg = SnippetsDialog(self)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_plantillas(self, event):
        wx.CallAfter(self._abrir_dialogo_plantillas)

    def _abrir_dialogo_plantillas(self):
        try:
            from .plantillas_dialog import EditorPlantillasDialog
            from app.core.config_manager import config
            from app.core.speech import speak
            from app.core.event_bus import event_bus
            dlg = EditorPlantillasDialog(self)
            if dlg.ShowModal() == wx.ID_OK and getattr(dlg, "hubo_cambios", False):
                from app.core.plantillas import definicion
                for clave, val in getattr(dlg, "_finales", {}).items():
                    config.set("accessibility", clave, val)
                    d_pl = definicion(clave)
                    if d_pl and all(plant != val for _n, plant in d_pl.get("presets", [])):
                        config.set("accessibility", f"{clave}_custom", val)
                    elif clave in getattr(dlg, "_limpiar_custom", set()):
                        config.set("accessibility", f"{clave}_custom", "")
                config.save()
                self._cargar_listado_chats()
                event_bus.emit("plantillas_actualizadas")
                self._actualizar_checks_presets()
                speak(_("Plantillas guardadas y aplicadas."), interrupt=True)
            dlg.Destroy()
        except Exception as e:
            log.exception(f"Error al abrir diálogo de plantillas: {e}")
            from .accessible_controls import mostrar_error
            mostrar_error(self, _("No se pudo abrir el editor de plantillas: {0}").format(e))

    def _poblar_submenu_modelos(self, submenu: wx.Menu, clave: str, callback):
        """Rellena un submenú de modelos de lectura e incluye la opción Personalizada si existe."""
        from app.core.plantillas import definicion
        for it in list(submenu.GetMenuItems()):
            submenu.Delete(it)
        d = definicion(clave)
        if not d or "presets" not in d:
            return
        actual = config.get("accessibility", clave, "") or d["default"]
        custom = config.get("accessibility", f"{clave}_custom", "")
        presets = d["presets"]
        if custom and all(p != custom for _n, p in presets):
            nom_c = _("Personalizada")
            it_c = submenu.AppendRadioItem(wx.ID_ANY, nom_c)
            if actual == custom:
                it_c.Check(True)
            self.Bind(wx.EVT_MENU, lambda e, p=custom, n=nom_c: callback(p, n), it_c)
        elif all(p != actual for _n, p in presets):
            nom_c = _("Personalizada")
            it_c = submenu.AppendRadioItem(wx.ID_ANY, nom_c)
            it_c.Check(True)
            self.Bind(wx.EVT_MENU, lambda e, p=actual, n=nom_c: callback(p, n), it_c)
        for nom_fn, plant in presets:
            nom = nom_fn()
            it = submenu.AppendRadioItem(wx.ID_ANY, nom)
            if plant == actual:
                it.Check(True)
            self.Bind(wx.EVT_MENU, lambda e, p=plant, n=nom: callback(p, n), it)

    def _aplicar_preset_chat(self, plantilla: str, nombre: str):
        config.set("accessibility", "telegram_chat", plantilla)
        config.save()
        self._cargar_listado_chats()
        self._actualizar_checks_presets()
        speak(_("Modelo de chats aplicado: {0}").format(nombre), interrupt=True)

    def _aplicar_preset_msg(self, plantilla: str, nombre: str):
        config.set("accessibility", "telegram_message", plantilla)
        config.save()
        from app.core.event_bus import event_bus
        event_bus.emit("plantillas_actualizadas")
        self._actualizar_checks_presets()
        speak(_("Modelo de mensajes aplicado: {0}").format(nombre), interrupt=True)

    def _actualizar_checks_presets(self):
        try:
            if hasattr(self, "_sub_modelos_chats"):
                self._poblar_submenu_modelos(self._sub_modelos_chats, "telegram_chat", self._aplicar_preset_chat)
            if hasattr(self, "_sub_modelos_msgs"):
                self._poblar_submenu_modelos(self._sub_modelos_msgs, "telegram_message", self._aplicar_preset_msg)
        except Exception:
            pass

    def _on_lector_tts(self, event):
        from .tts_dialog import TTSReaderDialog
        texto = ""
        try:
            if wx.TheClipboard.Open():
                if wx.TheClipboard.IsSupported(wx.DataFormat(wx.DF_TEXT)):
                    data = wx.TextDataObject()
                    wx.TheClipboard.GetData(data)
                    texto = data.GetText()
                wx.TheClipboard.Close()
        except Exception:
            pass
        dlg = TTSReaderDialog(self, _("Lector TTS"), texto)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_abrir_carpeta_descargas(self, event):
        from app.core.paths import get_data_path
        from app.core.config_manager import config
        ruta = config.get("telegram", "download_dir", "")
        p = Path(ruta) if ruta else (get_data_path("downloads") / "telegram")
        p.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(p))
        except Exception as e:
            mostrar_error(self, _("No se pudo abrir la carpeta: {0}").format(e))

    def _on_abrir_carpeta_datos(self, event):
        from app.core.paths import DATA_DIR
        try:
            os.startfile(str(DATA_DIR))
        except Exception as e:
            mostrar_error(self, _("No se pudo abrir la carpeta: {0}").format(e))

    def _on_abrir_carpeta_logs(self, event):
        from app.core.paths import get_data_path
        p = get_data_path("logs")
        p.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(p))
        except Exception as e:
            mostrar_error(self, _("No se pudo abrir la carpeta: {0}").format(e))

    def _on_exportar_copia(self, event=None):
        from .backup_dialog import ExportarCopiaDialog
        dlg = ExportarCopiaDialog(self)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_importar_copia(self, event=None):
        from .backup_dialog import ImportarCopiaDialog
        def _detener():
            try:
                if self.timer_sync.IsRunning():
                    wx.CallAfter(self.timer_sync.Stop)
            except Exception:
                pass
            try:
                player_service.detener()
            except Exception:
                pass
            try:
                telegram_service.shutdown()
            except Exception:
                pass
        dlg = ImportarCopiaDialog(self, detener_servicios_cb=_detener)
        dlg.ShowModal()
        importado = dlg.importado
        dlg.Destroy()
        if importado:
            self._construir_arbol()
            self._cargar_listado_chats()
            if confirmar(self, _("¿Cerrar TelegramAccess ahora para reiniciarlo con la copia recién importada?"),
                         _("Reinicio recomendado")):
                self.Close()

    def _on_menu_salir(self, event):
        self.Close()

    def _on_close(self, event):
        if config.get("general", "confirm_exit", True):
            if not confirmar(self, _("¿Desea salir de TelegramAccess?")):
                event.Veto()
                return

        if self.timer_sync.IsRunning():
            self.timer_sync.Stop()

        # Cerrar limpiamente conversaciones abiertas y ventanas de Telegram Drive (guardando borradores/lectura).
        for conv in list(getattr(self, "_convs_abiertas", {}).values()):
            try:
                if bool(conv):
                    if hasattr(conv, "_finalizar_cierre"):
                        conv._finalizar_cierre()
                    conv.Destroy()
            except Exception:
                pass
        self._convs_abiertas.clear()

        for drv in list(getattr(self, "_drive_frames", {}).values()):
            try:
                if bool(drv):
                    drv.Destroy()
            except Exception:
                pass
        self._drive_frames.clear()

        for ev_nom, fn in (
            ("telegram_new_message", self._on_tg_evt_nuevo_mensaje),
            ("telegram_message_edited", self._on_tg_evt_mensaje_editado),
            ("telegram_messages_deleted", self._on_tg_evt_mensajes_borrados),
            ("telegram_chat_updated", self._on_tg_evt_chat_actualizado),
            ("telegram_typing", self._on_tg_evt_typing),
            ("telegram_user_status", self._on_tg_evt_user_status),
            ("tgdrive_share_promoted", self._on_tg_evt_share_promoted),
        ):
            try:
                event_bus.unsubscribe(ev_nom, fn)
            except Exception:
                pass

        # Detener clientes, audio y guardar/cerrar configuración y base de datos limpiamente
        try:
            from app.services.tgdrive.tgdrive_sync import tgdrive_sync
            tgdrive_sync.detener_planificador()
        except Exception:
            pass
        try:
            player_service.detener()
            telegram_service.shutdown()
        except Exception:
            pass
        try:
            config.save()
        except Exception:
            pass
        try:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            db.close()
        except Exception:
            pass

        self.Destroy()
