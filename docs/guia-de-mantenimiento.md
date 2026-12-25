# Guía de mantenimiento

Las órdenes se escriben en PowerShell, en la carpeta de JARVIS. `jarvisx` es
`.\OpenJarvis\.venv\Scripts\jarvisx.exe`.

## Órdenes

| Orden | Qué hace |
|---|---|
| `jarvisx app` | Abre la ventana (lo mismo que el icono) |
| `jarvisx bandeja [--sin-ventana]` | Icono junto al reloj, con los atajos Ctrl+Alt+J (abrir JARVIS) y Ctrl+Alt+K (con el texto seleccionado) |
| `jarvisx inicio activar` / `desactivar` / `parar` | Arrancar con Windows, sin ventana. Dejarlo. Parar el servidor |
| `jarvisx copia` | Copia de seguridad ahora |
| `jarvisx copia listar` / `restaurar [ARCHIVO.zip]` | Ver las copias. Volver a una (la última si no dices cuál) |
| `jarvisx pausa` | Si está en pausa y por qué |
| `jarvisx pendientes`, `aprobar ID`, `denegar ID` | Contestar peticiones sin la web |
| `jarvisx auditoria [N]` | Últimas decisiones, y si alguien ha tocado el registro |
| `jarvisx google`, `conectar`, `quitar` | Correo y calendario de Google, solo lectura ([guía](google.md)) |
| `jarvisx movil` | Acceso desde el móvil |

## Copias de seguridad

Se hace una al día, al abrir JARVIS o con él en marcha, en `D:\Copias\JARVIS`. Se guardan las 14 últimas. Cada una se comprueba
antes de darla por buena.

- **Dentro:** memoria, tareas, recordatorios, registro, identidad, configuración, lo leído en «Conexiones», la voz elegida,
  conversaciones de la ventana y el código con su historial.
- **Fuera:** modelo y voces (se descargan), móviles vinculados y sus avisos (hay que vincularlos otra vez), fotos y capturas del
  chat, las conversaciones hechas desde el móvil, que están en el móvil, y los encargos de «Programar» con sus copias para
  deshacer. Tampoco van los proyectos ni los documentos que hacen los agentes (`Documentos\JARVIS`): guárdalos tú. Las claves de
  Google, GitHub, Notion y los modelos de Internet están en Windows y hay que volver a ponerlas.
- No van cifradas: quien abra ese disco puede leerlas.

Restaurar pide que JARVIS esté cerrado y guarda antes lo que hay, en un archivo `antes-de-restaurar-…zip`. Esos no se
borran solos.

## Instalar en un ordenador nuevo

1. Saca `jarvis.bundle` del zip de la última copia y clónalo:

   ```powershell
   git clone jarvis.bundle JARVIS
   ```

