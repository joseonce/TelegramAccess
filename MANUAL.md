# TelegramAccess — Manual de Usuario

**Versión 1.0.59**  
**Desarrollador / Adaptador:** José Manuel Fernández Cortés  
**Autor original de Social RSS:** Héctor J. Benítez Corredera (xebolax)  
**Licencia:** GPL (Licencia Pública General de GNU)  

---

## 1. Introducción y Origen del Proyecto

**TelegramAccess** es un cliente accesible para Windows de Telegram (basado en el motor MTProto Kurigram), diseñado al 100 % para el manejo completo por teclado y optimizado para lectores de pantalla como **NVDA**, **JAWS** y el **Narrador de Windows**.

### Relación con Social RSS
Este programa es la parte referente a Telegram extraída y ampliada a partir de **Social RSS**, una suite accesible multiplataforma creada y programada originalmente por su autor **Héctor J. Benítez Corredera (xebolax)**. 

Social RSS gestiona de forma centralizada y accesible una gran variedad de redes sociales y fuentes de información:
- **Mastodon** (red social descentralizada y federada en el Fediverso).
- **Bluesky** (red social sobre protocolo AT).
- **RSS / Atom / JSON Feeds** (canales de noticias, publicaciones periódicas y podcasts).
- **X (Twitter)** (red social de microblogging).
- **IRC** (redes clásicas de chat como Libera.Chat, OFTC, etc.).
- **Matrix** (mensajería federada segura).
- **Reddit** (comunidades y foros temáticos).
- **PeerTube / Canales de YouTube / GitHub Releases** (difusión de vídeos y seguimiento de software).

