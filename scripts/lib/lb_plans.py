"""Planes (listas de objetivos o "retos") contra los que se cruzan las unidades.

Un plan es una taxonomia oficial de dos o tres niveles (nivel 1 -> [nivel 2 ->]
hoja) que ya viene nombrada: no pasa por la extraccion por LLM. El cruce
(scripts/analysis/ceplan_units.py) trabaja sobre las hojas. Cualquier dominio
se puede cruzar con cualquier plan (`ceplan_units.py --plan <clave>`);
lb_domains.Domain.plan es solo el plan por defecto del dominio.

  pedn2050     PEDN 2050 / CEPLAN (Peru): ON -> Tematica -> Sub-tematica (126).
               Desde datos/PEDN2050.xlsx via lb_ceplan.
  pnd_ec_2025  PND 2025-2029 "Ecuador no se detiene": Eje -> Objetivo ->
               Politica (45). Desde el policies.csv estandar que escribe
               scripts/datasets/ecotec.py.
  mit_airisk   Repositorio de Riesgos de IA del MIT (v4): Dominio -> categoria de
               riesgo (24 sub-dominios). Sin pais. Desde datos/plans/mit_airisk/
               policies.csv, que escribe scripts/plans/mit_airisk.py.
  enciclica_mh Enciclica «Magnifica Humanitas» (Leon XIV, 2026): Capitulo ->
               Seccion -> reto (63). Sin pais. La enciclica no trae lista de
               retos: un borrador por LLM revisado a mano, en
               datos/plans/enciclica_mh/policies.csv (scripts/plans/enciclica.py).
  retos_lb     Retos del Libro Blanco (Peru): Eje -> reto (22). Lista propia del
               equipo, desde la hoja «Retos» de Insumos_Atlas_etapas, en
               datos/plans/retos_lb/policies.csv (scripts/plans/retos_lb.py).
  ods          Objetivos de Desarrollo Sostenible (ONU): ODS -> meta (107 metas de
               resultado de 169). Sin pais. Desde el anexo oficial en espanol de
               A/RES/71/313, en datos/plans/ods/policies.csv (scripts/plans/ods.py).

Anadir un plan = su policies.csv en datos/plans/<clave>/ (columnas abajo) y
una entrada en PLANS con `load=_policies_csv_loader(plan_csv("<clave>"))`;
para el atlas, ademas una entrada en atlas_profiles.PLANS. Columnas del CSV:

  policy_id, label, text, l1_id, l1_label[, l2_label]

`text` es lo que se embebe (la hoja enriquecida con su contexto); `l2_label`
puede faltar o quedar vacio en un plan de dos niveles. Las hojas salen como
{id, label, tema, on, on_label, text}: `on` y `tema` son los niveles 1 y 2 (los
nombres vienen del primer plan, CEPLAN, y se conservan para que las salidas ya
publicadas sigan leyendose igual; `tema` es "" en un plan de dos niveles).

El prompt del verificador sale de una sola plantilla (JUDGE_TEMPLATE) con el
plan y el dataset. Para un dataset del mismo pais que el plan reproduce letra
por letra el prompt que tenia cada plan antes de existir la plantilla: el cache
del verificador se indexa por el prompt, y cambiar una letra obligaria a
pagarlo de nuevo (tests/test_plans.py lo fija con un hash). Para un dataset de
otro pais agrega una frase: se juzga por el tema, no por el pais estudiado.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import lb_ceplan
import lb_domains

REPO_ROOT = Path(__file__).resolve().parents[2]

JUDGE_TEMPLATE = (
    "Evaluas si una investigacion universitaria {demonym} desarrolla o aporta a {a} {leaf} "
    "{scope}.{foreign} Para cada {leaf} responde 2 = la investigacion {pron} desarrolla claramente o "
    "aporta conocimiento directamente util para {ella}; 1 = relacion tangencial o indirecta; 0 = sin "
    "relacion real. Responde SOLO un arreglo JSON de enteros, uno por {leaf}, en orden.")

# Plantilla para una taxonomia de riesgos o problemas (mit_airisk): la de
# arriba pregunta si la investigacion "desarrolla o aporta a" la hoja, que con
# un objetivo se lee bien y con un daño no (en una muestra, un estudio de etica
# algoritmica y desigualdad digital quedaba en 1 contra «Aumento de la
# desigualdad»). Esta pregunta si estudia el tema que la hoja describe.
TOPIC_JUDGE_TEMPLATE = (
    "Evaluas si una investigacion universitaria {demonym} estudia el tema de {a} {leaf} {scope}: "
    "el fenomeno que describe, sus causas, sus efectos o como prevenirlo o mitigarlo, aunque la "
    "investigacion no trate de inteligencia artificial.{foreign} Para cada {leaf} responde 2 = la "
    "investigacion estudia claramente ese tema o aporta conocimiento directamente util sobre el; "
    "1 = relacion tangencial o indirecta; 0 = sin relacion real. Responde SOLO un arreglo JSON de "
    "enteros, uno por {leaf}, en orden.")

FOREIGN_CLAUSE = (
    " El plan es de {country} y la investigacion de una universidad de {other}: juzga por el tema y "
    "el conocimiento que aporta, no por el pais donde se hizo ni por el pais que estudia.")


@dataclass
class Plan:
    key: str
    name: str                   # "PEDN 2050"
    load: Callable[[], list[dict]]
    leaf: str                   # "sub-temática"
    leaves: str                 # "sub-temáticas"
    level1: str                 # "ON"
    level1_long: str            # "Objetivo Nacional"
    level2: str                 # "Temática" ("" en un plan de dos niveles)
    # --- Prompt del verificador (0/1/2 por hoja): ver JUDGE_TEMPLATE ------
    # Sin tildes, como el resto del prompt.
    judge_leaf: str             # "sub-tematica"
    judge_scope: str            # "del Plan Estrategico de Desarrollo Nacional (PEDN 2050, CEPLAN)"
    judge_header: str           # "SUB-TEMATICAS": encabezado de la lista de candidatas
    judge_level2_tag: str       # "tematica": como se rotula el nivel 2 de cada candidata
    translate_system: str
    # --- Archivos: salidas/topics/<dominio>/<run>/07_<prefix>_units.json --
    file_prefix: str
    leaf_slug: str              # "subtematica" -> <prefix>_por_subtematica.csv
    csv_columns: tuple[str, str, str]   # nivel 1, nivel 2, hoja
    cache_dir: Path             # traduccion, embeddings y cobertura conjunta
    source_note: str            # de donde salen las hojas, para los reportes
    # Pais del plan (sin tildes); None si no es de un pais (p.ej. los ODS).
    country: str | None = None
    # Dataset para el que se armo el plan: su cobertura conjunta se escribe en
    # cache_dir/reporte_cobertura.md (la de siempre); la de cualquier otro, en
    # reporte_cobertura_<dataset>.md.
    home_dataset: str | None = None
    judge_feminine: bool = True  # "una politica ... la desarrolla" / "un reto ... lo desarrolla"
    # Grado minimo del verificador para que un vinculo cuente (ceplan_units).
    # 1: claro o tangencial (PEDN, PND). 2: solo los claros, dos clases en el
    # resultado (vinculo / sin vinculo) aunque el prompt siga siendo 0/1/2.
    # Se puede sobrescribir en [plans.<clave>] min_grade.
    min_grade: int = 1
    # Plantilla del prompt del verificador (mismos campos que JUDGE_TEMPLATE).
    judge_template: str = JUDGE_TEMPLATE

    def judge_system(self, dataset: str) -> str:
        """Prompt del verificador para cruzar las unidades de `dataset` con este plan."""
        ds = lb_domains.dataset(dataset)
        foreign = ""
        if self.country and ds.country != self.country:
            foreign = FOREIGN_CLAUSE.format(country=self.country, other=ds.country)
        fem = self.judge_feminine
        return self.judge_template.format(
            demonym=ds.demonym, a="una" if fem else "un", leaf=self.judge_leaf,
            scope=self.judge_scope, foreign=foreign,
            pron="la" if fem else "lo", ella="ella" if fem else "el")

    def coverage_report_path(self, dataset: str) -> Path:
        name = ("reporte_cobertura.md" if dataset == self.home_dataset
                else f"reporte_cobertura_{dataset}.md")
        return self.cache_dir / name


def plan_csv(key: str) -> Path:
    """Donde va el policies.csv de un plan que no sale de un adaptador de dataset."""
    return REPO_ROOT / "datos" / "plans" / key / "policies.csv"


def _pedn_leaves() -> list[dict]:
    tax = lb_ceplan.build_taxonomy()
    out = []
    for on_id, on in tax["on"].items():
        for tema, tnode in on["temas"].items():
            for sub_id, sub in tnode["subtemas"].items():
                out.append({"id": sub_id, "label": sub["label"], "tema": tema,
                            "on": on_id, "on_label": on["label"], "text": sub["text"]})
    return out


def read_policies_csv(path: Path) -> list[dict]:
    """Hojas de un policies.csv estandar (ver el docstring del modulo)."""
    if not path.exists():
        raise FileNotFoundError(
            f"No existe {path}. Lo escribe el adaptador del dataset (scripts/datasets/) "
            "o se arma a mano desde el documento del plan (ver lb_plans).")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    missing = {"policy_id", "label", "text", "l1_id", "l1_label"} - set(rows[0] if rows else {})
    if missing:
        raise ValueError(f"{path}: faltan columnas {sorted(missing)}")
    leaves, seen = [], set()
    for n, r in enumerate(rows, 2):
        pid = (r["policy_id"] or "").strip()
        if not pid or not (r["text"] or "").strip() or not (r["l1_id"] or "").strip():
            raise ValueError(f"{path}, fila {n}: policy_id, text y l1_id no pueden quedar vacios")
        if pid in seen:
            raise ValueError(f"{path}, fila {n}: policy_id repetido {pid!r}")
        seen.add(pid)
        leaves.append({"id": pid, "label": r["label"].strip(),
                       "tema": (r.get("l2_label") or "").strip(),
                       "on": r["l1_id"].strip(), "on_label": r["l1_label"].strip(),
                       "text": r["text"].strip()})
    return leaves


def _policies_csv_loader(path: Path) -> Callable[[], list[dict]]:
    return lambda: read_policies_csv(path)


PLANS: dict[str, Plan] = {
    "pedn2050": Plan(
        key="pedn2050", name="PEDN 2050", load=_pedn_leaves,
        leaf="sub-temática", leaves="sub-temáticas",
        level1="ON", level1_long="Objetivo Nacional", level2="Temática",
        judge_leaf="sub-tematica",
        judge_scope="del Plan Estrategico de Desarrollo Nacional (PEDN 2050, CEPLAN)",
        judge_header="SUB-TEMATICAS", judge_level2_tag="tematica",
        translate_system=lb_ceplan._TRANSLATE_SYSTEM,
        file_prefix="ceplan", leaf_slug="subtematica",
        csv_columns=("on", "tematica", "sub_tematica"),
        cache_dir=REPO_ROOT / "salidas" / "topics" / "ceplan",
        source_note="`Líneas de Inv.` de datos/PEDN2050.xlsx",
        country="Peru", home_dataset="pucp",
    ),
    "pnd_ec_2025": Plan(
        key="pnd_ec_2025", name="PND 2025-2029 (Ecuador)",
        load=_policies_csv_loader(REPO_ROOT / "salidas" / "datasets" / "ecotec" / "policies.csv"),
        leaf="política", leaves="políticas",
        level1="Eje", level1_long="Eje", level2="Objetivo",
        judge_leaf="politica",
        judge_scope=("del Plan Nacional de Desarrollo 2025-2029 del Ecuador "
                     "(\"Ecuador no se detiene\")"),
        judge_header="POLITICAS", judge_level2_tag="objetivo",
        translate_system=(
            "Traduces al ingles textos de planificacion publica ecuatoriana (Plan Nacional de "
            "Desarrollo 2025-2029). Traduccion fiel y natural, sin resumir ni agregar nada. Responde "
            "SOLO con un arreglo JSON de strings, uno por texto de entrada, en el mismo orden."),
        file_prefix="pnd", leaf_slug="politica",
        csv_columns=("eje", "objetivo", "politica"),
        cache_dir=REPO_ROOT / "salidas" / "topics" / "plans" / "pnd_ec_2025",
        source_note="columna `Política` de datos/ecotec/anexoPND25-29.xlsx "
                    "(enriquecida con su objetivo, indicadores y lineamientos ETN)",
        country="Ecuador", home_dataset="ecotec",
    ),
    # Taxonomia de dominios del MIT AI Risk Repository (v4, dic. 2025): no es
    # de un pais ni de una universidad. policies.csv: scripts/plans/mit_airisk.py.
    # El cruce es por tema: se buscan las unidades que estudian el tema de cada
    # categoria aunque no traten de IA (las descripciones del MIT hablan de IA,
    # y sin decirlo el verificador las rechazaria por eso). Usa
    # TOPIC_JUDGE_TEMPLATE: «estudia el tema», no «desarrolla o aporta a», que
    # con un daño no se lee bien. Su `text` esta en ingles, como la fuente:
    # translate_system lo pasa al espanol, y la cache "<slug>s_en.json" guarda
    # aqui la version en espanol (el cruce toma la mejor de las dos).
    "mit_airisk": Plan(
        key="mit_airisk", name="Repositorio de Riesgos de IA (MIT)",
        load=_policies_csv_loader(plan_csv("mit_airisk")),
        leaf="categoría de riesgo", leaves="categorías de riesgo",
        level1="Dominio", level1_long="Dominio", level2="",
        judge_leaf="categoria de riesgo",
        judge_scope="de la taxonomia del MIT AI Risk Repository",
        judge_header="CATEGORIAS DE RIESGO", judge_level2_tag="dominio",
        translate_system=(
            "Traduces al espanol textos de la taxonomia de riesgos de la inteligencia artificial "
            "del MIT AI Risk Repository. Traduccion fiel y natural, sin resumir ni agregar nada. "
            "Responde SOLO con un arreglo JSON de strings, uno por texto de entrada, en el mismo "
            "orden."),
        file_prefix="mitai", leaf_slug="categoria",
        csv_columns=("dominio", "nivel2", "categoria_riesgo"),
        cache_dir=REPO_ROOT / "salidas" / "topics" / "plans" / "mit_airisk",
        source_note="Domain Taxonomy del MIT AI Risk Repository v4 (24 sub-dominios, "
                    "enriquecidos con su descripcion y riesgos de ejemplo de la base)",
        country=None, home_dataset=None,
        # El cruce por tema junta candidatas de similitud pareja (0.50-0.57 en
        # una misma unidad) y el verificador es generoso con el grado 1: en una
        # muestra de 80 vinculos, la mitad de los de grado 1 no se sostenian.
        min_grade=2,
        judge_template=TOPIC_JUDGE_TEMPLATE,
    ),
    # Retos de la enciclica Magnifica Humanitas sobre la persona humana y la IA.
    # No es un documento de planificacion: la lista la armamos (borrador por
    # LLM, scripts/plans/enciclica.py) y la reviso una persona (63 de 86 retos;
    # datos/plans/enciclica_mh/revision_reporte.md). Los retos estan formulados
    # como acciones, asi que usa JUDGE_TEMPLATE («desarrolla o aporta a»).
    # min_grade=2 como el MIT, el otro plan sobre IA: sin una revision de
    # vinculos todavia, solo cuentan los claros.
    "enciclica_mh": Plan(
        key="enciclica_mh", name="Encíclica Magnifica Humanitas",
        load=_policies_csv_loader(plan_csv("enciclica_mh")),
        leaf="reto", leaves="retos",
        level1="Capítulo", level1_long="Capítulo", level2="Sección",
        judge_leaf="reto",
        judge_scope=("de la enciclica Magnifica Humanitas (Leon XIV, 2026), sobre la custodia de "
                     "la persona humana en el tiempo de la inteligencia artificial"),
        judge_header="RETOS", judge_level2_tag="seccion",
        translate_system=(
            "Traduces al ingles retos extraidos de una enciclica papal sobre la persona humana y la "
            "inteligencia artificial. Traduccion fiel y natural, sin resumir ni agregar nada. "
            "Responde SOLO con un arreglo JSON de strings, uno por texto de entrada, en el mismo "
            "orden."),
        file_prefix="enciclica", leaf_slug="reto",
        csv_columns=("capitulo", "seccion", "reto"),
        cache_dir=REPO_ROOT / "salidas" / "topics" / "plans" / "enciclica_mh",
        source_note="retos de la enciclica Magnifica Humanitas: borrador por LLM revisado a mano "
                    "(datos/plans/enciclica_mh/policies.csv)",
        country=None, home_dataset=None,
        judge_feminine=False,
        min_grade=2,
    ),
    # Retos de politica publica del Peru que arma el equipo del Libro Blanco
    # (22 retos en 5 ejes; datos/plans/retos_lb/policies.csv, que escribe
    # scripts/plans/retos_lb.py). Sintesis propia, no un plan oficial. Es del
    # Peru y sobre politica publica como el PEDN, asi que usa JUDGE_TEMPLATE y
    # min_grade=1 como los planes nacionales.
    "retos_lb": Plan(
        key="retos_lb", name="Retos del Libro Blanco",
        load=_policies_csv_loader(plan_csv("retos_lb")),
        leaf="reto", leaves="retos",
        level1="Eje", level1_long="Eje", level2="",
        judge_leaf="reto",
        judge_scope=("de politica publica del Peru, de la lista de retos nacionales del Libro Blanco "
                     "LB-RPU 2050"),
        judge_header="RETOS", judge_level2_tag="eje",
        translate_system=(
            "Traduces al ingles retos de politica publica del Peru (desafios nacionales en seguridad, "
            "ambiente, desarrollo social, economia y gestion del Estado). Traduccion fiel y natural, "
            "sin resumir ni agregar nada. Responde SOLO con un arreglo JSON de strings, uno por texto "
            "de entrada, en el mismo orden."),
        file_prefix="retoslb", leaf_slug="reto",
        csv_columns=("eje", "nivel2", "reto"),
        cache_dir=REPO_ROOT / "salidas" / "topics" / "plans" / "retos_lb",
        source_note="hoja «Retos» de Insumos_Atlas_etapas (equipo del Libro Blanco), "
                    "datos/plans/retos_lb/policies.csv",
        country="Peru", home_dataset="pucp",
        judge_feminine=False,
    ),
    # Metas de los ODS (ONU, Agenda 2030): texto oficial en espanol del anexo
    # de A/RES/71/313 (datos/plans/ods/policies.csv, que escribe
    # scripts/plans/ods.py). Solo las 107 metas de resultado: las de medios de
    # implementacion (1.a..., todo el ODS 17) son genericas y quedan en
    # metas.csv. Sin pais. Las metas son objetivos («reducir...», «garantizar...»),
    # asi que usa JUDGE_TEMPLATE; min_grade=2 como los otros planes sin pais,
    # hasta revisar una muestra de vinculos.
    "ods": Plan(
        key="ods", name="Objetivos de Desarrollo Sostenible",
        load=_policies_csv_loader(plan_csv("ods")),
        leaf="meta", leaves="metas",
        level1="ODS", level1_long="Objetivo de Desarrollo Sostenible", level2="",
        judge_leaf="meta",
        judge_scope=("de los Objetivos de Desarrollo Sostenible (Agenda 2030 de las Naciones "
                     "Unidas)"),
        judge_header="METAS", judge_level2_tag="ods",
        translate_system=(
            "Traduces al ingles metas de los Objetivos de Desarrollo Sostenible de la Agenda 2030 "
            "de las Naciones Unidas. Traduccion fiel y natural, sin resumir ni agregar nada. "
            "Responde SOLO con un arreglo JSON de strings, uno por texto de entrada, en el mismo "
            "orden."),
        file_prefix="ods", leaf_slug="meta",
        csv_columns=("ods", "nivel2", "meta"),
        cache_dir=REPO_ROOT / "salidas" / "topics" / "plans" / "ods",
        source_note="metas de resultado de los ODS, texto oficial en espanol del anexo de "
                    "A/RES/71/313 (UNSD), datos/plans/ods/policies.csv",
        country=None, home_dataset=None,
        min_grade=2,
    ),
}


def get(key: str) -> Plan:
    if key not in PLANS:
        raise KeyError(f"plan desconocido: {key!r}; disponibles: {sorted(PLANS)}")
    return PLANS[key]
