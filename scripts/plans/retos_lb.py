#!/usr/bin/env python3
"""Plan «Retos del Libro Blanco»: policies.csv desde Insumos_Atlas_etapas.

Fuente: libro de Excel que arma el equipo del Libro Blanco LB-RPU 2050
(Gabriel Riega, v2 del 16-12-2026). Se deja en datos/plans/retos_lb/
(datos/ no se versiona):

    cp Insumos_Atlas_etapas_v2.xlsx datos/plans/retos_lb/
    python scripts/plans/retos_lb.py

Que se toma (ver lb_plans, plan `retos_lb`):
  - Hojas: los 22 retos de la hoja «Retos» (R01-R22). Nivel 1: los 5 ejes
    (E1-E5). Dos niveles: la hoja «Plan» dice que el nivel 2 no aplica.
  - `label`: el nombre del reto; `text` (lo que se embebe): nombre y
    descripcion, tal como vienen.
  - Ademas, para scripts/analysis/etapas_units.py (etapa del ciclo de
    politica y tipo de aporte de cada vinculo claro unidad <-> reto):
      politicas_por_reto.json  reto -> politicas nacionales ancladas a el, con
                               sus objetivos prioritarios (hojas
                               «Politicas_resumen» y «Politicas»).
      etapas.json              etapas ET1-ET6 y reglas del tipo de aporte
                               (hojas «Etapas» y «Tipo_aporte»), tal cual.
  - No se toman: los 1.237 servicios de «Politicas» (enlace fino unidad ->
    elemento de politica, paso aparte si se hace).

La lista es una sintesis propia del equipo, no un plan oficial, y el libro la
marca como borrador sin revision humana. Si cambia el numero de retos o
aparece un eje nuevo, el script falla en vez de escribir un plan a medias.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[2]
PLAN_DIR = REPO_ROOT / "datos" / "plans" / "retos_lb"
SHEET = "Retos"
N_RETOS = 22
EJES = {"E1", "E2", "E3", "E4", "E5"}

FIELDS = ["policy_id", "label", "text", "l1_id", "l1_label", "l2_id", "l2_label", "descripcion"]


def clean(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def default_xlsx() -> Path:
    """La version mas nueva de Insumos_Atlas_etapas*.xlsx en PLAN_DIR."""
    found = sorted(PLAN_DIR.glob("Insumos_Atlas_etapas*.xlsx"))
    if not found:
        raise SystemExit(f"No hay Insumos_Atlas_etapas*.xlsx en {PLAN_DIR}")
    return found[-1]


def read_retos(path: Path) -> list[dict]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = list(wb[SHEET].iter_rows(values_only=True))
    header = [clean(h) for h in rows[0]]
    retos = [dict(zip(header, map(clean, r))) for r in rows[1:] if r and clean(r[0])]
    ids = [r["reto_id"] for r in retos]
    problems = []
    if len(retos) != N_RETOS or len(set(ids)) != len(ids):
        problems.append(f"se esperaban {N_RETOS} retos distintos, hay {len(retos)}: {ids}")
    if {r["nivel1_id"] for r in retos} != EJES:
        problems.append(f"ejes: {sorted({r['nivel1_id'] for r in retos})}, se esperaban {sorted(EJES)}")
    for r in retos:
        if not (r["nombre"] and r["descripcion"] and r["nivel1_nombre"]):
            problems.append(f"{r['reto_id']}: falta nombre, descripcion o nombre del eje")
        if r.get("nivel2_id") or r.get("nivel2_nombre"):
            problems.append(f"{r['reto_id']}: trae nivel 2, y el plan es de dos niveles")
    if problems:
        raise SystemExit(f"{path.name}, hoja «{SHEET}»:\n  " + "\n  ".join(problems))
    return retos


def sheet_rows(wb, name: str) -> list[dict]:
    rows = list(wb[name].iter_rows(values_only=True))
    header = [clean(h) for h in rows[0]]
    return [dict(zip(header, map(clean, r))) for r in rows[1:] if r and clean(r[0])]


def read_politicas(path: Path, reto_ids: set[str]) -> dict[str, list[dict]]:
    """reto_id -> [{pn_id, politica, objetivos: [{id, texto}]}], en el orden del libro."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    objetivos: dict[str, list[dict]] = {}
    for r in sheet_rows(wb, "Politicas"):
        if r["tipo"] == "objetivo prioritario":
            objetivos.setdefault(r["pn_id"], []).append(
                # «correccion» describe el arreglo ya aplicado a «texto», no es otro texto
                {"id": r["elemento_id"], "texto": r["texto"]})
    out: dict[str, list[dict]] = {rid: [] for rid in sorted(reto_ids)}
    for r in sheet_rows(wb, "Politicas_resumen"):
        retos = [x.strip() for x in r["reto_id"].split(";") if x.strip()]
        unknown = set(retos) - reto_ids
        if unknown:
            raise SystemExit(f"Politicas_resumen, {r['pn_id']}: retos desconocidos {sorted(unknown)}")
        for rid in retos:
            out[rid].append({"pn_id": r["pn_id"], "politica": r["politica"],
                             "objetivos": objetivos.get(r["pn_id"], [])})
    return out


def read_etapas(path: Path) -> dict:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    etapas = sheet_rows(wb, "Etapas")
    if [e["etapa_id"] for e in etapas] != [f"ET{n}" for n in range(1, 7)]:
        raise SystemExit(f"Etapas: se esperaban ET1-ET6, hay {[e['etapa_id'] for e in etapas]}")
    reglas = {r["campo"]: r["regla"] for r in sheet_rows(wb, "Tipo_aporte")}
    return {"etapas": etapas, "tipo_aporte": reglas}


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--xlsx", type=Path, default=None,
                        help="por defecto, el Insumos_Atlas_etapas*.xlsx mas nuevo de datos/plans/retos_lb/")
    parser.add_argument("--out", type=Path, default=PLAN_DIR / "policies.csv")
    args = parser.parse_args()
    xlsx = args.xlsx or default_xlsx()

    retos = read_retos(xlsx)
    politicas = read_politicas(xlsx, {r["reto_id"] for r in retos})
    etapas = read_etapas(xlsx)
    out_dir = args.out.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "politicas_por_reto.json").write_text(
        json.dumps(politicas, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "etapas.json").write_text(json.dumps(etapas, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    sin = [rid for rid, ps in politicas.items() if not ps]
    print(f"-> {out_dir / 'politicas_por_reto.json'} "
          f"({len({p['pn_id'] for ps in politicas.values() for p in ps})} politicas; "
          f"retos sin politica: {', '.join(sin) or 'ninguno'})")
    print(f"-> {out_dir / 'etapas.json'} ({len(etapas['etapas'])} etapas, "
          f"{len(etapas['tipo_aporte'])} reglas de tipo de aporte)")

    rows = [{
        "policy_id": r["reto_id"], "label": r["nombre"],
        "text": f"{r['nombre']}. {r['descripcion']}",
        "l1_id": r["nivel1_id"], "l1_label": r["nivel1_nombre"], "l2_id": "", "l2_label": "",
        "descripcion": r["descripcion"],
    } for r in retos]
    with args.out.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"-> {args.out} ({len(rows)} retos, {len({r['l1_id'] for r in rows})} ejes; desde {xlsx.name})")


if __name__ == "__main__":
    main()
