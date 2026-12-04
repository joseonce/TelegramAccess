# -*- coding: utf-8 -*-
"""Diálogos accesibles para exportar e importar copias de seguridad portables entre PCs."""

import os
from datetime import datetime
import wx

from app.core.speech import speak, notificar
from app.core.task_manager import task_manager
from app.core.backup_service import (
    exportar_copia_seguridad,
    inspeccionar_copia_seguridad,
    importar_copia_seguridad,
)
from .accessible_controls import AccessibleTextCtrl, confirmar, mostrar_error, mostrar_info


class ExportarCopiaDialog(wx.Dialog):
    """Exporta toda la configuración, api_id/api_hash, claves de IA, sesiones y base de datos
    a un archivo ZIP con las credenciales cifradas por contraseña."""

    def __init__(self, parent):
        super().__init__(
            parent,
            title=_("Exportar copia de seguridad (migración a otro PC)"),
            size=(560, 340),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=_("Exportar copia de seguridad"),
        )
        self._init_ui()
        self.CenterOnParent()

    def _init_ui(self):
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(
            wx.StaticText(
                self,
                label=_(
                    "Crea un archivo portátil para llevar toda tu configuración a otro ordenador "
                    "(incluidos api_id, api_hash, claves de IA, plantillas, atajos y sesiones). "
                    "Las credenciales irán cifradas con la contraseña que elijas aquí:"
                ),
            ),
            0, wx.ALL | wx.EXPAND, 10,
        )

        f_ruta = wx.BoxSizer(wx.HORIZONTAL)
        f_ruta.Add(wx.StaticText(self, label=_("Archivo de &destino (.zip):")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        nombre_def = f"TelegramAccess_Copia_{datetime.now().strftime('%Y%m%d_%H%M')}.zip"
        escr = os.path.join(os.path.expanduser("~"), "Desktop")
        ruta_def = os.path.join(escr if os.path.isdir(escr) else os.path.expanduser("~"), nombre_def)
        self.txt_ruta = AccessibleTextCtrl(
            self, value=ruta_def, name=_("Ruta del archivo ZIP de destino"),
            ayuda_texto=_("Ruta completa del archivo .zip donde se guardará la copia de seguridad."),
        )
        f_ruta.Add(self.txt_ruta, 1, wx.EXPAND | wx.RIGHT, 6)
        b_examinar = wx.Button(self, label=_("E&xaminar..."))
        b_examinar.SetHelpText(_("Permite elegir otra carpeta o nombre para el archivo de copia de seguridad."))
        b_examinar.Bind(wx.EVT_BUTTON, self._on_examinar)
        f_ruta.Add(b_examinar, 0)
        s.Add(f_ruta, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        f_p1 = wx.BoxSizer(wx.HORIZONTAL)
        f_p1.Add(wx.StaticText(self, label=_("&Contraseña de cifrado:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.txt_pass1 = AccessibleTextCtrl(
            self, style=wx.TE_PASSWORD, name=_("Contraseña para cifrar las credenciales"),
            ayuda_texto=_("Escribe una contraseña (mínimo 4 caracteres) para proteger tus api_id, api_hash y claves privadas dentro del archivo."),
        )
        f_p1.Add(self.txt_pass1, 1, wx.EXPAND)
        s.Add(f_p1, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        f_p2 = wx.BoxSizer(wx.HORIZONTAL)
        f_p2.Add(wx.StaticText(self, label=_("&Repetir contraseña:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.txt_pass2 = AccessibleTextCtrl(
            self, style=wx.TE_PASSWORD, name=_("Repetir contraseña"),
            ayuda_texto=_("Vuelve a escribir exactamente la misma contraseña para evitar errores."),
        )
        f_p2.Add(self.txt_pass2, 1, wx.EXPAND)
        s.Add(f_p2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.cb_incluir_db = wx.CheckBox(
            self,
            label=_("&Incluir base de datos (cuentas, historial de chats, Telegram Drive y snippets)"),
        )
        self.cb_incluir_db.SetValue(True)
        self.cb_incluir_db.SetHelpText(_("Recomendado: incluye tus cuentas guardadas, caché de mensajes, fragmentos de texto (snippets) e índice de Telegram Drive."))
        s.Add(self.cb_incluir_db, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_exportar = wx.Button(self, label=_("&Exportar copia"))
        self.btn_exportar.SetHelpText(_("Genera el archivo de copia de seguridad listo para llevar a otro ordenador."))
        self.btn_exportar.SetDefault()
        self.btn_exportar.Bind(wx.EVT_BUTTON, self._on_exportar)
        btns.Add(self.btn_exportar, 0, wx.ALL, 5)

        b_cancel = wx.Button(self, wx.ID_CANCEL, _("&Cancelar"))
        btns.Add(b_cancel, 0, wx.ALL, 5)
        s.Add(btns, 0, wx.ALIGN_RIGHT | wx.ALL, 6)

        self.SetSizer(s)
        self.txt_pass1.SetFocus()

    def _on_examinar(self, event=None):
        actual = self.txt_ruta.GetValue().strip()
        dlg = wx.FileDialog(
            self,
            message=_("Guardar copia de seguridad como"),
            defaultDir=os.path.dirname(actual) if actual else "",
            defaultFile=os.path.basename(actual) if actual else "TelegramAccess_Copia.zip",
            wildcard=_("Copias de TelegramAccess (*.zip)|*.zip"),
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        if dlg.ShowModal() == wx.ID_OK:
            self.txt_ruta.SetValue(dlg.GetPath())
        dlg.Destroy()

    def _on_exportar(self, event=None):
        ruta = self.txt_ruta.GetValue().strip()
        p1 = self.txt_pass1.GetValue()
        p2 = self.txt_pass2.GetValue()
        incluir_db = self.cb_incluir_db.GetValue()
        if not ruta:
            mostrar_error(self, _("Elige un archivo ZIP de destino."))
            self.txt_ruta.SetFocus()
            return
        if len(p1) < 4:
            mostrar_error(self, _("La contraseña debe tener al menos 4 caracteres."))
            self.txt_pass1.SetFocus()
            return
        if p1 != p2:
            mostrar_error(self, _("Las dos contraseñas no coinciden."))
            self.txt_pass2.SetFocus()
            return

        self.btn_exportar.Disable()
        speak(_("Creando copia de seguridad, por favor espera..."), interrupt=True)

        def _bg(ctx):
            return exportar_copia_seguridad(ruta, p1, incluir_db=incluir_db)

        def _fin(res, err):
            if not self:
                return
            self.btn_exportar.Enable()
            if err:
                mostrar_error(self, _("No se pudo crear la copia: {0}").format(err))
                return
            mb = (res.get("size_bytes", 0) or 0) / (1024 * 1024)
            api_txt = _("Sí (api_id y api_hash incluidos)") if res.get("has_api_credentials") else _("No configuradas")
            msg = _(
                "Copia de seguridad guardada en:\n{0}\n\n"
                "Tamaño: {1:.2f} MB\n"
                "Credenciales API de Telegram: {2}\n"
                "Secretos cifrados: {3}\n"
                "Archivos de configuración: {4}\n"
                "Archivos de sesión: {5}\n"
                "Base de datos incluida: {6}"
            ).format(
                res["ruta"], mb, api_txt, res["secrets_count"],
                res["config_count"], res["session_count"],
                _("Sí") if res["has_db"] else _("No"),
            )
            notificar(_("Copia de seguridad exportada correctamente."))
            mostrar_info(self, msg, _("Copia completada"))
            self.EndModal(wx.ID_OK)

        task_manager.start_task(_bg, callback=_fin, pass_context=True)


class ImportarCopiaDialog(wx.Dialog):
    """Restaura una copia exportada previamente, recifrando api_id/api_hash y demás secretos
    con la protección DPAPI del ordenador actual."""

    def __init__(self, parent, detener_servicios_cb=None):
        super().__init__(
            parent,
            title=_("Importar copia de seguridad (desde otro PC)"),
            size=(540, 270),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=_("Importar copia de seguridad"),
        )
        self._detener_servicios_cb = detener_servicios_cb
        self.importado = False
        self._init_ui()
        self.CenterOnParent()

    def _init_ui(self):
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(
            wx.StaticText(
                self,
                label=_(
                    "Selecciona el archivo .zip creado en el otro ordenador e introduce la contraseña "
                    "con la que lo cifraste para restaurar tu configuración, api_id, api_hash y sesiones:"
                ),
            ),
            0, wx.ALL | wx.EXPAND, 10,
        )

        f_ruta = wx.BoxSizer(wx.HORIZONTAL)
        f_ruta.Add(wx.StaticText(self, label=_("&Archivo de copia (.zip):")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.txt_ruta = AccessibleTextCtrl(
            self, name=_("Ruta del archivo ZIP de copia de seguridad"),
            ayuda_texto=_("Ruta al archivo .zip exportado desde otro ordenador o copia anterior."),
        )
        f_ruta.Add(self.txt_ruta, 1, wx.EXPAND | wx.RIGHT, 6)
        b_examinar = wx.Button(self, label=_("E&xaminar..."))
        b_examinar.SetHelpText(_("Abre el selector de archivos para elegir la copia de seguridad .zip."))
        b_examinar.Bind(wx.EVT_BUTTON, self._on_examinar)
        f_ruta.Add(b_examinar, 0)
        s.Add(f_ruta, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        f_p = wx.BoxSizer(wx.HORIZONTAL)
        f_p.Add(wx.StaticText(self, label=_("&Contraseña de la copia:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.txt_pass = AccessibleTextCtrl(
            self, style=wx.TE_PASSWORD, name=_("Contraseña de descifrado"),
            ayuda_texto=_("Introduce la contraseña que elegiste al exportar la copia de seguridad."),
        )
        f_p.Add(self.txt_pass, 1, wx.EXPAND)
        s.Add(f_p, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_importar = wx.Button(self, label=_("&Importar copia"))
        self.btn_importar.SetHelpText(_("Comprueba la contraseña, muestra un resumen y restaura toda la configuración en este equipo."))
        self.btn_importar.SetDefault()
        self.btn_importar.Bind(wx.EVT_BUTTON, self._on_importar)
        btns.Add(self.btn_importar, 0, wx.ALL, 5)

        btns.Add(wx.Button(self, wx.ID_CANCEL, _("&Cancelar")), 0, wx.ALL, 5)
        s.Add(btns, 0, wx.ALIGN_RIGHT | wx.ALL, 6)

        self.SetSizer(s)
        self.txt_ruta.SetFocus()

    def _on_examinar(self, event=None):
        dlg = wx.FileDialog(
            self,
            message=_("Seleccionar copia de seguridad"),
            wildcard=_("Copias de TelegramAccess (*.zip)|*.zip"),
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        if dlg.ShowModal() == wx.ID_OK:
            self.txt_ruta.SetValue(dlg.GetPath())
            self.txt_pass.SetFocus()
        dlg.Destroy()

    def _on_importar(self, event=None):
        ruta = self.txt_ruta.GetValue().strip()
        pwd = self.txt_pass.GetValue()
        if not ruta:
            mostrar_error(self, _("Selecciona primero un archivo de copia de seguridad."))
            self.txt_ruta.SetFocus()
            return
        if not pwd:
            mostrar_error(self, _("Introduce la contraseña de la copia de seguridad."))
            self.txt_pass.SetFocus()
            return

        self.btn_importar.Disable()
        speak(_("Comprobando copia de seguridad..."), interrupt=True)

        def _bg_check(ctx):
            return inspeccionar_copia_seguridad(ruta, pwd)

        def _fin_check(info, err):
            if not self:
                return
            if err:
                self.btn_importar.Enable()
                mostrar_error(self, str(err))
                self.txt_pass.SetFocus()
                return

            api_txt = _("Sí") if info.get("has_api_credentials") else _("No")
            resumen = _(
                "Copia válida (TelegramAccess v{0}):\n"
                "• Credenciales API (api_id / api_hash): {1}\n"
                "• Secretos cifrados: {2}\n"
                "• Archivos de configuración: {3}\n"
                "• Archivos de sesión: {4}\n"
                "• Base de datos incluida: {5}\n\n"
                "Se restaurará toda la configuración en este ordenador (se guardará un respaldo previo "
                "automático en data/backups). ¿Continuar?"
            ).format(
                info.get("version", "?"), api_txt, info.get("secrets_count", 0),
                info.get("config_count", 0), info.get("session_count", 0),
                _("Sí") if info.get("has_db") else _("No"),
            )
            if not confirmar(self, resumen, _("Confirmar importación")):
                self.btn_importar.Enable()
                return

            speak(_("Restaurando copia de seguridad..."), interrupt=True)

            def _bg_imp(ctx):
                return importar_copia_seguridad(ruta, pwd, detener_servicios_cb=self._detener_servicios_cb)

            def _fin_imp(res, err2):
                if not self:
                    return
                self.btn_importar.Enable()
                if err2:
                    mostrar_error(self, _("Error al importar la copia: {0}").format(err2))
                    return
                self.importado = True
                notificar(_("Configuración y credenciales importadas correctamente."))
                mostrar_info(
                    self,
                    _("Copia importada con éxito (incluyendo credenciales cifradas para este equipo).\n\n"
                      "Es recomendable cerrar y volver a abrir TelegramAccess para que todas las cuentas, "
                      "sesiones, idioma y ajustes queden activos limpiamente."),
                    _("Importación completada"),
                )
                self.EndModal(wx.ID_OK)

            task_manager.start_task(_bg_imp, callback=_fin_imp, pass_context=True)

        task_manager.start_task(_bg_check, callback=_fin_check, pass_context=True)
