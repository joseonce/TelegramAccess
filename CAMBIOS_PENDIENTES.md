# Novedades desde la última subida a GitHub (v1.0.59 — commit 2c86fa3)

Registro de todas las mejoras, correcciones y archivos modificados desde la Release **v1.0.59**.

---

## 1. Conversaciones y Telegram Drive independientes (sin bloqueos con `Alt+Tab`)
- **Conversaciones no modales desde la lista principal** (`app/ui/main_frame.py`, `app/ui/telegram_conversation.py`, `app/ui/telegram_conv_acciones.py`):
  - Al abrir un chat desde la ventana principal (`Intro`, menú contextual, búsquedas o *Mensajes guardados*), se abre como ventana independiente (`.Show()`, registrada en `_convs_abiertas` para no duplicar chats ya abiertos).
  - Ya puedes cambiar libremente con `Alt+Tab` entre la lista de chats, las conversaciones abiertas y **Telegram Drive** sin que Drive quede deshabilitado ni bloqueado.
- **Restauración automática del foco al cambiar de ventana** (`app/ui/tgdrive_window.py`, `app/ui/main_frame.py`, `app/ui/telegram_conversation.py`):
  - Añadido `EVT_ACTIVATE` en `TelegramDriveFrame`, `MainFrame` y `TelegramConversationDialog` para devolver el foco a su lista si Windows lo dejó vacío al volver con `Alt+Tab`.
  - `TelegramDriveFrame` pasa a ser ventana independiente (`parent=None`, gestionada en `_drive_frames` y cerrada ordenadamente al salir de la app).
- **Actualización automática de la lista de chats al salir de una conversación** (`app/ui/main_frame.py`, `app/services/telegram/telegram_chats.py`, `app/services/telegram/telegram_mensajes.py`):
  - Al cerrar un chat, además de refrescar de inmediato la caché local conservando la vista y el foco en ese chat, sincroniza silenciosamente en segundo plano con Telegram (`cargar_chats`) y actualiza los contadores de no leídos y últimos mensajes en el árbol y la lista.

## 2. Borradores persistentes por chat y por tema
- **Guardado garantizado al salir por cualquier vía** (`app/ui/telegram_conversation.py`, `app/ui/telegram_conv_acciones.py`):
  - Corregido el fallo por el que salir de un chat con `Escape` o el botón «Cerrar» (`wx.ID_CANCEL`) saltaba `EVT_CLOSE`; ahora `_finalizar_cierre()` se ejecuta siempre (también en `EndModal`, `Escape`, botón Cerrar, `Alt+F4` o cierre de la app).
- **Guardado en tiempo real, cursor al final y foco automático en borradores** (`app/ui/telegram_conv_extras.py`, `app/ui/telegram_conv_acciones.py`, `app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_conversation.py`, `app/ui/main_frame.py`):
  - Guardado local diferido (`config.set_diferido`) mientras escribes en el cuadro de redacción.
  - Conserva el texto exacto (incluidos espacios finales) y, si hay borrador en el chat o tema al entrar en él, coloca automáticamente el foco en el campo de texto (`txt_mensaje`) con el cursor al final (`SetInsertionPointEnd()`) en lugar de la lista de mensajes (manteniéndolo también tras la sincronización inicial del historial).
  - En foros, separa borradores por tema (`_tema_filtro`) y descarta el borrador local si su texto viaja como comentario de un archivo adjunto o pegado.

## 3. Selector accesible de emojis al redactar (`Ctrl+Mayús+E`)
- **Nuevo diálogo `EmojiPickerDialog`** (`app/ui/emoji_picker.py`, `app/ui/shortcut_manager.py`, `app/ui/telegram_conversation.py`, `app/ui/telegram_envio.py`, `app/ui/telegram_conv_acciones.py`, `TECLAS.md`, `data/docs/teclas_es.md`, `data/docs/teclas_es.html`):
  - Atajo **`Ctrl+Mayús+E`** (personalizable en el editor de atajos como `insertar_emoji`, evitando el conflicto de `Ctrl+E` en Windows español) en el cuadro de redacción del chat y en el comentario de *Enviar archivos*, además de la entrada *«Insertar emoji... (Ctrl+Mayús+E)»* en *Más acciones*.
  - Buscador en español (sin distinguir tildes), selector de categorías (*Todas*, *Recientes*, *Caras y emociones*, *Gestos y manos*, *Corazones y amor*, etc.), historial de los últimos 20 emojis usados e inserción directa en la posición del cursor.

