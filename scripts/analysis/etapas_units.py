#!/usr/bin/env python3
"""Etapa del ciclo de politica y tipo de aporte de cada vinculo claro unidad <-> reto.

Segundo paso sobre el cruce con los Retos del Libro Blanco (plan `retos_lb`,
ceplan_units.py --plan retos_lb). Para cada vinculo de grado 2 (relacion
clara) un modelo lee el texto de la unidad, el reto y los objetivos
prioritarios de las politicas nacionales ancladas a el, y responde:

  - etapa principal ET1-ET6 o «ninguna», y hasta dos secundarias;
  - tipo de aporte: instrumental, conceptual o «ninguna»;
  - la cita del texto de la unidad que lo justifica, y una razon breve.

Las etapas y las reglas son las del equipo del Libro Blanco (hojas «Etapas» y
«Tipo_aporte» de Insumos_Atlas_etapas), tal cual: las lee de
datos/plans/retos_lb/etapas.json y politicas_por_reto.json, que escribe
scripts/plans/retos_lb.py. Los vinculos de grado 1 no se clasifican.

Una llamada por vinculo; cache por modelo+prompt: re-ejecutar no vuelve a
pagar, y la muestra (--sample) llena la misma cache que la corrida completa.

Salidas, en salidas/topics/<dominio>/<run>/:
  08_retoslb_etapas.json            un registro por vinculo
  retoslb_etapas_por_vinculo.csv    lo mismo en tabla
  08_retoslb_etapas_cache.jsonl     respuestas del modelo
Con --sample N: solo N vinculos al azar de todos los --run, en
salidas/topics/plans/retos_lb/etapas_muestra.csv (para revisar a mano).

    source config/env.sh
    python3 scripts/analysis/etapas_units.py --sample 50 \\
        --run projects=<run> --run publications_linked=<run>
    python3 scripts/analysis/etapas_units.py \\
        --run projects=<run> --run publications_linked=<run>
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "analysis"))

import lb_aws      # noqa: E402
import lb_config   # noqa: E402
import lb_domains  # noqa: E402
import lb_plans    # noqa: E402
import lb_store    # noqa: E402
from ceplan_judge_benchmark import MAX_TEXT_CHARS, PRICES  # noqa: E402

PLAN = lb_plans.get("retos_lb")
PLAN_DIR = ROOT / "datos" / "plans" / "retos_lb"
PREFIX = PLAN.file_prefix
MODEL_ID = "us.meta.llama4-maverick-17b-instruct-v1:0"
PRICE = PRICES["llama4_maverick"]
WORKERS = 4
ETAPA_IDS = [f"ET{n}" for n in range(1, 7)]
TIPOS = ("instrumental", "conceptual", "ninguna")


# --------------------------------------------------------------------------
# Prompt
# --------------------------------------------------------------------------

def build_system(rules: dict) -> str:
    etapas = "\n".join(
        f"{e['etapa_id']} {e['nombre']}. Comprende: {e['que_comprende']} "
        f"Decision que informa: {e['decision_que_informa']} "
        f"Aportes tipicos: {e['aportes_tipicos']} "
        f"No basta: {e['no_basta']}"
        for e in rules["etapas"])
    tipo = rules["tipo_aporte"]
    reglas = "\n".join(f"- {k}: {v}" for k, v in tipo.items() if k != "respaldo")
    return (
        "Clasificas el aporte potencial de una investigacion universitaria a la politica publica "
        "del Peru. Recibes el texto de la investigacion (titulo y resumen) y un reto de politica "
        "publica con el que ya se verifico que tiene una relacion clara, junto con los objetivos "
        "prioritarios de las politicas nacionales ancladas a ese reto. Decide en que etapa del ciclo "
        "de politica publica podria servir la investigacion y que tipo de aporte hace, con estas "
        "reglas. Se trata de relevancia potencial: no supongas uso ni impacto que el texto no "
        "muestre.\n\n"
        f"ETAPAS:\n{etapas}\n\n"
        f"TIPO DE APORTE Y REGLAS:\n{reglas}\n\n"
        "COMO APLICARLAS:\n"
        "- «No basta» es excluyente: si lo unico que hay es eso, esa etapa no va.\n"
        "- ET5 pide un usuario o una intervencion publica identificable en el texto (un "
        "ministerio, un gobierno regional o local, un programa o servicio del Estado, o la "
        "poblacion que atiende). Una tecnologia o un metodo para empresas o para la industria, sin "
        "eso, no es ET5.\n"
        "- Cada etapa secundaria necesita su propio apoyo en el texto; no agregues ET2 u otra por "
        "defecto. Sin ese apoyo, etapas_secundarias es [].\n"
        "- Si la investigacion solo comparte el tema del reto y no nombra un problema publico, la "
        "etapa y el tipo de aporte son «ninguna».\n\n"
        "Responde SOLO un objeto JSON, sin texto antes ni despues, con estas claves en este orden:\n"
        '{"cita": "fragmento literal del texto de la investigacion que justifica la etapa y el tipo '
        'de aporte (\\"\\" si la etapa es ninguna)", '
        '"razon": "una oracion", '
        '"etapa_principal": "ET1".."ET6" o "ninguna", '
        '"etapas_secundarias": [hasta dos de ET1..ET6, distintas de la principal; [] si no hay], '
        '"tipo_aporte": "instrumental" | "conceptual" | "ninguna"}')


def build_user(text: str, reto: dict, politicas: list[dict]) -> str:
    if politicas:
        ctx = "\n".join(
            f"- {p['politica']}: " + " ".join(f"{o['id'].rsplit('_', 1)[-1]}. {o['texto']}"
                                               for o in p["objetivos"])
            for p in politicas)
    else:
        ctx = "(ninguna politica nacional ancla este reto)"
    return (f"INVESTIGACION:\n{text[:MAX_TEXT_CHARS]}\n\n"
            f"RETO: {reto['label']}. {reto['descripcion']}\n\n"
            f"OBJETIVOS PRIORITARIOS DE LAS POLITICAS NACIONALES DEL RETO:\n{ctx}")


def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


def parse_answer(raw: str, text: str) -> dict | None:
    """El ultimo objeto JSON valido de la respuesta, normalizado; None si no se puede leer."""
    for m in reversed(list(re.finditer(r"\{", raw))):
        end = raw.rfind("}")
        try:
            obj = json.loads(raw[m.start():end + 1])
            break
        except (json.JSONDecodeError, ValueError):
            continue
    else:
        return None
    main = str(obj.get("etapa_principal", "")).strip().upper()
    main = "ninguna" if main in ("NINGUNA", "") else main
    tipo = str(obj.get("tipo_aporte", "")).strip().lower()
    if main != "ninguna" and main not in ETAPA_IDS or tipo not in TIPOS:
        return None
    sec = [str(s).strip().upper() for s in obj.get("etapas_secundarias") or []]
    sec = [s for s in dict.fromkeys(sec) if s in ETAPA_IDS and s != main][:2]
    if main == "ninguna":
        sec = []
    cita = str(obj.get("cita") or "").strip()
    return {"etapa_principal": main, "etapas_secundarias": sec, "tipo_aporte": tipo,
            "cita": cita, "razon": str(obj.get("razon") or "").strip(),
            # la cita debe salir del texto de la unidad (regla «cita obligatoria»)
            "cita_literal": bool(cita) and _norm(cita) in _norm(text)}


# --------------------------------------------------------------------------
# LLM con cache
# --------------------------------------------------------------------------

def classify(cfg, system: str, jobs: list[dict], cache_path: Path):
    """jobs: [{key, user, text, ...}]. Devuelve {key: respuesta|None} y el uso de tokens."""
    cache = {}
    if cache_path.exists():
        for line in cache_path.open(encoding="utf-8"):
            row = json.loads(line)
            cache[row["key"]] = row
    lock = threading.Lock()
    usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "failed": 0}

    def work(job):
        key = hashlib.sha256(f"{MODEL_ID}\n{system}\n{job['user']}".encode()).hexdigest()[:24]
        if key in cache and cache[key]["answer"] is not None:
            return job["id"], cache[key]["answer"]
        client = lb_aws.BedrockClient(cfg)
        answer, raw, used = None, "", [0, 0]
        for _attempt in range(2):  # un reintento si la respuesta no se pudo leer
            raw = client.converse(system, job["user"], model_id=MODEL_ID, max_tokens=1024)
            used[0] += client.last_usage["input_tokens"]
            used[1] += client.last_usage["output_tokens"]
            answer = parse_answer(raw, job["text"])
            if answer is not None:
                break
        with lock:
            usage["calls"] += 1
            usage["input_tokens"] += used[0]
            usage["output_tokens"] += used[1]
            usage["failed"] += answer is None
            with cache_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"key": key, "id": job["id"], "model": MODEL_ID,
                                         "answer": answer, "raw": raw[-1500:]},
                                        ensure_ascii=False) + "\n")
            if usage["calls"] % 100 == 0:
                print(f"    {usage['calls']} llamadas nuevas...")
        return job["id"], answer

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = dict(pool.map(work, jobs))
    usage["usd"] = (usage["input_tokens"] * PRICE[0] + usage["output_tokens"] * PRICE[1]) / 1e6
    return results, usage


# --------------------------------------------------------------------------
# Vinculos
# --------------------------------------------------------------------------

def load_links(cfg, domain: str, run_id: str, retos: dict, politicas: dict) -> list[dict]:
    """Los vinculos de grado 2 de una corrida con el plan retos_lb, listos para el prompt."""
    out_dir = ROOT / "salidas" / "topics" / domain / run_id
    cross = out_dir / f"07_{PREFIX}_units.json"
    if not cross.exists():
        raise SystemExit(f"No existe {cross.relative_to(ROOT)}: correr antes "
                         f"ceplan_units.py --plan retos_lb --run {domain}={run_id}")
    payload = json.loads(cross.read_text(encoding="utf-8"))
    units = {u["unit_id"]: u for u in lb_store.open_store(cfg, domain, run_id).read_units()}
    links = []
    for unit_id, u in payload["units"].items():
        for s in u["subs"]:
            if s["grade"] != 2:
                continue
            text = units[unit_id]["text"]
            links.append({
                "id": f"{domain}|{unit_id}|{s['sub_id']}", "domain": domain, "run": run_id,
                "unit_id": unit_id, "title": u.get("title", ""), "reto_id": s["sub_id"],
                "reto": retos[s["sub_id"]]["label"], "sim": s["sim"], "text": text,
                "user": build_user(text, retos[s["sub_id"]], politicas[s["sub_id"]])})
    return links


CSV_FIELDS = ["domain", "unit_id", "title", "reto_id", "reto", "etapa_principal",
              "etapas_secundarias", "tipo_aporte", "cita_literal", "cita", "razon"]


def csv_row(link: dict, ans: dict | None) -> dict:
    row = {k: link[k] for k in ("domain", "unit_id", "title", "reto_id", "reto")}
    if ans is None:
        return row | {"etapa_principal": "verificacion_fallida"}
    return row | {k: ans[k] for k in ("etapa_principal", "tipo_aporte", "cita", "razon")} | {
        "etapas_secundarias": "; ".join(ans["etapas_secundarias"]),
        "cita_literal": "sí" if ans["cita_literal"] else "no"}


def summary(links: list[dict], results: dict) -> list[str]:
    answers = [results.get(l["id"]) for l in links]
    ok = [a for a in answers if a]
    main = Counter(a["etapa_principal"] for a in ok)
    tipo = Counter(a["tipo_aporte"] for a in ok)
    sec = Counter(s for a in ok for s in a["etapas_secundarias"])
    with_cita = [a for a in ok if a["etapa_principal"] != "ninguna"]
    n = max(len(ok), 1)
    return [
        f"  vinculos de grado 2: {len(links)}; clasificados: {len(ok)}; "
        f"ilegibles: {len(answers) - len(ok)}",
        "  etapa principal: " + ", ".join(f"{k} {main.get(k, 0)} ({main.get(k, 0) / n:.0%})"
                                         for k in ETAPA_IDS + ["ninguna"]),
        "  etapas secundarias: " + ", ".join(f"{k} {sec.get(k, 0)}" for k in ETAPA_IDS),
        "  tipo de aporte: " + ", ".join(f"{k} {tipo.get(k, 0)} ({tipo.get(k, 0) / n:.0%})"
                                         for k in TIPOS),
        f"  cita literal (con etapa): {sum(a['cita_literal'] for a in with_cita)}"
        f"/{len(with_cita)}"]


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="append", required=True, metavar="DOMINIO=RUN_ID")
    parser.add_argument("--sample", type=int, help="Solo N vinculos al azar (para revisar a mano).")
    parser.add_argument("--seed", type=int, default=20261216)
    parser.add_argument("--dry-run", action="store_true",
                        help="Solo cuenta vinculos y estima el costo; no llama al LLM.")
    args = parser.parse_args()
    runs = [pair.partition("=")[::2] for pair in args.run]

    cfg = lb_config.load()
    rules = json.loads((PLAN_DIR / "etapas.json").read_text(encoding="utf-8"))
    politicas = json.loads((PLAN_DIR / "politicas_por_reto.json").read_text(encoding="utf-8"))
    with (PLAN_DIR / "policies.csv").open(encoding="utf-8-sig", newline="") as h:
        retos = {r["policy_id"]: r for r in csv.DictReader(h)}
    system = build_system(rules)

    by_run = {(d, r): load_links(cfg, d, r, retos, politicas) for d, r in runs}
    for (d, r), links in by_run.items():
        print(f"{d} ({r}): {len(links)} vinculos de grado 2")

    if args.dry_run or args.sample:
        pool = [l for links in by_run.values() for l in links]
        chosen = (random.Random(args.seed).sample(pool, min(args.sample, len(pool)))
                  if args.sample else pool)
        # ~4 caracteres por token; la salida, ~150 tokens por vinculo
        tok_in = sum(len(system) + len(l["user"]) for l in chosen) / 4
        usd = (tok_in * PRICE[0] + len(chosen) * 150 * PRICE[1]) / 1e6
        print(f"Estimado para {len(chosen)} vinculos: ~{tok_in / 1e6:.2f} M tokens de entrada, "
              f"~USD {usd:.2f}")
        if args.dry_run:
            return
        # la cache de cada vinculo va en su corrida, la misma que usa la corrida completa
        results, total = {}, Counter()
        for (d, r), _links in by_run.items():
            mine = [l for l in chosen if (l["domain"], l["run"]) == (d, r)]
            if not mine:
                continue
            res, usage = classify(cfg, system, mine, ROOT / "salidas" / "topics" / d / r /
                                  f"08_{PREFIX}_etapas_cache.jsonl")
            results.update(res)
            total.update(usage)
        print(f"  LLM: {total['calls']} llamadas nuevas, ~USD {total['usd']:.3f}")
        print("\n".join(summary(chosen, results)))
        out = PLAN.cache_dir / "etapas_muestra.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8-sig", newline="") as h:
            w = csv.DictWriter(h, fieldnames=CSV_FIELDS)
            w.writeheader()
            w.writerows(csv_row(l, results.get(l["id"])) for l in chosen)
        print(f"-> {out.relative_to(ROOT)}")
        return

    for (d, r), links in by_run.items():
        print(f"\n=== {d} ({r}) ===")
        out_dir = ROOT / "salidas" / "topics" / d / r
        results, usage = classify(cfg, system, links, out_dir / f"08_{PREFIX}_etapas_cache.jsonl")
        print(f"  LLM: {usage['calls']} llamadas nuevas ({len(links) - usage['calls']} desde cache), "
              f"{usage['input_tokens']:,} / {usage['output_tokens']:,} tokens, ~USD {usage['usd']:.3f}")
        lines = summary(links, results)
        print("\n".join(lines))
        records = [{k: l[k] for k in ("unit_id", "title", "reto_id", "reto", "sim")}
                   | {"status": "clasificado" if results.get(l["id"]) else "verificacion_fallida"}
                   | (results.get(l["id"]) or {})
                   for l in links]
        (out_dir / f"08_{PREFIX}_etapas.json").write_text(json.dumps({
            "domain": d, "run": r, "plan": PLAN.key, "model": MODEL_ID, "min_grade": 2,
            "usage": usage, "summary": lines, "links": records}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        with (out_dir / f"{PREFIX}_etapas_por_vinculo.csv").open("w", encoding="utf-8-sig",
                                                                  newline="") as h:
            w = csv.DictWriter(h, fieldnames=CSV_FIELDS)
            w.writeheader()
            w.writerows(csv_row(l, results.get(l["id"])) for l in links)
        print(f"  -> {out_dir.relative_to(ROOT)}/08_{PREFIX}_etapas.json, "
              f"{PREFIX}_etapas_por_vinculo.csv")


if __name__ == "__main__":
    main()
