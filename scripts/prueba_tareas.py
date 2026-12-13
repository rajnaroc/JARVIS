"""Prueba de la fase 7 contra el servidor en marcha y con el modelo de verdad.

Pide una tarea por el chat, la aprueba, espera a que se haga sola, para otra a mitad de una respuesta y borra
lo que ha creado. Uso: OpenJarvis/.venv/Scripts/python.exe scripts/prueba_tareas.py
"""

from __future__ import annotations

import threading
import time

import httpx

c = httpx.Client(base_url="http://127.0.0.1:8000", timeout=300)
creados: list[str] = []
fallos = 0


def ver(nombre: str, bien: bool, detalle: object = "") -> None:
    global fallos
    fallos += not bien
    print(f"{'OK  ' if bien else 'MAL '} {nombre}  {str(detalle)[:300]}", flush=True)


def agentes() -> list[dict]:
    return c.get("/v1/managed-agents").json()["agents"]


def tareas() -> dict:
    return c.get("/v1/jarvis/tareas").json()


def pedir(texto: str, aprobar: bool = True) -> tuple[str, int]:
    """Habla por el chat y contesta a las peticiones de permiso que salgan."""
    salida: dict = {}

    def chat() -> None:
        salida["r"] = c.post("/v1/chat/completions", json={
            "model": "qwen3.5:9b", "messages": [{"role": "user", "content": texto}]}).json()

    h = threading.Thread(target=chat)
    h.start()
    vistas = 0
    while h.is_alive():
        for a in c.get("/v1/approvals/pending").json().get("actions", []):
            vistas += 1
            print("     permiso:", a["description"][:250].replace("\n", " | "))
            c.post(f"/v1/approvals/{a['id']}/{'approve' if aprobar else 'deny'}")
        time.sleep(0.5)
    return salida["r"]["choices"][0]["message"]["content"], vistas


def esperar(condicion, segundos: float) -> bool:
    limite = time.time() + segundos
    while time.time() < limite:
        if condicion():
            return True
        time.sleep(0.5)
    return False


antes = {a["id"] for a in agentes()}
try:
    ver("el planificador está activo", tareas()["activo"])
    texto, permisos = pedir("Dentro de 1 minuto mira cuánta memoria RAM libre tiene el ordenador y avísame.")
    nuevos = [a for a in agentes() if a["id"] not in antes]
    creados += [a["id"] for a in nuevos]
    ver("programar por el chat pide permiso y crea una", permisos == 1 and len(nuevos) == 1, texto)
    if nuevos:
        id_ = nuevos[0]["id"]
        print("     horario:", {k: v for k, v in nuevos[0]["config"].items() if k.startswith(("sche", "instr"))})

        def hechas() -> list[dict]:
            return [e for e in tareas()["ejecuciones"] if e["agente"] == id_ and e["fin"]]

        esperar(hechas, 180)
        e = next(iter(hechas()), {})
        ver("se hace sola y bien", e.get("estado") == "bien" and e.get("programada"), e.get("detalle"))

    texto, permisos = pedir("¿Qué tareas tienes programadas?")
    ver("las lista sin pedir permiso", permisos == 0, texto)

    a = c.post("/v1/managed-agents", json={"name": "prueba-larga", "agent_type": "orchestrator", "config": {
        "instruction": "Escribe un cuento larguísimo, de al menos 3000 palabras.", "max_tokens": 6000}}).json()
    creados.append(a["id"])
    c.post(f"/v1/managed-agents/{a['id']}/run")
    time.sleep(8)
    inicio = time.time()
    r = c.post(f"/v1/jarvis/tareas/{a['id']}/cancelar")
    parada = esperar(lambda: next(x for x in agentes() if x["id"] == a["id"])["status"] == "idle", 20)
    e = next(x for x in tareas()["ejecuciones"] if x["agente"] == a["id"])
    ver("cancelar a mitad de una respuesta", r.status_code == 200 and parada and e["estado"] == "cancelada",
        f"{time.time() - inicio:.1f} s, duró {e['fin'] - e['inicio']:.1f} s")
    inicio = time.time()
    texto, _ = pedir("Di hola.")
    ver("el chat sigue bien justo después (gráfica libre)", time.time() - inicio < 15, f"{time.time() - inicio:.1f} s: {texto}")

    malo = c.post("/v1/managed-agents", json={"name": "prueba-bucle", "agent_type": "orchestrator", "config": {
        "instruction": "x", "schedule_type": "interval", "schedule_value": 1}}).json()
    creados.append(malo["id"])
    time.sleep(8)
    m = next(x for x in agentes() if x["id"] == malo["id"])
    ver("no acepta repetirse cada segundo", m["status"] == "needs_attention" and not m["total_runs"], m["summary_memory"])
finally:
    for id_ in creados:
        c.delete(f"/v1/managed-agents/{id_}")
print("fallos:", fallos)
raise SystemExit(bool(fallos))
