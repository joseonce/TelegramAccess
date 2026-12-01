# -*- coding: utf-8 -*-
"""Visor genérico de resultados de IA: muestra siempre el resultado en un cuadro de texto
multilínea accesible (navigable con flechas, tabulador, copia y lector de pantalla).
Si la librería opcional `wx_accessible_webview` está instalada y el texto es markdown,
puede usar la vista web accesible; NUNCA recurre a WebView clásico ni HtmlWindow porque
impiden la lectura y navegación por teclado con lectores de pantalla.
"""
import re
import importlib.util
import logging

import wx

from .accessible_controls import AccessibleTextCtrl

log = logging.getLogger(__name__)

try:
    _
except NameError:
    _ = lambda x: x


# Marcadores que delatan markdown (con al menos uno se trata como markdown).
_RE_MARKDOWN = [
    re.compile(r"^\s{0,3}#{1,6}\s+\S", re.MULTILINE),        # encabezados  # Título
    re.compile(r"^\s{0,3}[-*+]\s+\S", re.MULTILINE),         # lista con viñetas
    re.compile(r"^\s{0,3}\d+\.\s+\S", re.MULTILINE),         # lista numerada
    re.compile(r"\*\*[^\s*][^*]*\*\*"),                      # **negrita**
    re.compile(r"__[^\s_][^_]*__"),                          # __negrita__
    re.compile(r"\[[^\]]+\]\([^)]+\)"),                      # [enlace](url)
    re.compile(r"^\s{0,3}>\s+\S", re.MULTILINE),             # > cita
    re.compile(r"```"),                                       # bloque de código
    re.compile(r"^\s{0,3}(---|\*\*\*|___)\s*$", re.MULTILINE),  # regla horizontal
]


def parece_markdown(texto: str) -> bool:
    """True si el texto contiene marcas de markdown (títulos, listas, negritas, enlaces...)."""
    if not texto:
        return False
    for pat in _RE_MARKDOWN:
        if pat.search(texto):
            return True
    return False


def limpiar_markdown_legible(texto: str) -> str:
    """Convierte marcas markdown habituales en texto limpio y agradable para leer con teclado/voz."""
    if not texto:
        return ""
    t = str(texto)
    # Bloques de código ```lang ... ``` -> quitar cercas
    t = re.sub(r"```[a-zA-Z0-9_-]*\n?", "", t)
    # Enlaces [etiqueta](url) -> etiqueta (url)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", t)
    # Encabezados # Título -> Título
    t = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", t)
    # Listas con viñetas * / - / + -> •
    t = re.sub(r"(?m)^(\s*)[-*+]\s+", r"\1• ", t)
    # Citas > texto -> texto
    t = re.sub(r"(?m)^\s{0,3}>\s?", "", t)
    # Reglas horizontales --- -> línea vacía
    t = re.sub(r"(?m)^\s{0,3}(---|___|\*\*\*)\s*$", "", t)
    # Negritas/cursivas **x**, __x__, `x`
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"__([^_]+)__", r"\1", t)
    t = re.sub(r"`([^`]+)`", r"\1", t)
    # Cursiva simple *x* (evitando viñetas ya convertidas)
    t = re.sub(r"(?<!\S)\*([^*\n]+)\*(?!\S)", r"\1", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def markdown_a_html(texto: str) -> str:
    """Convierte markdown a HTML (cuerpo)."""
    try:
        import markdown as _md
        return _md.markdown(texto or "", extensions=["extra", "sane_lists", "nl2br"])
    except Exception as e:
        log.debug(f"No se pudo convertir markdown con la librería: {e}")
        import html as _html
        parrafos = [f"<p>{_html.escape(p).replace(chr(10), '<br>')}</p>"
                    for p in (texto or "").split("\n\n") if p.strip()]
        return "\n".join(parrafos) or "<p></p>"


class TextoResultadoDialog(wx.Dialog):
    """Diálogo accesible de solo lectura para resultados de IA (descripciones, resúmenes...).
    El foco arranca en el cuadro de texto multilínea y permite tabular a Copiar y Aceptar."""

    def __init__(self, parent, titulo: str, texto: str):
        super().__init__(parent, title=titulo, size=(660, 480),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER, name=titulo)
        self._texto = texto or ""
        self._init_ui(titulo)
        self.CenterOnParent()

    def _init_ui(self, titulo: str):
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label=_("Resultado (usa las flechas para leer o Tab para ir a los botones):")),
              0, wx.LEFT | wx.TOP, 8)
        self.txt = AccessibleTextCtrl(
            self, value=self._texto, style=wx.TE_MULTILINE | wx.TE_READONLY,
            name=titulo,
            ayuda_texto=_("Texto del resultado. Muévete con las flechas para leerlo o pulsa Tab para copiar o cerrar.")
        )
        self.txt.SetInsertionPoint(0)

        def _on_txt_key(ev):
            if ev.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
                self.EndModal(wx.ID_OK)
                return
            ev.Skip()
        self.txt.Bind(wx.EVT_KEY_DOWN, _on_txt_key)
        s.Add(self.txt, 1, wx.EXPAND | wx.ALL, 8)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_copiar = wx.Button(self, label=_("&Copiar texto"))
        self.btn_copiar.Bind(wx.EVT_BUTTON, self._on_copiar)
        btns.Add(self.btn_copiar, 0, wx.ALL, 5)
        btns.AddStretchSpacer()
        self.btn_ok = wx.Button(self, wx.ID_OK, _("&Aceptar"))
        self.btn_ok.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_OK))
        self.btn_ok.SetDefault()
        btns.Add(self.btn_ok, 0, wx.ALL, 5)
        s.Add(btns, 0, wx.EXPAND | wx.ALL, 6)

        self.SetSizer(s)
        self.Bind(wx.EVT_CLOSE, lambda e: self.EndModal(wx.ID_OK))
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.txt.SetFocus()

    def _on_copiar(self, event):
        from app.core.speech import copiar_al_portapapeles
        copiar_al_portapapeles(self._texto, _("Texto copiado al portapapeles."))

    def _on_char_hook(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_OK)
            return
        event.Skip()


