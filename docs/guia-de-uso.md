# Guía de uso

## Abrirlo

Doble clic en **JARVIS**, en el escritorio. La primera respuesta tarda unos 25 s, mientras carga el modelo; las
siguientes, unos 6–9 s. Al cerrar la ventana, el icono sigue junto al reloj para volver a abrirlo con un clic o con
Ctrl+Alt+J. El servidor se para, salvo que haya recordatorios o tareas esperando su hora: entonces sigue en marcha, y te lo
dice con un aviso de Windows.

### Icono junto al reloj y Ctrl+Alt+J

El acceso del escritorio (o `jarvisx bandeja`) pone el icono de JARVIS junto al reloj y abre la ventana. Desde ahí:

- **Ctrl+Alt+J**, desde cualquier programa: abre JARVIS o, si ya está abierto, lo trae al frente.
- **Clic** en el icono: lo mismo.
- **Clic derecho**: si el servidor está en marcha o en pausa y cuántos avisos esperan, «Escuchar «Jarvis» con la ventana
  cerrada» ([más abajo](#hablar-con-él)), «Quitar el icono» y «Cerrar JARVIS del todo». Quitar el icono no cierra JARVIS;
  cerrarlo del todo, sí, y entonces no hay recordatorios hasta que lo abras.

Si otro programa ya usa Ctrl+Alt+J, el icono lo avisa con un globo. Los atajos se cambian en `config/jarvis.toml`, sección
`[bandeja]`. Admiten Ctrl, Alt, Mayús o Win (con Ctrl o Alt al menos) más una letra, un número o F1–F12, y vacío los quita.
Con `--sin-ventana` solo pone el icono. Una segunda copia no pone otro icono: abre la ventana de la primera.

### Ctrl+Alt+K: preguntar por un texto

Selecciona un texto en cualquier programa y pulsa **Ctrl+Alt+K**. JARVIS se abre con él y eliges: Explicar, Traducir,
Corregir, Resumir, o le preguntas otra cosa. Lo que tuvieras copiado se queda como estaba. Lo contesta el modelo de tu PC,
sin herramientas: si el texto lleva órdenes escondidas, no puede cumplirlas. Solo sale del PC si has elegido tú un modelo de
la nube.

«Corregir» acierta con las tildes, la puntuación y las faltas corrientes; con palabras muy mal escritas se equivoca a veces.

### De noche

De 23:00 a 07:00, mientras entrena FrankyCoach, el modelo local y la voz están en pausa, y JARVIS lo dice. Los recordatorios
salen igual, y por escrito puedes pedirle la música, el volumen, la hora, el tiempo, las noticias o un recordatorio. Los agentes que piensan con modelos de
Internet también trabajan de noche.

## Qué puedes pedirle

| Ejemplo | ¿Pregunta antes? |
|---|---|
| «¿Cuánta memoria libre tengo?», «¿qué programas consumen más?» | No |
| «Busca el PDF de la factura en Descargas y resúmelo» | No |
| «Busca en Internet…» | No, salvo que antes haya leído algo tuyo |
| «¿Va a llover mañana?», «¿qué noticias hay?» ([conexiones](#conexiones)) | No |
| «¿Hasta cuándo dura la garantía de la lavadora?», «¿a qué hora quedamos el sábado?» ([conexiones](#conexiones)) | No |
| «¿Qué tengo mañana?», «¿tengo correos nuevos?» ([conectarlo antes](google.md)) | No |
| «¿Qué error me sale en la pantalla?» ([fotos y pantalla](imagenes.md)) | Sí, cada vez |
| «Recuérdame en 20 minutos sacar la pizza», «recuérdame todos los días a las 22 la pastilla» | No |
| «Pausa la música», «siguiente canción», «¿qué está sonando?», «pon el volumen al 30» | No |
| «Abre Spotify» | No. Con otras aplicaciones, sí |
| «Crea un archivo con esta lista», «mueve esto a Documentos» | Sí |
| «Ejecuta esta orden» | Sí |
| «Cada lunes a las 9 resúmeme las noticias de…» ([agentes](#agentes)) | Sí, al crearlo |
| «Hazme una web para…», «en el proyecto X, cambia…» ([programar](#programar)) | Te enseña el plan, y pregunta antes de ejecutar algo |
| «Recuerda que…», «¿qué recuerdas de mí?» | No |

Los recordatorios, la música, el volumen, la hora, el tiempo y las noticias se hacen al momento, sin modelo. Si lo dices de una forma rara, lo
entiende el modelo y tarda algo más.

**La música** es lo que ya esté sonando o en pausa en Spotify, el navegador u otro reproductor. Poner una canción concreta
no puede.

## Conexiones

En **Conexiones** eliges qué puede mirar cuando le preguntas: el tiempo de tu ciudad, los periódicos que sigues, carpetas y archivos
tuyos, chats de WhatsApp, el correo y el calendario de Google, los avisos de GitHub y Notion. Después pregúntale sin más: él busca
dónde está. Se queda en tu PC, y los modelos de Internet no lo ven. Cómo se conecta cada una y sus límites:
[conexiones.md](conexiones.md).

## Programar

En **Programar** (o desde el chat) le encargas una web, una aplicación o un cambio en un proyecto tuyo. Te enseña el plan,
espera tu sí, lo hace, lo prueba y te deja una foto y la lista de cambios. Después puedes pedirle más cosas o deshacerlo. Para
usarla otro día: «Abrir la web» en ese encargo.

Lo hacen modelos gratis de Internet: no gasta dinero, pero **los archivos que lean de ese proyecto salen de tu ordenador**.
Qué protege, qué no y cómo dejar carpetas fuera: [programar.md](programar.md).

## Agentes

En **Agentes** le encargas algo que hará solo: comparar precios, seguir una noticia, pasar tus facturas a Excel, ordenar una carpeta.
Eliges cuándo trabaja (cuando se lo digas, a una hora, al llegar un archivo o al cambiar una web), con qué modelo piensa y qué
carpetas ve. Guarda lo que hace en `Documentos\JARVIS` y te avisa al acabar.

Con los modelos gratis de Internet, **lo que lea sale de tu ordenador**. Para lo privado, elige el de tu PC. Todo lo demás:
[agentes.md](agentes.md).

## Recordatorios

Salen a su hora en Windows y se quedan en la pantalla hasta que pulsas «Hecho» o «Posponer». Confirma siempre la fecha
entera que te contesta: «a las 6» es la primera que llegue. Los ves en la pantalla de inicio y en Actividad, y se quitan con
la X. Si JARVIS estaba cerrado a la hora, salen al abrirlo y dicen de cuándo eran.

## Cuando pide permiso

Aparece un aviso en la campana con lo que va a hacer. **Léelo entero**: lo que apruebas, se hace. Si no contestas en 3
minutos (30 en «Programar» y en los agentes), se da por rechazado. Hay cosas que no hace ni con tu permiso: leer contraseñas, cambiar sus propios permisos,
apagar el antivirus o abrirse a Internet.

## Hablar con él

- **En la ventana:** el botón «Hablar». Empieza la frase por «Jarvis» y puedes cortarlo hablando encima.
- **Con la ventana cerrada:** clic derecho en el icono, «Escuchar «Jarvis» con la ventana cerrada». Viene apagado, porque el
  micrófono queda siempre abierto; el icono lo indica al pasar el ratón. Lo que no va con JARVIS se descarta en el PC sin
  guardarlo. Mientras habla no lo puedes cortar. Lo que pida permiso abre la ventana: por voz no se aprueba nada.
- **Dictar y leer:** el micrófono de la caja de escribir dicta, y el altavoz de cada respuesta la lee.
- **Su voz:** en Ajustes, Voz, hay cuatro para elegir, con un botón para escuchar cada una. Vale para todos tus aparatos.

Para que escuche desde que se pone el icono, `escuchar = true` en `[bandeja]` de `config\jarvis.toml`. Al hablarle contesta un
modelo de la nube, al que llega lo que dices como texto; para que todo quede en el PC, [freellmapi.md](freellmapi.md) §2.

## Desde el móvil

Con Tailscale encendido en el móvil y JARVIS en marcha en el PC, abre su dirección en el navegador. Para vincular otro
móvil o quitar uno: Ajustes, «Dispositivos vinculados». Las conversaciones de cada aparato se guardan en ese aparato.

Para que funcione sin la ventana abierta, haz que arranque con Windows (`jarvisx inicio activar`).

**Recordatorios en el móvil y hablarle desde él.** Hace falta activar una vez HTTPS en Tailscale:

1. En https://login.tailscale.com/admin/dns, «Enable HTTPS». El nombre de este PC sale entonces en un registro público de
   certificados; lo que haces con JARVIS, no.
2. En el PC: `jarvisx movil activar`. La dirección pasa a empezar por `https`.
3. En el móvil, abre la dirección nueva y, en Ajustes, pulsa «Avisarme aquí». En iPhone, añade antes JARVIS a la pantalla de
   inicio y ábrelo desde ahí.

Los avisos llegan aunque JARVIS esté cerrado en el móvil, si el PC está encendido y en marcha. Los reparte Google, Apple o
Mozilla, según el navegador: ven que llega un aviso y a qué hora, no lo que dice.

## Si se equivoca

Es un modelo pequeño (9B): puede dar datos falsos con seguridad. Comprueba lo importante. Lo que sí es fiable es el
registro de lo que ha hecho: `jarvisx auditoria`.