## 4. Portapapeles inteligente (`Ctrl+C` y `Ctrl+V`)
- **Copia de audio, vídeo, foto o documento al portapapeles** (`app/ui/telegram_conv_mensajes.py`, `TECLAS.md`, `data/docs/teclas_es.md`, `data/docs/teclas_es.html`):
  - Al pulsar `Ctrl+C` sobre un mensaje con archivo descargable (o elegir *«Copiar archivo al portapapeles (Ctrl+C)»* en el menú contextual), coloca el archivo en el portapapeles (`wx.FileDataObject`; en fotos usa `wx.DataObjectComposite` añadiendo también `BitmapDataObject`) listo para pegar en Explorador, Telegram Drive u otro chat.
  - Si no estaba descargado aún en disco, lo descarga automáticamente mostrando progreso en la fila y al terminar anuncia: **«Descarga terminada, disponible para ser pegado.»** (respetando chats con contenido protegido y manteniendo *«Copiar texto del mensaje»* en el menú contextual).
- **`Ctrl+V` sensible al contenido del portapapeles en conversaciones** (`app/ui/telegram_conv_acciones.py`, `TECLAS.md`, `data/docs/teclas_es.md`, `data/docs/teclas_es.html`):
  - Si el portapapeles contiene archivos o imágenes, sigue abriendo el diálogo previo de envío para adjuntar con comentario.
  - Si contiene texto y el foco está en la lista de mensajes (o fuera del cuadro de redacción), lleva el foco al campo de mensaje y pega el texto ahí directamente.

## 5. Telegram Drive: foco al salir de carpeta, `F2` sensible al contexto y jerarquía real en la Papelera
- **Tecla `F2` sensible al contexto y `Supr` correcto en Transferencias** (`app/ui/tgdrive_window.py`, `app/ui/tgdrive_dialogs.py`, `TECLAS.md`, `data/docs/teclas_es.md`, `data/docs/teclas_es.html`):
  - En Telegram Drive, `F2` pausa primero la reproducción si hay audio reproduciéndose (`player_service` o `player2_service`); si no hay reproducción activa, renombra el elemento enfocado (`Ctrl+F2` sigue renombrando en cualquier momento).
  - En la ventana de *Transferencias*, pulsar `Supr` quita únicamente la transferencia de esa lista sin propagar la tecla a Drive ni enviar archivos de la nube a la papelera.
- **Foco sobre la carpeta recién abandonada** (`app/ui/tgdrive_window.py`):
  - Al subir de nivel (`Retroceso`) o retroceder hacia la carpeta contenedora (`Alt+Izquierda`), el cursor queda situado sobre la carpeta de la que acabas de salir en lugar de volver al principio de la lista.
- **Árbol de carpetas en la Papelera** (`app/services/tgdrive/tgdrive_repo.py`, `app/ui/tgdrive_window.py`):
  - `listar_papelera()` muestra en la raíz de la Papelera únicamente los elementos superiores eliminados (ocultando sus subcarpetas y archivos hijos hasta que entras en ellos).
  - Permite abrir carpetas dentro de la Papelera (`Intro` o menú contextual *Abrir*), ver la ruta `Papelera / Carpeta / ...`, subir de nivel con `Retroceso` conservando el foco en la carpeta anterior, descargar archivos o subárboles desde la Papelera y restaurar de forma segura aunque el padre original siga en la Papelera.

## 6. Reacciones válidas por chat, mensajes propios y botón de pago en bots
- **Reacciones reales permitidas en cada chat** (`app/services/telegram/telegram_mensajes.py`, `app/ui/telegram_conv_mensajes.py`):
  - Añadido `obtener_reacciones_disponibles()` consultando `ChatReactionsNone`, `ChatReactionsSome` y `messages.GetAvailableReactions` (usando los emojis estándar válidos de Telegram como `😁` y `❤`, excluyendo reacciones inactivas o exclusivas de Premium si la cuenta no lo es) para evitar errores `REACTION_INVALID` al reaccionar.
