#!/usr/bin/env python3
"""Plan «ODS»: policies.csv con las metas de los Objetivos de Desarrollo Sostenible.

Fuente: anexo de la resolucion A/RES/71/313 de la Asamblea General de la ONU
(marco de indicadores mundiales), version oficial en espanol que publica la
Division de Estadistica de la ONU (UNSD). Trae los 17 objetivos y las 169 metas
tal como estan en la Agenda 2030 (A/RES/70/1), con sus codigos. datos/ no se
versiona:

    curl -L -o datos/plans/ods/Global-Indicator-Framework-Spanish.xlsx \\
      "https://unstats.un.org/sdgs/indicators/Global-Indicator-Framework-after-2026-refinement-Spanish.xlsx"
    python scripts/plans/ods.py

Que se toma (ver lb_plans, plan `ods`):
  - Hojas: las metas. Nivel 1: los 17 objetivos. Dos niveles, sin l2.
  - `text` (lo que se embebe y juzga): la meta y el enunciado completo de su
    objetivo, «<meta>. ODS <n>: <enunciado>», como los elementos de politica de
    retos_lb («<elemento>. Politica: <politica>»).
  - `label`: el texto de la meta. `l1_label`: «ODS <n> · <nombre corto>»; el
    nombre corto (p.ej. «Salud y bienestar») es el de la ONU en su sitio en
    espanol (un.org/sustainabledevelopment/es), no esta en la resolucion: solo
    rotula, no entra al texto que se cruza.
  - Metas de resultado (1.1, 3.4...) en policies.csv. Las de medios de
    implementacion (1.a, 17.1...: financiamiento, cooperacion, capacidades) van
    solo a metas.csv con tipo=medio: son genericas («fortalecer la capacidad de
    investigacion») y en el paso 2 de etapas ese tipo de elemento daba
    vinculos falsos. --incluir-medios las pasa tambien al plan. El ODS 17 es
    entero de medios.
  - Los indicadores no se toman: son medidas estadisticas, no algo a lo que
    una investigacion aporte.

Si el archivo no trae 17 objetivos y 169 metas, el script falla en vez de
escribir un plan a medias.
"""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[2]
PLAN_DIR = REPO_ROOT / "datos" / "plans" / "ods"
DEFAULT_XLSX = PLAN_DIR / "Global-Indicator-Framework-Spanish.xlsx"

# Nombres cortos oficiales en espanol (un.org/sustainabledevelopment/es).
SHORT_ES = {
    1: "Fin de la pobreza", 2: "Hambre cero", 3: "Salud y bienestar", 4: "Educación de calidad",
    5: "Igualdad de género", 6: "Agua limpia y saneamiento", 7: "Energía asequible y no contaminante",
    8: "Trabajo decente y crecimiento económico", 9: "Industria, innovación e infraestructura",
    10: "Reducción de las desigualdades", 11: "Ciudades y comunidades sostenibles",
    12: "Producción y consumo responsables", 13: "Acción por el clima", 14: "Vida submarina",
    15: "Vida de ecosistemas terrestres", 16: "Paz, justicia e instituciones sólidas",
    17: "Alianzas para lograr los objetivos",
}
GOAL_RE = re.compile(r"^Objetivo\s+(\d{1,2})\.\s+(.+)$", re.S)
TARGET_RE = re.compile(r"^(\d{1,2})\.(\d{1,2}|[a-z])\s+(.+)$", re.S)
N_GOALS, N_TARGETS = 17, 169


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def parse(xlsx: Path) -> tuple[dict[int, str], list[dict]]:
    ws = openpyxl.load_workbook(xlsx, read_only=True).worksheets[0]
    goals, targets, current = {}, [], None
    for row in ws.iter_rows(values_only=True):
        cell = clean(str(row[1])) if len(row) > 1 and row[1] else ""
        if not cell:
            continue
        m = GOAL_RE.match(cell)
        if m:
            current = int(m.group(1))
            goals[current] = m.group(2).rstrip(". ")
            continue
        m = TARGET_RE.match(cell)
        if m and current is not None:
            g, sub, text = int(m.group(1)), m.group(2), m.group(3)
            if g != current:
                raise SystemExit(f"meta {g}.{sub} fuera de su objetivo ({current})")
            # Medios: las de letra, y todo el ODS 17 (Alianzas).
            tipo = "medio" if (sub.isalpha() or g == 17) else "resultado"
            targets.append({"ods": g, "meta_id": f"{g}.{sub}", "meta_texto": text, "tipo": tipo})
    if len(goals) != N_GOALS or len(targets) != N_TARGETS:
        raise SystemExit(f"se esperaban {N_GOALS} objetivos y {N_TARGETS} metas; "
                         f"salieron {len(goals)} y {len(targets)}: revisar el archivo")
    if len({t["meta_id"] for t in targets}) != N_TARGETS:
        raise SystemExit("hay metas repetidas")
    return goals, targets


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    ap.add_argument("--incluir-medios", action="store_true",
                    help="poner tambien las metas de medios de implementacion en policies.csv")
    args = ap.parse_args()
    goals, targets = parse(args.xlsx)

    rows = []
    for t in targets:
        g = t["ods"]
        rows.append({
            "policy_id": t["meta_id"], "label": t["meta_texto"],
            "text": f"{t['meta_texto'].rstrip('. ')}. ODS {g}: {goals[g]}",
            "l1_id": f"ODS{g:02d}", "l1_label": f"ODS {g} · {SHORT_ES[g]}",
            "ods": g, "ods_nombre": SHORT_ES[g], "ods_enunciado": goals[g],
            "meta_texto": t["meta_texto"], "tipo": t["tipo"]})

    PLAN_DIR.mkdir(parents=True, exist_ok=True)
    cols = list(rows[0])
    with (PLAN_DIR / "metas.csv").open("w", encoding="utf-8", newline="") as h:
        w = csv.DictWriter(h, fieldnames=cols); w.writeheader(); w.writerows(rows)
    plan = [r for r in rows if args.incluir_medios or r["tipo"] == "resultado"]
    with (PLAN_DIR / "policies.csv").open("w", encoding="utf-8", newline="") as h:
        w = csv.DictWriter(h, fieldnames=cols); w.writeheader(); w.writerows(plan)

    n_res = sum(r["tipo"] == "resultado" for r in rows)
    print(f"{len(goals)} objetivos, {len(rows)} metas ({n_res} de resultado, {len(rows) - n_res} de medios)")
    print(f"-> {(PLAN_DIR / 'metas.csv').relative_to(REPO_ROOT)} (todas)")
    print(f"-> {(PLAN_DIR / 'policies.csv').relative_to(REPO_ROOT)} ({len(plan)} metas en el plan)")


if __name__ == "__main__":
    main()
