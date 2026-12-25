# JARVIS · Fase 6: voz

12-dic-2026. Todo en local y en la CPU: la gráfica la ocupa el modelo. El audio no se guarda.

## 1. Uso

**En la ventana de JARVIS** (14-dic-2026): botón «Hablar», en la caja de escribir. Se enciende siempre a
mano y se apaga al volver a pulsarlo, al salir del chat o al cerrar la ventana. Lo que dices y lo que contesta queda en
la conversación abierta, la respuesta se lee frase a frase mientras llega y el núcleo se mueve con las dos voces.

**Con la ventana cerrada** (24-dic-2026): clic derecho en el icono junto al reloj, «Escuchar «Jarvis» con la ventana
cerrada». Viene apagado (apartado 10).

**Desde una terminal**, con el servidor en marcha (`jarvisx serve`):

```powershell
& "C:\Users\Usuario\Desktop\Proyectos\JARVIS\OpenJarvis\.venv\Scripts\jarvisx.exe" voz
```

- **Llamarlo:** «Jarvis, ¿qué hora es?», «Oye Jarvis, abre la calculadora». Su nombre tiene que ir entre las
  4 primeras palabras. «Jarvis» a secas: contesta «Dime» y espera.
- **Seguir hablando:** durante 12 s tras cada respuesta no hace falta repetir el nombre.
- **Interrumpir:** habla encima y se calla.
- **Terminar:** «eso es todo», «hasta luego», «para»… o Ctrl+C en la terminal para cerrar el micrófono.
- **Permisos:** los avisa en voz alta, pero se aprueban en la web. Por voz no se puede aprobar nada.

Mientras entrena FrankyCoach, la voz se pausa igual que el resto y no transcribe nada.

Con Gemini o FreeLLMAPI elegidos, lo que digas sale como texto, igual que si lo escribes. El audio no sale del PC.

**Con qué voz habla** (25-dic-2026): se elige en Ajustes, Voz, escuchándolas. Vale para la ventana, el móvil, la terminal y con la
ventana cerrada (apartado 11).

En la web también: micrófono para dictar y botón para escuchar cada respuesta. Se activan en Ajustes, Voz («Leer siempre»
las lee solas). En un navegador que ya se había usado antes hay que activarlos a mano la primera vez.

## 2. Ajustes (`config\jarvis.toml`, sección `[voz]`)

| Clave | Qué es |
|---|---|
| `microfono`, `altavoz` | Parte del nombre. Vacío: el de Windows. Lista: `jarvisx voz --dispositivos` |
| `conversacion_s` | Segundos para seguir sin decir su nombre (12) |
| `interrumpir` | `true` con cascos. Con altavoces, `false` si se oye a sí mismo y se corta. En la ventana el navegador quita el eco |

## 3. Piezas

| Pieza | Qué se usa | Por qué |
|---|---|---|
| Escuchar | faster-whisper `small`, int8, 6 hilos | Ya venía con OpenJarvis. ~1,7 s por frase |
| Hablar | Piper, voz `es_ES-davefx-medium` (CC0), con el timbre de JARVIS (apartado 11) | ~0,2 s por frase, 63 MB. Kokoro, el de OpenJarvis, pedía 51 paquetes y cambiar 3 instalados |
| Saber cuándo hablas | Silero VAD | Viene con faster-whisper |
| Activación | La propia transcripción | Ver abajo |

**Activación por nombre.** openWakeWord, con su modelo «hey jarvis», reconocía voces sintéticas en inglés (0,999),
0,9 con la voz Helena de Windows, pero casi 0 con la de Piper, y ninguna sin el «hey». Whisper, con la pista «Jarvis»,
acierta en español, no obliga a decir «hey» y deja la orden transcrita en la misma pasada. openWakeWord se
desinstaló. El coste: se transcribe toda frase que oiga el micrófono; si no iba con JARVIS, se descarta sin
mostrarla ni mandarla al modelo.

Código: `jarvis_ext/piper.py` (motor registrado en OpenJarvis, idioma por defecto de Whisper) y `jarvis_ext/voz.py`
(cliente de terminal). La ventana manda el micrófono por el WebSocket `/v1/jarvis/voz` (`jarvis_ext/voz_web.py`), que
usa los mismos detectores y decide qué frases iban con JARVIS; lo demás se descarta en el servidor. Pasa por la misma
puerta que el resto: ni otra página ni un dispositivo sin vincular pueden abrirlo. La parte de la web está en
`frontend/src/lib/conversacion.ts` y `public/micro.js` (parche 0002). Usan las rutas oficiales `/v1/speech/*`. El servidor con las voces cargadas ocupa ~0,7 GB de RAM.

