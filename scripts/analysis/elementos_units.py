#!/usr/bin/env python3
"""Paso 2 de LibroBlancoGabriel: vinculo claro unidad <-> reto -> elemento de politica.

Diseño de Gabriel Riega (datos/plans/retos_lb/DISENO_INSUMOS_HARVEY_v1.md, §5 y
§5.1). Para cada vinculo de grado 2 con un reto de la lista del Libro Blanco
(ceplan_units.py --plan retos_lb), el juez elige el objetivo prioritario o el
servicio de una politica de ESE reto con el que se relaciona el resultado de
la investigacion, o «ninguno»:

  1. candidatos por embeddings: los K elementos del reto mas parecidos a la
     unidad (max de la similitud con su version en espanol y en ingles, como
     el cruce). Elementos y embeddings: scripts/plans/retos_lb_elementos.py.
  2. juez: Llama 4 Maverick (el mismo de los cruces), temperatura 0, UN PAR
     POR LLAMADA (unidad x elemento), con «no» por defecto. Para decir «si»
     tiene que nombrar quien ejecuta el elemento y que decision o tarea
     cambiaria, con una cita literal de cada lado. Los «si» de confianza
     alta son el vinculo (hasta dos, por similitud); los de confianza media
     quedan como secundarios; sin ninguno, «ninguno». Los elementos que
     fomentan la investigacion o las capacidades en general no cuentan salvo
     que traten el mismo asunto (segunda ronda: aceptaban cualquier
     investigacion).

  Por que por par y no una lista: la primera version (elegir de una lista de
  8, diciendo que el vinculo con el reto ya estaba verificado) eligio algo en
  el 100 % de los vinculos y acepto el 73 % de los controles. La lista y esa
  frase presuponen que hay un elemento que elegir.

Pruebas de §5.4 que corren en la misma pasada (--sample-tests N vinculos):
  control      la unidad frente a K elementos de un reto con el que NO tiene
               vinculo; deberia salir «no» en todos.
  estabilidad  los mismos pares con la pregunta redactada de otra forma;
               deberia salir lo mismo.
--per-reto N limita la pasada a N vinculos al azar por reto (ronda chica).
Y sobre todas las respuestas: citas literales en los dos lados, reparto de
elementos por vinculo y por tipo, y en que posicion del ranking estaba el
elegido (si siempre es el primero, el juez no esta leyendo).

    source config/env.sh
    python3 scripts/analysis/elementos_units.py --retos R09,R05,R18 --dry-run \\
        --run projects=full-proj-20261018 --run publications_linked=publications_linked-20261018
    python3 scripts/analysis/elementos_units.py --retos R09,R05,R18 \\
        --run projects=full-proj-20261018 --run publications_linked=publications_linked-20261018

Salidas en salidas/topics/plans/retos_lb/elementos_<retos>/:
  vinculos.csv     un vinculo por fila, con los elementos elegidos
  pares.csv        un par unidad x elemento por fila (lo que recibe la etapa)
  pruebas.json     metricas, control y estabilidad
  reporte.md       lo mismo para leer
  (cache del juez: salidas/topics/plans/retos_lb/elementos_cache.jsonl)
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

import numpy as np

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
K = 5
CONFIANZAS = ("alta", "media", "baja")

_RULES = (
    "REGLAS:\n"
    "- La respuesta por defecto es «no». Di «si» solo si puedes nombrar QUIEN ejecuta este objetivo "
    "o servicio (la entidad publica o el actor que lo presta) y QUE decision o tarea concreta haria "
    "mejor gracias al resultado de esta investigacion.\n"
    "- Compartir el tema, la poblacion o la region no basta. Que la investigacion «podria ser "
    "relevante» o «podria ayudar» tampoco: si no hay una tarea concreta del elemento que use el "
    "resultado, es «no».\n"
    "- Una tecnologia, un metodo o un hallazgo sin relacion con lo que hace este elemento es «no», "
    "aunque sea buena investigacion.\n"
    "- Si el elemento financia, fomenta o fortalece la investigacion, la innovacion, la ciencia o "
    "las capacidades EN GENERAL (fondos, concursos, programas de I+D, formacion de investigadores), "
    "es «no» salvo que trate del mismo asunto concreto que la investigacion: que la investigacion "
    "sea un ejemplo de investigacion no la hace util para ese elemento.\n"
    "- Si dices «si», copia dos citas literales y contiguas, sin cambiar nada: una del texto de la "
    "investigacion y una del texto del elemento.\n"
    "- confianza: alta (la investigacion produce algo que el elemento necesita para su tarea), media "
    "(le sirve de forma indirecta pero nombrable), baja (plausible pero debil).\n\n"
    "Responde SOLO un objeto JSON, sin texto antes ni despues:\n"
    '{"relevante": "si" | "no", "quien": "quien ejecuta el elemento (\\"\\" si no)", '
    '"que_cambia": "decision o tarea concreta que cambiaria (\\"\\" si no)", '
    '"cita_investigacion": "...", "cita_elemento": "...", "razon": "una oracion", '
    '"confianza": "alta" | "media" | "baja"}')

SYSTEM = (
    "Evaluas si una investigacion universitaria podria servir a un elemento concreto de una "
    "politica nacional del Peru: un objetivo prioritario o un servicio. Recibes el texto de la "
    "investigacion (titulo y resumen) y UN elemento, con su politica y, si se conoce, a quien "
    "atiende y quien lo presta. Se trata de relevancia potencial: no supongas uso ni impacto que el "
    "texto no muestre.\n\n" + _RULES)

# La misma tarea redactada de otra forma: prueba de estabilidad (§5.4).
SYSTEM_ALT = (
    "Tu tarea es decidir si el resultado de una investigacion de una universidad peruana le seria "
    "util a quien ejecuta un objetivo prioritario o un servicio de una politica nacional. Se te da "
    "el titulo y resumen de la investigacion y la descripcion del elemento de politica (su politica, "
    "su poblacion usuaria y la entidad que lo presta, cuando se conocen). Juzga solo lo que el texto "
    "muestra, no usos o impactos supuestos.\n\n" + _RULES)


def build_user(text: str, el: dict) -> str:
    extra = "".join(f"\n{k}: {el[f]}" for k, f in (("Atiende a", "usuario"),
                                                   ("Lo presta", "entidad_proveedora")) if el.get(f))
    return (f"INVESTIGACION:\n{text[:MAX_TEXT_CHARS]}\n\n"
            f"ELEMENTO DE POLITICA ({el['tipo']}):\n{el['texto']}\n"
            f"Politica: {el['politica']}{extra}")


def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


def parse_answer(raw: str, text: str, el: dict) -> dict | None:
    """Respuesta normalizada del par, o None si no se puede leer."""
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        obj = json.loads(raw[start:end + 1])
    except (json.JSONDecodeError, ValueError):
        return None
    rel = str(obj.get("relevante") or "").strip().lower().replace("í", "i")
    if rel not in ("si", "no"):
        return None
    ci, ce = str(obj.get("cita_investigacion") or "").strip(), str(obj.get("cita_elemento") or "").strip()
    conf = str(obj.get("confianza") or "").strip().lower()
    return {"relevante": rel == "si", "quien": str(obj.get("quien") or "").strip(),
            "que_cambia": str(obj.get("que_cambia") or "").strip(),
            "cita_investigacion": ci, "cita_elemento": ce,
            "cita_investigacion_literal": bool(ci) and _norm(ci) in _norm(text),
            "cita_elemento_literal": bool(ce) and _norm(ce) in _norm(el["texto"]),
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
        system = job.get("system", SYSTEM)
        key = hashlib.sha256(f"{MODEL_ID}\n{TEMPERATURE}\n{system}\n{job['user']}".encode()).hexdigest()[:24]
        if key in cache and cache[key]["answer"] is not None:
            return job["id"], cache[key]["answer"]
        client = lb_aws.BedrockClient(cfg)
        answer, raw, used = None, "", [0, 0]
        for _attempt in range(2):
            raw = client.converse(system, job["user"], model_id=MODEL_ID, max_tokens=700,
                                  temperature=TEMPERATURE)
            used[0] += client.last_usage["input_tokens"]
            used[1] += client.last_usage["output_tokens"]
            answer = parse_answer(raw, job["text"], job["el"])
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
# Elementos, vinculos y candidatos
# --------------------------------------------------------------------------

def load_elements():
    with (PLAN_DIR / "elementos.csv").open(encoding="utf-8-sig", newline="") as h:
        rows = list(csv.DictReader(h))
    texts = list(dict.fromkeys(r["texto_embebido"] for r in rows))
    emb = np.load(CACHE_DIR / "elementos_emb.npz")
    if emb["es"].shape[0] != len(texts):
        raise SystemExit("elementos_emb.npz no corresponde a elementos.csv: correr "
                         "scripts/plans/retos_lb_elementos.py")
    index = {t: i for i, t in enumerate(texts)}
    by_reto = defaultdict(list)
    for r in rows:
        by_reto[r["reto_id"]].append(r | {"i": index[r["texto_embebido"]]})
    return by_reto, emb["es"], emb["en"]


def candidates(vec: np.ndarray, elements: list[dict], e_es, e_en, k: int = K) -> list[dict]:
    idx = np.array([e["i"] for e in elements])
    sim = np.maximum(e_es[idx] @ vec, e_en[idx] @ vec)
    order = np.argsort(-sim)[:k]
    return [elements[j] | {"sim": round(float(sim[j]), 4)} for j in order]


def load_links(cfg, domain, run_id, retos, wanted, by_reto, e_es, e_en):
    out_dir = ROOT / "salidas" / "topics" / domain / run_id
    cross = out_dir / f"07_{PLAN.file_prefix}_units.json"
    if not cross.exists():
        raise SystemExit(f"No existe {cross.relative_to(ROOT)}")
    payload = json.loads(cross.read_text(encoding="utf-8"))
    store = lb_store.open_store(cfg, domain, run_id)
    units = {u["unit_id"]: u for u in store.read_units()}
    vecs = {e["unit_id"]: np.asarray(e["embedding"], dtype=np.float32) for e in store.read_unit_embeddings()}
    links = []
    for unit_id, u in payload["units"].items():
        linked = {s["sub_id"] for s in u["subs"]}          # cualquier grado: para el control
        for s in u["subs"]:
            if s["grade"] != 2 or s["sub_id"] not in wanted or unit_id not in vecs:
                continue
            v = vecs[unit_id] / np.linalg.norm(vecs[unit_id])
            links.append({
                "id": f"{domain}|{unit_id}|{s['sub_id']}", "domain": domain, "run": run_id,
                "unit_id": unit_id, "title": u.get("title", ""), "reto_id": s["sub_id"],
                "reto": retos[s["sub_id"]]["label"], "text": units[unit_id]["text"], "vec": v,
                "linked": linked, "cands": candidates(v, by_reto[s["sub_id"]], e_es, e_en)})
    return links


def pair_jobs(link: dict, cands: list[dict], tag: str = "", system: str = SYSTEM) -> list[dict]:
    """Una llamada por par unidad x elemento."""
    return [{"id": f"{link['id']}|{c['elemento_reto_id']}{tag}", "link": link["id"], "el": c,
             "text": link["text"], "system": system, "user": build_user(link["text"], c)}
            for c in cands]


def control_cands(link, by_reto, e_es, e_en, rng):
    """Los K elementos mas parecidos de un reto con el que la unidad no tiene
    ningun vinculo (de cualquier grado) y que tiene al menos K elementos."""
    pool = sorted(r for r in by_reto if r not in link["linked"] and len(by_reto[r]) >= K)
    if not pool:
        return None, []
    other = rng.choice(pool)
    return other, candidates(link["vec"], by_reto[other], e_es, e_en)


def link_answer(link_id: str, cands: list[dict], results: dict, tag: str = "") -> dict | None:
    """Los «si» de un vinculo: los de confianza alta son el vinculo (hasta dos,
    por similitud); los de confianza media quedan como secundarios. None si
    algun par quedo ilegible."""
    yes = []
    for rank, c in enumerate(cands, 1):
        a = results.get(f"{link_id}|{c['elemento_reto_id']}{tag}")
        if a is None:
            return None
        if a["relevante"]:
            yes.append(a | {"elemento_reto_id": c["elemento_reto_id"], "elemento_id": c["elemento_id"],
                            "tipo": c["tipo"], "rank": rank, "sim": c["sim"]})
    yes.sort(key=lambda e: -e["sim"])
    return {"elementos": [e for e in yes if e["confianza"] == "alta"][:2],
            "secundarios": [e for e in yes if e["confianza"] == "media"][:2],
            "si_total": len(yes)}


# --------------------------------------------------------------------------
# Metricas
# --------------------------------------------------------------------------

def metrics(links, answers, pair_results) -> dict:
    ok = [(l, answers[l["id"]]) for l in links if answers.get(l["id"])]
    n = max(len(ok), 1)
    chosen = [e for _, a in ok for e in a["elementos"]]
    pairs = [pair_results[k] for k in pair_results if k.count("|") == 3 and pair_results[k]]
    by_reto = defaultdict(lambda: [0, 0])
    for l, a in ok:
        by_reto[l["reto_id"]][0] += bool(a["elementos"])
        by_reto[l["reto_id"]][1] += 1
    return {
        "vinculos": len(links), "leidos": len(ok), "ilegibles": len(links) - len(ok),
        "pares": len(pairs), "pares_si": (sum(p["relevante"] for p in pairs) / len(pairs)) if pairs else None,
        "con_elemento": sum(bool(a["elementos"]) for _, a in ok) / n,
        "solo_secundario": sum(not a["elementos"] and bool(a["secundarios"]) for _, a in ok) / n,
        "ninguno": sum(not a["elementos"] and not a["secundarios"] for _, a in ok) / n,
        "si_por_vinculo": dict(sorted(Counter(a["si_total"] for _, a in ok).items())),
        "tipo": dict(Counter(e["tipo"] for e in chosen)),
        "confianza": dict(Counter(e["confianza"] for e in chosen)),
        "rank_elegido": dict(sorted(Counter(e["rank"] for e in chosen).items())),
        "cita_investigacion_literal": (sum(e["cita_investigacion_literal"] for e in chosen) / len(chosen)
                                       if chosen else None),
        "cita_elemento_literal": (sum(e["cita_elemento_literal"] for e in chosen) / len(chosen)
                                  if chosen else None),
        "por_reto": {k: {"con_elemento": a, "vinculos": t} for k, (a, t) in sorted(by_reto.items())},
    }


def control_rate(ctrl: list[tuple], results) -> dict | None:
    ans = [link_answer(l["id"], cands, results, "|control") for l, _other, cands in ctrl]
    pairs = [results.get(f"{l['id']}|{c['elemento_reto_id']}|control") for l, _o, cands in ctrl for c in cands]
    pairs = [p for p in pairs if p]
    ok = [a for a in ans if a]
    if not ok:
        return None
    return {"n": len(ok), "pares": len(pairs),
            "pares_si": sum(p["relevante"] for p in pairs) / len(pairs),
            "vinculos_con_algun_si": sum(a["si_total"] > 0 for a in ok) / len(ok),
            "vinculos_con_si_alta": sum(bool(a["elementos"]) for a in ok) / len(ok)}


def stability(sample, results) -> dict | None:
    same_pair = n_pair = same_none = same_set = n_link = 0
    for l in sample:
        for c in l["cands"]:
            a = results.get(f"{l['id']}|{c['elemento_reto_id']}")
            b = results.get(f"{l['id']}|{c['elemento_reto_id']}|alt")
            if a and b:
                n_pair += 1
                same_pair += a["relevante"] == b["relevante"]
        a, b = link_answer(l["id"], l["cands"], results), link_answer(l["id"], l["cands"], results, "|alt")
        if a and b:
            n_link += 1
            sa = {e["elemento_reto_id"] for e in a["elementos"]}
            sb = {e["elemento_reto_id"] for e in b["elementos"]}
            same_none += (not sa) == (not sb)
            same_set += sa == sb
    if not n_link:
        return None
    return {"n": n_link, "pares": n_pair, "mismo_si_no_por_par": same_pair / max(n_pair, 1),
            "mismo_ninguno_o_no": same_none / n_link, "mismo_conjunto": same_set / n_link}


def pct(x):
    return "—" if x is None else f"{x:.0%}"


def write_outputs(out_dir, links, answers, tests, retos_sel, usage, n_per_reto):
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "vinculos.csv").open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h)
        w.writerow(["domain", "unit_id", "title", "reto_id", "estado", "elementos", "si_total", "candidatos"])
        for l in links:
            a = answers.get(l["id"])
            w.writerow([l["domain"], l["unit_id"], l["title"], l["reto_id"],
                        "ilegible" if a is None else ("con_elemento" if a["elementos"] else "ninguno"),
                        "; ".join(e["elemento_id"] for e in (a or {}).get("elementos", [])),
                        (a or {}).get("si_total", ""),
                        "; ".join(f"{c['elemento_id']}:{c['sim']}" for c in l["cands"])])
    fields = ["domain", "unit_id", "title", "reto_id", "elemento_id", "tipo", "politica", "texto_elemento",
              "rank", "sim", "confianza", "quien", "que_cambia", "cita_investigacion",
              "cita_investigacion_literal", "cita_elemento", "cita_elemento_literal", "razon",
              "doc_id", "chunk_id", "pagina"]
    with (out_dir / "pares.csv").open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.DictWriter(h, fieldnames=fields)
        w.writeheader()
        for l in links:
            for e in (answers.get(l["id"]) or {}).get("elementos", []):
                c = next(c for c in l["cands"] if c["elemento_reto_id"] == e["elemento_reto_id"])
                w.writerow({"domain": l["domain"], "unit_id": l["unit_id"], "title": l["title"],
                            "reto_id": l["reto_id"], "elemento_id": e["elemento_id"], "tipo": e["tipo"],
                            "politica": c["politica"], "texto_elemento": c["texto"], "rank": e["rank"],
                            "sim": e["sim"], "confianza": e["confianza"], "quien": e["quien"],
                            "que_cambia": e["que_cambia"], "cita_investigacion": e["cita_investigacion"],
                            "cita_investigacion_literal": "sí" if e["cita_investigacion_literal"] else "no",
                            "cita_elemento": e["cita_elemento"],
                            "cita_elemento_literal": "sí" if e["cita_elemento_literal"] else "no",
                            "razon": e["razon"], "doc_id": c["doc_id"], "chunk_id": c["chunk_id"],
                            "pagina": c["pagina"]})
    meta = {"modo": "por_par", "retos": retos_sel, "por_reto": n_per_reto, "modelo": MODEL_ID,
            "temperatura": TEMPERATURE, "k": K, "uso": usage}
    (out_dir / "pruebas.json").write_text(json.dumps(meta | tests, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
    m, st, ct = tests["principal"], tests.get("estabilidad"), tests.get("control")
    lines = [
        f"# Paso 2, piloto por par: vínculo → elemento de política ({', '.join(retos_sel)})", "",
        f"Juez `{MODEL_ID}`, temperatura {TEMPERATURE}; una llamada por par unidad × elemento, «no» por "
        f"defecto; {K} candidatos por vínculo"
        f"{f', {n_per_reto} vínculos al azar por reto' if n_per_reto else ''}. "
        f"Costo de esta pasada: ~USD {usage['usd']:.2f} ({usage['calls']} llamadas nuevas).", "",
        "## Resultado", "",
        f"- Vínculos de grado 2: **{m['vinculos']}** ({m['ilegibles']} con algún par ilegible); "
        f"pares juzgados: {m['pares']}, «sí» en {pct(m['pares_si'])}.",
        f"- Con al menos un elemento de confianza alta (el vínculo): **{pct(m['con_elemento'])}**; "
        f"solo con uno de confianza media (secundario): {pct(m['solo_secundario'])}; "
        f"«ninguno»: **{pct(m['ninguno'])}**.",
        f"- «Sí» por vínculo (de {K}): {m['si_por_vinculo']}.",
        f"- Elegidos (confianza alta, hasta 2 por vínculo): tipo {m['tipo']}; confianza {m['confianza']}; "
        f"posición entre los {K} candidatos {m['rank_elegido']}.",
        f"- Citas literales: de la investigación {pct(m['cita_investigacion_literal'])}, "
        f"del elemento {pct(m['cita_elemento_literal'])}.", "",
        "| Reto | Con elemento / vínculos |", "|---|---:|"]
    lines += [f"| {k} | {v['con_elemento']} / {v['vinculos']} |" for k, v in m["por_reto"].items()]
    lines += ["", "## Pruebas (§5.4 del diseño)", ""]
    if ct:
        lines.append(f"- **Control cruzado** ({ct['n']} vínculos frente a {K} elementos de un reto ajeno, "
                     f"{ct['pares']} pares): «sí» en {pct(ct['pares_si'])} de los pares; vínculos con algún "
                     f"«sí» {pct(ct['vinculos_con_algun_si'])}, con «sí» de confianza alta "
                     f"{pct(ct['vinculos_con_si_alta'])}. Debería acercarse a 0.")
    if st:
        lines.append(f"- **Estabilidad** ({st['n']} vínculos, {st['pares']} pares, con la pregunta redactada "
                     f"de otra forma): mismo sí/no por par {pct(st['mismo_si_no_por_par'])}; misma decisión "
                     f"elemento/ninguno por vínculo {pct(st['mismo_ninguno_o_no'])}; mismo conjunto "
                     f"{pct(st['mismo_conjunto'])}.")
    lines += ["", "Estas pruebas dicen si el método discrimina y es estable, no si cada vínculo es correcto "
              "(§5.4)."]
    (out_dir / "reporte.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="append", required=True, metavar="DOMINIO=RUN_ID")
    parser.add_argument("--retos", required=True, help="p.ej. R09,R05,R18")
    parser.add_argument("--per-reto", type=int, default=0,
                        help="solo N vinculos al azar por reto (0 = todos)")
    parser.add_argument("--sample-tests", type=int, default=100,
                        help="vinculos (de los elegidos) para control y estabilidad (0 = sin pruebas)")
    parser.add_argument("--seed", type=int, default=20261220)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    runs = [pair.partition("=")[::2] for pair in args.run]
    wanted = [r.strip() for r in args.retos.split(",") if r.strip()]

    cfg = lb_config.load()
    with (PLAN_DIR / "policies.csv").open(encoding="utf-8-sig", newline="") as h:
        retos = {r["policy_id"]: r for r in csv.DictReader(h)}
    unknown = set(wanted) - set(retos)
    if unknown:
        raise SystemExit(f"retos desconocidos: {sorted(unknown)}")
    by_reto, e_es, e_en = load_elements()
    empty = [r for r in wanted if not by_reto.get(r)]
    if empty:
        raise SystemExit(f"retos sin elementos de politica: {empty}")

    links = []
    for d, r in runs:
        mine = load_links(cfg, d, r, retos, set(wanted), by_reto, e_es, e_en)
        print(f"{d} ({r}): {len(mine)} vinculos de grado 2 con {', '.join(wanted)}")
        links += mine
    rng = random.Random(args.seed)
    if args.per_reto:
        chosen = []
        for rid in wanted:
            pool = [l for l in links if l["reto_id"] == rid]
            chosen += rng.sample(pool, min(args.per_reto, len(pool)))
        links = chosen
        print(f"Ronda chica: {len(links)} vinculos ({args.per_reto} por reto)")
    sample = rng.sample(links, min(args.sample_tests, len(links))) if args.sample_tests else []
    ctrl = [(l, *control_cands(l, by_reto, e_es, e_en, rng)) for l in sample]
    ctrl = [(l, other, cands) for l, other, cands in ctrl if cands]

    jobs = [j for l in links for j in pair_jobs(l, l["cands"])]
    jobs += [j for l, _o, cands in ctrl for j in pair_jobs(l, cands, "|control")]
    jobs += [j for l in sample for j in pair_jobs(l, l["cands"], "|alt", SYSTEM_ALT)]
    tok_in = sum(len(j["system"]) + len(j["user"]) for j in jobs) / 4
    usd = (tok_in * PRICE[0] + len(jobs) * 200 * PRICE[1]) / 1e6
    print(f"Llamadas: {len(links) * K} pares + {len(ctrl) * K} control + {len(sample) * K} estabilidad = "
          f"{len(jobs)}; ~{tok_in / 1e6:.2f} M tokens de entrada, ~USD {usd:.2f}")
    if args.dry_run:
        return

    results, usage = judge(cfg, jobs, CACHE_DIR / "elementos_cache.jsonl")
    print(f"  LLM: {usage['calls']} llamadas nuevas, {usage['failed']} ilegibles, ~USD {usage['usd']:.3f}")
    answers = {l["id"]: link_answer(l["id"], l["cands"], results) for l in links}
    tests = {"principal": metrics(links, answers, results),
             "control": control_rate(ctrl, results),
             "estabilidad": stability(sample, results)}
    out_dir = CACHE_DIR / f"elementos_par2_{'_'.join(wanted)}{f'_n{args.per_reto}' if args.per_reto else ''}"
    write_outputs(out_dir, links, answers, tests, wanted, usage, args.per_reto)
    print((out_dir / "reporte.md").read_text(encoding="utf-8"))
    print(f"-> {out_dir.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