- **Mensajes propios nunca marcados como no leídos, borrado múltiple y opción «solo para mí / para todos»** (`app/services/telegram/telegram_mensajes.py`, `app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_conv_compartir.py`):
  - `_cargar_mensajes_cache()` y `_on_ir_primer_no_leido()` filtran explícitamente los mensajes salientes (`outgoing`) para que tus propios mensajes enviados desde este cliente o desde el móvil nunca reciban la marca `(nuevo)` ni coloquen el separador encima.
  - Si marcas varios mensajes con `Ctrl+Espacio` y pulsas `Supr` o *Borrar*, se borran **todos** los mensajes marcados (limpiando la selección y situando el foco automáticamente en el siguiente mensaje).
  - En chats privados y grupos básicos, al borrar puedes elegir entre **«Borrar solo para mí»** (`revoke=False`) o **«Borrar para todos»** (`revoke=True`); en supergrupos y canales sigue indicando borrado para todos.
- **Botón de pago nativo en bots** (`app/services/telegram/telegram_bots.py`, `app/ui/telegram_bot_dialogs.py`):
  - `pulsar_boton()` reconoce ahora `pay=True` (`tipo="pago"`) e informa claramente que se trata de un botón de pago nativo de Telegram que debe completarse desde el móvil o Telegram Desktop.

## 7. Foros: sincronización real de contadores de no leídos
- **Suma real de no leídos de todos los temas y corrección del «1 sin leer» fantasma** (`app/services/telegram/telegram_chats.py`, `app/services/telegram/telegram_cliente.py`):
  - En los grupos foro (`is_forum`), `telegram_chats.unread_count` se sincroniza ahora con la **suma real** de los no leídos de cada tema (`obtener_temas()`, `marcar_tema_leido_hasta()` y al actualizar diálogos en `cargar_chats()`), evitando que el grupo muestre un conteo distinto (p. ej. 10 en el grupo cuando la suma de temas es 40, o «1 sin leer» fantasma cuando todos los temas están a 0).

## 8. Preferencias, reproducción encadenada de voz e idiomas
- **Reproducción seguida de mensajes de voz consecutivos** (`app/core/config_manager.py`, `app/ui/prefs_telegram.py`, `app/ui/preferences_dialog.py`, `app/services/media_player/player_service.py`, `app/ui/telegram_conversation.py`, `app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_conv_acciones.py`):
  - Nueva opción configurable en *Preferencias → Telegram* (*«Reproducir seguidos los mensajes de voz consecutivos (uno tras otro)»*, activada por defecto vía `chain_voice_messages`).
  - Al reproducir un mensaje de voz/audio y existir otros consecutivos a continuación (saltando el separador de no leídos), los reproduce uno tras otro de forma automática, deteniéndose al pulsar `F4` o al llegar al siguiente mensaje no vocal.
- **Opciones configurables de traducción en Preferencias, traducción del chat completo y modo automático** (`app/core/config_manager.py`, `app/core/migrations.py`, `app/services/translation/translation_service.py`, `app/ui/prefs_avanzado.py`, `app/ui/preferences_dialog.py`, `app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_conv_extras.py`, `app/ui/telegram_conv_acciones.py`, `app/ui/telegram_conversation.py`):
  - En *Preferencias → Traducción* ahora puedes configurar si los mensajes traducidos permanecen traducidos directamente en la lista (`keep_translated_in_list`), si se recuerdan al cerrar y reabrir el chat (`persist_translated_in_list`, guardados en `telegram_message_translations`), si llevan el prefijo `[Traducido] ` (`translated_prefix`), y si se abre además la ventana emergente con el texto completo (`show_dialog_on_translate`).
  - Pulsar `Ctrl+T` de nuevo sobre un mensaje ya traducido en la lista (o elegir *«Mostrar texto original (Ctrl+T)»* en el menú contextual) alterna de vuelta al texto original, y la traducción nativa de Telegram respeta también el idioma de destino configurado.
  - Añadidas en *Más acciones* las opciones **«Traducir mensajes de la conversación...»** (en segundo plano con respaldo automático entre motores gratuitos y pausas suaves), **«Restaurar mensajes al texto original»** y **«Traducir este chat automáticamente»** por conversación (traduce los últimos mensajes entrantes al abrir y los nuevos que lleguen en vivo).