## 4. Instalar en una copia nueva

Lo hace `scripts/instalar.ps1`. A mano:

```powershell
uv pip install -p OpenJarvis\.venv\Scripts\python.exe piper-tts==1.9.1
```

En `~/.openjarvis/voz` van `es_ES-davefx-medium.onnx` y `es_ES-davefx-medium.onnx.json`, de
`huggingface.co/rhasspy/piper-voices` (carpeta `es/es_ES/davefx/medium`). SHA-256 del `.onnx`:
`d2c9224e122321aac3c33343957fff4d0f465226cb74c66b0f520ca3f8c0dd07`. Whisper se descarga solo la primera vez (484 MB).

## 5. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | 378 pasan |
| `vitest` en la web | 202 pasan |
| `scripts/prueba_voz.py`: servidor y modelo reales, Piper hace de usuario | 5 pasadas: 5, 3, 5, 5 y 5 de 5 |
| `scripts/prueba_voz_web.py`: lo mismo en la ventana, con Edge | 3 pasadas: 8, 7 y 6 de 8 |
| Transcribir una grabación en el formato del navegador (webm/opus) | Bien |
| Botón de leer en voz alta en la web | Suena entera |

En la pasada de 3 de 5, Whisper oyó «noce por doce» en vez de «doce por doce»; el otro fallo fue del guion, ya corregido.

Tiempos: empieza a contestar 6–9 s después de que acabes (25 s si hay que cargar el modelo) y se calla en 0,8 s.

En la ventana, micrófono, activación, interrupción, despedida y apagado salieron bien las 3 veces. Fallaron respuestas:
otro «noce por doce» (con la cuenta siguiente mal por arrastre) y una vez en que el modelo no siguió el hilo de «¿y si
le sumas seis?». Empieza a contestar en 5–9 s (29 s cargando el modelo).

De paso se arregló un fallo de la web con dos pestañas: si en una se borraba la conversación abierta en la otra,
lo que se escribía en esta se perdía.

## 6. Límites conocidos

- **Sin probar con una persona**: todas las pruebas son con voz sintética. Falta micrófono real, acento y ruido.
- **El eco con altavoces reales, sin probar.** Si se corta a sí mismo: cascos, o `interrumpir = false`.
- En el móvil, el navegador solo da el micrófono con HTTPS (`docs/fase8-remoto.md` §5).
- Con la ventana cerrada no se le puede interrumpir: sin navegador no hay quien quite el eco.
- Whisper `small` a veces entiende mal una palabra. `turbo` acierta más, pero en la CPU es demasiado lento (apartado 7).
- Con la tele o gente hablando cerca gasta CPU transcribiendo, y durante los 12 s de conversación puede darse por
  aludido.
- Piper tiene licencia GPL-3.0: para uso propio no afecta; habría que tenerlo en cuenta si se distribuye JARVIS.

## 7. Roadmap

Al día en `docs/fase10-version-definitiva.md`, §5.

## 7. Qué hace que conteste antes (14-dic-2026)

**Whisper.** `scripts/comparar_whisper.py`: 12 frases, limpias y con ruido, en la CPU (182 palabras).

| Modelo | Segundos por frase | Memoria | Palabras mal |
|---|---|---|---|
| `small`, 4 hilos (antes) | 1,9–2,2 | 320 MB | 17–19 |
| **`small`, 6 hilos (ahora)** | 1,7 | 320 MB | 12–17 |
| `turbo` (large-v3-turbo) | 7,9 | 876 MB | 12 |
| `turbo`, versión rápida (beam 1, 8 hilos) | 6,6 | 881 MB | 19 |

«Turbo» es rápido comparado con el Whisper grande, no con `small`. En la gráfica iría bien, pero la ocupa el modelo
local. Se probó y se borró. Las diferencias de aciertos entre hilos son azar de la prueba.

**Quién piensa la respuesta** pesa más. Desde que acabas de hablar hasta que empieza a contestar, con
`scripts/prueba_voz_web.py`:

| Modelo | Primera respuesta | Siguiente |
|---|---|---|
| Local (`qwen3.5:9b`) | 9,6 s (26,6 s si hay que cargarlo) | 5,0–6,5 s |
| FreeLLMAPI (automático) | 3,0–3,5 s | 2,7 s |

A cambio, con la nube el texto de lo que dices sale del PC y JARVIS no puede tocar archivos ni usar la memoria.

## 8. Que piense antes de contestar (20-dic-2026)

`scripts/comparar_pensar.py`: 10 preguntas con trampa, como si fueran habladas («¿qué día será dentro de cien días si hoy
es jueves?», «¿cuántas erres tiene ferrocarril?»…).

| Modelo | Aciertos | Segundos por respuesta |
|---|---|---|
| Local sin pensar (como estaba) | 4 de 10 | 0,7 |
| Local pensando (`think`) | 10 de 10 | 24 (hasta 32) |
| `gpt-oss-120b` en FreeLLMAPI (Groq) | 10 de 10 | 0,6 |
| `gpt-oss-20b` en FreeLLMAPI (Groq) | 10 de 10 | 0,5 |
| FreeLLMAPI automático | 7 de 10 | 3,0 |

Desde entonces, al hablarle contesta `gpt-oss` en la nube aunque esté elegido el local (`docs/freellmapi.md` §2). Con
`prueba_voz_web.py`: primera respuesta en 2,5 s (antes 9,6) y 7–8 de 8. Con FreeLLMAPI cerrado contesta el local en
9,2 s. Si el local está sin cargar y queda poca RAM, la primera respuesta puede pasar del minuto (99 s con 1,8 GB libres).
El cupo gratis de `gpt-oss-120b` se agota con unas 20 preguntas seguidas: entonces contesta `gpt-oss-20b`.

## 9. Botón «Pensar» en el chat escrito (20-dic-2026)

Al medir, se vio que el chat escrito ya razona un poco: para decidir si usa una herramienta, el agente pide `think` con un
tope de 2048 tókenes (`pausa.py`, `_con_precision`). Con las mismas 10 preguntas (`comparar_pensar.py jarvis:qwen3.5:9b`)
acierta 8 de 10, en 11 s de media.

Con el botón «Pensar» (junto a «Investigar»; se recuerda al cerrar), lo que escribes lo contesta primero un
modelo de la nube que piensa, el mismo que al hablarle (`[freellmapi] voz`). Si no contesta, lo contesta el modelo local
pensando a fondo, en `POST /v1/jarvis/pensar` (`jarvis_ext/pensar.py`). Esa ruta no usa el agente ni las herramientas, así
que no puede tocar nada del PC. Usa la identidad de JARVIS, `think` y hasta 8192 tókenes. Mientras razona, manda un
comentario SSE cada 10 s para que no se corte la conexión, y respeta la pausa nocturna.

| Cómo contesta | Aciertos | Segundos |
|---|---|---|
| Chat normal | 8 de 10 | 11 de media, hasta 31 |
| «Pensar» en local (`jarvis+:qwen3.5:9b`) | 9 de 10 | 12 de media, hasta 27 |
| «Pensar» en la nube (`gpt-oss-120b`) | 10 de 10 | 0,7 |

En la web (servidor de prueba): con FreeLLMAPI cerrado contestó el local pensando a fondo en 11 s. Con FreeLLMAPI abierto,
`gpt-oss-120b` en 0,7 s, y solo le llegó la pregunta nueva. El local sigue fallando a veces las horas dichas con «menos
cuarto»: en esa prueba leyó «nueve menos cuarto» como 9:45.

## 10. «Jarvis» con la ventana cerrada (24-dic-2026)

Lo enciende y lo apaga el menú del icono; para que escuche desde que sale el icono, `escuchar = true` en `[bandeja]`. Viene
apagado porque deja el micrófono siempre abierto. Es un proceso aparte (`fondo.py`) que se cierra al apagarlo o al
desaparecer el icono. Si el servidor no está en marcha, lo arranca.

- Lo que oye se mira en el PC. Si no iba con JARVIS, se descarta sin guardarlo ni anotarlo.
- Mientras la ventana escucha, este se calla: no contestan los dos.
- Si algo pide permiso, abre la ventana. Por voz no se aprueba nada, y así la tele tampoco puede.
- Ocupa 63 MB, además de los 629 MB del servidor.

