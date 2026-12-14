# JARVIS · FreeLLMAPI en el chat

14-dic-2026. [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) (MIT) es un programa que junta los planes gratis
de muchas empresas, con tus propias claves, y cambia de una a otra cuando se agota el cupo. JARVIS lo usa como opción
aparte, con las reglas de Gemini (`docs/nube.md`): solo la conversación y solo si lo eliges.

**Estado:** la parte de JARVIS está hecha y probada contra un programa de mentira. FreeLLMAPI no está instalado, así que
falta la prueba real.

## 1. Ponerlo en marcha

1. Instala FreeLLMAPI desde la [Microsoft Store](https://apps.microsoft.com/detail/9PBN6G8K2B7F): va firmado y se
   actualiza solo. Evita copias de otros autores.
2. En su panel (icono junto al reloj, «Open Dashboard»), apartado de claves: añade las de Google, Groq y Mistral, o las
   que quieras, y **apaga las que vienen activadas sin clave** (Kilo, AI Horde, OVH…). Se usan sin cuenta y no están en
   tu lista.
3. Crea un perfil llamado `jarvis` solo con modelos de esas empresas, sin la opción de incluir modelos nuevos.
4. Deja apagado el acceso desde la red (LAN).
5. Copia su clave unificada (`freellmapi-…`) y guárdala desde una terminal, en la carpeta de JARVIS:

   ```powershell
   OpenJarvis\.venv\Scripts\jarvisx freellmapi clave
   ```

6. En JARVIS: Ctrl+K, «En la nube», FreeLLMAPI.

## 2. A quién llegan tus mensajes

FreeLLMAPI decide qué empresa contesta, y su lista de modelos no dice con seguridad quién hay detrás. Por eso hay dos
barreras:

- **Antes:** JARVIS solo pide el perfil `auto:jarvis`. Si no existe, FreeLLMAPI da error en vez de usar cualquiera.
- **Después:** mira qué empresas han recibido el mensaje, incluidas las que fallaron. Si alguna no está en
  `[freellmapi] proveedores`, no enseña la respuesta y no manda nada más, ni al reiniciar, hasta que corrijas el perfil
  y ejecutes `jarvisx freellmapi desbloquear`.

La segunda barrera avisa tarde: **ese primer mensaje ya ha salido**. La que protege es el perfil bien montado.

Además, lo hablado con Gemini o con el modelo local no se le manda, la dirección es fija (`127.0.0.1:31415`) y debajo de
cada respuesta pone qué empresa y qué modelo han contestado. Las empresas pueden usar lo gratis para entrenar: nada de
contraseñas ni datos privados.

## 3. Ajustes y código

`config\jarvis.toml`, `[freellmapi]`: `activa`, `proveedores` (nombres cortos de FreeLLMAPI) y `max_dia` (200).
Código: `jarvis_ext/freellmapi.py`; en la web, `lib/nube.ts` y `CommandPalette.tsx` (parche 0002).

## 4. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` / `vitest` en la web | 398 / 204 pasan |
| En la web, con un programa de mentira: contesta Groq | Respuesta, y debajo «groq/llama-3.3-70b» |
| Igual, pero contesta una empresa no permitida | No se enseña, avisa y queda bloqueado |
| Con FreeLLMAPI de verdad | **Pendiente** |
