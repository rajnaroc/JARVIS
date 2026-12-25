# Programar

JARVIS hace webs, aplicaciones y programas, y cambia los que ya tienes. El código lo escriben modelos gratis de Internet, así
que no gasta dinero. Quien abre los archivos, ejecuta y prueba es [OpenCode](https://github.com/anomalyco/opencode), un
programa libre que se queda dentro de la carpeta de JARVIS y que solo usa JARVIS.

## 1. Pedirle algo

En **Programar**, en el menú de la izquierda, o escribiéndolo en el chat:

- «Hazme una web para…», «hazme un juego que…», «hazme un script que…» empieza un proyecto nuevo.
- «En el proyecto missietevida, cambia…» trabaja en uno que ya tienes. El nombre es el de su carpeta.

Cuanto más concreto, mejor sale: qué tiene que verse, qué se podrá hacer y qué no quieres. Después:

1. **Te enseña el plan.** Hasta que pulses «Hazlo» no toca nada. Para cambiarlo, escribe debajo qué harías distinto.
2. **Lo hace.** Escribe solo dentro de la carpeta del proyecto. Antes de ejecutar o instalar algo te enseña la orden exacta y
   espera tu sí. Puedes marcar que no te vuelva a preguntar por esa misma orden en ese encargo.
3. **Lo prueba.** Con una web, abre un navegador invisible, pulsa los botones, mira si hay errores y si cabe en un móvil.
4. **Te cuenta cómo ha quedado,** con una foto, los archivos cambiados línea a línea y «Abrir la web» o «Abrir la carpeta».

Para seguir, escribe en el mismo encargo qué quieres cambiar o añadir: se acuerda de lo anterior.

**Si la aplicación necesita su propio servidor**, por ejemplo para guardar datos en un archivo, «Abrir la web» te enseña la orden
que lo pone en marcha y espera tu sí. Funciona hasta que lo cierres en «Programar» o cierres JARVIS. En los programas nuevos se le
pide que deje también un `Abrir.cmd`: con doble clic se abre sin JARVIS. Si ves datos inventados, son de sus pruebas: pídele que los
borre.

- **Parar** lo deja donde esté y **Seguir** continúa desde ahí. Vale también si se corta la luz o cierras JARVIS.
- **Deshacer** devuelve los archivos a como estaban antes de esa petición. Si has cambiado alguno después, te lo dice antes de
  perderlo. Se puede deshacer una petición tras otra, hasta la primera.
- La papelera quita el encargo de la lista, y con él la posibilidad de deshacer. Los archivos se quedan como están.

Desde el móvil puedes pedir, aprobar y ver la foto. Abrir la web o la carpeta, solo en el PC. Si no tienes la página delante,
te avisa cuando el plan está listo, cuando necesita un permiso y cuando acaba. Un permiso sin contestar en 30 minutos es un no.

## 2. Qué puedes esperar

Para webs y programas pequeños o medianos va bien. En proyectos grandes o delicados se nota la diferencia con Claude: revisa lo
que hace, sobre todo con dinero, contraseñas o datos de otras personas. «Comprobado» quiere decir que ha pasado las pruebas que
él mismo ha pensado.

Medido el 25-dic-2026 para elegir los modelos, con un programa de pruebas más simple que OpenCode, el mismo encargo para todos y
un examen de 8 puntos:

| Modelo | Aciertos | Tiempo |
|---|---|---|
| kilo-auto | 8 de 8 | 33 s |
| gemini-3.5-flash-lite | 8 de 8 | 123 s |
| gemini-3-flash-preview | 8 de 8 | 126 s |
| qwen3.5:9b, el de tu PC | 7 de 8 | 245 s |
| nemotron-3.5-lightning | 5 de 8 | 108 s |
| gpt-oss-120b | 2 de 8 | 114 s, sin acabar |

El encargo era una tienda de cartas con buscador, filtro, orden y carrito. Los dos Gemini pasaron 92 s de los suyos esperando cupo.

Ya con OpenCode, y con kilo-auto: una floristería con catálogo y cesta (30 s y 7 peticiones) y una biblioteca de cuatro páginas (un
minuto y 16 peticiones). Un programa de gastos en Python, con sus pruebas, lo empezó un Gemini y, al quedarse sin cupo, lo acabó
kilo-auto. Unas reservas de pádel, con servidor propio y sin que dos se pisen, 11 peticiones; los dos cambios que se le pidieron
después, 7 y 19, el último entre tres modelos porque se acababa el cupo.

### El cupo gratis

Cada paso es una petición, y los modelos gratis tienen un tope: unas 200 por hora en kilo-auto y unas 20 al día en cada Gemini.
Cuando uno se queda sin cupo sigue el siguiente de la lista. Si no queda ninguno, espera hasta 10 minutos; si tardan más en
volver, lo deja a medias y dice cuándo pulsar «Seguir». Las empresas cambian estos topes, y qué modelos son gratis, sin avisar.

JARVIS también se pone los suyos: 30 minutos y 80 peticiones por encargo, y 500 peticiones al día.

## 3. Qué sale de tu ordenador

Lo que pides, los archivos que el modelo lee y lo que contestan las órdenes van a la empresa que conteste. **Pueden guardarlo y
entrenar con ello.** Al elegir un proyecto que ya tienes, la página te lo recuerda.

- **No se leen** los archivos de contraseñas (`.env`, claves privadas y parecidos). Los rellenas tú; al modelo se le pide que
  deje un `.env.example` con los nombres.
- **Se tapan** los valores de esos archivos si aparecen en otro sitio, y lo que tiene forma de clave conocida (OpenAI, Google,
  AWS, GitHub, Slack…).
- **No se detecta** una contraseña escrita en medio del código ni una que un programa imprima cambiada. Si un proyecto las
  tiene así, exclúyelo. En uno con miles de carpetas, como FrankyCoach, busca durante un segundo, empezando por las de arriba.

Para dejar carpetas fuera, en `config\jarvis.toml`:

```toml
[programar]
excluidos = ["busqueda-empleo"]
```

## 4. Qué no puede hacer

- Salir de la carpeta del proyecto, tampoco por un enlace o con un nombre raro.
- Escribir donde algo se ejecuta solo más tarde, como los ganchos de git o las tareas del editor.
- Subir nada a Internet: `git push`, publicar paquetes o desplegar una web lo haces tú.
- Tocar la carpeta de JARVIS nunca, ni la de FrankyCoach mientras entrena. En los demás proyectos trabaja también de noche:
  no usa la gráfica ni el modelo local, y va con prioridad baja.
- Cerrar programas tuyos. Solo puede cerrar el servidor que ha lanzado él: una orden como `taskkill` ni te la pregunta, porque no
  podrías saber qué programa es ese número, y «node.exe» es también FreeLLMAPI.
- Hacer dos encargos a la vez.

**Una orden que apruebas se ejecuta con tus permisos**, y puede ejecutar código que acaba de escribir el modelo. Las reglas de
arriba revisan el texto de la orden, no lo que hará por dentro el programa que lanza. Si no entiendes una orden, di que no: lo
intenta de otra forma o lo deja dicho al final.

«Deshacer» necesita git. A las carpetas que no lo tienen, JARVIS les pone un `.git` oculto; tus commits y tus ramas no se tocan.
No deshace lo que hagan las órdenes fuera del proyecto, ni lo que git ignora (`node_modules`, por ejemplo).

## 5. Ajustes

En `[programar]` de `config\jarvis.toml`. Después, cierra JARVIS del todo y ábrelo.

| Ajuste | Para qué |
|---|---|
| `activo` | `false` lo quita |
| `carpeta` | Dónde están los proyectos. Trabaja en las carpetas que hay justo dentro |
| `excluidos` | Carpetas en las que no debe programar |
| `modelos` | Quién lo hace, por orden |
| `max_minutos`, `max_peticiones` | Tope de cada encargo, sin contar lo que tardes en contestar |
| `max_dia` | Peticiones de todo el día |

Necesita [FreeLLMAPI](freellmapi.md) abierto y con su clave guardada.

## 6. Cómo está hecho

Todo en `jarvis_ext\src\jarvis_ext\programar`:

| Módulo | Qué hace |
|---|---|
| `encargos.py` | El taller: planear, aprobar, trabajar, parar, seguir y deshacer |
| `motor.py` | Arranca OpenCode y habla con su API |
| `reglas.py` | Decide cada operación mirando el archivo de verdad |
| `salida.py` | Tapa las contraseñas antes de que salgan |
| `modelos.py` | Reparte las peticiones entre los modelos y lleva la cuenta |
| `vista.py` | Sirve la web del proyecto y la prueba con un Edge invisible |
| `servidor.py` | De quién es cada puerto, y volver a poner en marcha una aplicación con servidor propio |
| `trabajo.py` | Cierra los programas que haya lanzado al acabar o al cerrar JARVIS |
| `rutas.py` | Lo que usan la página y OpenCode |

- OpenCode escucha solo en este ordenador, en un puerto distinto cada vez y con una contraseña de usar y tirar. No conoce la clave
  de FreeLLMAPI: le pide los modelos a JARVIS, que pone la clave, tapa lo que no debe salir y lleva la cuenta.
- Pregunta antes de cada operación y contesta JARVIS, porque sus propias reglas comparan nombres escritos y en Windows un archivo
  tiene varios. No carga las instrucciones que traiga el proyecto (`opencode.json`, `AGENTS.md`), ni se actualiza, ni descarga nada.
- El navegador de las pruebas solo abre archivos del proyecto o un servidor que haya puesto en marcha ese encargo, y no llega a
  nada más: ni a Internet ni a los demás programas de este ordenador. Si ese servidor se ve desde toda la red de casa, se le dice al
  modelo que lo corrija.
- Los programas que lanza no ven tus variables de entorno, donde podría haber claves.
- Los datos están en `.openjarvis\programar` y `.openjarvis\programar.db`. No van en la copia de seguridad.

**Cambiar la versión de OpenCode:** `VERSION` en `motor.py`, y `$OPENCODE` y `$OPENCODE_SHA` en `scripts\instalar.ps1`. Después, los
tests `test_programar_*`, que usan el OpenCode de verdad con un modelo de mentira y no gastan cupo.
