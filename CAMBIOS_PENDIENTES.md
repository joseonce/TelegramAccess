# Cambios pendientes de compilar y publicar (desde v1.0.57)

Este registro recopila todas las implementaciones y correcciones realizadas desde que se indicó **no compilar** (tras `v1.0.57`, probando con `ejecutar.bat`) para volcarlas en `RELEASE_NOTES.txt`, actualizar la documentación (`MANUAL.md`, `TECLAS.md`, `README.md`, `data/docs/`) y publicar la próxima versión.

---

## Lista detallada de cambios implementados

1. **Telegram Drive — Eliminación definitiva (`Mayús+Supr`) y menú contextual** (`app/ui/tgdrive_window.py`)
   - Reconocimiento completo de `Supr` normal y del teclado numérico (`WXK_DELETE` / `WXK_NUMPAD_DELETE`) comprobando también el estado físico de `Shift` en Windows (`wx.GetKeyState` / `GetAsyncKeyState`), evitando fallos con Bloq Num activado.
   - Añadida la opción **Eliminar definitivamente (Mayús+Supr)** directamente en el menú contextual de la vista normal.

2. **Propiedades de chat — Enlace del chat y botón Copiar enlace (`Alt+L`)** (`app/services/telegram/telegram_chats.py`, `app/ui/telegram_dialogs_admin.py`)
   - `obtener_info_chat` obtiene automáticamente el enlace público (`https://t.me/<usuario>`, incluidos coleccionables) o de invitación cuando está disponible.
   - La pestaña *Información* de **Propiedades** muestra `Enlace: ...` e incorpora el botón **Copiar enlace del chat (`Alt+L`)** con ayuda contextual (`Ctrl+H`).

3. **Copia de seguridad cifrada y migración entre ordenadores** (`app/core/backup_service.py`, `app/ui/backup_dialog.py`, `app/core/security.py`, `app/ui/main_frame.py`)
   - Nuevas opciones en **Archivo**: **Exportar copia de seguridad (migración)...** e **Importar copia de seguridad...**.
   - Empaqueta ajustes, plantillas, atajos, idioma, sesiones (`.session`), base de datos SQLite en caliente y secretos (`api_id`, `api_hash`, claves de IA y clave de Drive) en `secrets.tgsec` cifrado con PBKDF2-SHA256 + Fernet, re-cifrando automáticamente con el DPAPI del equipo destino al importar (con respaldo previo automático en `data/backups/`).

4. **Lista de chats — Conservar el cursor al salir de una conversación** (`app/ui/main_frame.py`)
   - Al cerrar un chat, el foco vuelve exactamente al mismo chat en la lista (aunque se haya reordenado); solo vuelve al principio al cambiar de categoría, carpeta o cuenta en el árbol.

5. **Grupos con temas (foros) — Apertura directa de temas y salto a mensajes no leídos** (`app/ui/main_frame.py`, `app/ui/telegram_temas_dialog.py`, `app/services/telegram/telegram_chats.py`, `app/services/telegram/telegram_cliente.py`, `app/ui/telegram_conversation.py`, `app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_conv_acciones.py`, `app/core/migrations.py`)
   - Al entrar en un grupo foro (`is_forum = 1`), se abre directamente la lista de temas colocando el foco en el primer tema con mensajes sin leer (`Escape` regresa a los chats).
   - Nueva tabla `telegram_topic_reads`, consulta a `GetForumTopics`, marcado con `ReadDiscussion`, descarga directa del historial del tema (`get_discussion_replies`) y posicionamiento automático en el primer mensaje no leído del tema.

6. **Telegram Drive — Fiabilidad en subidas grandes y deduplicación segura** (`app/services/tgdrive/tgdrive_storage.py`, `app/services/tgdrive/tgdrive_service.py`, `app/services/tgdrive/tgdrive_repo.py`, `app/ui/tgdrive_window.py`)
   - Validación estricta de `message_id` y `file_id` devueltos por Telegram en cada parte subida (si faltan, la transferencia falla en lugar de darse por completada).
   - `buscar_por_sha256` comprueba que todas las partes referenciadas tengan `message_id` y `tg_file_id` reales.
   - Aviso claro al iniciar la subida en segundo plano.

