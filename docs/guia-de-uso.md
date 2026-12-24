# Guía de uso

## Abrirlo

Doble clic en **JARVIS**, en el escritorio. La primera respuesta tarda unos 25 s, mientras carga el modelo; las
siguientes, unos 6–9 s. Al cerrar la ventana se para el servidor, pero el icono sigue junto al reloj para volver a
abrirlo con un clic o con Ctrl+Alt+J.

### Icono junto al reloj y Ctrl+Alt+J

El acceso del escritorio (o `jarvisx bandeja`) pone el icono de JARVIS junto al reloj y abre la ventana. Desde ahí:

- **Ctrl+Alt+J**, desde cualquier programa: abre JARVIS o, si ya está abierto, lo trae al frente.
- **Clic** en el icono: lo mismo.
- **Clic derecho**: si el servidor está en marcha o en pausa, y «Quitar el icono». Quitarlo no cierra JARVIS.

Si otro programa ya usa Ctrl+Alt+J, el icono lo avisa con un globo. El atajo se cambia en `config/jarvis.toml`, sección
`[bandeja]`. Admite Ctrl, Alt, Mayús o Win (con Ctrl o Alt al menos) más una letra, un número o F1–F12, y vacío lo quita.
Con `--sin-ventana` solo pone el icono. Una segunda copia no pone otro icono: abre la ventana de la primera.

De 23:00 a 07:00, mientras entrena FrankyCoach, JARVIS está en pausa y lo dice. No responde hasta que acabe.

## Qué puedes pedirle

| Ejemplo | ¿Pregunta antes? |
|---|---|
| «¿Cuánta memoria libre tengo?», «¿qué programas consumen más?» | No |
| «Busca el PDF de la factura en Descargas y resúmelo» | No |
| «Busca en Internet…» | No, salvo que antes haya leído algo tuyo |
| «¿Qué tengo mañana?», «¿tengo correos nuevos?» ([conectarlo antes](google.md)) | No |
| «Abre Spotify» | No. Con otras aplicaciones, sí |
| «Crea un archivo con esta lista», «mueve esto a Documentos» | Sí |
| «Ejecuta esta orden» | Sí |
| «Cada lunes a las 9 resúmeme las noticias de…» | Sí, al crearla |
| «Recuerda que…», «¿qué recuerdas de mí?» | No |

## Cuando pide permiso

Aparece un aviso en la campana con lo que va a hacer. **Léelo entero**: lo que apruebas, se hace. Si no contestas en 3
minutos, se da por rechazado. Hay cosas que no hace ni con tu permiso: leer contraseñas, cambiar sus propios permisos,
apagar el antivirus o abrirse a Internet.

## Hablar con él

En la web, el botón del micrófono dicta y el del altavoz lee la respuesta. Para una conversación de viva voz, con
JARVIS abierto:

```powershell
C:\Users\Usuario\Desktop\Proyectos\JARVIS\OpenJarvis\.venv\Scripts\jarvisx.exe voz
```

Empieza la frase por «Jarvis». Puedes cortarlo hablando encima; con altavoces en vez de cascos, pon
`interrumpir = false` en `config\jarvis.toml`.

## Desde el móvil

Con Tailscale encendido en el móvil y JARVIS en marcha en el PC, abre su dirección en el navegador. Para vincular otro
móvil o quitar uno: Ajustes, «Dispositivos vinculados». Las conversaciones de cada aparato se guardan en ese aparato.

Para que funcione sin la ventana abierta, haz que arranque con Windows (`jarvisx inicio activar`).

## Si se equivoca

Es un modelo pequeño (9B): puede dar datos falsos con seguridad. Comprueba lo importante. Lo que sí es fiable es el
registro de lo que ha hecho: `jarvisx auditoria`.
