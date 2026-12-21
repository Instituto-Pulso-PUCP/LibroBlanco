#!/usr/bin/env python3
"""Pagina experimental de LibroBlancoGabriel: investigacion -> elemento de politica -> etapa.

Junta los pasos 1 a 3 del diseño de Gabriel Riega (DISENO_INSUMOS_HARVEY_v1.md)
en una pagina aparte del atlas, para mirar los resultados del piloto sin tocar
la interfaz publicada:

  paso 1  vinculo claro investigacion <-> reto      (ceplan_units.py --plan retos_lb)
  paso 2  vinculo -> objetivo o servicio de politica (elementos_units.py)
  paso 3  par investigacion x elemento -> etapa      (etapas_pares.py)

La pagina es un solo HTML con los datos incrustados (plantilla en
scripts/analysis/templates/experimental/; toma el estilo del atlas). Va en
salidas/topics/atlas/experimental/index.html, asi que deploy_atlas.sh la
publica con el atlas en http://44.195.204.129/experimental/ (misma clave).

    source config/env.sh
    python3 scripts/analysis/build_experimental.py --pares elementos_par2_R09_R05_R18 \\
        --run projects=full-proj-20261018 --run publications_linked=publications_linked-20261018
    ./scripts/analysis/deploy_atlas.sh
"""
from __future__ import annotations

import argparse
import csv
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import lb_config  # noqa: E402
import lb_plans   # noqa: E402
import lb_store   # noqa: E402

PLAN = lb_plans.get("retos_lb")
PLAN_DIR = ROOT / "datos" / "plans" / "retos_lb"
TEMPLATE = ROOT / "scripts" / "analysis" / "templates" / "experimental"
ATLAS_CSS = ROOT / "scripts" / "analysis" / "templates" / "atlas" / "atlas.css"
OUT = ROOT / "salidas" / "topics" / "atlas" / "experimental" / "index.html"
TEXT_CHARS = 1500


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as h:
        return list(csv.DictReader(h))


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def bundle(pares_dir: str, runs: dict[str, str]) -> dict:
    src = PLAN.cache_dir / pares_dir
    retos_sel = pares_dir.replace("elementos_par2_", "").split("_n")[0].split("_")
    retos = {r["policy_id"]: r for r in read_csv(PLAN_DIR / "policies.csv")}
    rules = read_json(PLAN_DIR / "etapas.json")
    elementos = [e for e in read_csv(PLAN_DIR / "elementos.csv") if e["reto_id"] in retos_sel]
    vinculos = read_csv(src / "vinculos.csv")
    paso2 = {(p["domain"], p["unit_id"], p["reto_id"], p["elemento_id"]): p for p in read_csv(src / "pares.csv")}
    etapas_csv = src / "etapas" / "etapas_por_par.csv"
    if not etapas_csv.exists():
        raise SystemExit(f"Falta {etapas_csv.relative_to(ROOT)}: correr etapas_pares.py --pares {pares_dir}")
    paso3 = read_csv(etapas_csv)

    cfg = lb_config.load()
    texts = {}
    for d in sorted({v["domain"] for v in vinculos}):
        if d not in runs:
            raise SystemExit(f"falta --run {d}=<corrida>")
        for u in lb_store.open_store(cfg, d, runs[d]).read_units():
            texts[(d, u["unit_id"])] = u
    units = {}
    for v in vinculos:
        key = f"{v['domain']}/{v['unit_id']}"
        u = texts.get((v["domain"], v["unit_id"]), {})
        units[key] = {"t": v["title"], "k": "proyecto" if v["domain"] == "projects" else "publicación",
                      "y": u.get("year") or "", "x": (u.get("text") or "")[:TEXT_CHARS]}

    pairs = []
    for e in paso3:
        s2 = paso2.get((e["domain"], e["unit_id"], e["reto_id"], e["elemento_id"]), {})
        pairs.append({
            "u": f"{e['domain']}/{e['unit_id']}", "r": e["reto_id"], "e": f"{e['elemento_id']}@{e['reto_id']}",
            "et": e["etapa_principal"], "es": [x for x in e["etapas_secundarias"].split("; ") if x],
            "ta": e["tipo_aporte"], "dec": e["decision"], "raz3": e["razon"],
            "ci3": e["cita_investigacion"], "ci3ok": e["cita_investigacion_literal"] == "sí",
            "quien": s2.get("quien", ""), "cambia": s2.get("que_cambia", ""), "raz2": s2.get("razon", ""),
            "ci2": s2.get("cita_investigacion", ""), "ci2ok": s2.get("cita_investigacion_literal") == "sí",
            "ce2": s2.get("cita_elemento", ""), "sim": float(s2.get("sim") or 0)})

    tests = {
        "paso2": read_json(src / "pruebas.json"),
        "paso2_chica": read_json(PLAN.cache_dir / f"{pares_dir}_n50" / "pruebas.json"),
        "paso3": read_json(src / "etapas" / "pruebas.json"),
    }
    return {
        "built": datetime.date.today().isoformat(), "pares_dir": pares_dir,
        "etapas": [{"id": e["etapa_id"], "n": e["nombre"], "d": e["decision_que_informa"]}
                   for e in rules["etapas"]],
        "retos": [{"id": r, "n": retos[r]["label"], "d": retos[r]["descripcion"], "eje": retos[r]["l1_label"]}
                  for r in retos_sel],
        "elementos": {f"{e['elemento_id']}@{e['reto_id']}": {
            "id": e["elemento_id"], "r": e["reto_id"], "pn": e["pn_id"], "pol": e["politica"],
            "tipo": e["tipo"], "t": e["texto"], "usu": e["usuario"], "prov": e["entidad_proveedora"],
            "src": f"{e['doc_id']} p. {e['pagina']}".strip(), "grp": e["grupo_similar"]} for e in elementos},
        "unidades": units,
        "vinculos": [{"u": f"{v['domain']}/{v['unit_id']}", "r": v["reto_id"], "st": v["estado"]}
                     for v in vinculos],
        "pares": pairs,
        "pruebas": tests,
    }