7. **Telegram Drive — Cifrado opcional AES-256-GCM en streaming** (`app/services/tgdrive/tgdrive_crypto.py`, `app/services/tgdrive/tgdrive_service.py`, `app/services/tgdrive/tgdrive_repo.py`, `app/ui/tgdrive_window.py`, `app/ui/prefs_telegram.py`, `app/ui/preferences_dialog.py`, `app/core/security.py`, `app/core/config_manager.py`, `app/core/database.py`, `app/core/migrations.py`)
   - Preferencia en **Preferencias → Telegram Drive** para activar el cifrado AES-256-GCM y guardar la clave protegida con DPAPI.
   - Cifrado y descifrado por bloques de 1 MiB (cabecera `TGDRV1`, `PBKDF2-HMAC-SHA256`), compatible con archivos multi-parte, indicador `Cifrado` en la lista y verificación SHA-256 al descargar.

8. **Telegram Drive — Progreso por voz en primer plano, columna Estado única, Detener/Reintentar y cancelación real** (`app/services/tgdrive/tgdrive_cola.py`, `app/services/tgdrive/tgdrive_storage.py`, `app/services/tgdrive/tgdrive_service.py`, `app/ui/tgdrive_dialogs.py`, `app/ui/tgdrive_window.py`, `app/core/plantillas.py`)
   - Anuncio periódico por lector de pantalla del porcentaje en subidas y descargas según `frecuencia_progreso_seg`, **solo cuando la aplicación está en primer plano** (`_app_en_primer_plano`).
   - La columna **Estado** (`{marcado}`) queda al principio (primera a la izquierda) integrando marcado y estado especial (`Marcado`, `Cifrado`, `Marcado, Cifrado` o vacío si no aplica), eliminando la columna `Estado` duplicada que aparecía vacía al final en `tgdrive_items`.
   - Cancelación real e inmediata de subidas y descargas (simples, multi-parte y pendientes) limpiando archivos `.temp`.
   - En *Transferencias*, el botón *Cancelar* pasa a llamarse **Detener** (visible solo si hay transferencias en curso/pendientes), **Reintentar** aparece solo si hay fallidas/detenidas y **Supr** permite quitar de la lista transferencias terminadas.

9. **Sincronización real de borrado, archivado y categoría «Archivados»** (`app/ui/main_frame.py`, `app/services/telegram/telegram_admin.py`, `app/services/telegram/telegram_chats.py`, `app/services/telegram/telegram_cliente.py`, `app/core/migrations.py`)
   - `salir_chat` resuelve el tipo de chat y ejecuta `delete_chat_history` / `leave_chat(delete=True)` / `leave_chat` en el servidor de Telegram para sincronizar la eliminación con otros clientes.
   - Sincronización de chats archivados (`from_archive=True`), columna `archived` en SQLite, opción contextual dinámica **Archivar este chat** / **Desarchivar este chat** y nueva categoría **Archivados** en el árbol de navegación (`Alt+1`).

10. **Telegram Drive — Ubicación de la ruta en barra de título o barra de estado** (`app/core/config_manager.py`, `app/ui/prefs_telegram.py`, `app/ui/preferences_dialog.py`, `app/ui/tgdrive_window.py`)
    - Preferencia en **Telegram Drive** para elegir mostrar la ruta actual en la **Barra de título** o en la **Barra de estado** (aplicándose en caliente).

11. **Sincronización real de chats silenciados entre clientes** (`app/services/telegram/telegram_cliente.py`, `app/services/telegram/telegram_chats.py`, `app/ui/main_frame.py`)
    - Lectura real de `dialog.raw.notify_settings` (`mute_until` / `silent` y ajustes globales por tipo), corrección de `silenciar_chat`, escucha en vivo de `UpdateNotifySettings` y supresión de sonido de nuevo mensaje en chats silenciados.

12. **Notas de voz (1.5x / 2.0x, precarga y caché) y gestión exacta de mensajes no leídos** (`app/services/media_player/player_service.py`, `app/core/config_manager.py`, `app/ui/shortcut_manager.py`, `app/ui/prefs_telegram.py`, `app/ui/preferences_dialog.py`, `app/ui/main_frame.py`, `app/ui/telegram_conversation.py`, `app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_conv_acciones.py`, `app/services/telegram/telegram_chats.py`, `app/services/telegram/telegram_cliente.py`)
    - Atajos configurables `F6` (ciclo 1.0x → 1.5x → 2.0x), `Mayús+F7` (1.5x) y `Mayús+F8` (2.0x) conservando la velocidad entre notas, más corrección de `config.set_diferido`.
    - Precarga en segundo plano configurable de notas de voz no leídas al entrar en un chat y botón en Preferencias para borrar la caché de voces descargadas.
    - Descarga de historial adaptada a `unread_count` (`max(50, no_leidos + 30)`), frontera de lectura precisa sin marcar de más al entrar (p. ej. 123 → 122), validación con `GetPeerDialogs` y actualización en vivo mediante `UpdateReadHistoryInbox` / `UpdateReadChannelInbox`.

