# -*- coding: utf-8 -*-
"""Activación unificada de enlaces de Telegram (chats, grupos, canales, invitaciones y carpetas).

Si un enlace apunta a Telegram (`t.me/...`, `telegram.me/...`, `tg://...`), permite previsualizarlo,
unirse y abrir la conversación directamente dentro de TelegramAccess; en caso contrario lo abre en
el navegador web como de costumbre.
"""
import wx

from app.core.privacy import abrir_url
from app.core.speech import notificar, speak
from app.core.task_manager import task_manager
from app.services.telegram.telegram_admin import parsear_enlace_telegram
from app.services.telegram.telegram_service import telegram_service
from .accessible_controls import confirmar, mostrar_error

_TIPOS_ES = {
    "private": lambda: _("el chat"),
    "bot": lambda: _("el bot"),
    "group": lambda: _("el grupo"),
    "supergroup": lambda: _("el supergrupo"),
    "channel": lambda: _("el canal"),
}


def _refrescar_ventana_principal():
    """Refresca la lista de chats de la ventana principal si sigue activa."""
    try:
        app = wx.GetApp()
        top = app.GetTopWindow() if app else None
        if top and hasattr(top, "_cargar_listado_chats"):
            top._cargar_listado_chats()
    except Exception:
        pass


def abrir_chat_resuelto(parent, account_id: int, info: dict):
    """Abre la conversación correspondiente a un diccionario devuelto por inspeccionar/unirse."""
    if not info or info.get("kind") != "chat":
        return
    _refrescar_ventana_principal()
    cid = info.get("chat_id")
    if cid is None:
        return
    mid = info.get("message_id")
    # Si ya estamos dentro de esa misma conversación y hay mensaje destino, saltar directamente a él.
    if (parent is not None and hasattr(parent, "chat_id") and hasattr(parent, "_ir_a_message_id")
            and getattr(parent, "account_id", None) == account_id
            and str(getattr(parent, "chat_id", "")) == str(cid)):
        if mid is not None:
            parent._ir_a_message_id(mid)
        else:
            speak(_("Ya estás en este chat."), interrupt=True)
        return

    from .telegram_conversation import TelegramConversationDialog
    dlg = TelegramConversationDialog(
        parent,
        account_id,
        cid,
        info.get("title") or str(cid),
        chat_type=info.get("chat_type") or "private",
    )
    if mid is not None and hasattr(dlg, "_ir_a_message_id"):
        wx.CallAfter(dlg._ir_a_message_id, mid)
    dlg.ShowModal()
    dlg.Destroy()


def _ejecutar_union(parent, account_id: int, enlace: str):
    """Ejecuta `unirse_por_enlace` en segundo plano y abre el chat resultante."""
    speak(_("Uniéndose al chat..."), interrupt=True)

    def _bg(ctx):
        return telegram_service.unirse_por_enlace(account_id, enlace)

    def _fin(res, err):
        if parent is not None and not parent:
            return
        if err:
            mostrar_error(parent, str(err), _("Error al unirse"))
            return
        if not res:
            return
        kind = res.get("kind")
        if kind == "request_sent":
            notificar(_("Solicitud de unión enviada. Un administrador deberá aceptarla."))
        elif kind == "folder":
            _refrescar_ventana_principal()
            notificar(_("Te has unido a la carpeta compartida."))
        elif kind == "chat":
            notificar(_("Conectado con «{0}».").format(res.get("title") or ""))
            abrir_chat_resuelto(parent, account_id, res)

    task_manager.start_task(_bg, callback=_fin, pass_context=True)


def abrir_enlace_o_chat(parent, account_id: int, url: str, login: bool = False):
    """Abre un enlace en el navegador o, si es de Telegram, lo resuelve/abre dentro de la app."""
    if not url:
        return
    if login:
        if confirmar(
            parent,
            _("Este enlace inicia sesión en un servicio externo con tu cuenta de Telegram. "
              "¿Abrirlo en el navegador?"),
            _("Abrir enlace de inicio de sesión"),
        ) != wx.ID_YES:
            return
        abrir_url(url)
        speak(_("Abriendo enlace."), interrupt=True)
        return

    parsed = parsear_enlace_telegram(url, acepta_arroba=False)
    if not parsed or not account_id:
        abrir_url(url)
        speak(_("Abriendo enlace: {0}").format(url), interrupt=True)
        return

    speak(_("Abriendo enlace en Telegram..."), interrupt=True)

    def _bg(ctx):
        return telegram_service.inspeccionar_enlace(account_id, url)

    def _fin(res, err):
        if parent is not None and not parent:
            return
        if err:
            if confirmar(
                parent,
                _("No se pudo abrir en Telegram ({0}). ¿Abrirlo en el navegador web?").format(err),
                _("Abrir enlace"),
            ) == wx.ID_YES:
                abrir_url(url)
                speak(_("Abriendo enlace: {0}").format(url), interrupt=True)
            return

        kind = (res or {}).get("kind")
        if kind == "folder":
            if confirmar(
                parent,
                _("Este enlace comparte una carpeta de chats de Telegram. ¿Quieres unirte a ella?"),
                _("Unirse a carpeta"),
            ) == wx.ID_YES:
                _ejecutar_union(parent, account_id, res.get("target") or url)
            return

        if kind == "invite_preview":
            titulo = res.get("title") or url
            tipo_fn = _TIPOS_ES.get(res.get("chat_type"), lambda: _("el chat"))
            tipo_txt = tipo_fn()
            miembros = res.get("members_count") or 0
            if res.get("join_by_request"):
                msg = (
                    _("¿Enviar solicitud para unirte a {0} «{1}» ({2} miembros)?").format(tipo_txt, titulo, miembros)
                    if miembros else
                    _("¿Enviar solicitud para unirte a {0} «{1}»?").format(tipo_txt, titulo)
                )
            else:
                msg = (
                    _("¿Unirte a {0} «{1}» ({2} miembros) y abrir la conversación?").format(tipo_txt, titulo, miembros)
                    if miembros else
                    _("¿Unirte a {0} «{1}» y abrir la conversación?").format(tipo_txt, titulo)
                )
            if confirmar(parent, msg, _("Unirse al chat de Telegram")) == wx.ID_YES:
                _ejecutar_union(parent, account_id, res.get("target") or url)
            return

        if kind == "chat":
            if res.get("ya_miembro", True):
                abrir_chat_resuelto(parent, account_id, res)
            else:
                titulo = res.get("title") or url
                tipo_fn = _TIPOS_ES.get(res.get("chat_type"), lambda: _("el chat"))
                if confirmar(
                    parent,
                    _("¿Unirte a {0} «{1}» y abrir la conversación?").format(tipo_fn(), titulo),
                    _("Abrir chat de Telegram"),
                ) == wx.ID_YES:
                    _ejecutar_union(parent, account_id, res.get("target") or url)

    task_manager.start_task(_bg, callback=_fin, pass_context=True)
