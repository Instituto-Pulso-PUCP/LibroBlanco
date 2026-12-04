#!/usr/bin/env python3
"""Adaptador PROINNÓVATE: datos abiertos -> CSV estandar en salidas/datasets/proinnovate/.

Fuente: «Proyectos financiados finalizados de PROINNOVATE», Plataforma Nacional
de Datos Abiertos (datosabiertos.gob.pe, licencia ODC-BY), corte 07/07/2026.
Antes se llamo FINCyT (2007-2014) e InnovatePeru (2014-2021). El CSV se baja a
mano a datos/proinnovate/ (el WAF del portal rechaza curl; el navegador sirve).

Solo trae el TITULO de cada proyecto: no hay resumen ni palabras clave. El
dominio proinnovate_projects (lb_domains) trabaja solo con el titulo.

A diferencia de ecotec.py, este adaptador SI fija el universo, por decision del
equipo (2026-12-04): los proyectos finalizados con contrato desde 2010, sin las
convocatorias que no financian un proyecto sino a una persona o un viaje
(becas, bootcamps de codigo, el concurso de fotografia, misiones y pasantias
tecnologicas), ni los titulos que son solo el numero de contrato. Cada paso
del embudo queda en embudo.json, que lee la pestaña «Datos de origen».

    python scripts/datasets/proinnovate.py

Salidas:
    salidas/datasets/proinnovate/projects.csv   el universo, formato estandar
    salidas/datasets/proinnovate/embudo.json    cifras de cada paso del filtro
"""
from __future__ import annotations

import csv
import html
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "datos" / "proinnovate" / "proyectos_finalizados_20260707.csv"
OUT = ROOT / "salidas" / "datasets" / "proinnovate"

MIN_YEAR = 2010
# Convocatorias que no financian un proyecto: becas (doctorado, maestria,
# diplomados, cursos virtuales, bootcamps), concursos de bootcamps, el concurso
# nacional de fotografia, misiones y pasantias tecnologicas (viajes).
EXCLUDED_CALL = re.compile(r"BECA|BOOTCAMP|FOTOGRAF|MISI[OÓ]N|PASANT", re.I)
EXCLUDED_REASONS = [  # (etiqueta, patron) para contar cada grupo en el embudo
    ("becas y bootcamps", re.compile(r"BECA|BOOTCAMP", re.I)),
    ("concurso de fotografía", re.compile(r"FOTOGRAF", re.I)),
    ("misiones y pasantías tecnológicas", re.compile(r"MISI[OÓ]N|PASANT", re.I)),
]
PLACEHOLDER_TITLE = re.compile(r"^CONTRATO\s+\S+$", re.I)

PROJECT_FIELDS = ["project_id", "title", "abstract", "keywords", "year", "start_date",
                  "end_date", "research_line", "amount", "fund", "call", "applicant",
                  "department"]


def clean_title(value: str) -> str:
    """Quita lo que dejo el export: entidades en mayusculas (&QUOT;), barras
    invertidas de escape (\\, \\"), comillas dobladas y espacios repetidos."""
    text = re.sub(r"&([A-Za-z]+|#\d+);", lambda m: html.unescape("&" + m.group(1).lower() + ";"),
                  value or "")
    text = text.replace("\\", "")
    text = re.sub(r'"{2,}', '"', text)
    return " ".join(text.split()).strip(' "')


def iso_date(value: str) -> str:
    v = (value or "").strip()
    return f"{v[:4]}-{v[4:6]}-{v[6:8]}" if re.fullmatch(r"\d{8}", v) else ""


def main():
    with SOURCE.open(encoding="utf-8-sig", newline="") as fh:
        raw = list(csv.DictReader(fh))
    recent = [r for r in raw if r["ANIO"].strip().isdigit() and int(r["ANIO"]) >= MIN_YEAR]
    projects = [r for r in recent if not EXCLUDED_CALL.search(r["CONCURSO"])]
    excluded = Counter(next(label for label, p in EXCLUDED_REASONS if p.search(r["CONCURSO"]))
                       for r in recent if EXCLUDED_CALL.search(r["CONCURSO"]))
    rows = []
    for r in projects:
        title = clean_title(r["TITULO"])
        if not title or PLACEHOLDER_TITLE.match(title):
            continue
        rows.append({
            "project_id": r["CONTRATO"].strip(), "title": title, "abstract": "", "keywords": "",
            "year": r["ANIO"].strip(), "start_date": iso_date(r["FECHA_INICIO"]),
            "end_date": iso_date(r["FECHA_FIN"]), "research_line": "",
            "amount": r["MONTO_RNR"].strip(), "fund": r["FONDO"].strip(),
            "call": r["CONCURSO"].strip(), "applicant": r["NOMBRE_SOLICITANTE"].strip(),
            "department": r["DEPARTAMENTO"].strip(),
        })
    ids = Counter(r["project_id"] for r in rows)
    dup = [k for k, n in ids.items() if n > 1]
    if dup:
        raise SystemExit(f"CONTRATO repetido en el universo: {dup[:5]}")

    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "projects.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=PROJECT_FIELDS)
        w.writeheader()
        w.writerows(rows)
    funnel = {
        "source": SOURCE.name, "cut": "2026-07-07",
        "finished": len(raw), "since_2010": len(recent),
        "excluded_calls": dict(excluded), "projects": len(projects),
        "placeholder_titles": len(projects) - len(rows), "universe": len(rows),
        "by_fund": dict(Counter(r["fund"] for r in rows).most_common()),
    }
    (OUT / "embudo.json").write_text(json.dumps(funnel, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(raw)} finalizados -> {len(recent)} desde {MIN_YEAR} -> {len(projects)} sin "
          f"becas/bootcamps/fotografía/misiones ({dict(excluded)}) -> {len(rows)} con título propio")
    print("por fondo:", funnel["by_fund"])
    print(f"-> {(OUT / 'projects.csv').relative_to(ROOT)}, embudo.json")


if __name__ == "__main__":
    main()
