# -*- coding: utf-8 -*-
"""Diálogo accesible para explorar, abrir y gestionar los temas (topics) de un supergrupo foro."""

from collections import defaultdict
import app.core.i18n
import wx

from app.core.config_manager import config
from app.core.plantillas import columnas_de_plantilla, definicion, pulir_lectura
from app.core.speech import notificar, speak
from app.core.task_manager import task_manager
from app.services.telegram.telegram_service import telegram_service
from app.ui.accessible_controls import (
    AccessibleListCtrl,
    CustomTextEntryDialog,
    confirmar,
    mostrar_error,
)
from app.ui.ui_helpers import formatear_tiempo_relativo


class TelegramTemasDialog(wx.Dialog):
    """Lista los temas de un grupo foro, permite abrir uno para leer/escribir dentro
    de ese hilo y ofrece acciones de gestión (crear, renombrar, cerrar/reabrir, fijar, borrar)."""

    def __init__(self, parent, account_id: int, chat_id: int, chat_title: str,
                 tema_actual=None, es_admin: bool = False):
        super().__init__(
            parent,
            title=_("Temas del foro: {0}").format(chat_title or ""),
            size=(820, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=_("Diálogo de temas del foro"),
        )
        self.account_id = account_id
        self.chat_id = chat_id
        self.chat_title = chat_title or ""
        self._tema_actual = tema_actual
        self._es_admin = bool(es_admin)
        self.temas = []
        self.selected_topic_id = None
        self.selected_topic_title = ""
        self.elegido = False
        self._temas_marcados_leidos = set()

        self._init_ui()
        self.CenterOnParent()
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self._cargar_temas()

    def _init_ui(self):
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(
            wx.StaticText(self, label=_(
                "Temas del foro (pulsa Intro sobre un tema para abrirlo y escribir dentro de él):"
            )),
            0, wx.ALL, 8,
        )

        self.lista = AccessibleListCtrl(
            self,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
            name=_("Lista de temas del foro"),
            ayuda_texto=_(
                "Muestra todos los temas del grupo foro con las mismas columnas configuradas para la lista de chats. Pulsa Intro para abrir ese tema y filtrar la conversación, F5 para actualizar o Aplicaciones para gestionar el tema."
            ),
        )
        self._cols_tema = []
        self._plantilla_actual = ""
        self._construir_columnas_temas()
        self.lista.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self._on_abrir())
        self.lista.Bind(wx.EVT_CONTEXT_MENU, self._on_menu_contextual)
        s.Add(self.lista, 1, wx.EXPAND | wx.ALL, 8)

        row1 = wx.BoxSizer(wx.HORIZONTAL)
        b_abrir = wx.Button(self, label=_("&Abrir tema"))
        b_abrir.SetHelpText(_("Filtra la conversación al tema seleccionado; los mensajes, archivos y notas de voz que envíes irán a ese tema."))
        b_abrir.SetDefault()
        b_abrir.Bind(wx.EVT_BUTTON, lambda e: self._on_abrir())
        row1.Add(b_abrir, 0, wx.ALL, 4)

        b_todos = wx.Button(self, label=_("Ver &todos los temas"))
        b_todos.SetHelpText(_("Quita el filtro por tema y vuelve a mostrar todos los mensajes del grupo juntos."))
        b_todos.Bind(wx.EVT_BUTTON, lambda e: self._seleccionar_todos())
        row1.Add(b_todos, 0, wx.ALL, 4)

        b_crear = wx.Button(self, label=_("&Crear tema..."))
        b_crear.SetHelpText(_("Crea un nuevo tema en este grupo foro."))
        b_crear.Bind(wx.EVT_BUTTON, lambda e: self._on_crear())
        row1.Add(b_crear, 0, wx.ALL, 4)

        b_act = wx.Button(self, label=_("Act&ualizar (F5)"))
        b_act.SetHelpText(_("Vuelve a descargar la lista de temas desde Telegram."))
        b_act.Bind(wx.EVT_BUTTON, lambda e: self._cargar_temas())
        row1.Add(b_act, 0, wx.ALL, 4)
        s.Add(row1, 0, wx.LEFT | wx.RIGHT, 4)

        row2 = wx.BoxSizer(wx.HORIZONTAL)
        self.b_ren = wx.Button(self, label=_("&Renombrar..."))
        self.b_ren.SetHelpText(_("Cambia el título del tema seleccionado."))
        self.b_ren.Bind(wx.EVT_BUTTON, lambda e: self._on_renombrar())
        row2.Add(self.b_ren, 0, wx.ALL, 4)

        self.b_cerrar_t = wx.Button(self, label=_("C&errar / Reabrir"))
        self.b_cerrar_t.SetHelpText(_("Cierra el tema seleccionado para impedir nuevas respuestas o lo reabre si estaba cerrado."))
        self.b_cerrar_t.Bind(wx.EVT_BUTTON, lambda e: self._on_toggle_cerrado())
        row2.Add(self.b_cerrar_t, 0, wx.ALL, 4)

        self.b_fijar = wx.Button(self, label=_("&Fijar / Desfijar"))
        self.b_fijar.SetHelpText(_("Fija o desfija el tema seleccionado en la parte superior del foro."))
        self.b_fijar.Bind(wx.EVT_BUTTON, lambda e: self._on_toggle_fijado())
        row2.Add(self.b_fijar, 0, wx.ALL, 4)

        self.b_borrar = wx.Button(self, label=_("&Borrar"))
        self.b_borrar.SetHelpText(_("Elimina permanentemente el tema seleccionado y sus mensajes del grupo."))
        self.b_borrar.Bind(wx.EVT_BUTTON, lambda e: self._on_borrar())
        row2.Add(self.b_borrar, 0, wx.ALL, 4)

        row2.AddStretchSpacer()
        b_close = wx.Button(self, wx.ID_CANCEL, _("&Salir"))
        b_close.SetHelpText(_("Cierra esta ventana sin cambiar el tema activo en la conversación."))
        row2.Add(b_close, 0, wx.ALL, 4)
        s.Add(row2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)

        self.SetSizer(s)
        self.lista.SetFocus()

    def _on_char_hook(self, event):
        kc = event.GetKeyCode()
        mods = event.GetModifiers()
        if kc == wx.WXK_F5 and mods == wx.MOD_NONE:
            self._cargar_temas()
            return
        if kc == ord("M") and mods == wx.MOD_CONTROL:
            self._on_marcar_leido()
            return
        if kc == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CANCEL)
            return
        event.Skip()

    def _cargar_temas(self):
        speak(_("Cargando temas del foro..."), interrupt=True)

        def _bg(ctx):
            return telegram_service.obtener_temas(self.account_id, self.chat_id)

        def _finish(res, err):
            if not self:
                return
            if err:
                if "CHANNEL_FORUM_MISSING" in str(err).upper():
                    notificar(_("Este supergrupo no tiene temas de foro habilitados."))
                    self.EndModal(wx.ID_CANCEL)
                else:
                    notificar(_("No se pudieron cargar los temas: {0}").format(err))
                return
            self.temas = res or []
            self._pintar()

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    _ANCHOS_CHAT = {
        "chat": 220, "type": 110, "unread": 90, "content": 300,
        "date": 120, "silenciado": 90, "fijado": 80, "verificado": 90, "protegido": 90,
    }

    @staticmethod
    def _plantilla_chat_actual():
        plantilla = config.get("accessibility", "telegram_chat", "") or definicion("telegram_chat")["default"]
        cols = columnas_de_plantilla(plantilla)
        if not cols:
            plantilla = definicion("telegram_chat")["default"]
            cols = columnas_de_plantilla(plantilla)
        return plantilla, cols

    def _construir_columnas_temas(self):
        """Aplica la misma configuración de columnas/plantilla que la lista de chats."""
        plantilla, cols = self._plantilla_chat_actual()
        if plantilla == self._plantilla_actual and self._cols_tema:
            return plantilla, cols
        while self.lista.GetColumnCount() > 0:
            self.lista.DeleteColumn(0)
        for i, (campo, enc) in enumerate(cols):
            self.lista.InsertColumn(i, enc, width=self._ANCHOS_CHAT.get(campo, 120))
        self._cols_tema = cols
        self._plantilla_actual = plantilla
        return plantilla, cols

    @staticmethod
    def _ordenar_temas(temas: list) -> list:
        """Ordena los temas respetando la preferencia `general.newest_first` (fijados primero)."""
        newest_first = bool(config.get("general", "newest_first", True))
        def _clave(t):
            return (int(t.get("last_date_ts") or 0), int(t.get("top_message") or 0))
        fijados = sorted([t for t in temas if t.get("is_pinned")], key=_clave, reverse=newest_first)
        normales = sorted([t for t in temas if not t.get("is_pinned")], key=_clave, reverse=newest_first)
        return fijados + normales

    def _pintar(self, foco_topic_id=None, anunciar_total: bool = True):
        plantilla_chat, cols_chat = self._construir_columnas_temas()
        campos_activos = {c for c, _e in cols_chat}
        col_date_idx = next((i for i, (c, _e) in enumerate(cols_chat) if c == "date"), None)

        self.temas = self._ordenar_temas(self.temas or [])
        self.lista.DeleteAllItems()
        self.lista.limpiar_lecturas()

        # Fila 0: Todos los temas (siguiendo las columnas configuradas)
        titulo_todos = _("Todos los temas (vista general del grupo)")
        estado_todos = _("Activo") if self._tema_actual is None else ""
        chat_todos = f"{titulo_todos} ({estado_todos})" if estado_todos and "type" not in campos_activos else titulo_todos
        vals_todos = {
            "chat": chat_todos,
            "type": estado_todos or _("Vista general"),
            "unread": "",
            "content": "",
            "date": "",
            "silenciado": "",
            "fijado": "",
            "verificado": "",
            "protegido": "",
        }
        for col_idx, (campo, _enc) in enumerate(cols_chat):
            val = vals_todos.get(campo, "")
            if col_idx == 0:
                self.lista.InsertItem(0, val)
            else:
                self.lista.SetItem(0, col_idx, val)
        self.lista.establecer_lectura(
            0, pulir_lectura(plantilla_chat.format_map(defaultdict(str, vals_todos)))
        )

        foco = None
        foco_explicito = None
        primer_no_leido = None
        for idx, t in enumerate(self.temas, start=1):
            titulo = t.get("title") or _("(sin título)")
            no_leidos = int(t.get("unread_count", 0) or 0)
            ultimo_msg = (t.get("last_message") or "").replace("\n", " ").strip()
            last_date = t.get("last_date") or ""
            fecha_rel = formatear_tiempo_relativo(str(last_date)) if last_date else ""
            estados = []
            marcas_titulo = []
            if foco_topic_id is not None and t.get("id") == foco_topic_id:
                foco_explicito = idx
            if t.get("id") == self._tema_actual:
                estados.append(_("Activo"))
                marcas_titulo.append(_("Activo"))
                foco = idx
            if primer_no_leido is None and no_leidos > 0:
                primer_no_leido = idx
            if t.get("is_general") or t.get("id") == 1:
                estados.append(_("General"))
            if t.get("is_closed"):
                estados.append(_("Cerrado"))
                marcas_titulo.append(_("Cerrado"))

            chat_val = f"{titulo} ({', '.join(marcas_titulo)})" if marcas_titulo and "type" not in campos_activos else titulo
            tipo_val = ", ".join(estados) if estados else _("Tema")
            valores = {
                "chat": chat_val,
                "type": tipo_val,
                "unread": _("{0} sin leer").format(no_leidos) if no_leidos > 0 else "",
                "content": ultimo_msg,
                "date": fecha_rel,
                "silenciado": _("Silenciado") if t.get("is_muted") else "",
                "fijado": _("Fijado") if t.get("is_pinned") else "",
                "verificado": "",
                "protegido": "",
            }
            for col_idx, (campo, _enc) in enumerate(cols_chat):
                val = valores.get(campo, "")
                if col_idx == 0:
                    self.lista.InsertItem(idx, val)
                else:
                    self.lista.SetItem(idx, col_idx, val)

            if col_date_idx is not None and last_date:
                self.lista.establecer_fecha(idx, col_date_idx, str(last_date), fecha_rel)

            try:
                lectura = pulir_lectura(plantilla_chat.format_map(defaultdict(str, valores)))
            except Exception:
                lectura = f"{titulo}. {ultimo_msg}".strip()
            self.lista.establecer_lectura(idx, lectura)

        if foco_explicito is not None:
            foco = foco_explicito
        if foco is None:
            if primer_no_leido is not None:
                foco = primer_no_leido
            elif self.temas:
                foco = 1
            else:
                foco = 0

        if self.lista.GetItemCount() > 0:
            self.lista.Focus(foco)
            self.lista.Select(foco)
            self.lista.EnsureVisible(foco)
            self.lista.SetFocus()
        if anunciar_total:
            speak(_("{0} temas disponibles.").format(len(self.temas)), interrupt=False)

    def _tema_seleccionado(self):
        idx = self.lista.GetFirstSelected()
        if idx == -1:
            idx = self.lista.GetFocusedItem()
        if idx <= 0:
            return None
        pos = idx - 1
        if 0 <= pos < len(self.temas):
            return self.temas[pos]
        return None

    def _on_abrir(self):
        idx = self.lista.GetFirstSelected()
        if idx == -1:
            idx = self.lista.GetFocusedItem()
        if idx <= 0:
            self._seleccionar_todos()
            return
        t = self._tema_seleccionado()
        if not t:
            return
        self.selected_topic_id = t.get("id")
        self.selected_topic_title = t.get("title") or ""
        self.elegido = True
        self.EndModal(wx.ID_OK)

    def _seleccionar_todos(self):
        self.selected_topic_id = None
        self.selected_topic_title = ""
        self.elegido = True
        self.EndModal(wx.ID_OK)

    def _on_crear(self):
        dlg = CustomTextEntryDialog(self, _("Título del nuevo tema:"), _("Crear tema del foro"))
        if dlg.ShowModal() == wx.ID_OK:
            titulo = dlg.GetValue().strip()
            dlg.Destroy()
            if not titulo:
                return
            speak(_("Creando tema..."), interrupt=True)

            def _bg(ctx):
                return telegram_service.crear_tema(self.account_id, self.chat_id, titulo)

            def _finish(res, err):
                if not self:
                    return
                if err:
                    mostrar_error(self, _("No se pudo crear el tema: {0}").format(err))
                else:
                    notificar(_("Tema creado: {0}").format(titulo))
                    self._cargar_temas()

            task_manager.start_task(_bg, callback=_finish, pass_context=True)
        else:
            dlg.Destroy()

    def _on_renombrar(self):
        t = self._tema_seleccionado()
        if not t:
            speak(_("Selecciona un tema concreto para renombrarlo."), interrupt=True)
            return
        dlg = CustomTextEntryDialog(self, _("Nuevo título del tema:"), _("Renombrar tema"),
                                    value=t.get("title", ""))
        if dlg.ShowModal() == wx.ID_OK:
            nuevo = dlg.GetValue().strip()
            dlg.Destroy()
            if not nuevo:
                return

            def _bg(ctx):
                return telegram_service.editar_tema(self.account_id, self.chat_id, t["id"], nuevo)

            def _finish(res, err):
                if not self:
                    return
                if err:
                    mostrar_error(self, _("No se pudo renombrar: {0}").format(err))
                else:
                    notificar(_("Tema renombrado."))
                    self._cargar_temas()

            task_manager.start_task(_bg, callback=_finish, pass_context=True)
        else:
            dlg.Destroy()

    def _on_toggle_cerrado(self):
        t = self._tema_seleccionado()
        if not t:
            speak(_("Selecciona un tema concreto primero."), interrupt=True)
            return
        cerrar = not bool(t.get("is_closed"))

        def _bg(ctx):
            return telegram_service.cerrar_tema(self.account_id, self.chat_id, t["id"], cerrar=cerrar)

        def _finish(res, err):
            if not self:
                return
            if err:
                mostrar_error(self, _("Error: {0}").format(err))
            else:
                notificar(_("Tema cerrado.") if cerrar else _("Tema reabierto."))
                self._cargar_temas()

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_toggle_fijado(self):
        t = self._tema_seleccionado()
        if not t:
            speak(_("Selecciona un tema concreto primero."), interrupt=True)
            return
        fijar = not bool(t.get("is_pinned"))

        def _bg(ctx):
            return telegram_service.fijar_tema(self.account_id, self.chat_id, t["id"], fijar=fijar)

        def _finish(res, err):
            if not self:
                return
            if err:
                mostrar_error(self, _("Error: {0}").format(err))
            else:
                notificar(_("Tema fijado.") if fijar else _("Tema desfijado."))
                self._cargar_temas()

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_borrar(self):
        t = self._tema_seleccionado()
        if not t:
            speak(_("Selecciona un tema concreto primero."), interrupt=True)
            return
        if not confirmar(self, _("¿Eliminar el tema «{0}» y todos sus mensajes?").format(t.get("title", "")),
                         _("Borrar tema")):
            return

        def _bg(ctx):
            return telegram_service.borrar_tema(self.account_id, self.chat_id, t["id"])

        def _finish(res, err):
            if not self:
                return
            if err:
                mostrar_error(self, _("No se pudo borrar: {0}").format(err))
            else:
                if self._tema_actual == t.get("id"):
                    self._tema_actual = None
                notificar(_("Tema eliminado."))
                self._cargar_temas()

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_marcar_leido(self):
        t = self._tema_seleccionado()
        if not t:
            speak(_("Selecciona un tema concreto para marcarlo como leído."), interrupt=True)
            return
        unread = int(t.get("unread_count") or 0)
        if unread <= 0:
            speak(_("Este tema no tiene mensajes sin leer."), interrupt=True)
            return
        tid = t.get("id")
        max_msg_id = int(t.get("top_message") or 0)
        titulo = t.get("title") or _("(sin título)")
        speak(_("Marcando tema como leído..."), interrupt=True)

        def _bg(ctx):
            return telegram_service.marcar_tema_leido(
                self.account_id, self.chat_id, tid, max_msg_id=max_msg_id
            )

        def _finish(res, err):
            if not self:
                return
            if err:
                mostrar_error(self, _("No se pudo marcar el tema como leído: {0}").format(err))
                return
            t["unread_count"] = 0
            if res:
                t["read_inbox_max_id"] = max(int(t.get("read_inbox_max_id") or 0), int(res))
            self._temas_marcados_leidos.add(tid)
            self._pintar(foco_topic_id=tid, anunciar_total=False)
            notificar(_("Tema «{0}» marcado como leído.").format(titulo))

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_menu_contextual(self, event):
        t = self._tema_seleccionado()
        menu = wx.Menu()
        it_ab = menu.Append(wx.ID_ANY, _("Abrir tema (Intro)") if t else _("Ver todos los temas"))
        self.Bind(wx.EVT_MENU, lambda e: self._on_abrir(), it_ab)
        if t and int(t.get("unread_count") or 0) > 0:
            it_leido = menu.Append(
                wx.ID_ANY,
                _("Marcar como leído ({0} sin leer)\tCtrl+M").format(int(t.get("unread_count") or 0)),
            )
            self.Bind(wx.EVT_MENU, lambda e: self._on_marcar_leido(), it_leido)
        it_cr = menu.Append(wx.ID_ANY, _("Crear tema..."))
        self.Bind(wx.EVT_MENU, lambda e: self._on_crear(), it_cr)
        if t:
            menu.AppendSeparator()
            it_ren = menu.Append(wx.ID_ANY, _("Renombrar..."))
            it_ce = menu.Append(wx.ID_ANY, _("Reabrir tema") if t.get("is_closed") else _("Cerrar tema"))
            it_fij = menu.Append(wx.ID_ANY, _("Desfijar tema") if t.get("is_pinned") else _("Fijar tema"))
            it_del = menu.Append(wx.ID_ANY, _("Borrar tema..."))
            self.Bind(wx.EVT_MENU, lambda e: self._on_renombrar(), it_ren)
            self.Bind(wx.EVT_MENU, lambda e: self._on_toggle_cerrado(), it_ce)
            self.Bind(wx.EVT_MENU, lambda e: self._on_toggle_fijado(), it_fij)
            self.Bind(wx.EVT_MENU, lambda e: self._on_borrar(), it_del)
        self.PopupMenu(menu)
        menu.Destroy()
