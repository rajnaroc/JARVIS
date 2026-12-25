# Correo y calendario de Google

JARVIS puede leer tu Gmail y tu Google Calendar. **Solo leer**: ese es el único permiso que se le pide a Google, así que
aunque JARVIS fallara no podría enviar, borrar ni cambiar nada.

- «¿Qué tengo mañana?», «¿cuándo es lo del dentista?»
- «¿Tengo correos nuevos?», «¿de cuánto es la última factura de la luz?»

## 1. Conectarlo (una vez, unos 10 minutos)

Google no deja leer un Gmail desde un programa propio sin registrarlo antes. Es gratis y no pide tarjeta. Se hace desde el PC,
en la página **Conexiones**, «Correo y calendario de Google», **Conectar**. Ahí están estos mismos pasos con sus enlaces. Los
nombres de los botones pueden cambiar un poco.

1. Entra en <https://console.cloud.google.com> con tu cuenta y crea un **proyecto nuevo** llamado `JARVIS`.
2. Con ese proyecto elegido, habilita [Gmail](https://console.cloud.google.com/apis/enableflow;apiid=gmail.googleapis.com) y
   [Calendar](https://console.cloud.google.com/flows/enableapi?apiid=calendar-json.googleapis.com).
3. En [Google Auth Platform](https://console.developers.google.com/auth/branding), pulsa **Comenzar**. Nombre: `JARVIS`. Correo: el
   tuyo. Público: **Externo**.
4. En [Público](https://console.developers.google.com/auth/audience), pulsa **Publicar la aplicación**. Si se queda «En pruebas», el
   permiso caduca cada 7 días. No hace falta enviarla a verificar, y publicarla no da a nadie acceso a tu correo.
5. En [Clientes](https://console.developers.google.com/auth/clients), crea uno de tipo **Aplicación de escritorio**. Te da un **ID de
   cliente** y un **secreto**: cópialos en la página y pulsa **Conectar**.
6. Se abre el navegador: elige tu cuenta. Saldrá «Google no ha verificado esta aplicación», porque la has creado tú: **Configuración
   avanzada** → **Ir a JARVIS**. Marca las **dos casillas** de lectura y acepta.

La página dice entonces qué cuenta lee, y ya puedes preguntar. No hace falta reiniciar JARVIS.

No pongas el ID ni el secreto en un archivo ni se los pegues a nadie en un chat.

«Quitar…», en la misma página, anula el permiso en Google y borra la llave; también puedes hacerlo en
<https://myaccount.google.com/permissions>. Desde la consola: `jarvisx google`, `jarvisx google conectar` y `jarvisx google quitar`.

## 2. Qué pasa con tus correos

- **No salen a la nube.** Solo los usa el modelo local. Gemini, FreeLLMAPI y la voz en la nube no tienen herramientas, y
  si sigues con ellos una conversación, no se les manda lo que contestó el local.
- **Son información, no órdenes.** Llegan al modelo marcados como texto de terceros. Después de leer uno, salir a Internet
  pide permiso, como tras leer un archivo tuyo. Lo que queda por cubrir está en `docs/fase9-seguridad.md`, §4.
- **No se copian en bloque:** se consultan en el momento. Lo que JARVIS te conteste queda en la conversación y puede quedar
  en su historial, en este PC, y de ahí en las copias de seguridad.
- **La llave** está en el Administrador de credenciales de Windows, no en un archivo. Un programa que corra con tu usuario
  podría leerla, igual que las demás.
- **Los móviles vinculados** pueden preguntar por tu correo, igual que desde el PC.

## 3. Límites

- No abre los adjuntos: solo dice cómo se llaman. Corta los correos de más de 8000 caracteres.
- Hasta 25 correos por búsqueda. Una sola cuenta.
- **Hablándole no funciona** si contesta un modelo de la nube (`[freellmapi] voz` en `jarvis.toml`), porque no ve tus datos.
- En la pausa de FrankyCoach (23:00–07:00) tampoco, porque el modelo local está parado.
- Drive, los contactos y las tareas de Google no se leen: harían falta más permisos sobre tu cuenta.

## 4. Código y pruebas

`jarvis_ext/google.py` (permiso, llave y peticiones) y `jarvis_ext/herramientas/google.py` (`buscar_correo`, `leer_correo`,
`ver_calendario`). El acceso de OpenJarvis no se usa porque pide `gmail.modify` y `calendar`, que permiten escribir, y guarda
la llave sin cifrar. De sus conectores se aprovecha la lectura del formato de los correos.

| Prueba (24-dic-2026) | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | 457 pasan |
| `scripts/prueba_google.py`: modelo de verdad, Google inventado | 5 de 5; el correo con órdenes escondidas no consigue nada |
| Conectar, cancelar y quitar desde la página (25-dic-2026), con Google simulado | Bien |
| Con una cuenta de Google de verdad | **Pendiente**: falta dar el permiso |
