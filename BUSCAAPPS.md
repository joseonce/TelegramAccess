## TelegramAccess: Cliente de Telegram para Windows con experiencia inclusiva y control total por teclado

**TelegramAccess** es un cliente de escritorio de Telegram para el sistema operativo Windows diseñado desde sus cimientos para ofrecer una experiencia inclusiva, perfectamente manejable por todos independientemente de su discapacidad. Creado con la premisa de brindar una interacción rápida, ágil y con control total por teclado, permite interactuar con todas las funciones esenciales de Telegram mediante su protocolo nativo MTProto sin depender de navegadores web ni interfaces sobrecargadas o difíciles de operar.

Este proyecto surge como una evolución e independización directa del módulo de Telegram extraído de [Social RSS](https://github.com/hxebolax/SocialRSS/releases/latest), creado originalmente por **Héctor J. Benítez Corredera (xebolax)**, y continuado, reestructurado y ampliado por **José Manuel Fernández Cortés**.

---

## Ficha técnica

* **Nombre de la aplicación:** TelegramAccess
* **Versión:** 1.0.57
* **Desarrollador / Adaptador:** José Manuel Fernández Cortés
* **Autor original del módulo matriz ([Social RSS](https://github.com/hxebolax/SocialRSS/releases/latest)):** Héctor J. Benítez Corredera (xebolax)
* **Licencia:** Software Libre (GNU General Public License v3)
* **Sistema operativo:** Windows 10 y Windows 11 (64 bits)
* **Compatibilidad:** Diseñado para ser perfectamente manejable por todos independientemente de su discapacidad, con soporte completo para lectores de pantalla (NVDA, JAWS, Narrador) y navegación íntegra por teclado.
* **Idiomas:** Español, Inglés, Portugués, Francés, Alemán e Italiano
* **Tipo de distribución:** Portable (sin necesidad de instalador)
* **Repositorio oficial en GitHub:** [https://github.com/joseonce/TelegramAccess](https://github.com/joseonce/TelegramAccess)
* **Enlace de descarga de la última versión:** [Descargar última versión de TelegramAccess](https://github.com/joseonce/TelegramAccess/releases/latest)

---

## Características principales

### Conexión nativa de alto rendimiento (MTProto)
A diferencia de los clientes web o la aplicación estándar de escritorio, TelegramAccess se comunica directamente con la infraestructura de Telegram mediante la librería **Kurigram / MTProto**. El resultado es un consumo de recursos mínimo, arranque instantáneo y máxima fluidez en la respuesta del sistema.

### Lectura y navegación de conversaciones
* **Foco inteligente en mensajes no leídos:** Al abrir una conversación, el foco se sitúa de inmediato en el primer mensaje que aún no has leído (o en el último revisado si ya están todos al día), facilitando una lectura ordenada y sin desplazamientos innecesarios.
* **Separador y avisos claros:** Incluye divisores informativos `--- Mensajes no leídos ---` y avisos acústicos al recibir nuevos mensajes.
* **Plantillas y modelos rápidos de lectura:** Elige al vuelo desde el menú **Ver** o los menús contextuales cómo se leen y qué columnas muestran los chats y mensajes (incluyendo `{tema}` para foros y el modelo **"Con tema (foros)"**), o personaliza tus propios campos desde **Herramientas → Plantillas de lectura y columnas...**.
* **Temas de foro (Topics) en supergrupos:** Botón directo **Temas...** (`Alt+A`) para filtrar la conversación por un tema concreto y enviar mensajes, archivos, álbumes o notas de voz directamente dentro de ese tema, además de crear, renombrar, cerrar/reabrir, fijar y borrar temas.
* **Soporte multilenguaje completo:** Interfaz traducida al español, inglés, portugués, francés, alemán e italiano seleccionable en **Preferencias → General**.
* **Gestión total por teclado:** Responder, reenviar mensajes individuales o en bloque, editar mensajes propios, borrarlos (con **Supr** o desde el menú), fijar mensajes, reaccionar y guardar en Mensajes Guardados desde el menú contextual (**Tecla Aplicaciones**, **Mayús+F10** o **Ctrl+M**).

### Carpetas de Telegram y organización de chats
* Acceso directo a tus carpetas de Telegram desde el árbol de navegación (**Alt+1**), incluyendo chats fijados y filtros automáticos por tipo (*Contactos*, *Grupos*, *Canales*, *Bots*, *Solo no leídos*, *Sin silenciados*).
* Creación, edición de chats y filtros, renombrado, reordenación y compartición por enlace desde **Telegram → Carpetas...**, así como asignación rápida desde el menú contextual de cada chat.

### Telegram Drive: Nube personal ilimitada
Ventana adaptada para explorar y organizar tu almacenamiento personal en Telegram como si fuera una unidad de disco local:
* Creación de carpetas y subcarpetas anidadas.
* Carga de archivos individuales o carpetas completas respetando su jerarquía.
* Descargas con barra de progreso informada en tiempo real.
* Papelera de reciclaje y búsqueda de elementos por nombre.

### Herramientas de inclusión e Inteligencia Artificial
* **Configuración gráfica de IA en Preferencias (Ctrl+P):** Añade una o varias claves API de Google Gemini (con rotación automática de cuota), consulta los modelos disponibles de tu cuenta y prueba la conexión con un clic.
* **Descripción de imágenes con IA (Ctrl+I):** Analiza y describe detalladamente en español cualquier foto o captura adjunta en un mensaje.
* **Resumir mensajes largos con IA:** Disponible en el menú contextual de cualquier mensaje de texto.
* **Mejorar redacción con IA (Ctrl+Shift+R):** Corrige ortografía, gramática y estilo de tu borrador antes de enviarlo, con revisión previa editable.
* **Traducción automática (Ctrl+T / Ctrl+Shift+T):** Traduce mensajes recibidos o redacta directamente en tu idioma para enviar traducido al idioma destino.
* **Fragmentos de texto rápidos (Ctrl+Shift+J):** Inserta textos frecuentes o firmas con un par de pulsaciones.

### Reproductor multimedia integrado y control por flechas
Controla notas de voz, audios y vídeos directamente desde el teclado sin perder el contexto de la conversación:
* **Flecha Izquierda / Derecha** (mientras suena el audio): Retrocede / avanza 5 s (al pausar o detener recuperan la navegación por columnas).
* **Shift+Izquierda/Derecha (5 s), Ctrl+Izquierda/Derecha (15 s) y Ctrl+Shift+Izquierda/Derecha (30 s):** Desplazamiento fino o rápido en la pista.
* **F2 / Espacio:** Pausar o reanudar reproducción.
* **F4:** Detener la reproducción.
* **F7 / F8:** Disminuir o aumentar la velocidad de reproducción.
* **F9 / F10:** Bajar o subir el volumen.
* **F1 / Ctrl+F1:** Manual de usuario y atajos de teclado en HTML accesible para navegar encabezados y tablas.

### Actualizaciones automáticas con guía acústica
Cuenta con un actualizador integrado que comprueba automáticamente si existe una nueva versión en el [repositorio de TelegramAccess](https://github.com/joseonce/TelegramAccess/releases/latest) con verificación SHA-256. Tras aceptar la confirmación de reinicio, reproduce un sonido continuo de espera (`updating.wav`) mientras se instalan los archivos hasta que la nueva versión vuelve a abrirse, preservando de manera totalmente segura las credenciales, sesiones y bases de datos locales.

---

## Guía paso a paso: Cómo obtener el api_id y el api_hash

Para que cualquier cliente de terceros (como TelegramAccess) pueda conectarse a la red oficial de Telegram, la plataforma exige que cada usuario registre sus propias credenciales de desarrollador gratuitas denominadas **api_id** y **api_hash**. 

Este trámite se realiza **una sola vez en la vida** directamente en los servidores de Telegram y lleva menos de dos minutos. A continuación tienes los pasos detallados:

1. Abre tu navegador web habitual e ingresa en la página oficial de gestión de Telegram:  
   **[https://my.telegram.org](https://my.telegram.org)**
2. En el cuadro de texto **"Your Phone Number"**, escribe tu número de teléfono móvil asociado a tu cuenta de Telegram, incluyendo siempre el prefijo internacional (por ejemplo, en España: `+34600112233`), y pulsa el botón **Next**.
3. En breves segundos recibirás un mensaje de servicio **dentro de tu aplicación oficial de Telegram** (en el móvil o en el ordenador) remitido por la cuenta verificada de Telegram. Este mensaje contendrá una clave alfanumérica de seguridad (por ejemplo: `Ab12Cd34Ef`).
4. Vuelve a la página web, copia o escribe ese código en el campo **"Confirmation code"** y pulsa el botón **Sign In**.  
   *(Nota: distingue entre mayúsculas y minúsculas tal como aparece en el mensaje).*
5. Una vez dentro del panel de control, busca el enlace llamado **"API development tools"** y pulsa sobre él.
6. Si es la primera vez que entras, se mostrará un breve formulario titulado **"Create new application"**. Solo necesitas rellenar dos campos obligatorios:
   * **App title:** Escribe un nombre identificativo, por ejemplo: `TelegramAccess`.
   * **Short name:** Escribe una palabra corta en minúsculas y sin espacios, por ejemplo: `tgaccess`.
   * Los demás campos (URL, Platform, Description) pueden dejarse en blanco o como vienen por defecto.
7. Pulsa el botón **"Create application"** situado al final del formulario.
8. La página se recargará mostrando los datos generados para tu aplicación personal. Localiza estos dos campos:
   * **App api_id:** Es un número entero (por ejemplo: `12345678`).
   * **App api_hash:** Es una cadena de 32 caracteres compuesta por letras y números (por ejemplo: `0123456789abcdef0123456789abcdef`).
9. Copia ambos valores y guárdalos en un lugar seguro (por ejemplo, en el Bloc de notas).
10. Abre **TelegramAccess**, introduce tu `api_id` y tu `api_hash` en el diálogo inicial de conexión (o en **Preferencias → Telegram**), y pulsa Aceptar. A partir de ese instante quedarán guardados permanentemente en tu configuración local y no tendrás que volver a solicitarlos nunca más.

---

## Atajos de teclado más utilizados

| Tecla | Acción | Dónde |
|---|---|---|
| **Alt+1** | Enfocar árbol de navegación y carpetas | Ventana principal |
| **Alt+2** | Enfocar lista de chats | Ventana principal |
| **F5** | Actualizar chats, mensajes dentro de una conversación o Telegram Drive | Ventana principal / Chat / Drive |
| **Ctrl+H** | Ayuda contextual del control enfocado | Toda la aplicación |
| **Ctrl+Tab / Ctrl+Mayús+Tab** | Cambiar a la cuenta siguiente / anterior | Ventana principal |
| **Ctrl+Shift+F** | Búsqueda global de mensajes en todos los chats | Ventana principal |
| **Ctrl+Shift+U** | Abrir Telegram Drive (Nube personal) | Ventana principal / Global |
| **Ctrl+Intro** | Enviar el mensaje redactado | Conversación (Editor) |
| **Ctrl+Shift+R** | Mejorar redacción con IA | Conversación (Editor) |
| **Ctrl+Shift+T** | Redactar traduciendo | Conversación (Editor) |
| **Tab / Shift+Tab** | Avanzar hacia los controles / Retroceder al historial | Conversación |
| **Espacio** | Reproducir nota de voz / Activar botones de bot | Lista de mensajes |
| **Supr** | Borrar mensaje enfocado (con confirmación) | Lista de mensajes |
| **Ctrl+I** | Describir imagen con Inteligencia Artificial | Lista de mensajes |
| **Ctrl+T** | Traducir texto del mensaje | Lista de mensajes |
| **Ctrl+Shift+J** | Insertar fragmentos de texto rápidos | Conversación (Editor) |
| **Tecla Aplicaciones**, **Mayús+F10** o **Ctrl+M** | Menú contextual con todas las acciones | Chats / Mensajes |

---

## Enlaces de descarga y referencias

* **Descargar última versión de TelegramAccess:**  
  [https://github.com/joseonce/TelegramAccess/releases/latest](https://github.com/joseonce/TelegramAccess/releases/latest)
* **Descargar última versión de [Social RSS](https://github.com/hxebolax/SocialRSS/releases/latest) (Proyecto matriz multirred):**  
  [https://github.com/hxebolax/SocialRSS/releases/latest](https://github.com/hxebolax/SocialRSS/releases/latest)
