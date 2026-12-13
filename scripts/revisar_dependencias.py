"""Busca fallos de seguridad conocidos en los paquetes instalados (base pública osv.dev).

Solo envía nombres y versiones de paquetes públicos. No cambia nada.
Uso: OpenJarvis/.venv/Scripts/python.exe scripts/revisar_dependencias.py
"""

from __future__ import annotations

import json
from importlib.metadata import distributions
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parents[1]
PROPIOS = {"jarvis-ext", "openjarvis", "openjarvis-rust"}


def de_python() -> set[tuple[str, str, str]]:
    nombres = {((d.metadata["Name"] or "").lower().replace("_", "-"), d.version) for d in distributions()}
    return {("PyPI", n, v) for n, v in nombres if n and n not in PROPIOS}


def de_web() -> set[tuple[str, str, str]]:
    """Solo lo que acaba en la página, no las herramientas de compilar."""
    bloqueo = json.loads((RAIZ / "OpenJarvis/frontend/package-lock.json").read_text(encoding="utf-8"))
    return {("npm", ruta.rpartition("node_modules/")[2], p["version"]) for ruta, p in bloqueo["packages"].items()
            if ruta and not p.get("dev") and not p.get("devOptional") and "version" in p}


def main() -> int:
    paquetes = sorted(de_python() | de_web())
    graves = total = 0
    with httpx.Client(base_url="https://api.osv.dev", timeout=60) as c:
        hallados: list[tuple[tuple[str, str, str], str]] = []
        for i in range(0, len(paquetes), 500):
            lote = paquetes[i:i + 500]
            r = c.post("/v1/querybatch", json={"queries": [
                {"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in lote]})
            r.raise_for_status()
            hallados += [(p, x["id"]) for p, res in zip(lote, r.json()["results"], strict=True) for x in res.get("vulns", [])]
        vistos: set[str] = set()
        for (e, n, v), id_ in hallados:
            d = c.get(f"/v1/vulns/{id_}").json()
            if d.get("withdrawn") or vistos & {id_, *d.get("aliases", [])}:
                continue
            vistos |= {id_, *d.get("aliases", [])}
            gravedad = str(d.get("database_specific", {}).get("severity", "?"))
            arreglo = sorted({ev["fixed"] for a in d.get("affected", []) if a.get("package", {}).get("name", "").lower() == n
                              for rg in a.get("ranges", []) if rg.get("type") != "GIT" for ev in rg["events"] if "fixed" in ev})
            total += 1
            graves += gravedad in ("HIGH", "CRITICAL")
            print(f"{gravedad:9} {e} {n} {v}  {id_}  arreglado en {', '.join(arreglo) or '—'}: {d.get('summary', '')[:90]}")
    print(f"{len(paquetes)} paquetes, {total} fallos conocidos, {graves} graves")
    return bool(graves)


if __name__ == "__main__":
    raise SystemExit(main())
