# -*- coding: utf-8 -*-
"""
Proveedor de Inteligencia Artificial para Google Gemini.
Utiliza la librería oficial google-genai cuando está disponible, con soporte completo
y transparente vía REST API directa (requests) como respaldo o fallback sin dependencias externas.
"""

import logging
import importlib.util
from pathlib import Path
import mimetypes
import base64
import requests
import json
from .base_provider import BaseAIProvider
from app.core.config_manager import config
from app.core.errors import AIError

# Carga DIFERIDA de google-genai si está instalado
HAS_GEMINI = importlib.util.find_spec("google.genai") is not None
genai = None
types = None


def _asegurar_sdk():
    """Importa google-genai la primera vez que se usa (carga diferida)."""
    global genai, types
    if genai is None:
        from google import genai as _genai
        from google.genai import types as _types
        genai = _genai
        types = _types

log = logging.getLogger(__name__)

class GeminiProvider(BaseAIProvider):
    """Implementación del proveedor Google Gemini (SDK + REST API nativo)."""
    
    def __init__(self):
        self._client = None
        self._key_idx = 0
        self._key_actual = None

    def _get_keys(self) -> list:
        """Devuelve la lista de claves API de Gemini (varias permiten rotación circular)."""
        claves = config.get("ai", "gemini_api_keys", [])
        if isinstance(claves, str):
            claves = [k.strip() for k in claves.replace(",", "\n").splitlines() if k.strip()]
        claves = [k for k in (claves or []) if k]
        # Compatibilidad con la clave única antigua
        unica = config.get("ai", "gemini_api_key", "")
        if unica and unica not in claves:
            claves.insert(0, unica)
        return claves

    def _get_client(self):
        """Devuelve el cliente SDK de Gemini con la clave activa actual."""
        if not HAS_GEMINI:
            return None
        _asegurar_sdk()
        claves = self._get_keys()
        if not claves:
            raise AIError("No se ha configurado ninguna clave API de Gemini en Preferencias.")
        if self._key_idx >= len(claves):
            self._key_idx = 0
        api_key = claves[self._key_idx]
        if not self._client or self._key_actual != api_key:
            try:
                self._client = genai.Client(api_key=api_key)
                self._key_actual = api_key
            except Exception as e:
                log.error(f"Error al inicializar el cliente Gemini SDK: {e}")
                return None
        return self._client

    def _rotar_clave(self) -> bool:
        """Pasa a la siguiente clave API (rotación circular). Devuelve True si hay otra."""
        claves = self._get_keys()
        if len(claves) <= 1:
            return False
        self._key_idx = (self._key_idx + 1) % len(claves)
        self._client = None
        log.info(f"Rotando a la clave API de Gemini número {self._key_idx + 1} de {len(claves)}.")
        return True

    @staticmethod
    def _es_error_de_cuota(e: Exception) -> bool:
        texto = str(e).lower()
        return ("quota" in texto or "rate" in texto or "429" in texto or
                "resource_exhausted" in texto or "exhausted" in texto)

    def _generar_rest(self, contents_payload, model: str = None) -> str:
        """Llamada directa a la API REST de Google Gemini (sin depender de google-genai)."""
        if model is None:
            model = config.get("ai", "model", "gemini-2.5-flash")
        if "/" in model:
            model = model.split("/")[-1]

        claves = self._get_keys()
        if not claves:
            raise AIError("No se ha configurado ninguna clave API de Gemini en Preferencias.")

        intentos = max(1, len(claves))
        ultimo_error = None
        for _ in range(intentos):
            if self._key_idx >= len(claves):
                self._key_idx = 0
            api_key = claves[self._key_idx]
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            try:
                payload = {"contents": contents_payload}
                resp = requests.post(url, json=payload, timeout=60)
                if resp.status_code == 200:
                    data = resp.json()
                    candidates = data.get("candidates", [])
                    if candidates:
                        parts = candidates[0].get("content", {}).get("parts", [])
                        textos = [p.get("text", "") for p in parts if "text" in p]
                        return "".join(textos) or "Sin respuesta del modelo."
                    return "Sin respuesta del modelo."

                # Error HTTP
                err_text = resp.text
                try:
                    err_json = resp.json()
                    err_text = err_json.get("error", {}).get("message", resp.text)
                except Exception:
                    pass

                ex = Exception(f"HTTP {resp.status_code}: {err_text}")
                ultimo_error = ex
                if (resp.status_code in (429, 503) or self._es_error_de_cuota(ex)) and self._rotar_clave():
                    continue
                raise AIError(f"Error en Gemini API: {err_text}")
            except AIError:
                raise
            except Exception as e:
                ultimo_error = e
                if self._es_error_de_cuota(e) and self._rotar_clave():
                    continue
                raise AIError(f"Error de conexión con Gemini: {e}")

        raise AIError(f"Todas las claves API de Gemini agotaron su cuota o fallaron. Último error: {ultimo_error}")

    def _generar(self, contents, model: str = None) -> str:
        """Ejecuta generate_content rotando de clave si una agota su cuota."""
        if model is None:
            model = config.get("ai", "model", "gemini-2.5-flash")

        # Intentar con el SDK oficial si está disponible
        if HAS_GEMINI:
            try:
                client = self._get_client()
                if client:
                    intentos = max(1, len(self._get_keys()))
                    ultimo_error = None
                    for _ in range(intentos):
                        try:
                            response = client.models.generate_content(model=model, contents=contents)
                            return response.text or "Sin respuesta del modelo."
                        except Exception as e:
                            ultimo_error = e
                            if self._es_error_de_cuota(e) and self._rotar_clave():
                                client = self._get_client()
                                continue
                            raise
            except Exception as e:
                log.warning(f"Error con SDK google-genai ({e}), recurriendo a REST API nativo.")

        # Fallback vía REST API
        # Adaptar contents si es texto simple o lista de textos
        if isinstance(contents, str):
            contents_payload = [{"parts": [{"text": contents}]}]
        elif isinstance(contents, (list, tuple)):
            parts = []
            for item in contents:
                if isinstance(item, str):
                    parts.append({"text": item})
                elif hasattr(item, "text") and item.text:
                    parts.append({"text": item.text})
            contents_payload = [{"parts": parts}] if parts else []
        else:
            contents_payload = [{"parts": [{"text": str(contents)}]}]

        return self._generar_rest(contents_payload, model=model)

    def listar_modelos(self) -> list:
        """Devuelve la lista de modelos de Gemini que soportan generación de contenido."""
        claves = self._get_keys()
        if not claves:
            raise AIError("No se ha configurado ninguna clave API de Gemini en Preferencias.")

        # Si el SDK está disponible, probarlo
        if HAS_GEMINI:
            try:
                client = self._get_client()
                if client:
                    modelos = []
                    for m in client.models.list():
                        nombre = getattr(m, "name", "") or ""
                        acciones = getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None) or []
                        if (not acciones) or any("generateContent" in str(a) for a in acciones):
                            modelos.append(nombre.replace("models/", ""))
                    if modelos:
                        return sorted(set(modelos))
            except Exception as e:
                log.warning(f"Error listando modelos vía SDK: {e}. Usando REST.")

        # Fallback vía REST API
        if self._key_idx >= len(claves):
            self._key_idx = 0
        api_key = claves[self._key_idx]
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
        try:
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
            raise AIError(f"HTTP {resp.status_code}: {resp.text}")
        except Exception as e:
            log.error(f"Error al listar modelos de Gemini vía REST: {e}")
            raise AIError(f"No se pudieron obtener los modelos: {e}")

    def describir_imagen(self, ruta_imagen: str, prompt: str) -> str:
        path = Path(ruta_imagen)
        if not path.exists():
            raise FileNotFoundError(f"Imagen no encontrada: {ruta_imagen}")
        mime_type, _ = mimetypes.guess_type(ruta_imagen)
        if not mime_type:
            mime_type = "image/jpeg"
        with open(path, "rb") as f:
            img_bytes = f.read()

        # Intentar primero con SDK si está presente
        if HAS_GEMINI:
            try:
                _asegurar_sdk()
                return self._generar([types.Part.from_bytes(data=img_bytes, mime_type=mime_type), prompt])
            except Exception as e:
                log.warning(f"Error usando SDK google-genai para imagen ({e}), recurriendo a REST API.")

        # Fallback REST nativo con base64 inline_data
        b64_data = base64.b64encode(img_bytes).decode("ascii")
        contents_payload = [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": b64_data
                        }
                    }
                ]
            }
        ]
        return self._generar_rest(contents_payload)

    def generar_texto_alternativo(self, ruta_imagen: str, prompt: str) -> str:
        return self.describir_imagen(ruta_imagen, prompt)

    def resumir_texto(self, texto: str, prompt: str) -> str:
        return self._generar([prompt, texto])

    def sugerir_hashtags(self, texto: str, prompt: str) -> str:
        return self._generar([prompt, texto])

    def mejorar_redaccion(self, texto: str) -> str:
        prompt = (
            "Corrige la ortografía, gramática y mejora el estilo del siguiente texto en español. "
            "Devuelve ÚNICAMENTE el texto corregido final, sin introducciones, explicaciones, "
            "comentarios ni comillas adicionales."
        )
        return self._generar([prompt, texto])

    def probar_conexion(self) -> bool:
        try:
            return bool(self._generar("test"))
        except Exception as e:
            log.error(f"Fallo de conexión en GeminiProvider: {e}")
            return False
