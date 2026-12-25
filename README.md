# JARVIS

Asistente personal que funciona entero en este ordenador: chat, voz, fotos y pantalla, archivos, aplicaciones, terminal,
búsquedas, recordatorios, tareas programadas, música y acceso desde el móvil. Está hecho sobre [OpenJarvis](https://github.com/open-jarvis/OpenJarvis),
con permisos propios: todo lo que cambia algo te pide un sí. También hace webs y programas, y tiene agentes que trabajan solos, con
modelos gratis de Internet o con el de este ordenador.

| Quiero… | Está en |
|---|---|
| Usarlo | [docs/guia-de-uso.md](docs/guia-de-uso.md) |
| Que haga una web o un programa, o cambie uno tuyo | [docs/programar.md](docs/programar.md) |
| Que trabaje solo: buscar, comparar, hacer documentos, ordenar archivos | [docs/agentes.md](docs/agentes.md) |
| Que mire una foto o tu pantalla | [docs/imagenes.md](docs/imagenes.md) |
| Instalarlo, actualizarlo, copias de seguridad, arreglarlo si falla | [docs/guia-de-mantenimiento.md](docs/guia-de-mantenimiento.md) |
| Saber qué protege y qué no | [docs/fase9-seguridad.md](docs/fase9-seguridad.md) |
| Que mire el tiempo, las noticias, tus documentos, WhatsApp, GitHub o Notion | [docs/conexiones.md](docs/conexiones.md) |
| Que lea tu correo y tu calendario de Google | [docs/google.md](docs/google.md) |
| Usar Gemini en el chat y qué se envía a Google | [docs/nube.md](docs/nube.md) |
| Usar modelos gratis de varias empresas con FreeLLMAPI | [docs/freellmapi.md](docs/freellmapi.md) |
| Entender el núcleo, el reloj y los colores | [docs/aspecto.md](docs/aspecto.md) |
| Ver cómo se hizo cada parte | `docs/fase1-…` a `docs/fase10-…` |

## Carpetas

| Carpeta | Qué hay |
|---|---|
| `jarvis_ext/` | El código propio y sus tests |
| `config/` | `jarvis.toml` (permisos, pausa, voz, copias, agentes) y `config.toml` (OpenJarvis) |
| `parches/` | Cambios en OpenJarvis: agentes y web |
| `scripts/` | Instalador, compilar la web y pruebas con el modelo de verdad |
| `OpenJarvis/`, `.uv/` | Se descargan al instalar; no están en git |

Los datos (memoria, tareas, registro, conversaciones) están en `C:\Users\<tú>\.openjarvis`.

Arranca siempre con el icono o con `jarvisx`. La orden `jarvis` es la de OpenJarvis y **no aplica los permisos**.
