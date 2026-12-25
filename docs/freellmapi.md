# JARVIS · FreeLLMAPI en el chat

14-dic-2026. [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) (MIT) es un programa que junta los planes gratis
de muchas empresas, con tus propias claves, y cambia de una a otra cuando se agota el cupo. JARVIS lo usa como opción
aparte, con las reglas de Gemini (`docs/nube.md`): solo la conversación y solo si lo eliges.

**Estado:** instalado el 14-dic-2026 desde la Microsoft Store (versión 0.16.72). Solo atiende en este PC
(`127.0.0.1:31415`) y pide clave. Ocupa unos 450 MB de RAM abierto. Con la clave guardada, JARVIS ve
93 modelos.

## 1. Ponerlo en marcha

1. Instala FreeLLMAPI desde la [Microsoft Store](https://apps.microsoft.com/detail/9PBN6G8K2B7F): va firmado y se
   actualiza solo. Evita copias de otros autores.
2. En su panel (icono junto al reloj, «Open Dashboard»), apartado de claves («Keys»), pega la clave de cada empresa. Las
   cuentas y las claves las creas tú en la web de cada una.
3. Las empresas que funcionan sin clave (Kilo, AI Horde, OVH…) vienen ya activadas: apaga ahí las que no quieras.
4. Deja apagado el acceso desde la red (LAN).
5. Copia su clave unificada (`freellmapi-…`) y guárdala desde una terminal, en la carpeta de JARVIS:

   ```powershell
   OpenJarvis\.venv\Scripts\jarvisx freellmapi clave
   ```

6. Con `abrir_con_jarvis = true`, al abrir la ventana de JARVIS se abre también FreeLLMAPI si está cerrado. Al cerrar
   JARVIS se queda abierto: se cierra desde su icono, junto al reloj.
7. En JARVIS: Ctrl+K, «En la nube», FreeLLMAPI.

## 2. A quién llegan tus mensajes

**Ahora, a cualquier empresa activa en FreeLLMAPI**, también las anónimas (`proveedores = ["*"]`, decidido el
14-dic-2026). En el selector salen «FreeLLMAPI (automático)» y todos los modelos con clave, uno a uno. Elegir un modelo
no asegura la empresa: varias pueden ofrecer el mismo. Debajo de cada respuesta pone cuál ha contestado.

Pueden usar lo gratis para entrenar: nada de contraseñas ni datos privados. Lo hablado con Gemini o con el modelo local
no se le manda, y la dirección es fija (`127.0.0.1:31415`).

**Para limitarlo**, pon una lista, por ejemplo `proveedores = ["google", "groq", "mistral"]`, y crea en su panel un perfil
llamado `jarvis` solo con modelos de esas empresas, sin la opción de incluir modelos nuevos. Entonces hay dos barreras:

- **Antes:** JARVIS solo pide el perfil `auto:jarvis`. Si no existe, FreeLLMAPI da error en vez de usar cualquiera.
- **Después:** si el mensaje ha llegado a otra empresa, no enseña la respuesta y no manda nada más hasta que corrijas el
  perfil y ejecutes `jarvisx freellmapi desbloquear`. Avisa tarde: ese primer mensaje ya ha salido.

**Al hablarle** (desde el 20-dic-2026, decidido por el usuario): aunque esté elegido el modelo local, cada frase va a
`gpt-oss-120b` y, si se le ha acabado el cupo, a `gpt-oss-20b` (los dos los sirve Groq). Son modelos que piensan antes
de contestar. Si ninguno contesta o FreeLLMAPI está cerrado, contesta el local, y eso solo añade unos 2 s. El botón
«Hablar» lo dice al pasar el ratón. Si eliges a mano un modelo de la nube, la voz usa ese. Para que la voz siga
en el PC: `voz = []`.

**Con el botón «Pensar»** del chat escrito (desde el 20-dic-2026): lo mismo para lo que escribes. Contestan esos mismos
modelos y, si no pueden, el modelo local pensando a fondo (`docs/fase6-voz.md` §9). Mientras está activado, encima de la
caja aparece en ámbar un aviso de que lo que escribes sale del PC. A la nube solo le llega el mensaje nuevo y lo que ya le
preguntaste a ella, nunca lo que contestó el modelo local.

**En «Programar»** (desde el 25-dic-2026, decidido por el usuario): lo que pides y los archivos del proyecto que lea el modelo.
Tiene su propia lista de modelos y sus propios topes ([programar.md](programar.md)).

**En «Agentes»** (desde el 25-dic-2026, decidido por el usuario): el encargo, las webs que lea y los archivos de las carpetas que le
marques, si ese agente piensa con modelos de Internet. También con su lista y sus topes ([agentes.md](agentes.md)).

## 3. Ajustes y código

`config\jarvis.toml`, `[freellmapi]`: `activa`, `proveedores` (nombres cortos de FreeLLMAPI, o `"*"`), `max_dia` (200)
y `voz` (modelos para la voz y el botón «Pensar», por orden; solo con `"*"`). Código: `jarvis_ext/freellmapi.py` (modelo `nube/freellmapi/voz`);
en la web, `lib/nube.ts` (`conRespaldo`), `InputArea.tsx` y `CommandPalette.tsx` (parche 0002).

## 4. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` / `vitest` en la web | 401 / 204 pasan |
| En la web, con un programa de mentira: contesta Groq | Respuesta, y debajo «groq/llama-3.3-70b» |
| Igual, con 60 modelos: buscar uno, elegirlo y preguntarle | Bien |
| Con una lista, contesta una empresa no permitida | No se enseña, avisa y queda bloqueado |
| Con FreeLLMAPI de verdad, en automático | 3 de 3, en 0,3–1,1 s (contestaron OVH y Groq) |
| Igual, eligiendo el modelo | 6 de 11 modelos: abajo |

De los elegidos a mano (14-dic-2026): bien y en menos de 4 s, Gemini 3.5 Flash Lite, GPT-OSS 120B, Llama 3.3 70B y Qwen
3.6 27B; bien pero lentos (45–52 s), los de Kilo. Fallaron Gemini 3.8 Flash, Llama 3.2 3B y los de Mistral. Los de Mistral,
porque su cuenta responde `out_of_credits`: falta activar el plan gratis en su web.

Que un modelo salga en la lista solo dice que tiene clave, no que vaya a contestar. Para no pensar en ello: «automático».
