# -*- coding: utf-8 -*-
"""
Punto de entrada principal para TelegramAccess.
Inicializa el entorno, base de datos, configuraciones, sonidos y lanza la UI.
"""

import sys
import os
import logging
import traceback
import warnings
import socket

warnings.filterwarnings("ignore", message=r".*chardet.*", module="requests")

sys.setswitchinterval(0.001)
socket.setdefaulttimeout(60)

# Asegurar ruta raíz en sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core.paths import inicializar_directorios, asegurar_bin_en_path, get_data_path

log = logging.getLogger(__name__)


def main():
    inicializar_directorios()
    asegurar_bin_en_path()

    from app.core.config_manager import config
    from app.core.logger import configurar_logging
    configurar_logging(debug_mode=config.get("general", "debug", False))

    from app.core.i18n import inicializar_traducciones
    inicializar_traducciones()

    log.info("Iniciando TelegramAccess...")

    import wx
    from app.core.speech import speak

    app = wx.App(False)
    try:
        wx.HelpProvider.Set(wx.SimpleHelpProvider())
    except Exception:
        pass
    from app.ui.wx_plataforma import registrar as _registrar_wx
    _registrar_wx()

    # Atajo global Ctrl+H (ayuda contextual sobre cualquier control enfocado de la app).
    def _on_global_char_hook(event):
        try:
            from app.ui.shortcut_manager import shortcut_manager
            if shortcut_manager.evento_coincide("ayuda_contexto", event):
                from app.ui.accessible_controls import describir_control_enfocado
                describir_control_enfocado()
                return
        except Exception:
            pass
        event.Skip()
    app.Bind(wx.EVT_CHAR_HOOK, _on_global_char_hook)

    try:
        lang_cfg = (config.get("general", "language", "es") or "es").lower()
        _wx_langs = {
            "es": getattr(wx, "LANGUAGE_SPANISH", wx.LANGUAGE_DEFAULT),
            "en": getattr(wx, "LANGUAGE_ENGLISH", wx.LANGUAGE_DEFAULT),
            "pt": getattr(wx, "LANGUAGE_PORTUGUESE", wx.LANGUAGE_DEFAULT),
            "fr": getattr(wx, "LANGUAGE_FRENCH", wx.LANGUAGE_DEFAULT),
            "de": getattr(wx, "LANGUAGE_GERMAN", wx.LANGUAGE_DEFAULT),
            "it": getattr(wx, "LANGUAGE_ITALIAN", wx.LANGUAGE_DEFAULT),
        }
        wx_locale = wx.Locale(_wx_langs.get(lang_cfg, wx.LANGUAGE_DEFAULT))
    except Exception as e:
        log.warning(f"No se pudo fijar la locale de wx: {e}")

    # Comprobación de instancia única
    global _instance_checker
    _instance_checker = wx.SingleInstanceChecker("TelegramAccess-" + wx.GetUserId())
    if _instance_checker.IsAnotherRunning():
        aviso = _("Ya hay otra instancia de TelegramAccess en ejecución.")
        log.warning(aviso)
        print(f"\n[AVISO] {aviso}\n")
        speak(aviso, interrupt=True)
        return

    # Aviso de inicio por voz
    speak(_("Iniciando TelegramAccess. Espere por favor."), interrupt=True, sync=True)

    # Migraciones de base de datos
    from app.core.migrations import ejecutar_migraciones
    try:
        ejecutar_migraciones()
    except Exception as e:
        log.critical(f"Error grave al inicializar la base de datos: {e}")
        speak(_("Error grave al inicializar la base de datos."), interrupt=True)
        sys.exit(1)

    # Inicializar motor de sonido
    from app.services.audio.sound_manager import sound_manager
    if not sound_manager.inicializar():
        log.warning("El sistema de audio no se pudo inicializar. La app se ejecutará sin sonidos.")

    # Crear y mostrar ventana principal
    from app.ui.main_frame import MainFrame
    frame = MainFrame()

    iniciar_en_bandeja = config.get("general", "start_minimized", False)
    if not iniciar_en_bandeja:
        frame.Show(True)
        try:
            from app.ui.wx_plataforma import forzar_primer_plano
            forzar_primer_plano(frame)
        except Exception:
            pass
        wx.CallLater(150, lambda: frame.poner_foco_inicial())
        wx.CallLater(600, lambda: frame.poner_foco_inicial())

    if config.get("general", "ready_sound", True):
        sound_manager.reproducir("ready")
    if config.get("general", "ready_message", True):
        speak(_("TelegramAccess listo."), interrupt=False)

    app.MainLoop()


if __name__ == "__main__":
    main()
