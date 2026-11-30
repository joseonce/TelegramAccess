# -*- coding: utf-8 -*-
"""Asistente de mejora de redacción con Inteligencia Artificial.

Permite analizar el texto que el usuario está escribiendo en el campo de mensaje,
corregir la ortografía, gramática y pulir el estilo con IA (Google Gemini), y revisar
el resultado antes de aplicarlo en el mensaje.
Se activa con el atajo Ctrl+Shift+R o desde el botón 'Mejorar redacción'.
"""
import builtins
if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

import wx

from app.core.speech import speak, notificar
from app.core.task_manager import task_manager
from .accessible_controls import AccessibleTextCtrl, mostrar_error


class MejorarRedaccionDialog(wx.Dialog):
    """Diálogo accesible para revisar y editar el texto mejorado por la IA antes de aplicarlo."""

    def __init__(self, parent, original: str, mejorado: str):
        super().__init__(
            parent,
            title=_("Mejora de redacción con IA"),
            size=(580, 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=_("Mejora de redacción con IA")
        )
        self.texto_final = mejorado
        self._init_ui(original, mejorado)
        self.CenterOnParent()

    def _init_ui(self, original: str, mejorado: str):
        sizer = wx.BoxSizer(wx.VERTICAL)

        sizer.Add(wx.StaticText(self, label=_("Texto mejorado por la IA (puedes editarlo o pulsar Enter para aplicar):")), 0, wx.ALL, 8)
        self.txt_mejorado = AccessibleTextCtrl(
            self, value=mejorado, style=wx.TE_MULTILINE,
            size=(540, 260), name=_("Texto mejorado"),
            ayuda_texto=_("Texto sugerido por la IA. Edítalo si lo deseas y pulsa el botón Aplicar o Enter.")
        )
        def _on_key(evt):
            if evt.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and not evt.ShiftDown():
                self.texto_final = self.txt_mejorado.GetValue().strip()
                self.EndModal(wx.ID_OK)
                return
            evt.Skip()
        self.txt_mejorado.Bind(wx.EVT_KEY_DOWN, _on_key)
        sizer.Add(self.txt_mejorado, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_aplicar = wx.Button(self, wx.ID_OK, _("&Aplicar al mensaje"))
        self.btn_aplicar.Bind(wx.EVT_BUTTON, self._on_aplicar)
        self.btn_aplicar.SetDefault()
        btns.Add(self.btn_aplicar, 0, wx.ALL, 5)

        self.btn_cancelar = wx.Button(self, wx.ID_CANCEL, _("&Descartar"))
        btns.Add(self.btn_cancelar, 0, wx.ALL, 5)

        sizer.Add(btns, 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(sizer)
        self.txt_mejorado.SetFocus()
        self.txt_mejorado.SetInsertionPointEnd()

    def _on_aplicar(self, event):
        self.texto_final = self.txt_mejorado.GetValue().strip()
        self.EndModal(wx.ID_OK)


def mejorar_redaccion_campo(text_ctrl):
    """Obtiene el texto del campo (o la selección activa), llama a la IA y ofrece aplicarlo."""
    if text_ctrl is None:
        return

    ini, fin = text_ctrl.GetSelection()
    if ini != fin:
        texto_original = text_ctrl.GetStringSelection().strip()
        es_seleccion = True
    else:
        texto_original = text_ctrl.GetValue().strip()
        es_seleccion = False

    if not texto_original:
        speak(_("Escribe algún texto en el mensaje para que la IA mejore su redacción."), interrupt=True)
        return

    from app.services.ai.ai_service import ai_service
    prov = ai_service.obtener_proveedor_activo()
    if not prov:
        mostrar_error(text_ctrl, _("No hay ningún proveedor de IA configurado. Abre Preferencias > Inteligencia Artificial para configurarlo."))
        return

    speak(_("Mejorando redacción con IA..."), interrupt=True)

    def _bg(ctx):
        return ai_service.mejorar_redaccion(texto_original)

    def _fin(res, err):
        if err or not res:
            err_msg = str(err) if err else _("Respuesta vacía de la IA.")
            notificar(_("Error al mejorar redacción: {0}").format(err_msg))
            return

        parent = text_ctrl.GetTopLevelParent()
        dlg = MejorarRedaccionDialog(parent, texto_original, res)
        if dlg.ShowModal() == wx.ID_OK and dlg.texto_final:
            try:
                if es_seleccion:
                    text_ctrl.Replace(ini, fin, dlg.texto_final)
                else:
                    text_ctrl.SetValue(dlg.texto_final)
                    text_ctrl.SetInsertionPointEnd()
                text_ctrl.SetFocus()
                notificar(_("Texto mejorado aplicado."))
            except Exception:
                pass
        dlg.Destroy()

    task_manager.start_task(_bg, callback=_fin, pass_context=True)


def instalar_asistente_redaccion(text_ctrl):
    """Activa Ctrl+Shift+R en un campo de texto para mejorar la redacción con IA."""
    if text_ctrl is None or getattr(text_ctrl, "_asistente_redaccion_instalado", False):
        return
    text_ctrl._asistente_redaccion_instalado = True

    hook_previo = getattr(text_ctrl, "_char_hook_handler", None)

    def _on_char_hook(event):
        try:
            from app.ui.shortcut_manager import shortcut_manager
            if hasattr(shortcut_manager, "evento_coincide") and shortcut_manager.evento_coincide("mejorar_redaccion_ia", event):
                mejorar_redaccion_campo(text_ctrl)
                return
        except Exception:
            pass
        try:
            if (event.GetKeyCode() == ord('R')
                    and event.GetModifiers() == (wx.MOD_CONTROL | wx.MOD_SHIFT)):
                mejorar_redaccion_campo(text_ctrl)
                return
        except Exception:
            pass
        if hook_previo:
            hook_previo(event)
        else:
            event.Skip()

    text_ctrl._char_hook_handler = _on_char_hook
    text_ctrl.Bind(wx.EVT_CHAR_HOOK, _on_char_hook)
