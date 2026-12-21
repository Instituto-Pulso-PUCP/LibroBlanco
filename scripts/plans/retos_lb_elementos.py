#!/usr/bin/env python3
"""Elementos de politica de los Retos del Libro Blanco (LibroBlancoGabriel).

Paso 2 del diseño de Gabriel Riega (DISENO_INSUMOS_HARVEY_v1.md, en
datos/plans/retos_lb/): enlazar cada proyecto con un OBJETIVO PRIORITARIO o un
SERVICIO concreto de una politica nacional del reto, y despues asignar la
etapa al par proyecto x elemento. Este script prepara esa capa, sin llamar a
ningun juez:

  1. tabla limpia: la hoja «Politicas» de Insumos_Atlas_etapas (227 objetivos
     y 1.237 servicios), una fila por elemento x reto (un elemento anclado a
     «R05; R07» queda en los dos). Conserva documento, chunk y pagina. Une las
     palabras que la extraccion dejo cortadas ("gesti ón") solo si la palabra
     unida aparece entera en otra parte de la hoja y uno de los pedazos casi
     no aparece solo; cada union queda registrada.
  2. embeddings en espanol e ingles con el mismo modelo y la misma via que
     las hojas de los planes (ceplan_units.load_taxonomy): Cohere multilingual
     v3 en Bedrock; traduccion con el modelo de chat de la pasarela.
  3. reporte: elementos por reto y tipo, retos sin elementos, uniones,
     textos a revisar, grupos casi iguales, y un control: si cada elemento
     queda mas cerca de su propio reto que de los otros.

Lo que se embebe es el texto del elemento seguido del nombre de la politica:
un servicio como «Fortalecimiento de capacidades» no dice de que trata sin
ella.

    python3 scripts/plans/retos_lb_elementos.py --no-embed   # solo 1 y 3, sin AWS
    source config/env.sh
    python3 scripts/plans/retos_lb_elementos.py              # 1, 2 y 3 (servidor)

Salidas:
    datos/plans/retos_lb/elementos.csv                       la tabla
    salidas/topics/plans/retos_lb/elementos_en.json          traducciones (cache)
    salidas/topics/plans/retos_lb/elementos_emb.npz          embeddings es/en (cache)
    salidas/topics/plans/retos_lb/elementos_reporte.md       el reporte
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "lib"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "plans"))

import retos_lb  # noqa: E402  (misma lectura de la hoja «Retos» y del libro)

PLAN_DIR = retos_lb.PLAN_DIR
CACHE_DIR = REPO_ROOT / "salidas" / "topics" / "plans" / "retos_lb"
OUT_CSV = PLAN_DIR / "elementos.csv"
SHEET = "Politicas"
TIPOS = {"objetivo prioritario", "servicio"}

FIELDS = ["elemento_reto_id", "elemento_id", "reto_id", "retos_todos", "pn_id", "politica", "tipo",
          "texto", "texto_embebido", "usuario", "entidad_responsable", "entidad_proveedora",
          "cobertura", "doc_id", "chunk_id", "pagina", "revisar_texto", "similar_a", "grupo_similar",
          "uniones"]

TRANSLATE_SYSTEM = (
    "Traduces al ingles objetivos prioritarios y servicios de politicas nacionales del Peru, cada "
    "uno seguido del nombre de su politica. Traduccion fiel y natural, sin resumir ni agregar nada; "
    "conserva siglas y nombres propios. Responde SOLO con un arreglo JSON de strings, uno por texto "
    "de entrada, en el mismo orden.")

WORD = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+")


# --------------------------------------------------------------------------
# 1. Tabla limpia
# --------------------------------------------------------------------------

def token_counts(texts: list[str]) -> Counter:
    return Counter(t.lower() for s in texts for t in WORD.findall(s))


def join_split_words(text: str, freq: Counter) -> tuple[str, list[str]]:
    """Une «gesti ón» -> «gestión» cuando «gestión» aparece entera en la hoja
    (al menos 2 veces) y uno de los dos pedazos aparece solo a lo sumo una vez
    (es un fragmento, no una palabra). «de la» no se une: «dela» no existe y
    ambos pedazos son frecuentes."""
    joins = []
    tokens = re.split(r"(\s+)", text)
    out, i = [], 0
    while i < len(tokens):
        a = tokens[i]
        if (i + 2 < len(tokens) and tokens[i + 1] == " " and WORD.fullmatch(a or "")
                and WORD.fullmatch(tokens[i + 2] or "")):
            b = tokens[i + 2]
            whole = (a + b).lower()
            # Ligaduras «ti»/«fi» del PDF: el corte queda justo despues de ellas
            # («lingüísti ca», «Enti dades»). En espanol casi ninguna palabra
            # termina en -ti o -fi, asi que ahi el corte es del PDF.
            ligature = (len(a) >= 3 and a.lower().endswith(("ti", "fi"))
                        and b.islower() and len(b) >= 2)
            if ligature or (freq[whole] >= 2 and min(freq[a.lower()], freq[b.lower()]) <= 1):
                out.append(a + b)
                joins.append(f"{a} {b} -> {a + b}")
                i += 3
                continue
        out.append(a)
        i += 1
    return "".join(out), joins


def similar_groups(rows: list[dict]) -> dict[str, str]:
    """elemento_id -> id del grupo (componentes conexas de «similar_a»); el id
    es el menor elemento_id del grupo. Los elementos sin pareja no aparecen."""
    parent: dict[str, str] = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for r in rows:
        for other in [s.strip() for s in r["similar_a"].split(";") if s.strip()]:
            ra, rb = find(r["elemento_id"]), find(other)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    groups = defaultdict(list)
    for x in list(parent):
        groups[find(x)].append(x)
    return {x: root for root, members in groups.items() if len(members) > 1 for x in members}


def build_table(xlsx: Path) -> tuple[list[dict], dict]:
    retos = {r["reto_id"]: r for r in retos_lb.read_retos(xlsx)}
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    raw = retos_lb.sheet_rows(wb, SHEET)
    problems = []
    ids = Counter(r["elemento_id"] for r in raw)
    problems += [f"elemento_id repetido: {k}" for k, n in ids.items() if n > 1]
    for r in raw:
        if r["tipo"] not in TIPOS:
            problems.append(f"{r['elemento_id']}: tipo desconocido {r['tipo']!r}")
        if not r["texto"]:
            problems.append(f"{r['elemento_id']}: sin texto")
        unknown = {x.strip() for x in r["reto_id"].split(";") if x.strip()} - set(retos)
        if unknown:
            problems.append(f"{r['elemento_id']}: retos desconocidos {sorted(unknown)}")
    if problems:
        raise SystemExit(f"{xlsx.name}, hoja «{SHEET}»:\n  " + "\n  ".join(problems[:20]))

    freq = token_counts([r["texto"] for r in raw] + [r["usuario"] for r in raw] +
                        [r["politica"] for r in raw] +
                        [f"{x['nombre']} {x['descripcion']}" for x in retos.values()])
    groups = similar_groups(raw)
    rows, all_joins = [], []
    for r in raw:
        texto, joins = join_split_words(r["texto"], freq)
        usuario, ujoins = join_split_words(r["usuario"], freq)
        all_joins += [(r["elemento_id"], j) for j in joins + ujoins]
        reto_ids = [x.strip() for x in r["reto_id"].split(";") if x.strip()]
        for rid in reto_ids:
            rows.append({
                "elemento_reto_id": f"{r['elemento_id']}@{rid}", "elemento_id": r["elemento_id"],
                "reto_id": rid, "retos_todos": "; ".join(reto_ids), "pn_id": r["pn_id"],
                "politica": r["politica"], "tipo": r["tipo"], "texto": texto,
                "texto_embebido": f"{texto.rstrip('. ')}. Política: {r['politica']}",
                "usuario": usuario, "entidad_responsable": r["entidad_responsable"],
                "entidad_proveedora": r["entidad_proveedora"], "cobertura": r["cobertura"],
                "doc_id": r["doc_id"], "chunk_id": r["chunk_id"], "pagina": r["pagina"],
                "revisar_texto": r["revisar_texto"], "similar_a": r["similar_a"],
                "grupo_similar": groups.get(r["elemento_id"], ""), "uniones": " | ".join(joins + ujoins),
            })
    info = {"retos": retos, "n_elementos": len(raw), "joins": all_joins,
            "tipos": Counter(r["tipo"] for r in raw),
            "multi_reto": sum(";" in r["reto_id"] for r in raw),
            "revisar": [r["elemento_id"] for r in raw if r["revisar_texto"]],
            "grupos": len(set(groups.values())), "en_grupos": len(groups)}
    return rows, info


# --------------------------------------------------------------------------
# 2. Embeddings (misma via que ceplan_units.load_taxonomy)
# --------------------------------------------------------------------------

def embed(texts_es: list[str]) -> tuple[np.ndarray, np.ndarray, dict]:
    import lb_aws
    import lb_ceplan
    import lb_cluster
    import lb_config
    cfg = lb_config.load()
    llm = lb_aws.llm_client(cfg)
    translations = lb_ceplan.translate_texts(llm, texts_es, cache_path=CACHE_DIR / "elementos_en.json",
                                             system=TRANSLATE_SYSTEM)
    model_id = cfg.get("bedrock.embedding_model_id")
    texts_en = [translations[t] for t in texts_es]
    digest = hashlib.sha256(json.dumps([model_id, texts_es, texts_en]).encode()).hexdigest()[:16]
    cache = CACHE_DIR / "elementos_emb.npz"
    meta = {"embedding_model": model_id,
            "chat_model": getattr(llm, "model", None) or cfg.get("gateway.chat_model"),
            "digest": digest}
    if cache.exists():
        stored = np.load(cache)
        if str(stored["digest"]) == digest:
            return stored["es"], stored["en"], {**meta, "cache": True}
    embedder = lb_aws.embedding_client(cfg)
    es = lb_cluster.normalize_rows(embedder.embed(texts_es))
    en = lb_cluster.normalize_rows(embedder.embed(texts_en))
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    np.savez(cache, es=es, en=en, digest=np.array(digest))
    return es, en, {**meta, "cache": False}


def reto_control(rows: list[dict], texts: list[str], es: np.ndarray, en: np.ndarray) -> dict | None:
    """¿Cada elemento queda mas cerca de alguno de sus propios retos que de
    los demas? Usa los embeddings de los retos que dejo el cruce del plan
    (ceplan_units.load_taxonomy -> retos_emb.npz), en el orden de policies.csv."""
    import lb_plans
    cache = CACHE_DIR / "retos_emb.npz"
    if not cache.exists():
        return None
    plan = lb_plans.get("retos_lb")
    reto_ids = [s["id"] for s in plan.load()]
    stored = np.load(cache)
    r_es, r_en = stored["es"], stored["en"]
    if r_es.shape[0] != len(reto_ids):
        return None
    index = {t: i for i, t in enumerate(texts)}
    hits, ranks, by_reto = 0, [], defaultdict(lambda: [0, 0])
    seen = set()
    for r in rows:
        if r["elemento_id"] in seen:
            continue
        seen.add(r["elemento_id"])
        i = index[r["texto_embebido"]]
        sim = np.maximum(r_es @ es[i], r_en @ en[i])   # max es/en, como el cruce
        order = [reto_ids[j] for j in np.argsort(-sim)]
        own = [x.strip() for x in r["retos_todos"].split(";")]
        best = min(order.index(x) for x in own if x in order) + 1
        ranks.append(best)
        hits += best == 1
        for x in own:
            by_reto[x][0] += best == 1
            by_reto[x][1] += 1
    n = len(ranks)
    return {"n": n, "top1": hits / n, "top3": sum(r <= 3 for r in ranks) / n,
            "median_rank": float(np.median(ranks)),
            "by_reto": {k: (v[0], v[1]) for k, v in sorted(by_reto.items())}}


# --------------------------------------------------------------------------
# 3. Reporte
# --------------------------------------------------------------------------

def write_report(path: Path, xlsx: Path, rows: list[dict], info: dict, emb_meta: dict | None,
                 control: dict | None):
    retos = info["retos"]
    per = defaultdict(Counter)
    for r in rows:
        per[r["reto_id"]][r["tipo"]] += 1
    lines = [
        "# Elementos de política de los Retos del Libro Blanco", "",
        f"Fuente: `{xlsx.name}`, hoja «{SHEET}». Generado por `scripts/plans/retos_lb_elementos.py`.", "",
        f"- **{info['n_elementos']:,} elementos**: {info['tipos']['objetivo prioritario']} objetivos "
        f"prioritarios y {info['tipos']['servicio']:,} servicios.",
        f"- {info['multi_reto']} elementos están anclados a más de un reto; en la tabla quedan una vez "
        f"por reto: **{len(rows):,} filas** elemento × reto.",
        f"- {len(info['joins'])} palabras cortadas unidas (lista abajo).",
        f"- {len(info['revisar'])} elementos marcados `revisar_texto` por el equipo: se conservan, marcados.",
        f"- {info['en_grupos']} elementos en {info['grupos']} grupos de textos casi iguales (`similar_a`): "
        "un vacío repetido en un grupo cuenta una vez.", "",
        "## Elementos por reto", "",
        "| Reto | Nombre | Objetivos | Servicios | Total |", "|---|---|---:|---:|---:|",
    ]
    for rid, reto in retos.items():
        c = per.get(rid, Counter())
        total = sum(c.values())
        lines.append(f"| {rid} | {reto['nombre']} | {c['objetivo prioritario']} | {c['servicio']} | "
                     f"{'**0**' if not total else total} |")
    sin = [rid for rid in retos if not per.get(rid)]
    pocos = [rid for rid in retos if 0 < sum(per.get(rid, Counter()).values()) < 10]
    lines += ["", f"Sin elementos: {', '.join(sin) or 'ninguno'}. Con menos de 10: {', '.join(pocos) or 'ninguno'}.", ""]
    if emb_meta:
        lines += ["## Embeddings", "",
                  f"- Modelo de embeddings: `{emb_meta['embedding_model']}`; traducción al inglés con "
                  f"`{emb_meta['chat_model']}` (pasarela). Huella `{emb_meta['digest']}`"
                  f"{' (desde cache)' if emb_meta['cache'] else ''}.",
                  "- Texto embebido: el del elemento seguido de «Política: <nombre>».", ""]
    if control:
        lines += ["## Control: ¿cada elemento queda junto a su propio reto?", "",
                  f"Similitud de cada elemento (máx. es/en) con los 22 retos. De {control['n']:,} elementos, "
                  f"**{control['top1']:.0%}** tienen a uno de sus retos como el más parecido y "
                  f"{control['top3']:.0%} entre los tres primeros (rango mediano {control['median_rank']:.0f}). "
                  "Un reto con pocos aciertos puede tener políticas ancladas que hablan de otra cosa, o una "
                  "descripción que no las recoge.", "",
                  "| Reto | Aciertos / elementos |", "|---|---:|"]
        lines += [f"| {k} | {a} / {n} |" for k, (a, n) in control["by_reto"].items()]
        lines.append("")
    if info["joins"]:
        lines += ["## Palabras unidas", "", "| Elemento | Unión |", "|---|---|"]
        lines += [f"| {e} | {j} |" for e, j in info["joins"]]
        lines.append("")
    if info["revisar"]:
        lines += ["## Marcados para revisar por el equipo", "", ", ".join(info["revisar"]), ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--xlsx", type=Path, default=None,
                        help="por defecto, el Insumos_Atlas_etapas*.xlsx mas nuevo de datos/plans/retos_lb/")
    parser.add_argument("--no-embed", action="store_true", help="sin traduccion ni embeddings (sin AWS)")
    args = parser.parse_args()
    xlsx = args.xlsx or retos_lb.default_xlsx()

    rows, info = build_table(xlsx)
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"-> {OUT_CSV.relative_to(REPO_ROOT)}: {info['n_elementos']} elementos, {len(rows)} filas "
          f"elemento x reto; {len(info['joins'])} uniones")

    emb_meta = control = None
    if not args.no_embed:
        texts = list(dict.fromkeys(r["texto_embebido"] for r in rows))
        es, en, emb_meta = embed(texts)
        print(f"-> {CACHE_DIR.relative_to(REPO_ROOT)}/elementos_emb.npz: {es.shape[0]} textos x {es.shape[1]}"
              f"{' (cache)' if emb_meta['cache'] else ''}")
        control = reto_control(rows, texts, es, en)
        if control:
            print(f"   control: {control['top1']:.0%} con su reto primero, {control['top3']:.0%} entre los 3 primeros")
    report = CACHE_DIR / "elementos_reporte.md"
    write_report(report, xlsx, rows, info, emb_meta, control)
    print(f"-> {report.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
