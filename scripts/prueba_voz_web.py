"""Prueba real de la conversación en la ventana, sin micrófono: Edge (invisible y sin sonido) abre la web y Piper hace
de usuario. Necesita el servidor en marcha (`jarvisx serve`); JARVIS_PUERTO si no es el 8000. Con
JARVIS_MODELO="FreeLLMAPI (automático)" contesta ese modelo de la nube: las frases de la prueba salen del PC.

    python scripts/prueba_voz_web.py

Usa un perfil de navegador temporal: no toca tus conversaciones.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from typing import Any

import websockets

from jarvis_ext.app import buscar_edge

WEB = f"http://localhost:{os.environ.get('JARVIS_PUERTO', '8000')}"
CDP = 9334

# El micrófono de la página es un destino de audio en el que se reproducen las frases.
PREPARAR = """
window.__ctx = null;
navigator.mediaDevices.getUserMedia = async () => {
  __ctx = new AudioContext(); window.__mic = __ctx.createMediaStreamDestination();
  const ruido = __ctx.createOscillator(), g = __ctx.createGain(); g.gain.value = 0.0005; ruido.connect(g).connect(__mic); ruido.start();
  return __mic.stream;
};
window.__decir = async (texto) => {
  const r = await fetch('/v1/speech/synthesize', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text: texto, voice_id: 'natural'})});
  const n = __ctx.createBufferSource(); n.buffer = await __ctx.decodeAudioData(await r.arrayBuffer());
  n.connect(__mic); n.start(); await new Promise((r) => { n.onended = r; });
};
window.__boton = () => [...document.querySelectorAll('button[aria-pressed]')].find((b) => b.querySelector('.lucide-audio-lines'));
window.__ver = () => ({
  fase: __boton()?.textContent, modo: document.querySelector('canvas')?.dataset.modo,
  mensajes: Object.values(JSON.parse(localStorage.getItem('openjarvis-conversations') || '{}').conversations || {})
    .flatMap((c) => c.messages.map((m) => m.role[0] + ': ' + m.content)),
});
"""


class Pagina:
    def __init__(self, ws: Any) -> None:
        self._ws, self._n = ws, 0

    async def orden(self, metodo: str, **params: Any) -> dict[str, Any]:
        self._n += 1
        await self._ws.send(json.dumps({"id": self._n, "method": metodo, "params": params}))
        while (m := json.loads(await self._ws.recv())).get("id") != self._n:
            pass
        return m.get("result", {})

    async def js(self, codigo: str) -> Any:
        r = await self.orden("Runtime.evaluate", expression=codigo, awaitPromise=True, returnByValue=True, userGesture=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", "error en la página"))
        return r.get("result", {}).get("value")

    async def esperar(self, condicion: str, s: float) -> float | None:
        t0 = time.monotonic()
        while time.monotonic() - t0 < s:
            if await self.js(f"(() => {{ const v = __ver(); return !!({condicion}); }})()"):
                return time.monotonic() - t0
            await asyncio.sleep(0.05)
        return None


async def probar(p: Pagina) -> int:
    bien: list[bool] = []

    def resultado(nombre: str, ok: bool, detalle: str = "") -> None:
        bien.append(ok)
        print(f"{'OK ' if ok else 'MAL'}  {nombre}  {detalle}", flush=True)

    await p.orden("Page.enable")
    await p.orden("Page.addScriptToEvaluateOnNewDocument", source=PREPARAR)
    await p.orden("Page.navigate", url=WEB)
    await asyncio.sleep(3)
    for _ in range(40):
        if await p.js("!!window.__boton && !!__boton()"):
            break
        await asyncio.sleep(0.5)
    if modelo := os.environ.get("JARVIS_MODELO"):
        await p.js("""(async () => {
          const boton = (f) => [...document.querySelectorAll('button')].find(f), esperar = () => new Promise((r) => setTimeout(r, 1500));
          boton((b) => b.textContent.includes('Ctrl+K')).click(); await esperar();
          boton((b) => b.textContent.startsWith('En la nube')).click(); await esperar();
          boton((b) => b.ariaLabel === 'Usar ' + MODELO).click(); await esperar();
        })()""".replace("MODELO", json.dumps(modelo)))
    await p.js("__boton().click()")
    resultado("abre el micrófono", await p.esperar("v.fase.startsWith('Di «Jarvis»')", 30) is not None, str(await p.js("__ver().fase")))

    await p.js("__decir('Mañana tengo que llamar al dentista.')")
    await asyncio.sleep(6)
    resultado("lo que no va con él se ignora", not await p.js("__ver().mensajes"))

    await p.js("__decir('Jarvis, ¿cuánto es doce por doce?')")
    t = await p.esperar("v.modo === 'hablando'", 120)
    texto = " | ".join(await p.js("__ver().mensajes"))
    resultado("contesta en voz alta", t is not None and ("144" in texto or "cuarenta y cuatro" in texto.lower()), f"{t and round(t, 1)} s  {texto}")
    resultado("se queda escuchando", await p.esperar("v.fase === 'Te escucho' && v.modo === 'escuchando'", 40) is not None)

    await p.js("__decir('¿Y si le sumas diez?')")  # «sumas seis» lo dice Piper tan pegado que se oye «sumas es»
    t = await p.esperar("v.modo === 'hablando'", 90)
    texto = " | ".join((await p.js("__ver().mensajes"))[-2:])
    resultado("sigue sin repetir el nombre", t is not None and ("154" in texto or "ciento cincuenta y cuatro" in texto.lower()),
              f"{t and round(t, 1)} s  {texto}")
    await p.esperar("v.fase === 'Te escucho'", 40)

    await p.js("__decir('Cuéntame la historia de Roma en ocho frases largas.')")
    await p.esperar("v.modo === 'hablando'", 120)
    await asyncio.sleep(1)
    habla = p.js("__decir('Oye, espera un momento, por favor.')")
    tarea = asyncio.create_task(habla)
    await tarea
    t = await p.esperar("v.modo !== 'hablando'", 3)
    resultado("se calla si le hablas encima", t is not None)
    await p.esperar("v.fase === 'Te escucho'", 90)

    await p.js("__decir('Jarvis, eso es todo.')")
    resultado("se despide", await p.esperar("v.fase.startsWith('Di «Jarvis»')", 40) is not None)
    await p.js("__boton().click()")
    cerrado = await p.js("__mic.stream.getTracks().every((t) => t.readyState === 'ended')")
    resultado("apagar cierra el micrófono", cerrado and await p.js("__ver().fase") == "Hablar")
    print(f"{sum(bien)} de {len(bien)}")
    return 0 if all(bien) else 1


async def main() -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as perfil:
        edge = subprocess.Popen([str(buscar_edge()), "--headless=new", f"--remote-debugging-port={CDP}", "--mute-audio",
                                 "--autoplay-policy=no-user-gesture-required", f"--user-data-dir={perfil}", "about:blank"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{CDP}/json") as r:
                        paginas = [x for x in json.load(r) if x["type"] == "page"]
                    if paginas:
                        break
                except OSError:
                    pass
                await asyncio.sleep(0.25)
            async with websockets.connect(paginas[0]["webSocketDebuggerUrl"], max_size=None) as ws:
                return await probar(Pagina(ws))
        finally:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{CDP}/json/version") as r:
                    raiz = json.load(r)["webSocketDebuggerUrl"]
                async with websockets.connect(raiz) as ws:
                    await ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
                edge.wait(15)
            except (OSError, websockets.WebSocketException, subprocess.TimeoutExpired):
                edge.kill()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
