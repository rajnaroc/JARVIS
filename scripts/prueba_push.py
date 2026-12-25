"""Un aviso de verdad: sale de aquí, pasa por el servicio de avisos de Google y lo recibe un Chrome con un perfil vacío.

Comprueba lo que no puede comprobar un test: que Google acepta la firma, que Chrome lo descifra y que el service worker lo
enseña. Solo viajan textos de prueba. Uso: OpenJarvis/.venv/Scripts/python.exe scripts/prueba_push.py
"""

import itertools
import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import uvicorn
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from websockets.sync.client import connect

from jarvis_ext import push

RAIZ = Path(__file__).resolve().parents[1]
CHROME = [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
          Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")]
WEB, DEPURAR = 8012, 9333
SUSCRIBIR = """(async () => {
  await navigator.serviceWorker.register('/sw.js');
  const sw = await navigator.serviceWorker.ready;
  const { clave } = await (await fetch('/v1/jarvis/push')).json();
  const k = Uint8Array.from(atob(clave.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
  const s = await sw.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: k });
  const r = await fetch('/v1/jarvis/push', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(s) });
  return [r.status, new URL(s.endpoint).host].join(' ');
})()"""
VER = """(async () => JSON.stringify((await (await navigator.serviceWorker.ready).getNotifications())
  .map((n) => [n.title, n.body])))()"""


def main() -> int:
    navegador = next((c for c in CHROME if c.exists()), None)
    if navegador is None:
        print("No hay Chrome ni Edge")
        return 1
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as carpeta:
        clave = ec.generate_private_key(ec.SECP256R1())
        avisos = push.Avisos(Path(carpeta) / "p.db", lambda: {"prueba"}, lambda: clave)
        app, router = FastAPI(), APIRouter(prefix="/v1/jarvis")
        push.anadir_rutas(router, avisos)
        app.include_router(router)
        app.get("/")(lambda: HTMLResponse("<title>prueba</title>"))
        # Además de lo de verdad (push.js), cuenta qué ha llegado y si se ha podido enseñar.
        app.get("/sw.js")(lambda: Response("""importScripts('push.js');
            const contar = (t) => fetch('/contar', { method: 'POST', body: t });
            const ensenar = self.registration.showNotification.bind(self.registration);
            self.registration.showNotification = (t, o) => ensenar(t, o).then(
              () => contar(`enseñado: ${t} | ${o.body}`), (e) => contar(`no se enseña: ${e}`));
            self.addEventListener('push', (e) => e.waitUntil(contar(`llega: ${e.data && e.data.text()}`)));""",
                                                media_type="text/javascript"))
        contado: list[str] = []

        @app.post("/contar")
        async def contar(request: Request) -> None:
            contado.append((await request.body()).decode())
        app.get("/push.js")(lambda: FileResponse(RAIZ / "OpenJarvis/frontend/public/push.js", media_type="text/javascript"))

        @app.middleware("http")
        async def puerta(request: Any, seguir: Any) -> Any:
            request.state.dispositivo = SimpleNamespace(id="prueba")
            return await seguir(request)

        servidor = uvicorn.Server(uvicorn.Config(app, port=WEB, log_level="warning"))
        threading.Thread(target=servidor.run, daemon=True).start()
        chrome = subprocess.Popen([str(navegador), "--headless=new", f"--remote-debugging-port={DEPURAR}", "--no-first-run",
                                   f"--user-data-dir={carpeta}/perfil", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(60):
                try:
                    fichas = httpx.get(f"http://127.0.0.1:{DEPURAR}/json").json()
                    break
                except (httpx.HTTPError, ValueError):
                    time.sleep(0.25)
            direccion = next(f for f in fichas if f["type"] == "page")["webSocketDebuggerUrl"]
            with connect(direccion, max_size=None) as ws:
                numeros = itertools.count(1)

                def pedir(metodo: str, **p: Any) -> Any:
                    n = next(numeros)
                    ws.send(json.dumps({"id": n, "method": metodo, "params": p}))
                    while (d := json.loads(ws.recv(timeout=40))).get("id") != n:
                        pass
                    if "error" in d:
                        raise RuntimeError(d["error"])
                    return d["result"]

                def js(codigo: str) -> str:
                    r = pedir("Runtime.evaluate", expression=codigo, awaitPromise=True, returnByValue=True)
                    if "exceptionDetails" in r:
                        raise RuntimeError(r["exceptionDetails"]["exception"].get("description", "error en la página"))
                    return str(r["result"]["value"])

                pedir("Browser.grantPermissions", permissions=["notifications"], origin=f"http://localhost:{WEB}")
                pedir("Page.navigate", url=f"http://localhost:{WEB}/")
                time.sleep(1)
                print("suscripción:", js(SUSCRIBIR))
                tardan: list[float | None] = []
                for n in range(1, 5):
                    texto, inicio = f"Aviso {n}: sacar la pizza del horno ñ €", time.monotonic()
                    aceptado = avisos.enviar("Recordatorio", texto)
                    # El primero espera a que un Chrome recién creado acabe de conectarse con Google: hasta medio minuto.
                    while f"enseñado: Recordatorio | {texto}" not in contado and time.monotonic() - inicio < (45 if n == 1 else 8):
                        time.sleep(0.05)
                    llega = f"enseñado: Recordatorio | {texto}" in contado
                    tardan.append(time.monotonic() - inicio if llega else None)
                    print(f"aviso {n}: aceptado={aceptado}", f"en pantalla a los {tardan[-1]:.1f} s" if llega else "NO LLEGA", flush=True)
                print("en pantalla:", js(VER))
                bien = None not in tardan
        finally:
            chrome.terminate()
            chrome.wait(10)
            servidor.should_exit = True
            avisos.cerrar()
    print("BIEN" if bien else "MAL")
    return 0 if bien else 1


if __name__ == "__main__":
    raise SystemExit(main())