13. **Navegación rápida por inicial y prefijo en la lista de chats y contactos** (`app/ui/main_frame.py`)
    - Pulsar una letra o escribir varias seguidas salta al chat o contacto correspondiente ignorando tildes, emojis iniciales y orden de columnas.

14. **Telegram Drive — Ventana no modal de Transferencias, columna Estado primera y selección múltiple** (`app/ui/tgdrive_dialogs.py`, `app/ui/tgdrive_window.py`)
    - `TransferenciasDialog` pasa de diálogo modal a ventana independiente no modal (`wx.Frame` con `wx.Panel`) reutilizable como instancia única: permite volver libremente a `Telegram Drive` sin bloquearlo, y al cerrar con `Escape`, `Ctrl+W`, `Alt+F4` o **Cerrar** detiene el temporizador y devuelve el foco a la lista de Drive.
    - La columna **Estado** pasa a ser la primera de la izquierda (combinando «Marcado» si procede y el estado de la transferencia), seguida de **Nombre**, **Operación** y **Progreso**.
    - Con `Espacio` se marca/desmarca una transferencia, `Ctrl+A` marca todas y `Ctrl+Mayús+A` las desmarca; los botones **Detener**, **Reintentar** y **Quitar de la lista** (`Supr`) y el menú contextual actúan en lote sobre las marcadas (o sobre la enfocada), conservando las marcas durante el refresco en vivo.

15. **Telegram Drive — Pegar o soltar archivos y carpetas desde el Explorador de Windows** (`app/ui/tgdrive_window.py`)
    - `Ctrl+V` (o **Editar → Pegar** / menú contextual **Pegar**) detecta archivos y carpetas copiados en el Explorador de Windows (`wx.DF_FILENAME`) y los encola directamente en la carpeta actual de Telegram Drive (respetando la prioridad temporal frente a copiar/cortar interno de Drive mediante el número de secuencia del portapapeles).
    - Soporte también para arrastrar y soltar archivos o carpetas desde el Explorador (`_DriveDropTarget`).

---

## Borrador propuesto para `RELEASE_NOTES.txt` (ya volcado a `RELEASE_NOTES.txt` para v1.0.58)

```text
⚠ AVISO IMPORTANTE DE ESTA VERSIÓN:
• Esta actualización incorpora numerosos cambios importantes; lee detenidamente todas las novedades descritas abajo.
• Reinicio de columnas recomendado: debido a los cambios en la estructura y orden de columnas (como la columna única «Estado» al principio en Telegram Drive y las nuevas columnas de plantillas), si habías personalizado alguna plantilla de columnas o ves cabeceras vacías/desordenadas, abre Herramientas → Plantillas de lectura y columnas... y pulsa «Restaurar esta» o «Restaurar todas» para reiniciar la configuración de columnas.
```

```text
• Copias de seguridad cifradas para migración entre ordenadores (Archivo → Exportar / Importar copia de seguridad), incluyendo ajustes, sesiones, base de datos y credenciales (api_id, api_hash, claves de IA y cifrado de Drive).
• Grupos con temas (foros): al abrir un foro muestra directamente sus temas enfocando el primero con mensajes sin leer, y al abrir un tema posiciona el cursor en su primer mensaje no leído.
• Gestión precisa de mensajes no leídos sincronizada con Telegram en tiempo real, más precarga configurable en segundo plano de notas de voz no leídas (con botón para limpiar su caché en Preferencias) y atajos rápidos de velocidad (F6, Mayús+F7 para 1.5x y Mayús+F8 para 2.0x).
• Lista de chats y contactos: navegación rápida por inicial o prefijo al escribir letras, conservación del foco al salir de un chat, nueva categoría «Archivados» en el árbol, opción dinámica Archivar/Desarchivar y sincronización real con otros clientes al borrar o silenciar chats.
• Propiedades de chat: visualización y botón directo «Copiar enlace del chat» (Alt+L).
• Telegram Drive: cifrado opcional AES-256-GCM en streaming configurable en Preferencias, validación estricta en subidas grandes, anuncio de progreso por voz solo cuando la app está en primer plano, columna «Estado» única al principio en Drive y Transferencias, opción de mostrar la ruta en barra de título o de estado, corrección de Mayús+Supr (incluido teclado numérico), cancelación real de subidas/descargas, ventana de Transferencias no modal que no bloquea Drive (cierre directo con Escape/Ctrl+W), botones dinámicos «Detener» y «Reintentar», selección múltiple con Espacio/Ctrl+A y Supr en Transferencias, y pegado o arrastre directo de archivos y carpetas desde el Explorador de Windows (Ctrl+V).
```