def render(data: dict) -> str:
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = (TEMPLATE / "index.html").read_text(encoding="utf-8")
    css = ATLAS_CSS.read_text(encoding="utf-8") + "\n" + (TEMPLATE / "exp.css").read_text(encoding="utf-8")
    for marker, value in (("/*__CSS__*/", css), ("/*__JS__*/", (TEMPLATE / "exp.js").read_text(encoding="utf-8")),
                          ("/*__DATA__*/null", blob)):
        if html.count(marker) != 1:
            raise SystemExit(f"plantilla: se esperaba un {marker!r}")
        html = html.replace(marker, value)
    return html


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pares", required=True, help="carpeta del paso 2, p.ej. elementos_par2_R09_R05_R18")
    parser.add_argument("--run", action="append", required=True, metavar="DOMINIO=RUN_ID")
    parser.add_argument("--from-json", type=Path, help="usar un bundle ya exportado (sin RDS)")
    parser.add_argument("--save-json", type=Path, help="guardar el bundle, para construir la pagina en otra maquina")
    args = parser.parse_args()
    data = (json.loads(args.from_json.read_text(encoding="utf-8")) if args.from_json
            else bundle(args.pares, dict(p.partition("=")[::2] for p in args.run)))
    if args.save_json:
        args.save_json.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    html = render(data)
    OUT.write_text(html, encoding="utf-8")
    print(f"-> {OUT.relative_to(ROOT)} ({len(html) / 1e6:.2f} MB; {len(data['pares'])} pares, "
          f"{len(data['unidades'])} investigaciones, {len(data['elementos'])} elementos)")


if __name__ == "__main__":
    main()