- **Botón «Mostrar contraseña» en campos de contraseña de Preferencias** (`app/ui/accessible_controls.py`, `app/ui/prefs_telegram.py`, `app/ui/prefs_avanzado.py`):
  - Añadido el botón accesible *«Mostrar contraseña» / «Ocultar contraseña»* junto a los tres campos protegidos (`api_hash de Telegram`, `Clave de cifrado de Telegram Drive` y `Contraseña del proxy`), alternando un control sin ocultar para que los lectores de pantalla lean los caracteres reales al mostrarla.
- **Botón «Explorar...» para carpetas de descarga** (`app/ui/prefs_telegram.py`):
  - Añadido selector accesible de carpeta (`wx.DirDialog`) tanto en *Preferencias → Telegram* como en *Preferencias → Telegram Drive*.
- **Traducciones actualizadas y compiladas** (`data/locales/`):
  - Actualizados `.pot`, `.po` y `.mo` en alemán, inglés, francés, italiano y portugués (`de`, `en`, `fr`, `it`, `pt`).

## 9. Persistencia de sesión tras reiniciar, cierre limpio y empaquetado `.zip`
- **Corrección crítica al arrancar con sesión guardada** (`app/ui/main_frame.py`):
  - En Windows, `wx.TreeCtrl.SelectItem()` dispara `EVT_TREE_SEL_CHANGED` de forma síncrona mientras `_construyendo_arbol` seguía a `True`, haciendo que `_on_tree_selection()` saliera sin asignar `active_account_id` y la aplicación mostrara el aviso *«No hay cuentas de Telegram conectadas. Vaya al menú Archivo para Iniciar sesión.»* en cada arranque aunque la sesión estuviera guardada en la base de datos.
  - Extraído `_aplicar_datos_nodo_arbol()` y sincronizado el estado tras finalizar `_construir_arbol()` (corrigiendo también `preservar_seleccion=True` al cambiar de cuenta con anterior/siguiente o en la sincronización en segundo plano, y `_on_importar_copia()`).
- **Cierre limpio de Telegram, configuración y SQLite WAL** (`app/services/telegram/telegram_service.py`, `app/ui/main_frame.py`):
  - Añadido el alias `TelegramService.shutdown()` apuntando a `apagar()` (antes `main_frame` llamaba a `shutdown()`, que fallaba en silencio sin cerrar los clientes ni el `.session`), y añadido guardado de `config`, `PRAGMA wal_checkpoint(TRUNCATE)` y `db.close()` en `_on_close()`.
- **Corrección de hilo en indicador «escribiendo...»** (`app/ui/main_frame.py`):
  - `_on_tg_evt_typing()` ahora ejecuta el cambio de barra de estado y el `wx.CallLater` en el hilo principal mediante `wx.CallAfter()`, evitando errores `wxThread::IsMain()` en los registros de sesión.
- **Paquete `.zip` limpio sin carpetas personales vacías** (`comprimir_build.py`):
  - Eliminada la creación de entradas vacías `TelegramAccess/data/<carpeta_personal>/` dentro del `.zip` (solo se incluyen `bin`, `docs`, `locales` y `sounds`) para no interferir nunca con los datos personales al descomprimir encima de una instalación previa.
- **Estabilidad de foco dentro de conversaciones abiertas** (`app/ui/main_frame.py`):
  - `_construir_arbol(preservar_seleccion=True)` actualiza ahora las etiquetas/contadores del árbol **en el sitio** (`SetItemText`) cuando las cuentas y carpetas no han cambiado, evitando destruir el árbol (`DeleteAllItems`) y lanzar `SelectItem` en segundo plano.
  - Si `MainFrame` no está activo en primer plano (porque estás leyendo una conversación o usando Telegram Drive), las recargas periódicas y los eventos en tiempo real de árbol/lista (`_solicitar_refresco_ui()`) y barra de estado quedan pospuestos hasta que vuelvas a la ventana principal (`_aplicar_refresco_pendiente()`), eliminando saltos de foco al árbol de navegación.
  - `poner_foco_inicial()` evita reclamar el primer plano si ya hay una conversación o Drive abierto.
