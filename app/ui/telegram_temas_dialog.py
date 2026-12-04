# -*- coding: utf-8 -*-
"""Diálogo accesible para explorar, abrir y gestionar los temas (topics) de un supergrupo foro."""

import app.core.i18n
import wx

from app.core.speech import notificar, speak
from app.core.task_manager import task_manager
from app.services.telegram.telegram_service import telegram_service
from app.ui.accessible_controls import (
    AccessibleListCtrl,
    CustomTextEntryDialog,
    confirmar,
    mostrar_error,
)


class TelegramTemasDialog(wx.Dialog):
    """Lista los temas de un grupo foro, permite abrir uno para leer/escribir dentro
    de ese hilo y ofrece acciones de gestión (crear, renombrar, cerrar/reabrir, fijar, borrar)."""

    def __init__(self, parent, account_id: int, chat_id: int, chat_title: str,
                 tema_actual=None, es_admin: bool = False):
        super().__init__(
            parent,
            title=_("Temas del foro: {0}").format(chat_title or ""),
            size=(680, 480),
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
                "Muestra todos los temas del grupo foro. Pulsa Intro para abrir ese tema y filtrar la conversación, F5 para actualizar o Aplicaciones para gestionar el tema."
            ),
        )
        self.lista.InsertColumn(0, _("Tema"), width=320)
        self.lista.InsertColumn(1, _("No leídos"), width=100)
        self.lista.InsertColumn(2, _("Estado"), width=200)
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
        if kc == wx.WXK_F5 and event.GetModifiers() == wx.MOD_NONE:
            self._cargar_temas()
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
                notificar(_("No se pudieron cargar los temas: {0}").format(err))
                return
            self.temas = res or []
            self._pintar()

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _pintar(self):
        self.lista.DeleteAllItems()
        # Fila 0: Todos los temas
        self.lista.InsertItem(0, _("Todos los temas (vista general del grupo)"))
        self.lista.SetItem(0, 1, "")
        self.lista.SetItem(0, 2, _("Activo") if self._tema_actual is None else "")

        foco = None
        primer_no_leido = None
        for idx, t in enumerate(self.temas, start=1):
            titulo = t.get("title") or _("(sin título)")
            no_leidos = int(t.get("unread_count", 0) or 0)
            estados = []
            if t.get("id") == self._tema_actual:
                estados.append(_("Activo"))
                foco = idx
            if primer_no_leido is None and no_leidos > 0:
                primer_no_leido = idx
            if t.get("is_general") or t.get("id") == 1:
                estados.append(_("General"))
            if t.get("is_pinned"):
                estados.append(_("Fijado"))
            if t.get("is_closed"):
                estados.append(_("Cerrado"))

            self.lista.InsertItem(idx, titulo)
            self.lista.SetItem(idx, 1, str(no_leidos) if no_leidos > 0 else "")
            self.lista.SetItem(idx, 2, ", ".join(estados))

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

    def _on_menu_contextual(self, event):
        t = self._tema_seleccionado()
        menu = wx.Menu()
        it_ab = menu.Append(wx.ID_ANY, _("Abrir tema (Intro)") if t else _("Ver todos los temas"))
        self.Bind(wx.EVT_MENU, lambda e: self._on_abrir(), it_ab)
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
