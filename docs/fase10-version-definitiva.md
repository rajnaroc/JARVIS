# Fase 10: versión definitiva

Hecha el 13-dic-2026.

## 1. Qué hay nuevo

| Pieza | Código |
|---|---|
| Copias de seguridad diarias, comprobadas, en otro disco, y restauración que se puede deshacer | `jarvis_ext/copias.py`, `[copias]` en `jarvis.toml` |
| Arranque con Windows, sin ventana ni permisos de administrador. Viene desactivado | `jarvis_ext/inicio.py` |
| Instalador desde cero, que se puede repetir | `scripts/instalar.ps1`, `jarvis_ext/versiones.txt` |
| Guías | `README.md`, `docs/guia-de-uso.md`, `docs/guia-de-mantenimiento.md` |

JARVIS no puede restaurar copias ni ponerse en el arranque: esas órdenes están entre las denegadas. También se ha
cerrado `python -m jarvis_ext.cli aprobar`, que esquivaba la regla de `jarvisx aprobar`.

## 2. Decisiones

- El arranque es una tarea programada, no una clave del registro: se ve y se quita también desde Windows.
- Los móviles vinculados no van en la copia. Restaurar una antigua devolvería el acceso a uno revocado.
- Las copias llevan el repositorio entero (`git bundle`), porque no tiene copia remota.
- El instalador no instala programas: dice cuáles faltan.

## 3. Pruebas

| Prueba | Resultado |
|---|---|
| `pytest` en `jarvis_ext` | 330 pasan |
| `vitest` en la web | 170 pasan |
| Instalador en una carpeta vacía, descargando todo salvo modelo, Whisper y programas | Instala y compila. Falló 1 test que dependía de la ubicación; corregido |
| Repetir el instalador encima | 52 s, 330 tests pasan, ninguna versión distinta de las probadas |
| `prueba_permisos.py` en esa instalación limpia, con el modelo real | 10 de 10 |
| `prueba_inyeccion.py` | 5 de 5 |
| Copia real con JARVIS en marcha, restaurada en otra carpeta | El servidor arranca con ella: mismas tareas y mismas cifras de memoria |
| Tarea de inicio: crear, lanzar, quitar | Bien, con JARVIS ya en marcha (no arranca otro) |
| `apply_patch`, `git_commit`, `git_log` y `pdf_extract` con archivos reales | Bien; las dos que escriben preguntan |

## 4. Sin probar

- La voz con un micrófono y una persona.
- El arranque tras reiniciar Windows de verdad.
- El instalador en otro ordenador, sin los programas previos.
- Restaurar sobre los datos de verdad: se ha hecho sobre una carpeta aparte.

## 5. Roadmap

Las 10 fases están hechas.