2. Entra en la carpeta y ejecuta el instalador. Si falta algún programa, dice cuál y con qué orden se instala.

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\instalar.ps1
   ```

   Descarga también OpenCode (131 MB), que es quien escribe el código en «Programar». Con `-SinProgramar`, no.

3. En `config\jarvis.toml`, cambia las carpetas por las de ese ordenador. Sin FrankyCoach, pon `activa = false` en `[pausa]`.
4. Recupera los datos:

   ```powershell
   .\OpenJarvis\.venv\Scripts\jarvisx.exe copia restaurar C:\ruta\jarvis-AAAAMMDD-HHMMSS.zip
   ```

Hacen falta Windows 10 u 11, unos 20 GB libres y una gráfica de 8 GB para el modelo de 9B.

## Cambiar algo

- **Permisos, carpetas, pausa, voz, atajos, imágenes, copias, programar, agentes:** `config\jarvis.toml`. Reinicia JARVIS («Cerrar JARVIS del
  todo» en el menú del icono, y ábrelo otra vez).
- **Modelo o servidor:** `config\config.toml`, y después `jarvisx instalar`.
- **Web:** en `OpenJarvis\frontend`, y después `scripts\compilar_web.ps1`. Guarda el cambio
  [en el parche](#rehacer-el-parche-de-la-web).
- **Actualizar OpenJarvis:** no es automático. Los parches son para el commit `5d8352a`; con otro hay que rehacerlos y
  repetir todas las pruebas.

Tras cualquier cambio en el código:

```powershell
cd jarvis_ext; ..\OpenJarvis\.venv\Scripts\python.exe -m pytest -q
```

`scripts\revisar_dependencias.py` busca fallos de seguridad conocidos en los paquetes. Pásalo de vez en cuando.

### Rehacer el parche de la web

`OpenJarvis` no se guarda en el git de JARVIS: si no se rehace el parche, los cambios de la web se pierden al reinstalar. Las
órdenes usan un índice de git aparte, para incluir los archivos nuevos sin tocar el de verdad. Los avisos sobre «LF» y «CRLF» son
normales.

```powershell
cd OpenJarvis
$env:GIT_INDEX_FILE = "$env:TEMP\jarvis-indice"
git read-tree HEAD
git add -A frontend
git update-index --cacheinfo "100644,$(git rev-parse HEAD:frontend/tsconfig.tsbuildinfo),frontend/tsconfig.tsbuildinfo"
git diff --cached --binary --output=..\parches\0002-web-jarvis.patch HEAD -- frontend
Remove-Item Env:GIT_INDEX_FILE, "$env:TEMP\jarvis-indice"
cd ..
```

## Si algo falla

| Síntoma | Qué mirar |
|---|---|
| «El servidor de JARVIS no ha arrancado» | `C:\Users\<tú>\.openjarvis\servidor.log` |
| «El puerto 8000 lo está usando otro programa» | Cierra ese programa. Si es un `jarvis serve`, ese no aplica los permisos |
| No contesta, dice que está en pausa | `jarvisx pausa`. Si existe `PAUSA.txt` en la carpeta de JARVIS, bórralo |
| No contesta y no está en pausa | Que Ollama esté abierto, y que `ollama list` muestre `qwen3.5:9b` |
| El móvil no entra | Tailscale encendido en los dos, JARVIS en marcha y `jarvisx movil` |
| Una tarea programada no se ha hecho | Su historial, en la web. Tras 3 fallos seguidos deja de lanzarse sola |
| Un recordatorio no ha salido | Que JARVIS estuviera en marcha: sale al abrirlo. Si no se ve, mira «No molestar» en Windows |
| «Jarvis» no responde con la ventana cerrada | Pasa el ratón por el icono: tiene que decir que escucha. Si hay otra ventana de JARVIS escuchando, contesta esa |
| El móvil no recibe los avisos | La dirección tiene que empezar por `https`. En Ajustes, en ese móvil, «Probar» |
| Ctrl+Alt+K dice que no ve ningún texto | Ese programa no deja copiar, o se ejecuta como administrador |
| Ctrl+Alt+J no hace nada | Que el icono esté junto al reloj. Si otro programa usa el atajo, cámbialo en `[bandeja]`. Lo que pasa queda en `bandeja.log` |
| Dice que el permiso de Google ha caducado | Vuelve a conectarlo en «Conexiones». Si pasa cada 7 días, la aplicación sigue «En pruebas»: [guía](google.md), paso 4 |
| Una conexión dice «No se pone al día» | El motivo está debajo de su nombre. Si es la clave, ábrela y pon otra ahí mismo |
| No encuentra algo que está en tus documentos | Que su carpeta esté en «Conexiones» y que no sea un PDF escaneado. Los límites: [conexiones.md](conexiones.md) §2 |
| «Programar» dice que falta OpenCode | Repite `scripts\instalar.ps1` |
| «Programar» dice que FreeLLMAPI no está abierto o que falta su clave | [freellmapi.md](freellmapi.md) §1 |
| «Programar» se queda sin cupo gratis | Espera a la hora que dice y pulsa «Seguir». Los topes: [programar.md](programar.md) §2 |
| Un agente dice que FreeLLMAPI no está abierto o que falta su clave | [freellmapi.md](freellmapi.md) §1. O cámbialo al modelo de tu PC |
| Un agente se queda sin cupo gratis | Dice a qué hora vuelve. Los topes: [agentes.md](agentes.md) §2 |
| Un agente no puede leer una web | Hay webs que no dejan entrar a programas. No se intenta saltar |
| Un agente no guarda porque el archivo está abierto | Ciérralo en Excel o Word y pulsa «Trabajar ahora» |
| No hay copias nuevas | Que exista el disco D:. El motivo queda en `servidor.log` |

## Quitar JARVIS

`jarvisx inicio desactivar`, `jarvisx movil desactivar`, y borra la carpeta de JARVIS, `C:\Users\<tú>\.openjarvis` y el
icono. El modelo se quita con `ollama rm qwen3.5:9b`.
