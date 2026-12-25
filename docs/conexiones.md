# Conexiones

En la página **Conexiones** eliges qué puede mirar JARVIS cuando le preguntas. Después se usa desde el chat, sin decirle dónde
buscar: «¿hasta cuándo dura la garantía de la lavadora?», «¿va a llover mañana?», «¿qué noticias hay?».

| Conexión | Qué necesita | Cada cuánto se pone al día |
|---|---|---|
| El tiempo | Elegir tu ciudad. Sin cuenta ni clave | En el momento |
| Noticias | Marcar los periódicos o webs que sigues | Cada hora |
| Documentos | Elegir carpetas, subir archivos o pegar un texto | Cada hora, las carpetas |
| WhatsApp | Exportar cada chat desde el móvil y subirlo | A mano: se exporta y se sube otra vez |
| Correo y calendario de Google | Registrar JARVIS en Google, unos 10 minutos ([google.md](google.md)) | En el momento |
| GitHub (tus avisos) | Una clave que solo da acceso a los avisos | Cada media hora |
| Notion | Una clave, y elegir en Notion qué páginas ve | Cada 6 horas |

Los pasos de cada una están en la página. Todas se quitan con «Quitar…», que borra lo que JARVIS ha leído y la clave. Tus
archivos, tus chats y tus cuentas no se tocan.

## 1. Qué pasa con tus datos

- **Se quedan en este PC**, en `C:\Users\<tú>\.openjarvis\knowledge.db`. Solo los lee el modelo local. Gemini, FreeLLMAPI y la voz
  en la nube no los ven, y tampoco los agentes.
- **Las claves** de GitHub, Notion y Google van al Administrador de credenciales de Windows, no a un archivo.
- **Lo que sale a Internet** es lo justo para preguntar: el nombre de la ciudad a [Open-Meteo](https://open-meteo.com), la visita a la
  web de cada periódico, y las peticiones a GitHub, Notion y Google con tu clave.
- **Es información, no órdenes.** Los mensajes, los titulares y los avisos los escriben otros, así que llegan al modelo marcados como
  texto ajeno.
- **Después de leer algo tuyo, buscar en Internet pide permiso** mientras sigas en esa conversación. En una nueva, no. Mirar el tiempo de
  una ciudad no pregunta nunca, porque solo sale su nombre.
- Los archivos con aspecto de contraseñas o claves no se leen, aunque estén en una carpeta elegida.
- Desde un móvil vinculado se puede preguntar por todo, subir archivos y cambiar el tiempo y las noticias. Las carpetas, las claves y Google
  solo se tocan desde el PC.

## 2. Límites

- **Hablándole**, el tiempo y las noticias funcionan siempre. Lo demás no, si contesta un modelo de la nube, porque no ve tus datos: escríbelo.
- De 23:00 a 07:00, con el modelo local en pausa, solo contesta el tiempo y las noticias.
- Documentos: Word, Excel, PDF, texto, CSV y HTML de hasta 30 MB. De cada PDF, 60 páginas; si está escaneado, no hay texto que leer. Hasta 10
  carpetas y los 2000 documentos más recientes. Lo que subas, hasta 50 MB.
- Noticias: 20 medios, los 40 últimos titulares de cada uno, durante 30 días. Lee el titular y el resumen, no el artículo entero.
- WhatsApp no deja leer los chats a otros programas, por eso hay que exportarlos. Un chat con la privacidad avanzada no se puede exportar.
- GitHub: solo los avisos (te mencionan, te piden revisar algo…), no el código ni las incidencias. Su API solo admite las claves clásicas.
- Notion no ve ninguna página hasta que se la das en Notion.

## 3. Qué fallaba en la página anterior

Era la de OpenJarvis, con 26 fuentes. Lo que se encontró al revisarla el 25-dic-2026:

| Fallo | Ahora |
|---|---|
| El chat no podía usar nada de lo conectado: solo lo hacía «Investigar» | Lo busca el chat, con sus permisos |
| Nada se ponía al día solo | Cada una a su ritmo, y la página dice de cuándo es |
| Las noticias y GitHub fallaban a partir de la segunda vez | Corregido, con pruebas |
| Las carpetas elegidas y la clave de Notion se olvidaban al reiniciar | Se guardan |
| WhatsApp solo entendía el formato de Estados Unidos | Entiende el de Android y el del iPhone, en español |
| Hacker News salía siempre conectado y «Desconectar» no hacía nada | Es un medio más, y se quita |
| Seis fuentes de Apple en un PC con Windows | Quitadas |
| Las claves se guardaban en archivos sin cifrar | Al Administrador de credenciales de Windows |
| Errores en inglés o códigos sueltos | Dicen qué pasa y qué hacer |

Si quedó algo de esa página (claves sin cifrar o textos), al final aparece «Borrarlo».

### Lo que ya no está

- **Spotify y Strava.** Sus normas prohíben dar sus datos a una IA, también los tuyos
  ([Spotify](https://developer.spotify.com/policy), [Strava](https://www.strava.com/legal/api_policy)). Pausar, pasar de canción o saber
  qué suena no los necesita: eso se hace con Windows.
- **Outlook, Dropbox y Oura.** La forma de entrar que usaba OpenJarvis ya no vale o caduca enseguida.
- **Slack y Granola.** No se han podido comprobar. Si los usas, se pueden mirar.
- **Drive, contactos y tareas de Google.** Harían falta más permisos sobre tu cuenta.
- **Mensajería** (contestar por Telegram, Slack…). Pide paquetes sin instalar y funcionaba al margen de los permisos de JARVIS.

Sus rutas de la API contestan ahora con un error que explica dónde se hace.

## 4. Código y pruebas

`jarvis_ext/conexiones/`: `fuentes.py` (carpetas, noticias, GitHub y Notion), `whatsapp.py`, `meteo.py`, `servicio.py` (conectar, poner al
día, buscar y quitar) y `rutas.py`. Las herramientas del chat están en `herramientas/conexiones.py`: `buscar_en_lo_mio`, `ver_noticias` y
`ver_tiempo`. El tiempo y las noticias se contestan también sin modelo (`ordenes.py`). Se aprovecha de OpenJarvis el almacén
(`knowledge.db`) y el motor que lo rellena. Los ajustes, sin claves, en `~/.openjarvis/conexiones.json`.

La descripción de `buscar_en_lo_mio` dice qué hay conectado en cada momento. Sin eso, el modelo buscaba en Internet hasta cuándo dura tu
garantía.

| Prueba (25-dic-2026) | Resultado |
|---|---|
| `test_conexiones_*.py` | 110 pasan |
| 11 medios de verdad | 352 titulares en 3,7 s; la segunda vez, 2,3 s y sin errores |
| El tiempo de verdad | Bien en Valencia y en Soria |
| La página en el navegador, en ordenador y en móvil, en claro y en oscuro | Bien |
| Seis preguntas al modelo del PC, con documentos y chats inventados | Las 6 bien, sin pedir permisos de más |
| GitHub, Notion y Google | Solo con servicios simulados: **falta probarlos con una cuenta de verdad** |
