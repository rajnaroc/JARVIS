"""Estado del equipo: CPU, RAM, GPU, discos, procesos, servicios y conexión. Solo consulta."""

from __future__ import annotations

import socket
import time
from typing import Any

import psutil

from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta, entero, gb


def leer_gpu() -> list[dict[str, Any]]:
    """Datos de las GPU de NVIDIA; lista vacía si no hay o no responde el controlador."""
    import pynvml

    try:
        pynvml.nvmlInit()
    except pynvml.NVMLError:
        return []
    try:
        gpus = []
        for i in range(pynvml.nvmlDeviceGetCount()):
            h = pynvml.nvmlDeviceGetHandleByIndex(i)
            mem = pynvml.nvmlDeviceGetMemoryInfo(h)
            gpus.append({
                "nombre": pynvml.nvmlDeviceGetName(h),
                "uso": pynvml.nvmlDeviceGetUtilizationRates(h).gpu,
                "vram_usada": mem.used,
                "vram_total": mem.total,
                "temperatura": pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU),
            })
        return gpus
    except pynvml.NVMLError:
        return []
    finally:
        pynvml.nvmlShutdown()


class EstadoSistema(Herramienta):
    tool_id = "estado_sistema"
    descripcion = "Consulta el estado real del ordenador ahora: CPU, RAM, GPU, VRAM, temperatura, discos y tiempo encendido."

    def hacer(self) -> str:
        ram = psutil.virtual_memory()
        lineas = [
            f"CPU: {psutil.cpu_percent(interval=0.5):.0f} % "
            f"({psutil.cpu_count(logical=False)} núcleos, {psutil.cpu_count()} hilos)",
            f"RAM: {gb(ram.used)} usados de {gb(ram.total)} ({ram.percent:.0f} %), {gb(ram.available)} disponibles",
        ]
        gpus = leer_gpu()
        for g in gpus:
            lineas.append(
                f"VRAM (memoria de la GPU): {gb(g['vram_usada'])} ocupados de {gb(g['vram_total'])}")
            lineas.append(
                f"GPU {g['nombre']}: procesador gráfico al {g['uso']} % de carga, {g['temperatura']} °C")
        if not gpus:
            lineas.append("GPU: sin datos (no hay NVIDIA o no responde el controlador)")
        for d in psutil.disk_partitions(all=False):
            try:
                u = psutil.disk_usage(d.mountpoint)
            except OSError:
                continue  # lector vacío o unidad bloqueada
            lineas.append(f"Disco {d.device}: {gb(u.free)} libres de {gb(u.total)} ({u.percent:.0f} % usado)")
        lineas.append(f"Encendido desde hace {(time.time() - psutil.boot_time()) / 3600:.1f} h")
        return "\n".join(lineas)


class ListarProcesos(Herramienta):
    tool_id = "listar_procesos"
    descripcion = "Lista los procesos en ejecución agrupados por programa, ordenados por memoria o CPU."
    parametros = {
        "orden": {"type": "string", "enum": ["memoria", "cpu"], "description": "Criterio (por defecto, memoria)."},
        "filtro": {"type": "string", "description": "Solo programas cuyo nombre contenga este texto."},
        "maximo": {"type": "integer", "description": "Cuántos programas mostrar (15 por defecto, máximo 50)."},
    }

    def hacer(self, orden: str = "memoria", filtro: str = "", maximo: Any = 15) -> str:
        procesos = [p for p in psutil.process_iter(["name", "memory_info"]) if p.pid != 0]
        if orden == "cpu":
            for p in procesos:
                _cpu(p)  # la primera lectura siempre da 0: fija el punto de partida
            time.sleep(0.5)
        grupos: dict[str, list[float]] = {}
        for p in procesos:
            nombre = p.info["name"] or "?"
            if filtro and filtro.casefold() not in nombre.casefold():
                continue
            g = grupos.setdefault(nombre, [0, 0.0, 0.0])
            g[0] += 1
            g[1] += p.info["memory_info"].rss if p.info["memory_info"] else 0
            g[2] += _cpu(p) / (psutil.cpu_count() or 1) if orden == "cpu" else 0.0
        if not grupos:
            return f"No hay procesos en ejecución que contengan «{filtro}»."
        n = entero(maximo, 15, 1, 50)
        filas = sorted(grupos.items(), key=lambda x: x[1][2 if orden == "cpu" else 1], reverse=True)[:n]
        return "\n".join(
            f"{nombre}: {int(g[0])} proceso(s), {g[1] / 1024**2:.0f} MB" + (f", {g[2]:.1f} % CPU" if orden == "cpu" else "")
            for nombre, g in filas)


def _cpu(p: psutil.Process) -> float:
    try:
        return p.cpu_percent()
    except psutil.Error:
        return 0.0


class ListarServicios(Herramienta):
    tool_id = "listar_servicios"
    descripcion = "Consulta los servicios de Windows y si están en marcha. No los cambia."
    parametros = {
        "filtro": {"type": "string", "description": "Texto que debe contener el nombre del servicio."},
    }
    obligatorios = ("filtro",)

    def hacer(self, filtro: str) -> str:
        if not hasattr(psutil, "win_service_iter"):
            raise ErrorHerramienta("Solo disponible en Windows.")
        f, filas = filtro.casefold(), []
        for s in psutil.win_service_iter():
            try:
                if f in s.name().casefold() or f in s.display_name().casefold():
                    filas.append(f"{s.name()} ({s.display_name()}): {s.status()}, inicio {s.start_type()}")
            except (psutil.Error, OSError):
                continue  # servicio que se borra mientras se lista o sin permiso
        return "\n".join(filas[:40]) or f"Ningún servicio contiene «{filtro}»."


class ComprobarConexion(Herramienta):
    tool_id = "comprobar_conexion"
    descripcion = "Comprueba si el ordenador tiene red, DNS y salida a Internet."

    def hacer(self) -> str:
        activas = [n for n, s in psutil.net_if_stats().items() if s.isup and "loopback" not in n.casefold()]
        lineas = [f"Interfaces activas: {', '.join(activas) or 'ninguna'}"]
        try:
            socket.getaddrinfo("www.microsoft.com", 443)
            lineas.append("DNS: funciona")
        except OSError as exc:
            lineas.append(f"DNS: falla ({exc})")
        t = time.perf_counter()
        try:
            with socket.create_connection(("1.1.1.1", 443), timeout=5):
                lineas.append(f"Internet: hay salida ({(time.perf_counter() - t) * 1000:.0f} ms)")
        except OSError as exc:
            lineas.append(f"Internet: sin salida ({exc})")
        return "\n".join(lineas)


HERRAMIENTAS = (EstadoSistema, ListarProcesos, ListarServicios, ComprobarConexion)