- **Submenús de traducción, aviso «Traducido» configurable y silencio de «Cifrado» en lista de Drive** (`app/ui/telegram_conv_mensajes.py`, `app/ui/telegram_conv_acciones.py`, `app/ui/telegram_conv_extras.py`, `app/ui/prefs_avanzado.py`, `app/ui/tgdrive_window.py`, `app/core/plantillas.py`):
  - En el menú contextual de mensajes y en *Más acciones...*, las opciones de traducción quedan agrupadas dentro de un submenú **«Traducir»**.
  - En *Preferencias → Traducción*, la casilla **«Indicar «Traducido» delante del mensaje traducido (en la lista y al leerlo)»** permanece siempre disponible y controla tanto el prefijo `[Traducido]` en la lista como el anuncio hablado *«Traducido: ...»* cuando se lee sin ventana emergente.
  - En **Telegram Drive**, la lista principal ya no muestra ni anuncia `Cifrado` en cada elemento para evitar redundancia; ese dato queda reservado a **Propiedades** (`Cifrado: sí / no`).

## 10. Telegram Drive multinube y sincronización unidireccional PC → Nube
- **Múltiples nubes independientes por cuenta** (`app/core/migrations.py`, `app/services/tgdrive/tgdrive_models.py`, `app/services/tgdrive/tgdrive_repo.py`, `app/services/tgdrive/tgdrive_manifest.py`, `app/services/tgdrive/tgdrive_cola.py`, `app/services/tgdrive/tgdrive_service.py`, `app/ui/tgdrive_window.py`, `app/ui/tgdrive_dialogs.py`, `TECLAS.md`, `data/docs/teclas_es.md`, `data/docs/teclas_es.html`):
  - Nueva tabla `tgdrive_drives` (`NubeDrive`) y columna `drive_id` en `tgdrive_items`, `tgdrive_transfers` y `tgdrive_pending_deletes`, migrando automáticamente los datos y el canal de la nube única anterior sin pérdida de archivos.
  - En el menú **Nube** de Telegram Drive se añaden: *«Cambiar de nube... (Ctrl+Mayús+D)»*, *«Nueva nube (canal privado)...»*, *«Vincular canal existente como nube...»*, *«Renombrar esta nube...»*, *«Marcar como nube predeterminada»* y *«Eliminar esta nube por completo...»* (borra solo la nube seleccionada sin afectar al resto).
  - Índices remotos, manifiestos, papelera, contadores, deduplicación y cola de transferencias quedan aislados por nube (`drive_id`).
- **Sincronización unidireccional de carpetas del PC hacia Drive (`PC → Nube`)** (`app/services/tgdrive/tgdrive_sync.py`, `app/core/migrations.py`, `app/ui/tgdrive_dialogs.py`, `app/ui/tgdrive_window.py`, `app/ui/main_frame.py`):
  - Nuevas tablas `tgdrive_sync_pairs` y `tgdrive_sync_state` junto al servicio y planificador `tgdrive_sync` (arranca y se detiene limpiamente con la aplicación).
  - En **Nube → Sincronizar carpetas del PC (PC → Nube)...** (`SincronizarCarpetaDialog` / `EditarSyncCarpetaDialog`) y *«Sincronizar carpetas del PC ahora»*, permite vincular carpetas locales hacia la nube y destino elegidos.
  - Comprueba tamaño y fecha de modificación y, si cambian, calcula la huella (**SHA-256** o **CRC32**, configurable por carpeta): solo sube archivos nuevos o cuyo contenido cambió realmente, enviando la versión reemplazada a la Papelera de Drive sin tocar jamás los archivos locales.
  - Intervalo automático configurable (`Solo manual`, 5, 15, 30 o 60 minutos) y opción de reflejar o no borrados locales en la Papelera (desactivada por defecto).
  - Vigilancia en tiempo real (`watch_changes` mediante `ReadDirectoryChangesW` en Windows con espera de estabilidad de 2 s): detecta al instante archivos creados o modificados en la carpeta del PC y los sincroniza hacia Drive automáticamente sin esperar al temporizador.
- **Progreso de división y unión en archivos grandes (>2 GB)** (`app/services/tgdrive/tgdrive_models.py`, `app/services/tgdrive/tgdrive_split.py`, `app/services/tgdrive/tgdrive_service.py`, `app/services/tgdrive/tgdrive_cola.py`, `app/ui/tgdrive_dialogs.py`, `app/ui/tgdrive_window.py`):
  - Al subir archivos divididos en partes, la ventana de *Transferencias* muestra y anuncia el progreso de división (`Dividiendo ... X%`); al descargarlos y reconstruirlos muestra y anuncia `Uniendo ... X%` (además de reflejar el porcentaje real en la columna de progreso).
