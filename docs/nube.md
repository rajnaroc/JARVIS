# Gemini en el chat (opcional)

Hecho el 14-dic-2026. JARVIS sigue siendo local; Gemini es un modelo más que puedes elegir para charlar.

## Ponerlo en marcha

1. Crea una clave en <https://aistudio.google.com/apikey>, en un proyecto **sin facturación** si quieres que sea gratis.
2. En una terminal, en la carpeta de JARVIS: `OpenJarvis\.venv\Scripts\jarvisx nube clave`. Pega la clave (no se ve).
   Se comprueba con Google y se guarda en el Administrador de credenciales de Windows. No hace falta reiniciar.
3. En la web: Ctrl+K, «En la nube», elige modelo. Al recargar la página se vuelve al modelo local.

`jarvisx nube` dice el estado; `jarvisx nube quitar` borra la clave de este PC.

## Qué sale del ordenador

| Sale | No sale |
|---|---|
| Lo que escribes con Gemini elegido | Archivos, memoria, herramientas, estado del equipo |
| Las respuestas anteriores de Gemini en ese chat | Los turnos contestados por el modelo local en ese chat |
| La fecha y unas instrucciones fijas | Tareas, voz e investigación a fondo. Los agentes eligen aparte con qué piensan ([agentes.md](agentes.md)) |

Si pegas tú un texto privado, sí sale: eso no se puede filtrar.

Cómo se asegura (`jarvis_ext/nube.py`): ruta propia (`/v1/jarvis/nube/chat`) que no pasa por OpenJarvis, dirección de
Google fija en el código, solo mensajes «user» y «assistant», y el bloqueo de las demás nubes (`solo_local.py`) sigue
puesto. El filtro de los turnos locales lo hace la web (`lib/nube.ts`).

Funciona durante la pausa de FrankyCoach, porque no usa la gráfica.

## Condiciones de Google (leídas el 14-dic-2026)

Fuente: <https://ai.google.dev/gemini-api/terms>.

- En el plan gratis Google usa lo enviado para mejorar sus productos y puede leerlo una persona. Para quien está en el
  Espacio Económico Europeo dice que se aplican las condiciones de pago: no lo usa para eso. Aun así pide no enviar
  datos personales ni confidenciales al plan gratis.
- El servicio es para desarrolladores, con fines profesionales y no de consumo, y mayores de 18 años.
- Si ofreces una aplicación a usuarios del EEE, solo con el plan de pago. Este uso es propio; no lo compartas con otros.
- Google no publica el cupo gratis de cada modelo: se ve en <https://aistudio.google.com/rate-limit>. Mediciones de
  terceros: unas 20 peticiones al día en Flash y unas 500 en Flash-Lite.

Tope propio: 200 peticiones al día (`[nube] max_dia`), por si el proyecto tuviera la facturación activada.

## Pruebas

358 tests propios y 192 de la web. Una clave falsa, contra Google de verdad, se rechaza con un mensaje claro.

Con la clave real, 14-dic-2026 sobre las 17 h, plan gratis:

| Modelo | Resultado |
|---|---|
| Gemini 3.5 Flash Lite | 2 de 2, en 3 y 6 s. El recomendado |
| Gemini 4 Hydrogen | 2 de 3, en 5 y 52 s; una vez no contestó en 120 s |
| Gemini 3.8 Flash | 0 de 2: saturado, y sin contestar en 120 s |

Los que contestaron dijeron que son JARVIS con Gemini y que no pueden tocar archivos. JARVIS espera 60 s como mucho.
