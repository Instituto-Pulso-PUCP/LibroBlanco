#!/usr/bin/env python3
"""Genera el Atlas Temático: explorador HTML de la cuantificacion bidireccional.

Lee los resultados de RDS (o del store local) de las corridas de UN dataset
y los escribe como un archivo de datos que carga la pagina de `templates/atlas/`
(armada por atlas_page.py).
Para cambiar el diseño o el texto comun, editar esa plantilla; el texto propio
de cada dataset (institucion, universos, plan nacional) esta en
atlas_profiles.py. El HTML publicado es una salida, no una fuente que haya que
editar a mano.

    python scripts/analysis/build_atlas.py \
        --run projects=full-proj-20261018 \
        --run publications_linked=publications_linked-20261018
    python scripts/analysis/build_atlas.py \
        --run ecotec_projects=ecotec-proj-20261028 \
        --run ecotec_publications=ecotec-pubs-20261028

El dataset sale de los dominios (lb_domains.Domain.dataset). Los planes son
todos los de atlas_profiles.PLANS con los que ya se cruzo alguna de las corridas
(scripts/analysis/ceplan_units.py --plan ...: el archivo 07_<prefijo>_units.json
de la corrida); se abre primero el plan por defecto de los dominios. Salidas:

    salidas/topics/atlas/index.html        la pagina, con selector de dataset y de plan
    salidas/topics/atlas/datasets.json     que datasets y planes hay (se actualiza, no se pisa)
    salidas/topics/atlas/data/<id>.json    numeros y textos de un dataset, sin los planes
    salidas/topics/atlas/data/<id>/<plan>.json
                                           cruce de ese dataset con un plan; la pagina lo
                                           carga cuando se elige el plan
    salidas/topics/atlas_<id>.html         archivo unico con ese dataset y todos sus planes
                                           incrustados, para abrir sin servidor (sin selector
                                           de dataset)

Publicar en el servidor (nginx, http://44.195.204.129/): deploy_atlas.sh, ver
docs/servidor_atlas.md. Para ver la carpeta en local: serve_atlas.py. Abierta
desde el disco, el navegador no deja que index.html lea data/: usar el
archivo unico.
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

import lb_cluster    # noqa: E402
import lb_config     # noqa: E402
import lb_coverage   # noqa: E402
import lb_domains    # noqa: E402
import lb_membership # noqa: E402
import lb_plans      # noqa: E402
import lb_store      # noqa: E402

import atlas_page      # noqa: E402
import atlas_profiles  # noqa: E402

DEFAULT_OUT_DIR = ROOT / "salidas" / "topics" / "atlas"


def decompose(cfg, store, unit_id, topics):
    """Rehace, solo para la unidad del ejemplo, las dos mitades de su fila.

    La pagina afirma que la fila de afinidades no la escribe el LLM sino una
    mezcla 70/30. Esto lo demuestra con los numeros de la propia corrida en vez
    de pedir que se crea: se recalcula la mitad de extraccion y la mitad de
    similitud por separado, con los mismos parametros de la etapa 04.
    """
    alpha = float(cfg.get("quantification.hybrid_alpha", 0.7))
    top_k = int(cfg.get("quantification.similarity_top_k", 8))
    floor = float(cfg.get("quantification.similarity_floor", 0.30))
    power = float(cfg.get("quantification.similarity_power", 3.0))

    extracted = store.read_extracted_topics()
    llm = []
    ext_rows = []
    for entry in store.read_topic_map():
        if str(entry["unit_id"]) != str(unit_id):
            continue
        record = extracted[entry["extracted_index"]]
        ext_rows.append({"unit_id": unit_id, "topic_id": entry["topic_id"],
                         "confidence": record.get("confidence", 0.0)})
        llm.append({"c": round(float(record.get("confidence") or 0), 2),
                    "t": record["topic"],
                    "tid": entry["topic_id"]})
    llm.sort(key=lambda x: -x["c"])
    extraction = lb_membership.row_normalize(
        lb_membership.affinity_from_extraction(ext_rows))

    centroids = {t: topics[t]["centroid"] for t in topics if topics[t].get("centroid")}
    vector = None
    for row in store.read_unit_embeddings():
        if str(row["unit_id"]) == str(unit_id):
            vector = row["embedding"]
            break
    if vector is None or not centroids:
        return {}
    cosines = lb_cluster.similarity_matrix({str(unit_id): vector}, centroids, top_k=top_k)
    raw = {r["topic_id"]: r["score"] for r in cosines}
    similarity = lb_membership.row_normalize(
        lb_membership.affinity_from_similarity(cosines, top_k=top_k, floor=floor, power=power))
    blend = lb_membership.blend_affinities(extraction, similarity, alpha=alpha)

    comp = []
    for (_u, tid), w in sorted(blend.items(), key=lambda kv: -kv[1]):
        comp.append({"t": topics.get(tid, {}).get("label", tid),
                     "cos": round(raw.get(tid, 0.0), 4),
                     "e": round(extraction.get((str(unit_id), tid), 0.0), 4),
                     "s": round(similarity.get((str(unit_id), tid), 0.0), 4),
                     "w": round(w, 4)})
    return {"alpha": alpha, "k": top_k, "floor": floor, "power": power,
            "llm": llm, "comp": comp,
            "nllm": len({r["topic_id"] for r in ext_rows})}


def examples(cfg, store, rows, topics, units, raw_topics):
    """Celdas reales de esta corrida para el ejemplo de la pestana de metodologia.

    Se eligen solas. Escritas a mano, cada renormalizacion las dejaria
    desfasadas sin que nadie lo note: la pagina seguiria mostrando numeros de
    una corrida que ya no existe.
    """
    if not rows:
        return {}
    by_unit, by_topic = {}, {}
    for r in rows:
        by_unit.setdefault(r["unit_id"], []).append(r)
        by_topic.setdefault(r["topic_id"], []).append(r)

    def size(topic_id):
        return topics.get(topic_id, {}).get("eq", 0) or 0

    def describe(r):
        siblings = sorted(by_unit[r["unit_id"]], key=lambda x: -x["affinity"])
        return {
            "uid": r["unit_id"],
            "u": units.get(r["unit_id"], {}).get("t") or r["unit_id"],
            "tid": r["topic_id"],
            "t": topics.get(r["topic_id"], {}).get("l", r["topic_id"]),
            "aff": round(r["affinity"], 4),
            "row": [round(x["affinity"], 4) for x in siblings[:8]],
            "nrow": len(siblings),
            "rowsum": round(sum(x["affinity"] for x in siblings), 4),
            "c": round(r["containment"], 4),
            "k": round(r["contribution"], 5),
            "eq": round(size(r["topic_id"]), 2),
            "nt": len(by_topic[r["topic_id"]]),
        }

    # Ejemplo principal: la celda mas concentrada de la corrida, pero de una
    # unidad con varios temas y de un tema que varias unidades tocan; si no,
    # el ejemplo saldria degenerado (una fila de un solo numero).
    def ok(r):
        return len(by_unit[r["unit_id"]]) >= 4 and len(by_topic[r["topic_id"]]) >= 8
    pool = [r for r in rows if ok(r)] or rows
    main = max(pool, key=lambda r: (r["containment"], -len(r["unit_id"])))

    # Par de contraste: misma pregunta, dos tamanos de tema.
    sizes = sorted((size(t) for t in by_topic), reverse=True)
    big_cut = sizes[max(len(sizes) // 20, 0)] if sizes else 0
    big_pool = [r for r in rows if size(r["topic_id"]) >= big_cut] or rows
    big = max(big_pool, key=lambda r: r["containment"])
    # El contraste solo dice algo si el tema chico lo tocan varias unidades: un
    # tema de una sola unidad da 100 % de aporte por definicion, no por medida.
    small_pool = [r for r in rows
                  if r["containment"] < 0.3 and len(by_topic[r["topic_id"]]) >= 5] or rows
    small = max(small_pool, key=lambda r: r["contribution"])
    main_cell = describe(main)
    main_cell["parts"] = decompose(cfg, store, main["unit_id"], raw_topics)
    return {"main": main_cell, "big": describe(big), "small": describe(small)}


def ceplan_block(domain: str, run_id: str, plan_key: str) -> dict | None:
    """Cruce unidad <-> hoja de un plan (scripts/analysis/ceplan_units.py), si
    ya se corrio para este run y este plan. Sin ese archivo la pestaña del plan
    muestra un aviso en vez de romperse: el cruce es aparte, no una etapa
    obligatoria del pipeline.

    Formato compacto: ``subs[sid] = {l, t, o, cov, n, n2, eq}`` y
    ``units[uid] = [[sid, grado, contencion, contribucion], ...]`` con todos
    los vinculos confirmados ordenados por contencion; ``top`` dice cuantos se
    listan por unidad."""
    prefix = lb_plans.get(plan_key).file_prefix
    path = ROOT / "salidas" / "topics" / domain / run_id / f"07_{prefix}_units.json"
    if not path.exists():
        return None
    p = json.loads(path.read_text(encoding="utf-8"))
    subs = {sid: {"l": v["label"], "t": v["tema"], "o": v["on"], "cov": v["coverage"],
                  "n": v["num_units"], "n2": v["num_grade2"],
                  "eq": round(v["units_equivalent"], 2)}
            for sid, v in p["subtematicas"].items()}
    units, status = {}, {}
    for uid, u in p["units"].items():
        status[uid] = u["status"]
        if u["subs"]:
            units[uid] = [[s["sub_id"], s["grade"], s["containment"], s["contribution"]]
                          for s in u["subs"]]
    pr = p["params"]
    return {"subs": subs, "units": units, "status": status, "on": p["on_labels"],
            "byOn": {k: round(v, 2) for k, v in p["by_on"].items()},
            "sc": p["status_counts"], "links": p["links_by_grade"],
            "top": pr["top_n"], "model": pr["judge_model_id"],
            "judge": atlas_profiles.MODEL_NAMES.get(pr["judge_model_id"], pr["judge_model_id"]),
            "floor": pr["floor"],
            "minG2": pr["developed_min_grade2"]}


GROUND_TRUTH_CSV = ROOT / "salidas" / "07_project_publication_ground_truth.csv"


def publication_years() -> dict[str, int]:
    """Año de cada publicacion, para el filtro de años de la pagina.

    El CSV de publications_linked no trae año (y la tabla `units` lo deja en
    NULL), asi que se completa aparte: primero el catalogo maestro por
    publication_id; para los ids `gt_<proyecto>_<cod_prod>` (resultados que no
    cruzaron al maestro) el año declarado en PULSO y, si falta, el de OpenAlex."""
    years = {}
    for r in lb_domains.read_source(lb_domains.get("publications")):
        y = lb_domains.clean_year(r.get("year"))
        if y:
            years[str(r["publication_id"])] = y
    if GROUND_TRUTH_CSV.exists():
        with GROUND_TRUTH_CSV.open(encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                key = f"gt_{r.get('project_id', '')}_{r.get('cod_prod', '')}"
                y = (lb_domains.clean_year(r.get("result_year"))
                     or lb_domains.clean_year(r.get("openalex_publication_year")))
                if y and key not in years:
                    years[key] = y
    return years


def collect(cfg, domain: str, run_id: str) -> dict:
    store = lb_store.open_store(cfg, domain, run_id)
    raw_topics = {t["topic_id"]: t for t in store.read_topics()}
    topics = {t["topic_id"]: {"l": t["label"], "d": t.get("description") or "",
                              "v": t.get("num_variants") or 0}
              for t in raw_topics.values()}
    unit_metrics, topic_metrics, partition = store.read_metrics()
    for tid, m in topic_metrics.items():
        if tid in topics:
            topics[tid].update({
                "eq": round(m["units_equivalent"] or 0, 2),
                "n": m["num_units"],
                "sh": round(m["share_of_corpus"] or 0, 5),
                "eff": round(m["effective_units"] or 0, 1)})
    units = {}
    for u in store.read_units():
        units[u["unit_id"]] = {"t": (u.get("title") or "")[:170],
                               "g": (u.get("grouping") or "")[:60],
                               "y": u.get("year")}
    spec = lb_domains.get(domain)
    if spec.dataset == "pucp" and spec.kind == "publications":
        years = publication_years()
        for uid, u in units.items():
            if not u["y"]:
                u["y"] = years.get(str(uid))
    for uid, m in unit_metrics.items():
        if uid in units:
            units[uid].update({"eff": round(m.get("effective_topics") or 0, 2),
                               "top": m.get("top_topic_id")})
    rows = store.read_membership()
    cells = [[r["unit_id"], r["topic_id"], round(r["containment"], 4), round(r["contribution"], 5)]
             for r in rows]
    cells.sort(key=lambda c: (c[0], -c[2]))
    side = partition.get("unit_side") or {}
    return {"run": run_id,
            "topics": topics, "units": units, "cells": cells,
            "ex": examples(cfg, store, rows, topics, units, raw_topics),
            "pc": round(side.get("partition_coefficient") or 0, 4),
            "pcn": round(side.get("partition_coefficient_normalized") or 0, 4),
            "pen": round(side.get("partition_entropy_normalized") or 0, 4),
            "mt": round(partition.get("mean_effective_topics_per_unit") or 0, 2),
            "mu": round(partition.get("mean_effective_units_per_topic") or 0, 1),
            "nu": partition.get("num_units_in_partition") or len(units),
            "nt": partition.get("num_topics_in_partition") or len(topics)}


def plan_blocks(runs: dict[str, str]) -> tuple[dict[str, dict], str]:
    """({plan: {dominio: bloque | None}}, plan por defecto) para estas corridas.

    Entran los planes de atlas_profiles.PLANS con el cruce hecho para al menos
    una corrida, en ese orden, y siempre el plan por defecto de los dominios
    (aunque no tenga cruce: la pestaña lo avisa)."""
    default = lb_domains.get(next(iter(runs))).plan
    out = {}
    for key in atlas_profiles.PLANS:
        blocks = {d: ceplan_block(d, run_id, key) for d, run_id in runs.items()}
        if key == default or any(blocks.values()):
            out[key] = blocks
    for key in sorted(set(lb_plans.PLANS) - set(atlas_profiles.PLANS)):
        prefix = lb_plans.get(key).file_prefix
        if any((ROOT / "salidas" / "topics" / d / r / f"07_{prefix}_units.json").exists()
               for d, r in runs.items()):
            print(f"  aviso: hay cruce con el plan {key!r} pero no esta en atlas_profiles.PLANS; "
                  "no se muestra.")
    return out, default


def coverage(domain: str, run_unit_ids: set[str] | None = None) -> dict:
    """Tasas de llenado de las columnas embebidas, para la pestaña de metodología.

    Se calcula sobre la poblacion YA filtrada por el universo minimo
    declarado (lb_domains.filter_min_requirements): antes de que ese filtro
    existiera esto se calculaba sobre TODAS las filas del CSV de origen, asi
    que las tasas de llenado mostradas no correspondian a la corrida real.

    Si se pasa ``run_unit_ids`` (los unit_id que de verdad estan en la
    corrida que se esta mostrando), se usa eso en vez de recalcular con la
    definicion VIGENTE de ``qualifying_project_ids()`` -- esa definicion
    cambia con el tiempo (p.ej. el cambio de criterio de proyectos en
    2026-09-29 movio, de paso, cuantas publicaciones_linked "califican" hoy,
    aunque la corrida `publications_linked-308` ya construida no cambio de
    unidades). Sin esto, un dominio que no se vuelve a correr podria mostrar
    una tabla de cobertura que ya no corresponde a su propia corrida.
    """
    spec = lb_domains.get(domain)
    raw_rows = lb_domains.read_source(spec)
    if run_unit_ids is not None:
        rows = [r for r in raw_rows if lb_domains.clean_value(r.get(spec.id_column)) in run_unit_ids]
        # Una publicacion declarada por dos proyectos tiene dos filas, y puede
        # que solo una consiguiera resumen (2026-10-18: la 6014). La unidad se
        # armo con la fila que cumple el minimo; la otra no debe contar en la
        # tabla de llenado. Solo se quita una fila si otra con su id cumple.
        passing, _ = lb_domains.filter_min_requirements(spec, rows)
        ok_ids = {lb_domains.clean_value(r.get(spec.id_column)) for r in passing}
        passing_ids = {id(r) for r in passing}
        rows = [r for r in rows if id(r) in passing_ids
                or lb_domains.clean_value(r.get(spec.id_column)) not in ok_ids]
        dropped_min_req = len(raw_rows) - len(rows)
    else:
        rows, dropped_min_req = lb_domains.filter_min_requirements(spec, raw_rows)
    units, dropped = lb_domains.to_units(spec, rows, 6000)
    if run_unit_ids is not None:
        # to_units() no deduplica por unit_id (eso lo hace el upsert a la
        # tabla `units`, con (dominio, unit_id) como llave); sin este paso
        # las filas de origen con id duplicado (p.ej. una publicacion
        # declarada por dos proyectos) se contarian dos veces aqui aunque en
        # la corrida real cuenten una sola.
        dedup = {}
        for u in units:
            dedup[u["unit_id"]] = u
        units = list(dedup.values())
    report = lb_coverage.build(spec, rows, units, dropped)
    cols = [{"n": c["column_name"], "f": round(c["fill_rate"], 4),
             "r": c["rows_filled"], "aux": c["column_name"].startswith("aux:")}
            for c in report["columns"] if c["used_in_embedding"]]
    cols.sort(key=lambda c: -c["f"])
    return {"src": spec.source_csv.name, "rows": report["rows_in_source"],
            "units": report["units_built"], "dropped": report["units_dropped"],
            "chars": report["text_chars"], "cols": cols, "req": spec.required_any,
            # Idioma del texto de las unidades (lb_lang), para «Datos de origen».
            "langs": report["languages"],
            "raw_rows": len(raw_rows), "dropped_min_req": dropped_min_req,
            # Embudo de «Datos de origen», contado sobre la corrida que se
            # muestra para que no quede desactualizado cuando cambia el
            # universo (p.ej. 2026-10-11: 646 -> 653 proyectos).
            "prov": atlas_profiles.provenance(spec.dataset, domain, raw_rows, rows, len(units))}


def write_page(path: Path, bundle) -> int:
    """La pagina con `bundle` incrustado (None = la pagina carga datasets.json)."""
    html = atlas_page.render(bundle)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return len(html)


def update_manifest(path: Path, entry: dict):
    """datasets.json: una entrada por dataset, en el orden de
    atlas_profiles.DATASETS. Construir un dataset no borra los demas."""
    entries = json.loads(path.read_text(encoding="utf-8"))["datasets"] if path.exists() else []
    entries = [e for e in entries if e["id"] != entry["id"]] + [entry]
    order = list(atlas_profiles.DATASETS)
    entries.sort(key=lambda e: order.index(e["id"]) if e["id"] in order else len(order))
    path.write_text(json.dumps({"datasets": entries}, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="append", required=True, metavar="DOMINIO=RUN_ID",
                        help="Se puede repetir: --run projects=full-proj-975")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()

    runs = {}
    for pair in args.run:
        domain, _, run_id = pair.partition("=")
        if not run_id:
            raise SystemExit(f"--run mal formado: {pair!r}. Formato: dominio=run_id")
        runs[domain] = run_id
    specs = [lb_domains.get(d) for d in runs]
    datasets = {s.dataset for s in specs}
    if len(datasets) != 1:
        raise SystemExit(f"Un atlas por dataset: estas corridas mezclan {sorted(datasets)}. "
                         "Correr una vez por dataset.")
    dataset = datasets.pop()

    cfg = lb_config.load()
    data, method = {}, {}
    for domain, run_id in runs.items():
        data[domain] = collect(cfg, domain, run_id)
        method[domain] = coverage(domain, set(data[domain]["units"].keys()))
        print(f"  {domain:22s} {len(data[domain]['topics'])} temas · "
              f"{len(data[domain]['units'])} unidades · {len(data[domain]['cells']):,} celdas")

    plans, default = plan_blocks(runs)
    for key, blocks in plans.items():
        crossed = [d for d, b in blocks.items() if b]
        print(f"  plan {key:14s} " + (", ".join(crossed) if crossed else "sin cruce todavia")
              + (" (por defecto)" if key == default else ""))
    profile = atlas_profiles.page_profile(dataset, list(runs),
                                          [lb_plans.get(k) for k in plans], default)
    bundle = {"profile": profile, "data": data, "method": method}

    def dump(path: Path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    out = args.out_dir.resolve()
    data_path = out / "data" / f"{dataset}.json"
    dump(data_path, bundle)
    plan_dir = out / "data" / dataset
    for key, blocks in plans.items():
        dump(plan_dir / f"{key}.json", blocks)
    for stale in plan_dir.glob("*.json"):
        if stale.stem not in plans:
            stale.unlink()
    # domains y plan_names: con ellos la pagina arma sus dos selectores
    # (investigacion x retos) sin bajar los datos de cada dataset.
    update_manifest(out / "datasets.json", {
        "id": dataset, "label": profile["label"], "title": profile["title"], "runs": runs,
        "domains": {d: profile["domains"][d]["tab"] for d in runs},
        "plans": list(plans), "plan": default,
        "plan_names": {k: profile["plans"][k].get("title") or profile["plans"][k]["short"] for k in plans},
        "built": datetime.date.today().isoformat()})
    write_page(out / "index.html", None)
    standalone = out.parent / f"atlas_{dataset}.html"
    size = write_page(standalone, {**bundle, "plans": plans})

    def rel(path: Path) -> Path:
        return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    print(f"\n-> {rel(data_path)}  ({data_path.stat().st_size/1e6:.2f} MB)")
    print(f"-> {rel(plan_dir)}/ (" + ", ".join(k + ".json" for k in plans) + ")")
    print(f"-> {rel(out / 'index.html')} + datasets.json")
    print(f"-> {rel(standalone)}  ({size/1e6:.2f} MB, archivo unico)")
    print("Publicar en el servidor: ./scripts/analysis/deploy_atlas.sh (docs/servidor_atlas.md).")


if __name__ == "__main__":
    main()
