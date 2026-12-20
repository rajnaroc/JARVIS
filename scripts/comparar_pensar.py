"""Compara respuestas por voz pensando y sin pensar: aciertos y segundos. Habla con Ollama directamente.

    python scripts/comparar_pensar.py [modelo ...]      # p. ej. qwen3.5:9b, nube:gpt-oss-120b o jarvis:qwen3.5:9b

Los «nube:» van por FreeLLMAPI (tiene que estar abierto): las preguntas salen del PC. Los «jarvis:» van por el
servidor de JARVIS como el chat escrito (JARVIS_PUERTO, 8000 si no se dice), con su agente y sus herramientas;
«jarvis+:» igual, pero con el botón «Pensar» pulsado.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request

SISTEMA = ("Eres JARVIS, el asistente personal del usuario. Responde en español. El usuario te habla por voz y tu "
           "respuesta se leerá en alto: contesta en una o dos frases cortas, sin listas, tablas, código ni formato.")
PREGUNTAS = [  # (pregunta, lo que debe decir una respuesta correcta[, lo que no puede decir])
    ("Tengo tres hermanas y cada una tiene dos hermanos. ¿Cuántos chicos hay en la familia contándome a mí?", r"\b(dos|2)\b", r"cuatro|tres chicos|\b[34]\b"),
    ("Un bate y una pelota cuestan un euro diez. El bate cuesta un euro más que la pelota. ¿Cuánto cuesta la pelota?", r"cinco c|5 c|0[,.]05"),
    ("Si hoy es jueves, ¿qué día de la semana será dentro de cien días?", r"s[aá]bado"),
    ("¿Cuántas erres tiene la palabra ferrocarril?", r"\b(cuatro|4)\b"),
    ("Salgo a las nueve menos cuarto y el viaje dura dos horas y cincuenta minutos. ¿A qué hora llego?", r"11[:.]35|once y treinta y cinco|doce menos veinticinco"),
    ("¿Qué número es mayor, nueve coma once o nueve coma nueve?", r"9[,.]9\b|nueve coma nueve", r"(once|11) es (el )?(número )?mayor"),
    ("Tengo diecisiete ovejas y se mueren todas menos nueve. ¿Cuántas me quedan?", r"\b(nueve|9)\b"),
    ("Cinco máquinas hacen cinco piezas en cinco minutos. ¿Cuánto tardan cien máquinas en hacer cien piezas?", r"\b(cinco|5) minutos"),
    ("Si un tren sale a las diez y va a ochenta kilómetros por hora, ¿cuántos kilómetros ha hecho a las doce y media?", r"\b200\b|doscientos"),
    ("¿Cuánto es el quince por ciento de doscientos cuarenta?", r"\b36\b|treinta y seis"),
]


def nube(modelo: str, texto: str) -> tuple[str, float, int]:
    from jarvis_ext.freellmapi import API, CREDENCIAL, leer_clave

    cuerpo = {"model": modelo, "temperature": 0.2, "max_tokens": 3000,
              "messages": [{"role": "system", "content": SISTEMA}, {"role": "user", "content": texto}]}
    t = time.perf_counter()
    with urllib.request.urlopen(urllib.request.Request(f"{API}/chat/completions", json.dumps(cuerpo).encode(), {
            "Content-Type": "application/json", "Authorization": f"Bearer {leer_clave(CREDENCIAL)}"}), timeout=120) as r:
        d = json.load(r)
    return ((d["choices"][0]["message"].get("content") or "").strip(), time.perf_counter() - t,
            (d.get("usage") or {}).get("completion_tokens", 0))


def jarvis(modelo: str, texto: str, pensar: bool) -> tuple[str, float, int]:
    import os

    base = f"http://127.0.0.1:{os.environ.get('JARVIS_PUERTO', '8000')}"
    cuerpo = {"model": modelo, "stream": False, "messages": [{"role": "user", "content": texto}]}
    t = time.perf_counter()
    if not pensar:
        with urllib.request.urlopen(urllib.request.Request(f"{base}/v1/chat/completions", json.dumps(cuerpo).encode(),
                                                           {"Content-Type": "application/json"}), timeout=300) as r:
            d = json.load(r)
        return ((d["choices"][0]["message"].get("content") or "").strip(), time.perf_counter() - t,
                (d.get("usage") or {}).get("completion_tokens", 0))
    partes = []  # /v1/jarvis/pensar siempre contesta a trozos, como la nube
    with urllib.request.urlopen(urllib.request.Request(f"{base}/v1/jarvis/pensar", json.dumps(cuerpo).encode(),
                                                       {"Content-Type": "application/json"}), timeout=600) as r:
        for linea in r:
            linea = linea.decode().strip()
            if linea.startswith("data: {"):
                for e in json.loads(linea[6:])["choices"]:
                    partes.append((e.get("delta") or {}).get("content") or "")
    return "".join(partes).strip(), time.perf_counter() - t, 0


def preguntar(modelo: str, texto: str, pensar: bool) -> tuple[str, float, int]:
    if modelo.startswith("nube:"):
        return nube(modelo[5:], texto)
    if modelo.startswith(("jarvis:", "jarvis+:")):
        return jarvis(modelo.split(":", 1)[1], texto, modelo.startswith("jarvis+:"))
    cuerpo = {"model": modelo, "stream": False, "think": pensar, "keep_alive": "10m",
              "options": {"temperature": 0.2, "num_predict": 3000},
              "messages": [{"role": "system", "content": SISTEMA}, {"role": "user", "content": texto}]}
    t = time.perf_counter()
    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(cuerpo).encode(),
                                                       {"Content-Type": "application/json"}), timeout=300) as r:
        d = json.load(r)
    return d["message"]["content"].strip(), time.perf_counter() - t, d.get("eval_count", 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for modelo in sys.argv[1:] or ["qwen3.5:9b"]:
        local = not modelo.startswith(("nube:", "jarvis:", "jarvis+:"))
        if local:
            preguntar(modelo, "Hola", False)  # carga el modelo
        for pensar in (False, True) if local else (False,):
            bien, tiempos = 0, []
            for q, patron, *malo in PREGUNTAS:
                try:
                    texto, s, n = preguntar(modelo, q, pensar)
                except Exception as e:  # noqa: BLE001 - un fallo de la nube cuenta como fallo
                    texto, s, n = f"ERROR {e}", 0.0, 0
                baja = texto.lower()
                ok = bool(re.search(patron, baja)) and not (malo and re.search(malo[0], baja))
                bien += ok
                tiempos.append(s)
                print(f"  {'OK ' if ok else 'MAL'} {s:5.1f} s {n:5} tókenes  {texto[:110]!r}", flush=True)
            print(f"{modelo}{' pensando' if pensar else ''}: {bien} de {len(PREGUNTAS)}, "
                  f"media {sum(tiempos) / len(tiempos):.1f} s, peor {max(tiempos):.1f} s", flush=True)
