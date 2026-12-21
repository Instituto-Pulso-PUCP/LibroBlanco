#!/usr/bin/env python3
"""Paso 3 de LibroBlancoGabriel: etapa del ciclo de politica por par unidad x elemento.

Diseño de Gabriel Riega (datos/plans/retos_lb/DISENO_INSUMOS_HARVEY_v1.md, §5.1
y §5.2): la etapa se asigna al PAR investigacion x elemento de politica, no a la
investigacion sola ni al reto. La misma investigacion puede quedar en etapas
distintas frente a dos elementos. Pregunta que decide la etapa: ¿que decision
publica alimenta el resultado de esta investigacion, frente a este elemento?

Entrada: los pares de confianza alta del paso 2 (scripts/analysis/
elementos_units.py -> pares.csv). Para cada par el juez (Llama 4 Maverick, el
mismo de los cruces, temperatura 0) responde:
  - la decision publica que alimenta (sin decision no hay etapa);
  - etapa principal ET1-ET6 o «ninguna», y hasta dos secundarias;
  - tipo de aporte: instrumental, conceptual o «ninguna»;
  - una cita literal de la investigacion y una del elemento, una razon y una
    confianza.
Las etapas y las reglas son las del equipo del Libro Blanco, tal cual
(datos/plans/retos_lb/etapas.json, de las hojas «Etapas» y «Tipo_aporte»).

Pruebas de §5.4 en la misma pasada:
  estabilidad    --sample-tests N pares con la pregunta redactada de otra
                 forma; deberia salir la misma etapa principal.
  discriminacion las investigaciones con pares en dos o mas politicas: ¿la
                 etapa cambia segun el elemento, o es siempre la misma?
  reparto        pares por etapa (ET3 y ET4 deberian quedar casi vacias).
  citas          literales en los dos lados.

    source config/env.sh
    python3 scripts/analysis/etapas_pares.py --pares elementos_par2_R09_R05_R18 --dry-run \\
        --run projects=full-proj-20261018 --run publications_linked=publications_linked-20261018

Salidas en salidas/topics/plans/retos_lb/<pares>/etapas/:
  etapas_por_par.csv, pruebas.json, reporte.md
  (cache del juez: salidas/topics/plans/retos_lb/etapas_pares_cache.jsonl)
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
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "analysis"))

import lb_aws      # noqa: E402
import lb_config   # noqa: E402
import lb_plans    # noqa: E402
import lb_store    # noqa: E402
from ceplan_judge_benchmark import MAX_TEXT_CHARS, PRICES  # noqa: E402

PLAN = lb_plans.get("retos_lb")
PLAN_DIR = ROOT / "datos" / "plans" / "retos_lb"
CACHE_DIR = PLAN.cache_dir
MODEL_ID = "us.meta.llama4-maverick-17b-instruct-v1:0"
TEMPERATURE = 0.0
PRICE = PRICES["llama4_maverick"]
WORKERS = 4
ETAPA_IDS = [f"ET{n}" for n in range(1, 7)]
TIPOS = ("instrumental", "conceptual", "ninguna")
CONFIANZAS = ("alta", "media", "baja")


# --------------------------------------------------------------------------
# Prompt
# --------------------------------------------------------------------------

def rules_block(rules: dict) -> str:
    etapas = "\n".join(
        f"{e['etapa_id']} {e['nombre']}. Comprende: {e['que_comprende']} "
        f"Decision que informa: {e['decision_que_informa']} "
        f"Aportes tipicos: {e['aportes_tipicos']} No basta: {e['no_basta']}"
        for e in rules["etapas"])
    reglas = "\n".join(f"- {k}: {v}" for k, v in rules["tipo_aporte"].items() if k != "respaldo")
    return (
        f"ETAPAS:\n{etapas}\n\n"
        f"TIPO DE APORTE Y REGLAS:\n{reglas}\n\n"
        "COMO APLICARLAS:\n"
        "- Primero nombra la decision publica concreta que alimenta el resultado, frente a ESTE "
        "elemento (quien decide y que decide). La etapa es la de esa decision. Sin una decision "
        "nombrable, la etapa y el tipo de aporte son «ninguna».\n"
        "- La etapa depende del elemento: la misma investigacion puede servir para diagnosticar un "
        "problema frente a un objetivo y para prestar mejor un servicio frente a otro.\n"
        "- «No basta» es excluyente: si lo unico que hay es eso, esa etapa no va.\n"
        "- ET3 y ET4 solo si el texto de la investigacion habla de planes o de gasto publico.\n"
        "- ET6 solo si la investigacion evalua una intervencion publica en marcha o ejecutada; "
        "evaluar antes de aplicar (simulacion, escenarios, comparar opciones) es ET2.\n"
        "- Cada etapa secundaria necesita su propio apoyo en el texto; sin el, [].\n"
        "- Las citas se copian tal cual: UN solo fragmento contiguo, en el idioma original del texto "
        "(si el resumen esta en ingles, la cita va en ingles), sin traducir, sin resumir y sin «...».\n\n"
        "Responde SOLO un objeto JSON, sin texto antes ni despues, con estas claves en este orden:\n"
        '{"decision": "quien decide y que decide (\\"\\" si ninguna)", '
        '"etapa_principal": "ET1".."ET6" o "ninguna", '
        '"etapas_secundarias": [hasta dos de ET1..ET6 distintas de la principal; [] si no hay], '
        '"tipo_aporte": "instrumental" | "conceptual" | "ninguna", '
        '"cita_investigacion": "fragmento literal y contiguo del texto de la investigacion", '
        '"cita_elemento": "fragmento literal y contiguo del texto del elemento", '
        '"razon": "una oracion", "confianza": "alta" | "media" | "baja"}')


def build_system(rules: dict, alt: bool = False) -> str:
    if alt:  # la misma tarea redactada de otra forma: prueba de estabilidad
        intro = (
            "Tu tarea: dado el resultado de una investigacion de una universidad peruana y un objetivo "
            "o servicio de una politica nacional al que ya se juzgo que podria servir, decide en que "
            "momento del ciclo de esa politica entraria el resultado. Pregunta guia: ¿que decision de "
            "quien conduce este objetivo o servicio cambiaria? Juzga solo lo que el texto muestra.\n\n")
    else:
        intro = (
            "Clasificas el aporte potencial de una investigacion universitaria a una politica publica "
            "del Peru. Recibes el texto de la investigacion (titulo y resumen) y un elemento concreto de "
            "una politica nacional (un objetivo prioritario o un servicio) con el que ya se verifico que "
            "la investigacion podria servir. Decide en que etapa del ciclo de politica publica, frente a "
            "ese elemento, podria servir el resultado, y que tipo de aporte hace. Se trata de relevancia "
            "potencial: no supongas uso ni impacto que el texto no muestre.\n\n")
    return intro + rules_block(rules)


def build_user(text: str, p: dict) -> str:
    extra = "".join(f"\n{k}: {p[f]}" for k, f in (("Atiende a", "usuario"),
                                                  ("Lo presta", "entidad_proveedora")) if p.get(f))
    return (f"INVESTIGACION:\n{text[:MAX_TEXT_CHARS]}\n\n"
            f"ELEMENTO DE POLITICA ({p['tipo']}):\n{p['texto_elemento']}\n"
            f"Politica: {p['politica']}{extra}")


def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


def is_literal(quote: str, text: str) -> bool:
    """La cita sale del texto. Acepta fragmentos unidos con «...» solo si cada
    uno es literal (la primera pasada los unia aunque el prompt pedia un
    fragmento contiguo)."""
    frags = [_norm(f) for f in re.split(r"\.\.\.|…", quote) if _norm(f)]
    target = _norm(text)
    return bool(frags) and all(f in target for f in frags)


def parse_answer(raw: str, text: str, element_text: str) -> dict | None:
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        obj = json.loads(raw[start:end + 1])
    except (json.JSONDecodeError, ValueError):
        return None
    main = str(obj.get("etapa_principal") or "").strip().upper()
    main = "ninguna" if main in ("NINGUNA", "") else main
    tipo = str(obj.get("tipo_aporte") or "").strip().lower()
    if (main != "ninguna" and main not in ETAPA_IDS) or tipo not in TIPOS:
        return None
    sec = [str(s).strip().upper() for s in obj.get("etapas_secundarias") or []]
    sec = [] if main == "ninguna" else [s for s in dict.fromkeys(sec) if s in ETAPA_IDS and s != main][:2]
    ci, ce = str(obj.get("cita_investigacion") or "").strip(), str(obj.get("cita_elemento") or "").strip()
    conf = str(obj.get("confianza") or "").strip().lower()
    return {"decision": str(obj.get("decision") or "").strip(), "etapa_principal": main,
            "etapas_secundarias": sec, "tipo_aporte": tipo,
            "cita_investigacion": ci, "cita_elemento": ce,
            "cita_investigacion_literal": is_literal(ci, text),
            "cita_elemento_literal": is_literal(ce, element_text),
            "razon": str(obj.get("razon") or "").strip(),
            "confianza": conf if conf in CONFIANZAS else "sin_dato"}


# --------------------------------------------------------------------------
# Juez con cache
# --------------------------------------------------------------------------

def judge(cfg, jobs: list[dict], cache_path: Path):
    cache = {}
    if cache_path.exists():
        for line in cache_path.open(encoding="utf-8"):
            row = json.loads(line)
            cache[row["key"]] = row
    lock = threading.Lock()
    usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "failed": 0}

    def work(job):
        key = hashlib.sha256(f"{MODEL_ID}\n{TEMPERATURE}\n{job['system']}\n{job['user']}".encode()).hexdigest()[:24]
        if key in cache and cache[key]["answer"] is not None:
            return job["id"], cache[key]["answer"]
        client = lb_aws.BedrockClient(cfg)
        answer, raw, used = None, "", [0, 0]
        for _attempt in range(2):
            raw = client.converse(job["system"], job["user"], model_id=MODEL_ID, max_tokens=900,
                                  temperature=TEMPERATURE)
            used[0] += client.last_usage["input_tokens"]
            used[1] += client.last_usage["output_tokens"]
            answer = parse_answer(raw, job["text"], job["element_text"])
            if answer is not None:
                break
        with lock:
            usage["calls"] += 1
            usage["input_tokens"] += used[0]
            usage["output_tokens"] += used[1]
            usage["failed"] += answer is None
            with cache_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"key": key, "id": job["id"], "model": MODEL_ID,
                                         "temperature": TEMPERATURE, "answer": answer,
                                         "raw": raw[-2000:]}, ensure_ascii=False) + "\n")
            if usage["calls"] % 100 == 0:
                print(f"    {usage['calls']} llamadas nuevas...")
        return job["id"], answer

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = dict(pool.map(work, jobs))
    usage["usd"] = (usage["input_tokens"] * PRICE[0] + usage["output_tokens"] * PRICE[1]) / 1e6
    return results, usage


# --------------------------------------------------------------------------
# Pruebas
# --------------------------------------------------------------------------

def pct(x):
    return "—" if x is None else f"{x:.0%}"


def metrics(pairs, results) -> dict:
    ok = [(p, results[p["id"]]) for p in pairs if results.get(p["id"])]
    n = max(len(ok), 1)
    with_stage = [a for _, a in ok if a["etapa_principal"] != "ninguna"]
    main = Counter(a["etapa_principal"] for _, a in ok)
    sec = Counter(s for _, a in ok for s in a["etapas_secundarias"])
    by_reto, by_tipo = defaultdict(Counter), defaultdict(Counter)
    for p, a in ok:
        by_reto[p["reto_id"]][a["etapa_principal"]] += 1
        by_tipo[p["tipo"]][a["etapa_principal"]] += 1
    # discriminacion: investigaciones con pares en dos o mas politicas distintas
    by_unit = defaultdict(list)
    for p, a in ok:
        by_unit[(p["domain"], p["unit_id"])].append((p["politica"], a["etapa_principal"]))
    multi = [v for v in by_unit.values() if len({pol for pol, _ in v}) >= 2]
    differ = sum(len({e for _, e in v}) > 1 for v in multi)
    return {
        "pares": len(pairs), "leidos": len(ok), "ilegibles": len(pairs) - len(ok),
        "etapa_principal": {k: main.get(k, 0) for k in ETAPA_IDS + ["ninguna"]},
        "etapas_secundarias": {k: sec.get(k, 0) for k in ETAPA_IDS},
        "tipo_aporte": dict(Counter(a["tipo_aporte"] for _, a in ok)),
        "confianza": dict(Counter(a["confianza"] for _, a in ok)),
        "ninguna": main.get("ninguna", 0) / n,
        "con_decision": (sum(bool(a["decision"]) for a in with_stage) / len(with_stage)) if with_stage else None,
        "cita_investigacion_literal": (sum(a["cita_investigacion_literal"] for a in with_stage) / len(with_stage)
                                       if with_stage else None),
        "cita_elemento_literal": (sum(a["cita_elemento_literal"] for a in with_stage) / len(with_stage)
                                  if with_stage else None),
        "por_reto": {k: dict(v) for k, v in sorted(by_reto.items())},
        "por_tipo": {k: dict(v) for k, v in sorted(by_tipo.items())},
        "discriminacion": {"investigaciones_en_2_o_mas_politicas": len(multi),
                           "con_etapa_distinta": differ,
                           "proporcion": (differ / len(multi)) if multi else None},
    }


def stability(sample, results) -> dict | None:
    both = [(results.get(p["id"]), results.get(p["id"] + "|alt")) for p in sample]
    both = [(a, b) for a, b in both if a and b]
    if not both:
        return None
    n = len(both)
    return {"n": n,
            "misma_principal": sum(a["etapa_principal"] == b["etapa_principal"] for a, b in both) / n,
            "mismo_tipo": sum(a["tipo_aporte"] == b["tipo_aporte"] for a, b in both) / n,
            "misma_principal_o_vecina": sum(
                a["etapa_principal"] == b["etapa_principal"]
                or b["etapa_principal"] in a["etapas_secundarias"]
                or a["etapa_principal"] in b["etapas_secundarias"] for a, b in both) / n}


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pares", required=True,
                        help="carpeta del paso 2 en salidas/topics/plans/retos_lb/ (p.ej. elementos_par2_R09_R05_R18)")
    parser.add_argument("--run", action="append", required=True, metavar="DOMINIO=RUN_ID")
    parser.add_argument("--sample-tests", type=int, default=60, help="pares para la prueba de estabilidad")
    parser.add_argument("--seed", type=int, default=20261221)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    runs = dict(pair.partition("=")[::2] for pair in args.run)

    src = CACHE_DIR / args.pares
    with (src / "pares.csv").open(encoding="utf-8-sig", newline="") as h:
        pairs = list(csv.DictReader(h))
    if not pairs:
        raise SystemExit(f"{src / 'pares.csv'} no tiene pares")
    with (PLAN_DIR / "elementos.csv").open(encoding="utf-8-sig", newline="") as h:
        el = {r["elemento_id"]: r for r in csv.DictReader(h)}
    rules = json.loads((PLAN_DIR / "etapas.json").read_text(encoding="utf-8"))
    system, system_alt = build_system(rules), build_system(rules, alt=True)

    cfg = lb_config.load()
    texts = {}
    for d in sorted({p["domain"] for p in pairs}):
        if d not in runs:
            raise SystemExit(f"falta --run {d}=<corrida>")
        for u in lb_store.open_store(cfg, d, runs[d]).read_units():
            texts[(d, u["unit_id"])] = u["text"]
    for p in pairs:
        p["id"] = f"{p['domain']}|{p['unit_id']}|{p['reto_id']}|{p['elemento_id']}"
        p["usuario"] = el[p["elemento_id"]]["usuario"]
        p["entidad_proveedora"] = el[p["elemento_id"]]["entidad_proveedora"]
        p["text"] = texts[(p["domain"], p["unit_id"])]

    def job(p, alt=False):
        return {"id": p["id"] + ("|alt" if alt else ""), "system": system_alt if alt else system,
                "user": build_user(p["text"], p), "text": p["text"], "element_text": p["texto_elemento"]}

    sample = random.Random(args.seed).sample(pairs, min(args.sample_tests, len(pairs)))
    jobs = [job(p) for p in pairs] + [job(p, alt=True) for p in sample]
    tok_in = sum(len(j["system"]) + len(j["user"]) for j in jobs) / 4
    usd = (tok_in * PRICE[0] + len(jobs) * 250 * PRICE[1]) / 1e6
    print(f"{len(pairs)} pares de {args.pares} + {len(sample)} de estabilidad = {len(jobs)} llamadas; "
          f"~{tok_in / 1e6:.2f} M tokens de entrada, ~USD {usd:.2f}")
    if args.dry_run:
        return

    results, usage = judge(cfg, jobs, CACHE_DIR / "etapas_pares_cache.jsonl")
    print(f"  LLM: {usage['calls']} llamadas nuevas, {usage['failed']} ilegibles, ~USD {usage['usd']:.3f}")
    m, st = metrics(pairs, results), stability(sample, results)

    out = src / "etapas"
    out.mkdir(parents=True, exist_ok=True)
    fields = ["domain", "unit_id", "title", "reto_id", "politica", "elemento_id", "tipo", "texto_elemento",
              "decision", "etapa_principal", "etapas_secundarias", "tipo_aporte", "confianza",
              "cita_investigacion", "cita_investigacion_literal", "cita_elemento", "cita_elemento_literal",
              "razon", "doc_id", "chunk_id", "pagina"]
    with (out / "etapas_por_par.csv").open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.DictWriter(h, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for p in pairs:
            a = results.get(p["id"])
            row = {k: p.get(k, "") for k in fields}
            if a is None:
                row["etapa_principal"] = "ilegible"
            else:
                row.update({k: a[k] for k in ("decision", "etapa_principal", "tipo_aporte", "confianza",
                                              "cita_investigacion", "cita_elemento", "razon")})
                row["etapas_secundarias"] = "; ".join(a["etapas_secundarias"])
                row["cita_investigacion_literal"] = "sí" if a["cita_investigacion_literal"] else "no"
                row["cita_elemento_literal"] = "sí" if a["cita_elemento_literal"] else "no"
            w.writerow(row)
    (out / "pruebas.json").write_text(json.dumps(
        {"modelo": MODEL_ID, "temperatura": TEMPERATURE, "pares_de": args.pares, "uso": usage,
         "resultado": m, "estabilidad": st}, ensure_ascii=False, indent=1), encoding="utf-8")

    n = max(m["leidos"], 1)
    d = m["discriminacion"]
    lines = [
        f"# Paso 3: etapa por par investigación × elemento ({args.pares})", "",
        f"Juez `{MODEL_ID}`, temperatura {TEMPERATURE}; pares de confianza alta del paso 2; rúbrica de "
        f"`etapas.json` tal cual. Costo: ~USD {usage['usd']:.2f} ({usage['calls']} llamadas nuevas).", "",
        "## Resultado", "",
        f"- Pares: **{m['pares']}** ({m['ilegibles']} ilegibles). «Ninguna»: **{pct(m['ninguna'])}**.",
        "- Etapa principal: " + ", ".join(f"{k} {v} ({v / n:.0%})" for k, v in m["etapa_principal"].items()) + ".",
        "- Etapas secundarias: " + ", ".join(f"{k} {v}" for k, v in m["etapas_secundarias"].items()) + ".",
        f"- Tipo de aporte: {m['tipo_aporte']}. Confianza: {m['confianza']}.",
        f"- Con decisión nombrada (de los que tienen etapa): {pct(m['con_decision'])}. Citas literales: "
        f"investigación {pct(m['cita_investigacion_literal'])}, elemento {pct(m['cita_elemento_literal'])}.", "",
        "| Reto | " + " | ".join(ETAPA_IDS + ["ninguna"]) + " |",
        "|---|" + "---:|" * (len(ETAPA_IDS) + 1)]
    lines += [f"| {r} | " + " | ".join(str(c.get(k, 0)) for k in ETAPA_IDS + ["ninguna"]) + " |"
              for r, c in m["por_reto"].items()]
    lines += ["", "Por tipo de elemento (un servicio es, por definición, algo que se presta: casi siempre "
              "cae en ET5; los objetivos se reparten más):", "",
              "| Tipo | " + " | ".join(ETAPA_IDS + ["ninguna"]) + " |",
              "|---|" + "---:|" * (len(ETAPA_IDS) + 1)]
    lines += [f"| {t} | " + " | ".join(str(c.get(k, 0)) for k in ETAPA_IDS + ["ninguna"]) + " |"
              for t, c in m["por_tipo"].items()]
    lines += ["", "## Pruebas (§5.4 del diseño)", "",
              f"- **Discriminación**: de {d['investigaciones_en_2_o_mas_politicas']} investigaciones con pares en dos "
              f"o más políticas, {d['con_etapa_distinta']} ({pct(d['proporcion'])}) reciben etapas principales "
              "distintas según el elemento. Si fuera 0, la etapa sería de la investigación y no del par."]
    if st:
        lines.append(f"- **Estabilidad** ({st['n']} pares con la pregunta redactada de otra forma): misma etapa "
                     f"principal {pct(st['misma_principal'])}; misma o intercambiada con una secundaria "
                     f"{pct(st['misma_principal_o_vecina'])}; mismo tipo de aporte {pct(st['mismo_tipo'])}.")
    lines += ["- **Reparto**: ET3 y ET4 deberían quedar casi vacías (§5.2).", "",
              "Estas pruebas dicen si el método discrimina y es estable, no si cada etapa es correcta (§5.4)."]
    (out / "reporte.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"-> {out.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
