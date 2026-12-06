# Cambios incluidos en v1.0.59 (desde v1.0.58)

Resumen de las mejoras y correcciones incorporadas en **v1.0.59**:

1. **Grupos con temas (foros)** (`app/services/telegram/telegram_chats.py`, `app/ui/telegram_temas_dialog.py`, `app/ui/telegram_conv_acciones.py`, `app/ui/telegram_conversation.py`)
   - Ocultación de *Temas del foro...* en supergrupos normales que no tienen foro habilitado y manejo limpio de `CHANNEL_FORUM_MISSING`.
   - Pulsar `Escape` dentro de un tema vuelve a la lista de temas enfocando el tema del que se acaba de salir (y al cancelar con `Escape` regresa a la lista de chats).
   - Unificación de la lista de temas con la plantilla de columnas de chats (`accessibility.telegram_chat`: `No leídos`, `Chat`, `Contenido`, `Fecha`, etc.), ordenación según `general.newest_first` (fijados primero), extracción de último mensaje/fecha/silenciado y respaldo de contador de no leídos.

2. **Redacción, envío configurable y pegado `Ctrl+V` de archivos/imágenes** (`app/core/config_manager.py`, `app/ui/prefs_telegram.py`, `app/ui/preferences_dialog.py`, `app/ui/telegram_conversation.py`, `app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_conv_acciones.py`, `app/ui/telegram_envio.py`)
   - Desplegable en *Preferencias → Telegram* (`telegram.send_key_mode`) para alternar entre `Ctrl+Intro` enviar / `Intro` nueva línea e `Intro` enviar / `Ctrl+Intro` nueva línea.
   - Anuncio de ayuda de tecla de envío una única vez por chat al tomar foco el campo de redacción.
   - Escribir texto desde la lista de mensajes enfoca automáticamente el cuadro de edición conservando el carácter pulsado.
   - Pulsar `Ctrl+V` en la conversación cuando hay archivos o una captura/imagen en el portapapeles abre `TelegramEnviarArchivosDialog` con vista de comentario previo y envío rápido con `Ctrl+Intro`.

3. **Fechas localizadas según el país** (`app/ui/ui_helpers.py`, `app/ui/prefs_general.py`, `app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_mensaje_dialog.py`, `app/ui/telegram_dialogs_perfil.py`, `app/ui/telegram_dialogs_admin.py`, `app/ui/tgdrive_window.py`, `app/ui/tgdrive_dialogs.py`)
   - Detección del formato regional del país (`dd/mm/aaaa` en España, etc.), mostrando solo hora hoy, día en el mes actual, fecha corta en el año actual y año en otros años en toda la interfaz.

4. **Enlaces de Telegram, Propiedades (`Alt+Intro`), Búsqueda y Menús** (`app/ui/telegram_link_helper.py`, `app/services/telegram/telegram_admin.py`, `app/services/telegram/telegram_cliente.py`, `app/ui/main_frame.py`, `app/ui/accessible_controls.py`, `app/ui/telegram_dialogs_admin.py`, `app/ui/telegram_busqueda.py`, `app/ui/telegram_bot_dialogs.py`)
   - Apertura y unión directa unificada para enlaces `t.me` y `tg://` (usuarios, bots, canales/grupos, invitaciones, mensajes y carpetas).
   - `Alt+Intro` abre Propiedades desde la lista de chats o dentro de la conversación; limpieza de duplicados en la barra de menús; filtro por pestañas en Propiedades sin interrumpir el anuncio de pestaña; y botones predeterminados de búsqueda (`Intro`).

5. **Telegram Drive y estabilidad en subidas >2 GB (`FloodPremiumWait`)** (`app/services/telegram/telegram_common.py`, `app/services/telegram/telegram_nucleo.py`, `app/services/tgdrive/tgdrive_storage.py`, `app/services/tgdrive/tgdrive_cola.py`, `app/ui/tgdrive_window.py`)
   - Envoltura de `Session.invoke` para respetar `SleepThreshold` (`60` s) por defecto dentro de `save_file()` cuando Telegram devuelve `FLOOD_PREMIUM_WAIT` en cuentas sin Premium, evitando abortos por bloque y reinicios desde 0 %.
   - Opción única marcable *Papelera* en menú *Ver* con `Escape` para volver a la vista normal; foco automático al crear carpeta; y locución de progreso restringida a la ventana activa de *Transferencias*.

6. **Traducciones** (`data/locales/`)
   - Actualizados y compilados los idiomas `de`, `en`, `fr`, `it` y `pt`.
