# -*- coding: utf-8 -*-
"""Paneles de preferencias: sección Inteligencia Artificial (mixin).
Configuración del proveedor de IA (Google Gemini, OpenAI, Claude, Llama local...),
claves API, modelos y caché de respuestas.
"""
import builtins
if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

import wx
import logging
from app.core.config_manager import config
from app.core.speech import speak, notificar
from app.core.task_manager import task_manager
from .accessible_controls import AccessibleTextCtrl, mostrar_info, mostrar_error

log = logging.getLogger(__name__)

MODELOS_GEMINI_SUGERIDOS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-1.5-flash",
    "gemini-1.5-pro",
]

class _PrefIAMixin:
    def _panel_ia(self, parent) -> wx.Panel:
        panel = wx.Panel(parent)
        sizer = wx.BoxSizer(wx.VERTICAL)

        # 1. Proveedor de IA
        sizer.Add(wx.StaticText(panel, label=_("Proveedor de Inteligencia Artificial:")), 0, wx.ALL, 5)
        from app.services.ai.ai_service import ai_service
        self._ai_provs = ai_service.proveedores_disponibles()
        self._ai_prov_ids = [p[0] for p in self._ai_provs]
        etiquetas = [p[1] for p in self._ai_provs]

        self.choice_ai_prov = wx.Choice(panel, choices=etiquetas, name=_("Proveedor de IA"))
        prov_actual = config.get("ai", "provider", "gemini")
        idx_prov = self._ai_prov_ids.index(prov_actual) if prov_actual in self._ai_prov_ids else 0
        self.choice_ai_prov.SetSelection(idx_prov)
        sizer.Add(self.choice_ai_prov, 0, wx.EXPAND | wx.ALL, 5)

        # 2. Clave o claves API de Gemini
        sizer.Add(wx.StaticText(panel, label=_("Clave o claves API de Google Gemini (una por línea para rotación):")), 0, wx.ALL, 5)
        claves = config.get("ai", "gemini_api_keys", [])
        if isinstance(claves, list):
            claves_str = "\n".join(claves)
        else:
            claves_str = str(claves or "")
        if not claves_str.strip():
            unica = config.get("ai", "gemini_api_key", "")
            if unica:
                claves_str = unica

        self.txt_gemini_keys = AccessibleTextCtrl(
            panel, value=claves_str, style=wx.TE_MULTILINE, size=(-1, 90),
            name=_("Claves API de Gemini"),
            ayuda_texto=_("Pega aquí tu clave API de Google Gemini. Si introduces varias claves (una por línea), rotarán automáticamente si se agota la cuota gratuita.")
        )
        sizer.Add(self.txt_gemini_keys, 0, wx.EXPAND | wx.ALL, 5)

        # Botones para enlace de Google AI Studio
        btn_link_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_obtener_key = wx.Button(panel, label=_("&Obtener clave gratis en Google AI Studio..."))
        self.btn_obtener_key.SetHelpText(_("Abre Google AI Studio en tu navegador web para crear o copiar tu clave gratuita de Gemini."))
        self.btn_obtener_key.Bind(wx.EVT_BUTTON, self._on_abrir_google_ai_studio)
        btn_link_sizer.Add(self.btn_obtener_key, 0, wx.RIGHT | wx.BOTTOM, 5)

        self.btn_copiar_url = wx.Button(panel, label=_("&Copiar enlace de obtención de clave"))
        self.btn_copiar_url.SetHelpText(_("Copia al portapapeles la dirección web de Google AI Studio para abrirla manualmente."))
        self.btn_copiar_url.Bind(wx.EVT_BUTTON, self._on_copiar_url_ai_studio)
        btn_link_sizer.Add(self.btn_copiar_url, 0, wx.RIGHT | wx.BOTTOM, 5)
        sizer.Add(btn_link_sizer, 0, wx.ALL, 5)

        # 3. Modelo de IA
        sizer.Add(wx.StaticText(panel, label=_("Modelo de Gemini:")), 0, wx.ALL, 5)
        modelo_actual = config.get("ai", "model", "gemini-2.5-flash")
        opciones_modelos = list(MODELOS_GEMINI_SUGERIDOS)
        if modelo_actual not in opciones_modelos:
            opciones_modelos.insert(0, modelo_actual)

        model_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.combo_ai_model = wx.ComboBox(
            panel, value=modelo_actual, choices=opciones_modelos,
            style=wx.CB_DROPDOWN, name=_("Modelo de Gemini")
        )
        self.combo_ai_model.SetHelpText(_("Selecciona o escribe el identificador del modelo de Gemini que se usará para describir imágenes, resumir y mejorar redacción."))
        model_sizer.Add(self.combo_ai_model, 1, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 5)

        self.btn_consultar_modelos = wx.Button(panel, label=_("&Consultar modelos de la cuenta..."))
        self.btn_consultar_modelos.SetHelpText(_("Consulta en línea qué modelos de Gemini tiene habilitados tu clave API y rellena la lista con ellos."))
        self.btn_consultar_modelos.Bind(wx.EVT_BUTTON, self._on_consultar_modelos_gemini)
        model_sizer.Add(self.btn_consultar_modelos, 0, wx.ALIGN_CENTER_VERTICAL)
        sizer.Add(model_sizer, 0, wx.EXPAND | wx.ALL, 5)

        # 4. Caché de respuestas
        self.cb_ai_cache = wx.CheckBox(
            panel,
            label=_("Guardar respuestas en caché SQLite para ahorrar consultas y cuota"),
            name=_("Caché de respuestas de IA")
        )
        self.cb_ai_cache.SetValue(config.get("ai", "cache_responses", True))
        self.cb_ai_cache.SetHelpText(_("Reutiliza resultados recientes de IA guardados localmente para no volver a consumir cuota ante la misma consulta."))
        sizer.Add(self.cb_ai_cache, 0, wx.ALL, 8)

        # 5. Probar conexión
        self.btn_probar_ia = wx.Button(panel, label=_("&Probar conexión con IA"), name=_("Probar conexión con la IA"))
        self.btn_probar_ia.SetHelpText(_("Envía una petición de prueba con la clave y el modelo seleccionados para verificar que la IA responde."))
        self.btn_probar_ia.Bind(wx.EVT_BUTTON, self._on_probar_ia)
        sizer.Add(self.btn_probar_ia, 0, wx.ALL, 8)

        panel.SetSizer(sizer)
        return panel

    def _on_abrir_google_ai_studio(self, event):
        import webbrowser
        webbrowser.open("https://aistudio.google.com/app/apikey")
        speak(_("Abriendo Google AI Studio en tu navegador web..."), interrupt=True)

    def _on_copiar_url_ai_studio(self, event):
        url = "https://aistudio.google.com/app/apikey"
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(url))
            wx.TheClipboard.Flush()
            wx.TheClipboard.Close()
        notificar(_("Enlace copiado al portapapeles."))

    def _on_consultar_modelos_gemini(self, event):
        claves = [k.strip() for k in self.txt_gemini_keys.GetValue().splitlines() if k.strip()]
        if not claves:
            mostrar_error(self, _("Introduce al menos una clave API de Gemini en el cuadro de texto para consultar los modelos disponibles."))
            return
        speak(_("Consultando modelos disponibles en Google Gemini..."), interrupt=True)
        self.btn_consultar_modelos.Disable()

        def _bg(ctx):
            import requests
            api_key = claves[0]
            url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
            resp = requests.get(url, timeout=30)
            if resp.status_code == 200:
                data = resp.json()
                modelos = []
                for m in data.get("models", []):
                    nombre = m.get("name", "").replace("models/", "")
                    metodos = m.get("supportedGenerationMethods", [])
                    if not metodos or "generateContent" in metodos:
                        modelos.append(nombre)
                return sorted(set(modelos))
            err_msg = resp.text
            try:
                err_msg = resp.json().get("error", {}).get("message", resp.text)
            except Exception:
                pass
            raise Exception(f"HTTP {resp.status_code}: {err_msg}")

        def _fin(res, err):
            self.btn_consultar_modelos.Enable()
            if err or not res:
                mostrar_error(self, _("No se pudieron obtener los modelos:\n\n{0}").format(err or "Error"))
                return
            actual = self.combo_ai_model.GetValue()
            self.combo_ai_model.Clear()
            for m in res:
                self.combo_ai_model.Append(m)
            self.combo_ai_model.SetValue(actual if actual in res else (res[0] if res else actual))
            mostrar_info(self, _("Se obtuvieron {0} modelos de generación de contenido.").format(len(res)), _("Modelos disponibles"))

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _on_probar_ia(self, event):
        claves = [k.strip() for k in self.txt_gemini_keys.GetValue().splitlines() if k.strip()]
        if not claves:
            mostrar_error(self, _("Introduce al menos una clave API de Gemini en el cuadro de texto para realizar la prueba."))
            return
        speak(_("Probando conexión con Google Gemini..."), interrupt=True)
        self.btn_probar_ia.Disable()
        modelo = self.combo_ai_model.GetValue().strip() or "gemini-2.5-flash"

        def _bg(ctx):
            import requests
            api_key = claves[0]
            mod = modelo.split("/")[-1]
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent?key={api_key}"
            payload = {"contents": [{"parts": [{"text": "Responde únicamente: Conexión realizada con éxito a Google Gemini."}]}]}
            resp = requests.post(url, json=payload, timeout=20)
            if resp.status_code == 200:
                data = resp.json()
                cand = data.get("candidates", [])
                if cand:
                    parts = cand[0].get("content", {}).get("parts", [])
                    txt = "".join(p.get("text", "") for p in parts if "text" in p)
                    return txt.strip()
                return "Conexión OK"
            err_msg = resp.text
            try:
                err_msg = resp.json().get("error", {}).get("message", resp.text)
            except Exception:
                pass
            raise Exception(f"HTTP {resp.status_code}: {err_msg}")

        def _fin(res, err):
            self.btn_probar_ia.Enable()
            if err:
                mostrar_error(self, _("Fallo de conexión con la IA:\n\n{0}").format(err), _("Prueba de IA"))
            else:
                mostrar_info(self, _("¡Conexión con Google Gemini completada con éxito!\n\nRespuesta del modelo:\n{0}").format(res), _("Prueba de IA exitosa"))

        task_manager.start_task(_bg, callback=_fin, pass_context=True)
