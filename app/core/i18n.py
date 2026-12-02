# -*- coding: utf-8 -*-
"""
Módulo para la internacionalización y localización (i18n) de TelegramAccess.
Usa gettext y expone la función global _() para traducir cadenas.
"""

import gettext
import builtins
import logging
from .config_manager import config
from .paths import get_locales_path

log = logging.getLogger(__name__)

# Nombres legibles de los códigos de idioma (ISO 639-1). Se envuelven al consultarse en nombre_idioma().
NOMBRES_IDIOMA = {
    "es": "Español", "en": "Inglés", "fr": "Francés", "de": "Alemán", "pt": "Portugués",
    "it": "Italiano", "ca": "Catalán", "gl": "Gallego", "eu": "Euskera", "nl": "Neerlandés",
    "ru": "Ruso", "pl": "Polaco", "tr": "Turco", "ar": "Árabe", "zh": "Chino", "ja": "Japonés",
    "ko": "Coreano",
}
_NOMBRES_IDIOMA_EXTRAIBLES = (
    lambda: _("Español"), lambda: _("Inglés"), lambda: _("Francés"), lambda: _("Alemán"),
    lambda: _("Portugués"), lambda: _("Italiano"), lambda: _("Catalán"), lambda: _("Gallego"),
    lambda: _("Euskera"), lambda: _("Neerlandés"), lambda: _("Ruso"), lambda: _("Polaco"),
    lambda: _("Turco"), lambda: _("Árabe"), lambda: _("Chino"), lambda: _("Japonés"),
    lambda: _("Coreano"),
)


def nombre_idioma(codigo: str) -> str:
    """Nombre legible y traducido de un código de idioma (p. ej. 'es' -> 'Español')."""
    base = NOMBRES_IDIOMA.get((codigo or "").lower())
    return _(base) if base else codigo


def idioma_sistema() -> str:
    """Código ISO de 2 letras del idioma del SISTEMA OPERATIVO ('es', 'en', 'de'...)."""
    import locale
    cod = ""
    try:
        import ctypes
        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        cod = locale.windows_locale.get(lcid, "")
    except Exception:
        cod = ""
    if not cod:
        import os
        for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
            valor = os.environ.get(var, "").split(":")[0]
            if valor and valor not in ("C", "POSIX"):
                cod = valor
                break
    if not cod:
        try:
            cod = (locale.getlocale()[0] or "")
        except Exception:
            cod = ""
    return cod.replace("-", "_").split("_")[0].lower()


def _resolver_idioma_inicial() -> str:
    """Idioma con el que arrancar."""
    try:
        if getattr(config, "instalacion_nueva", False):
            sistema = idioma_sistema()
            disponibles = idiomas_disponibles()
            elegido = sistema if sistema in disponibles else "es"
            config.set("general", "language", elegido)
            try:
                config.save()
            except Exception:
                pass
            log.info(f"Primer arranque: idioma del sistema='{sistema}', se usa '{elegido}'.")
            return elegido
    except Exception as e:
        log.debug(f"No se pudo autodetectar el idioma del sistema: {e}")
    return config.get("general", "language", "es")


def idiomas_disponibles() -> list:
    """Códigos de idioma disponibles: siempre 'es' (idioma base del código fuente) más los que tengan
    un catálogo compilado en data/locales/<código>/LC_MESSAGES/*.mo."""
    codigos = {"es"}
    try:
        base = get_locales_path()
        for sub in base.iterdir():
            try:
                lc = sub / "LC_MESSAGES"
                if sub.is_dir() and lc.is_dir() and any(f.suffix == ".mo" for f in lc.iterdir()):
                    codigos.add(sub.name)
            except Exception:
                continue
    except Exception:
        pass
    resto = sorted(codigos - {"es"}, key=lambda c: nombre_idioma(c).lower())
    return ["es"] + resto


def inicializar_traducciones():
    """Configura gettext y carga el idioma."""
    lang = _resolver_idioma_inicial()
    locale_dir = get_locales_path()

    log.info(f"Cargando traducciones para el idioma: {lang} desde {locale_dir}")

    try:
        traduccion = gettext.translation(
            domain="telegramaccess",
            localedir=str(locale_dir),
            languages=[lang],
            fallback=True
        )
        traduccion.install()
        builtins._ = traduccion.gettext
        log.info(f"Idioma '{lang}' cargado con éxito.")
    except Exception as e:
        fallback_trans = gettext.NullTranslations()
        fallback_trans.install()
        builtins._ = fallback_trans.gettext


# Instalar inmediatamente traducción nula para imports iniciales
if not hasattr(builtins, "_"):
    fallback_trans = gettext.NullTranslations()
    fallback_trans.install()
    builtins._ = fallback_trans.gettext


def _(text: str) -> str:
    """Función de traducción que delega a builtins._ o devuelve el texto tal cual."""
    f = getattr(builtins, "_", None)
    return f(text) if callable(f) else str(text)