def mostrar_resultado(frame, titulo: str, texto: str, mostrar_texto_largo=None):
    """Muestra un resultado de IA de forma 100 % accesible por teclado y lector de pantalla."""
    if parece_markdown(texto) and importlib.util.find_spec("wx_accessible_webview") is not None:
        try:
            dlg = HtmlViewerDialog(frame, titulo, markdown_a_html(texto), texto_plano=texto)
            dlg.ShowModal()
            dlg.Destroy()
            return
        except Exception as e:
            log.debug(f"No se pudo abrir HtmlViewerDialog; se usa visor de texto accesible: {e}")

    texto_legible = limpiar_markdown_legible(texto) if parece_markdown(texto) else (texto or "")
    dlg = TextoResultadoDialog(frame, titulo, texto_legible)
    dlg.ShowModal()
    dlg.Destroy()


class HtmlViewerDialog(wx.Dialog):
    """Diálogo con vista web accesible (wx_accessible_webview) para markdown."""

    def __init__(self, parent, titulo: str, html_cuerpo: str, texto_plano: str = ""):
        super().__init__(parent, title=titulo, size=(760, 560),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER, name=titulo)
        self._titulo = titulo
        try:
            from app.core.html_utils import sanear_html
            self._html = sanear_html(html_cuerpo) or "<p></p>"
        except Exception:
            self._html = "<p></p>"
        self._texto_plano = texto_plano or ""
        self._awv = None
        self._init_ui()
        self.CenterOnParent()
        self._pintado = False
        self.Bind(wx.EVT_SHOW, self._on_show)
        wx.CallAfter(self._pintar_una_vez)

    def _on_show(self, event):
        event.Skip()
        if event.IsShown():
            wx.CallAfter(self._pintar_una_vez)

    def _pintar_una_vez(self):
        if not self or self._pintado:
            return
        self._pintado = True
        self._pintar()

    def _init_ui(self):
        s = wx.BoxSizer(wx.VERTICAL)
        from wx_accessible_webview import AccessibleWebView
        self._awv = AccessibleWebView(self, title=self._titulo, lang="es",
                                      live_region=False, open_links_externally=True)
        s.Add(self._awv.control, 1, wx.EXPAND | wx.ALL, 8)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        b_copiar = wx.Button(self, label=_("&Copiar texto"))
        b_copiar.Bind(wx.EVT_BUTTON, self._on_copiar)
        btns.Add(b_copiar, 0, wx.ALL, 5)
        btns.AddStretchSpacer()
        btns.Add(wx.Button(self, wx.ID_CANCEL, _("Cerra&r")), 0, wx.ALL, 5)
        s.Add(btns, 0, wx.EXPAND | wx.ALL, 4)
        self.SetSizer(s)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CANCEL), id=wx.ID_CANCEL)

    def _pintar(self):
        import html as _html
        cuerpo = f'<h1>{_html.escape(self._titulo)}</h1>{self._html}'
        self._awv.set_content(cuerpo)
        try:
            self._awv.control.SetFocus()
        except Exception:
            pass

    def _on_copiar(self, event):
        from app.core.speech import copiar_al_portapapeles
        copiar_al_portapapeles(self._texto_plano or "", _("Texto copiado al portapapeles."))

    def _on_char_hook(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CANCEL)
            return
        event.Skip()