La última versión oficial (Latest Release) de **Social RSS** creada por xebolax se encuentra disponible en:  
👉 **[https://github.com/hxebolax/SocialRSS/releases/latest](https://github.com/hxebolax/SocialRSS/releases/latest)**

---

## 2. Novedades e Implementaciones de TelegramAccess respecto a Social RSS

En esta versión independiente adaptada y ampliada por **José Manuel Fernández Cortés**, se han implementado mejoras fundamentales y funciones exclusivas:

1. **Telegram Drive (Almacenamiento en la Nube Personal):**
   - Gestión completa de tu almacenamiento personal de Telegram con soporte para carpetas anidadas, carga y descarga en lote, papelera de reciclaje y atajos rápidos tipo explorador de archivos.

2. **Inteligencia Artificial integrada (Google Gemini y más proveedores):**
   - Sección dedicada en **Preferencias → Inteligencia Artificial** con rotación automática de claves API, prueba de conexión y consulta de modelos.
   - **Descripción de imágenes con IA (`Ctrl+I`)**, **resumen de mensajes largos con IA** desde el menú contextual y **mejora de redacción con IA (`Ctrl+Shift+R`)** mientras escribes tu mensaje.

3. **Plantillas de lectura, columnas y modelos rápidos:**
   - **Importante (reinicio de columnas):** debido a los cambios en la estructura y orden de columnas (como la columna única `Estado` al principio en Telegram Drive), tras actualizar desde una versión anterior es recomendable abrir **Herramientas → Plantillas de lectura y columnas...** y pulsar **Restaurar esta** o **Restaurar todas** para reiniciar la configuración de columnas.
   - Al cerrar una conversación, el foco vuelve al mismo chat en la lista; además puedes escribir la inicial (o varias letras seguidas) para saltar rápidamente a cualquier chat o contacto.
   - Nueva categoría **Archivados** en el árbol de navegación (`Alt+1`), menú contextual dinámico **Archivar este chat** / **Desarchivar este chat** y sincronización real con el móvil/servidor al borrar o silenciar chats.
   - Botón **Copiar enlace del chat (`Alt+L`)** en **Propiedades** del chat.

4. **Copias de Seguridad Cifradas (Migración entre ordenadores):**
   - Desde **Archivo → Exportar copia de seguridad (migración)...** e **Importar copia de seguridad...** puedes trasladar toda tu configuración a otro PC (ajustes, plantillas, atajos, sesiones, base de datos SQLite y credenciales `api_id`, `api_hash`, claves de IA y clave de cifrado de Drive) protegidas con contraseña.

4. **Temas de foro (Topics) e interfaz multilenguaje:**
   - Soporte completo para navegar, filtrar, publicar y gestionar **temas (topics)** en supergrupos configurados como foro mediante el botón **Temas...** (`Alt+A`), el menú **Más acciones** y **Administrar**.
   - Interfaz traducida a **6 idiomas** (español, inglés, portugués, francés, alemán e italiano), seleccionable en **Edición → Preferencias → General**.

5. **Carpetas de Telegram completas:**
   - Soporte integral para crear, renombrar, reordenar, compartir por enlace y editar tanto los chats incluidos como los filtros automáticos (Contactos, Grupos, Canales, Bots, Solo no leídos, Sin silenciados).

6. **Sistema de Actualización Automática Integrada:**
   - Comprobación transparente de nuevas versiones desde GitHub Releases con verificación SHA-256, descarga protegida y **sonido continuo de espera** que se reproduce tras confirmar el reinicio mientras se instalan los archivos hasta que la nueva versión arranca.

---

## 3. Conseguir el api_id y api_hash (Obligatorio, gratuito y una sola vez)

Para conectarse a la red de Telegram mediante su protocolo nativo MTProto:
1. Accede a **https://my.telegram.org** con tu número de teléfono en formato internacional (por ejemplo `+34600112233`). Introduce el código de confirmación que te llegará a la app de Telegram.
2. Pulsa en **"API development tools"** y rellena **App title** (ejemplo: `TelegramAccess`) y **Short name** (`tgaccess`).
3. Copia el **api_id** (número) y el **api_hash** (código alfanumérico).
4. En **TelegramAccess**, abre **Preferencias** (**Ctrl+P**), ve a la pestaña **Telegram**, introduce ambos datos y pulsa **Aceptar**.

---

## 4. Inicio de Sesión y Cuentas

En el menú **Archivo → Iniciar sesión en Telegram...** (**Ctrl+Shift+L**):
1. **Por teléfono y código:** Introduce tu número internacional. Recibirás un código de verificación en tu Telegram (o por SMS).
2. **Por código QR:** Muestra un código en pantalla para vincular la sesión desde los Ajustes de Telegram en el teléfono móvil.
3. **Verificación en dos pasos (2FA):** Si tu cuenta tiene contraseña en la nube, el sistema te la solicitará de forma totalmente accesible.
4. **Múltiples cuentas:** Puedes añadir varias cuentas de Telegram y conmutar entre ellas fácilmente con **Ctrl+Tab** y **Ctrl+Shift+Tab**.

---

## 5. Ventana Principal y Navegación

La ventana principal se compone de dos áreas principales:

### Árbol de Navegación Izquierdo (`Alt+1`)
Organizado por cuentas y categorías para filtrar los chats rápidamente:
- **Todos los chats:** Muestra todas las conversaciones activas.
- **No leídos:** Muestra únicamente los chats con mensajes pendientes de lectura.
- **Usuarios:** Conversaciones individuales privadas con contactos o usuarios.
- **Bots:** Mensajería con bots interactivos y asistentes.
- **Grupos y Supergrupos:** Comunidades, grupos de debate y temas/foros.
- **Canales:** Canales de difusión, noticias y contenido multimedia.
- **Contactos:** Libreta de contactos sincronizada.
- **Carpetas personalizadas (`Carpeta: <nombre>`):** Tus carpetas organizadas en la nube de Telegram (incluidos chats fijados y filtros automáticos por tipo).

### Lista Central de Chats (`Alt+2`)
Lista accesible con columnas personalizables que informan del título del chat, tipo, contador de no leídos, fecha del último mensaje y estado (fijado, silenciado, verificado, protegido).
- **Intro:** Abre la conversación completa del chat enfocado.
- **F5:** Actualiza la lista de chats desde los servidores de Telegram.
- **Ctrl+M:** Alterna el estado entre leído y no leído.
- **Ctrl+B:** Fija o desfija el chat en la parte superior.
- **Supr:** Salir del grupo/canal o borrar conversación (con confirmación).
- **Flecha Izquierda / Derecha:** Navegar columna a columna por la fila actual.
- **Ctrl+1 .. Ctrl+9:** Leer directamente la columna correspondiente.
- **Tecla Aplicaciones / Shift+F10:** Menú contextual con acciones completas:
  - Abrir conversación.
  - Marcar como leído / no leído.
  - Fijar / Desfijar.
  - Archivar / Desarchivar.
  - Silenciar notificaciones (1 hora, 8 horas, 2 días, para siempre o reactivar).
  - **Carpetas:** Añadir o quitar el chat de cualquier carpeta existente, o acceder a *Gestionar carpetas...*.
  - **Modelo de lectura de chats:** Cambiar al instante la plantilla de lectura y columnas (incluyendo tu opción *Personalizada*).
  - Propiedades del chat, miembros, canales similares o historias.

---

## 6. La Ventana de Conversación

Al pulsar **Intro** en un chat se abre su ventana de conversación:
- La lista de mensajes sitúa el foco automáticamente en el **primer mensaje no leído** o en el último mensaje revisado.
- Los mensajes no leídos se señalan con la etiqueta **"(nuevo)"** y una línea divisoria accesible **"--- Mensajes no leídos ---"**.
- **Lectura automática de mensajes nuevos:** mientras estás dentro de cualquier chat, grupo, canal o bot, los mensajes entrantes se anuncian por voz automáticamente (configurable en **Preferencias → Telegram → Mensajes**). Los mensajes de servicio de Telegram (como *«… se unió a Telegram»*, mensajes fijados o cambios de grupo) también se muestran y leen en texto claro.
- **Bots con botones interactivos:** si estás escribiendo o navegando en un chat con un bot y su respuesta incluye botones, el foco salta automáticamente a ese mensaje en la lista para abrir sus botones al instante con **Espacio** (o **Intro** si no tiene enlaces web) sin necesidad de pulsar **Mayús+Tab** desde el cuadro de edición (activado por defecto y configurable en **Preferencias → Telegram → Mensajes**).

### En la Lista de Mensajes
- **Flecha Arriba / Abajo:** Recorre los mensajes; **Flecha Izquierda / Derecha** lee columna a columna; **Ctrl+1 .. Ctrl+9** lee una columna concreta.
- **F5** (o **Alt+Z**): Descarga y actualiza los mensajes recientes de la conversación desde el servidor.
- **Alt+Izquierda / Alt+Derecha** y **Alt+Arriba / Alt+Abajo:** Cambian la unidad de navegación y saltan por tramos o autor.
- **Espacio:** En mensajes con audio, nota de voz o vídeo, alterna reproducción y pausa. En mensajes con botones interactivos de bot, abre el diálogo de botones (si el mensaje solo tiene botones y no enlaces web, **Intro** también los abre directamente).
- **Supr:** Borra el mensaje enfocado (con confirmación).
- **Ctrl+C:** Copia el texto completo del mensaje al portapapeles.
- **Ctrl+T:** Traduce el mensaje mediante el motor configurado.
- **Ctrl+I:** Describe con Inteligencia Artificial la imagen adjunta en el mensaje.
- **Ctrl+Shift+D:** Muestra o lee el pie/descripción de la multimedia.
- **Ctrl+Espacio:** Marca o desmarca mensajes para compartirlos en lote.
- **Ctrl+Shift+C:** Abre el diálogo para compartir o reenviar los mensajes marcados.
- **Tecla Aplicaciones / Shift+F10 / Ctrl+M:** Menú contextual del mensaje con todas las acciones:
  - Ver mensaje, botones, abrir enlaces.
  - Responder, responder en privado, editar texto o pie, reemplazar archivo, borrar, reaccionar, ver quién reaccionó, fijar/desfijar.
  - Copiar texto, compartir, marcar para compartir, reenviar a Mensajes guardados.
  - Traducir (Telegram o con la app), **Resumir con IA**, **Describir imagen con IA**, Leer en voz alta (TTS).
  - Reproducir en streaming, descargar, abrir archivo o carpeta, borrar descarga local.
  - **Modelo de lectura de mensajes:** Cambiar al instante el formato de lectura de la conversación.

### En el Cuadro de Redacción
- **Ctrl+Intro:** Envía el mensaje redactado (**Intro** inserta un salto de línea).
- **Ctrl+Shift+R** (o botón **Mejorar redacción** / `Alt+M`): Mejora la ortografía, gramática y estilo del texto que estás escribiendo (o de la selección) usando la IA, permitiéndote revisar o retocar la propuesta antes de aplicarla con **Intro**.
- **Ctrl+Shift+T:** Abre *"Redactar traduciendo"* para escribir en tu idioma y pegar la traducción en el mensaje.
- **Ctrl+Shift+J:** Abre el selector para insertar fragmentos de texto guardados (snippets).
- **Ctrl+Espacio** (en grupos y supergrupos): Autocompleta una `@mención` con un miembro del grupo.
- **Ctrl+M:** Abre el menú contextual del mensaje enfocado sin salir del cuadro de edición.
- **Tab / Shift+Tab / Escape:** Avanza hacia los botones de acción o regresa a la lista de mensajes.

### Temas de Foro (Topics) en Supergrupos
En supergrupos con los temas activados, al abrir el chat se muestra directamente la lista de temas enfocando el primero con mensajes sin leer, y al abrir un tema el cursor se posiciona en su primer mensaje no leído (también accesible mediante el botón **Temas...** (`Alt+A`), **Más acciones → Temas del foro...** y **Administrar → Gestionar temas...**):
- **Elegir y filtrar un tema:** Pulsa **Intro** sobre cualquier tema de la lista para ver únicamente sus mensajes (el título de la ventana mostrará `Tema: <nombre>`), o elige **"Todos los temas (vista general del grupo)"** para ver el grupo completo.
- **Publicar directamente en un tema:** Mientras tengas un tema abierto, todos los mensajes, archivos, álbumes o notas de voz que envíes se publicarán automáticamente dentro de ese tema.
- **Crear y administrar temas:** Desde el mismo diálogo (según permisos o administración) puedes usar los botones o el menú contextual para **Crear tema...**, **Renombrar...**, **Cerrar / Reabrir**, **Fijar / Desfijar**, **Borrar** o **Actualizar (`F5`)**.
- **Columna `{tema}`:** Añade `{tema}` en tus plantillas o activa el modelo rápido **"Con tema (foros)"** para oír a qué tema pertenece cada mensaje en la vista general.

### Añadir Miembros a un Grupo (`Administrar...`)
En grupos o supergrupos que administres, pulsa el botón **Administrar...** (`Alt+D`) y elige **Añadir miembros...** para buscar y marcar con **Espacio** varios contactos o chats privados a la vez (o escribir `@usuario` / ID manualmente), o bien usa **Crear enlace de invitación** / **Copiar enlace del chat**.

---

## 7. Inteligencia Artificial y Traducción

En **Preferencias (`Ctrl+P`) → Inteligencia Artificial**:
1. Elige tu proveedor de IA (por defecto **Google Gemini**; también OpenAI, Anthropic, Llama local u otros servicios compatibles).
2. Pega tu clave API de Google Gemini (puedes añadir varias claves, una por línea, para rotación automática si se agota la cuota gratuita). Incluye botones directos para abrir **Google AI Studio** o copiar el enlace de obtención.
3. Elige o consulta los modelos disponibles en tu cuenta y pulsa **Probar conexión con IA** para verificar que todo responde correctamente.
4. La caché SQLite opcional guarda descripciones de imágenes y resúmenes previos para ahorrar cuota y tiempo.

---

## 8. Telegram Drive (Tu nube personal)

Accesible desde el menú **Archivo / Telegram → Telegram Drive (tu nube personal)...** o con **Ctrl+Shift+U**:
- Almacena cualquier tipo de archivo o carpeta en un canal privado seguro de tu cuenta de Telegram sin límites de cuota general, con **cifrado opcional AES-256-GCM en streaming** configurable en **Preferencias → Telegram Drive**.
- **Gestión de archivos:**
  - Crear carpetas (**Ctrl+Mayús+N**).
  - Subir archivos (**Ctrl+U**), carpetas completas recursivamente (**Ctrl+Mayús+U**) o pegar/arrastrar directamente desde el Explorador de Windows (**Ctrl+V**).
  - Descargar archivos o carpetas (**Ctrl+D**) o abrir un archivo directamente desde el menú contextual (**Abrir archivo (carpeta temporal)**, descargándolo temporalmente para abrirlo con la aplicación del sistema).
  - Renombrar (**Ctrl+F2**), cortar/copiar/pegar (**Ctrl+X / C / V**), propiedades (**Alt+Intro**).
  - Enviar a la papelera (**Supr**) o eliminar definitivamente (**Mayús+Supr**, también desde el menú contextual).
  - Buscar en la nube (**Ctrl+F**) y leer estado (**Ctrl+Mayús+B**).
- **Columnas y ruta:** desde `Ver → Columnas...` puedes mostrar, ocultar y reordenar columnas de forma accesible. En **Preferencias → Telegram Drive** puedes activar el cálculo del tamaño de carpetas y elegir mostrar la ruta en la barra de título o en la barra de estado.
- **Multinube y memoria de carpeta (`Menú Nube`):**
  - Puedes crear varias nubes independientes (`Nube → Nueva nube...`), cambiar entre ellas con **Ctrl+Mayús+D** (cada nube recuerda la última carpeta que tenías abierta), renombrarlas, marcar la predeterminada o eliminar una nube concreta.
- **Compartir nubes con o sin contraseña (`Nube → Compartir esta nube...` y `Cifrado de esta nube...`):**
  - **Cifrado por nube:** decide por separado si cada nube usa la configuración global de Preferencias, va **sin cifrar** o usa una **contraseña propia (AES-256)** distinta de tu nube personal. La contraseña nunca se guarda en el canal de Telegram; compártela por separado.
  - **Personas con acceso y contactos:** muestra la lista actual de miembros con acceso (y sus permisos), permite cambiar entre *Solo lectura* y *Lectura y escritura* o retirar acceso, e incluye un buscador en vivo sobre tus contactos y chats privados para distinguir claramente a personas con el mismo nombre.
  - **Cómo funcionan los permisos en canales compartidos (incluso sin coincidir conectados):** en Telegram solo los administradores de un canal con permisos de publicar/editar/borrar pueden subir o eliminar archivos. Si añades directamente a un contacto en modo *Lectura y escritura*, los recibe al instante. Si le envías o copias un **enlace de invitación** con *Lectura y escritura* seleccionado (p. ej. si su privacidad impide añadirlo directo), Telegram lo unirá inicialmente como solo lectura (y avisará al invitado de ello al vincular), pero TelegramAccess recuerda esa invitación pendiente: en cuanto tu amigo entre y tu cuenta esté conectada (en tiempo real —incluso con Telegram Drive cerrado— o la próxima vez que abras TelegramAccess, Telegram Drive o pulses **F5**, aunque tu amigo ya esté desconectado), la app le concede automáticamente los permisos de subida y borrado en el servidor mediante un aviso inclusivo (cuadro de diálogo accesible + sonido dedicado), y cuando el invitado vuelva a abrir TelegramAccess o Drive recibirá también la confirmación de que ya dispone de permisos de lectura y escritura.
  - **Vincular una nube compartida o canal propio (`Nube → Vincular canal existente como nube...`):** muestra en primer lugar tus canales propios o administrados que aún no están asignados a ninguna nube para vincularlos directamente, y además detecta y pega automáticamente del portapapeles el enlace de invitación (`https://t.me/+...`), el ID del canal (`-100...`) o las instrucciones copiadas (incluyendo nombre y aviso de cifrado). Al pulsar **F5** o abrir la nube compartida, la lista sincroniza automáticamente los cambios publicados por la otra persona.
- **Sincronización unidireccional PC → Drive (`Nube → Sincronizar carpetas del PC...`):** vincula carpetas del PC en modo manual, periódico o inmediato en tiempo real (detectando cambios por tamaño, fecha y SHA-256/CRC32), con registro propio, pausa/reanudación y detención.
- **Ventana no modal de Transferencias (`Ver → Transferencias...`):** permite volver libremente a Telegram Drive sin bloquearlo (`Escape` o `Ctrl+W` para cerrar). Incluye selección múltiple (`Espacio`, `Ctrl+A`), botón **Detener todas...**, casilla para mostrar transferencias de **todas las nubes**, botón **Limpiar terminadas...** y umbral configurable en **Preferencias → Telegram Drive** para anunciar «Subida completada» solo a partir de cierto tamaño (200 MB por defecto).
- **Registro detallado de depuración (`Preferencias → Telegram Drive` / `Ver → Registro de depuración de Drive...`):** activable opcionalmente para guardar en `data/logs/tgdrive_debug.log` cada archivo subido (con tiempos por fase, duración total y velocidad), archivos descargados y cada archivo ignorado con su motivo exacto.
- **Archivos grandes:** Se particionan de forma automática al subir (mostrando porcentaje de división) y se recomponen al descargar de manera transparente (mostrando porcentaje de unión).

---

## 9. Carpetas, Plantillas, Seguridad y Actualizaciones

- **Carpetas de chats (`Telegram → Carpetas...`):** Crea carpetas, edita con **Intro** o el botón **Editar chats/filtros...** qué chats o categorías (*Contactos*, *No contactos*, *Grupos*, *Canales*, *Bots*, *Excluir silenciados*, *Solo no leídos*) incluyen, renómbralas conservando su contenido, reordénalas o compártelas mediante enlace de invitación.
- **Plantillas de lectura y columnas (`Herramientas → Plantillas de lectura y columnas...`):** Personaliza los campos y columnas de chats, mensajes, miembros y Telegram Drive. Recuerda tu configuración personalizada y permite volver a los valores de fábrica con **Restaurar esta** o **Restaurar todas**. *(Importante: tras actualizar a v1.0.58 se recomienda pulsar **Restaurar esta** o **Restaurar todas** en este diálogo para reiniciar la configuración de columnas al nuevo diseño con `Estado` al principio en Drive.)*
- **Personalizar teclas (`Edición / Herramientas → Personalizar atajos de teclado...`):** Adapta los atajos principales a tu preferencia.
- **Fragmentos de texto (`Herramientas → Fragmentos de texto (snippets)...`):** Guarda respuestas o textos frecuentes para insertarlos rápidamente con `Ctrl+Shift+J`.
- **Actualizaciones automáticas (`Ayuda → Buscar actualizaciones...`):** Descarga y verifica por SHA-256 las nuevas versiones desde GitHub (`https://github.com/joseonce/TelegramAccess`). Tras aceptar el diálogo final de confirmación (*"La nueva versión se ha descargado y verificado correctamente..."* —donde **Intro** activa **Aceptar** directamente desde el texto—), suena un **aviso acústico continuo de espera** mientras se instalan los archivos y hasta que la app reinicia en la nueva versión.

---

## 10. Resumen de Atajos de Teclado

### Generales y Navegación
| Tecla | Acción |
|---|---|
| **F1** | Abrir este manual de usuario (en HTML accesible) |
| **Ctrl+F1** | Ver listado de teclas de la aplicación (en HTML accesible) |
| **F5** | Actualizar chats, mensajes dentro de un chat o lista en Telegram Drive |
| **Ctrl+H** | Ayuda contextual sobre cualquier control enfocado en toda la app |
| **Ctrl+P** | Abrir Preferencias |
| **Alt+1** | Enfocar árbol de navegación y carpetas |
| **Alt+2** | Enfocar lista de chats |
| **Ctrl+M** | Alternar leído / no leído (en lista de chats) |
| **Ctrl+B** | Fijar o desfijar chat |
| **Supr** | Salir del chat o borrar conversación (en lista de chats) |
| **Ctrl+Tab / Ctrl+Shift+Tab** | Cambiar a la cuenta siguiente / anterior |
| **Ctrl+Shift+U** | Abrir Telegram Drive |
| **Ctrl+Shift+F** | Búsqueda global de mensajes |
| **Ctrl+Shift+S** | Buscar canales y usuarios públicos |
| **Ctrl+Shift+K** | Buscar publicaciones de canales por hashtag |
| **Ctrl+Shift+G** | Abrir Mensajes Guardados |
| **Ctrl+Shift+T** | Resumen de la cuenta de Telegram |
| **Ctrl+Shift+B** | Leer la barra de estado |

### En la Conversación
| Tecla | Acción |
|---|---|
| **Ctrl+Intro** | Enviar mensaje redactado (Intro inserta salto de línea) |
| **Ctrl+Shift+R** | Mejorar redacción con IA (en el cuadro de edición) |
| **Ctrl+Shift+T** | Redactar traduciendo al idioma destino (en el cuadro de edición) |
| **Ctrl+Shift+J** | Insertar fragmento de texto / snippet (en el cuadro de edición) |
| **Ctrl+Espacio** | Autocompletar `@mención` en grupos (en el cuadro de edición) |
| **Tab / Shift+Tab / Escape** | Ir a los botones o regresar a la lista de mensajes |
| **Alt+A** | Abrir el selector/gestor de temas del foro (en supergrupos foro) |
| **Espacio** | Pausar/Reproducir audio o abrir botones interactivos |
| **Supr** | Borrar el mensaje enfocado (en la lista de mensajes) |
| **Ctrl+C** | Copiar texto del mensaje |
| **Ctrl+T** | Traducir mensaje enfocado |
| **Ctrl+I** | Describir imagen con Inteligencia Artificial |
| **Ctrl+Shift+D** | Ver descripción / pie de la multimedia |
| **Ctrl+Shift+C** | Compartir / reenviar mensajes seleccionados |
| **Ctrl+Espacio** | Marcar / desmarcar mensaje para compartir en lote |
| **Aplicaciones / Shift+F10 / Ctrl+M** | Abrir menú contextual del mensaje |

### Reproductor de audio
| Tecla | Acción |
|---|---|
| **F2** | Reproducir o pausar el audio |
| **F4** | Detener la reproducción |
| **Izquierda / Derecha** | Retroceder / avanzar 5 s mientras se reproduce audio (fuera del editor; al pausar vuelven a leer columnas) |
| **Shift+Izquierda / Shift+Derecha** | Retroceder / avanzar 5 s (con audio activo o en pausa) |
| **Ctrl+Izquierda / Ctrl+Derecha** | Retroceder / avanzar 15 s (con audio activo o en pausa) |
| **Ctrl+Shift+Izquierda / Ctrl+Shift+Derecha** | Retroceder / avanzar 30 s (con audio activo o en pausa) |
| **F6** | Alternar velocidad rápida de reproducción (1.0x / 1.5x / 2.0x) |
| **Mayús+F7 / Mayús+F8** | Velocidad directa 1.5x / 2.0x (alternar con 1.0x) |
| **F7 / F8** | Reducir / aumentar velocidad (-/+ 0.25x) |
| **F9 / F10** | Bajar / subir volumen |

---

## 11. Créditos y Agradecimientos

- **Desarrollador / Adaptador:** José Manuel Fernández Cortés
- **Autor original de Social RSS:** Héctor J. Benítez Corredera (xebolax)
- **Licencia:** Licencia Pública General de GNU (GPL)
- **Software matriz:** [Social RSS](https://github.com/hxebolax/SocialRSS)
- **Última versión oficial de Social RSS:** [https://github.com/hxebolax/SocialRSS/releases/latest](https://github.com/hxebolax/SocialRSS/releases/latest)

*Dedicado a toda la comunidad de personas con discapacidad visual y a los usuarios de lectores de pantalla que disfrutan de una comunicación rápida, accesible y sin barreras.*
