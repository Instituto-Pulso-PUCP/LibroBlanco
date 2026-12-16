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
  - No se toman todavia: «Politicas» / «Politicas_resumen» (46 politicas
    nacionales con objetivos prioritarios y servicios, para un enlace mas fino
    unidad -> elemento de politica) ni «Etapas» / «Tipo_aporte» (etapa del
    ciclo de politica y tipo de aporte de cada vinculo). Son pasos aparte.

La lista es una sintesis propia del equipo, no un plan oficial, y el libro la
marca como borrador sin revision humana. Si cambia el numero de retos o
aparece un eje nuevo, el script falla en vez de escribir un plan a medias.
"""
from __future__ import annotations

import argparse
import csv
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


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--xlsx", type=Path, default=None,
                        help="por defecto, el Insumos_Atlas_etapas*.xlsx mas nuevo de datos/plans/retos_lb/")
    parser.add_argument("--out", type=Path, default=PLAN_DIR / "policies.csv")
    args = parser.parse_args()
    xlsx = args.xlsx or default_xlsx()

    rows = [{
        "policy_id": r["reto_id"], "label": r["nombre"],
        "text": f"{r['nombre']}. {r['descripcion']}",
        "l1_id": r["nivel1_id"], "l1_label": r["nivel1_nombre"], "l2_id": "", "l2_label": "",
        "descripcion": r["descripcion"],
    } for r in read_retos(xlsx)]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"-> {args.out} ({len(rows)} retos, {len({r['l1_id'] for r in rows})} ejes; desde {xlsx.name})")


if __name__ == "__main__":
    main()