**El oído** (`oido.py`). Con el micrófono siempre abierto, transcribir cada frase entera ocupaba 6 núcleos casi 2 segundos,
también con la tele. Ahora primero escucha solo los 3 primeros segundos y busca el nombre de tres maneras: lo que Whisper
escribe con la pista «Jarvis», lo que escribe sin ella y la probabilidad de que empiece por «Jarvis». Solo transcribe entero
lo que se le parece. Es el mismo modelo ya cargado.

Medido con `scripts/comparar_oido.py --entero`: 104 llamadas y 96 frases normales, con dos voces sintéticas, diciendo «Jarvis»
y «Yarvis», a volumen normal y muy bajo.

| | Antes (todo entero) | Ahora |
|---|---|---|
| Llamadas a las que hace caso | 101 de 104 | 103 de 104 |
| Salta sin que lo llamen | 0 de 96 | 0 de 96 |
| Frases normales que transcribe enteras | 96 de 96 | 27 de 96 |
| Tiempo en descartar una frase | 1,9 s | 0,3–0,5 s |

Hablar *de* él no es llamarlo: «el Jarvis este no funciona» se ignora.

Las órdenes cortas (`ordenes.py`: música, volumen, recordatorios, la hora) empiezan a oírse 2–3 s después de hablar. Lo que
contesta el modelo local, 6,5–10,5 s.

`scripts/prueba_voz.py --aparte` lo prueba entero, con su propio servidor y una voz sintética en lugar del micrófono: 7 de 7 el
25-dic-2026. No reacciona si no lo llaman, hace una orden corta, contesta, sigue la conversación sin repetir el nombre y deja de
atender al despedirse.

Ese día se repitió también `scripts/prueba_voz_web.py`, con la ventana nueva: 7 de 8 y, tras cambiar una frase, 8 de 8. El fallo era
de la voz de la prueba: Piper dice «¿y si le sumas seis?» tan pegado que se oye «sumas es», 10 veces de 10 y también sin la pista
«Jarvis». Con la voz de Windows la frase se oye bien, y con el texto correcto el modelo acierta 8 de 8. Ahora la frase es «¿y si le
sumas diez?».

## 11. La voz de JARVIS (25-dic-2026)

Es una voz propia: la de Piper que ya tenía, más grave y tranquila y con un ligero efecto de sistema. No descarga nada, no usa la gráfica
y no copia la de ningún actor. Hay cuatro, en Ajustes, Voz, con un botón para escuchar cada una:

| Voz | Cómo es | Tono |
|---|---|---|
| **JARVIS** (la que viene puesta) | Grave y tranquila, con un ligero efecto de sistema | 2 semitonos más grave |
| Serena | Un poco más grave y pausada, sin efectos | 1,5 |
| Núcleo | La más grave, con el efecto más marcado | 2,8 |
| Natural | La de antes, sin cambios | igual |

**Cómo se hace** (`timbre.py`). Piper dice la frase algo más deprisa y se reproduce más lenta, como un disco: baja el tono y el ritmo
vuelve a su sitio. Después se iguala el volumen, se refuerzan los graves y la claridad, y se añaden reflejos muy cortos y un poco de sala,
solo de los medios para arriba para que los graves queden limpios. Los números de cada voz están en `TIMBRES`. La elegida se guarda en
`~/.openjarvis/voz.json`, y por la API vale el nombre de cualquiera como `voice_id`.

| Medido con 8 frases (98 palabras) | Natural | JARVIS | Serena | Núcleo |
|---|---|---|---|---|
| Palabras que Whisper entiende mal | 0 | 0 | 2 | 2 |
| Lo que tardan en decirse | 31,6 s | 36,1 s | 36,5 s | 36,7 s |
| Tiempo de más por frase | – | 0,02–0,05 s | igual | igual |
| Satura | no | no | no | no |

**Lo que no se ha hecho: clonar la voz del doblaje de Iron Man.** Es la voz de un actor que no ha dado permiso. Con una voz que sí lo
tenga (la tuya, o la de alguien que acepte) se podría mirar: haría falta otro motor, descargarlo, y que se turnara con el modelo en la
gráfica, donde no caben los dos.

Una conversación entera con ella, por el camino de la ventana cerrada (`scripts/prueba_voz.py --aparte`): 7 de 7. Leer algo de casi 5.000
letras tarda 11 s en prepararse y no pasa de 400 MB, porque cada frase se trata por separado.

Quien ha hecho estas voces no las ha podido escuchar, solo medir: elige de oído.
