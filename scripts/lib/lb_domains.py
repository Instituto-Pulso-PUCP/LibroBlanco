"""Definicion de los dos dominios: proyectos y publicaciones.

Separados a proposito. Cada dominio tiene su propio corpus, sus propias
columnas de texto y —lo importante— SU PROPIO ESPACIO DE TEMAS: los temas de
proyectos y los de publicaciones no se mezclan ni se comparan entre si. Si en
algun momento hace falta cruzarlos, tiene que ser un paso explicito y aparte,
no un efecto lateral de compartir tabla.

Anadir un dataset nuevo = un adaptador en scripts/datasets/ que escriba los
CSV estandar (projects / publications / links / policies), una entrada aqui
por cada dominio, su institucion en DATASETS, su plan por defecto en lb_plans
y el valor del enum en RDS (sql/migrations/). El resto del pipeline (extraccion, normalizacion,
cuantificacion, reportes, cruce con el plan) no cambia.
"""

from __future__ import annotations

import csv
import sys
from dataclasses import dataclass, field
from pathlib import Path

import lb_titles

REPO_ROOT = Path(__file__).resolve().parents[2]

# Marcadores de "vacio" que aparecen en los CSV de origen y que NO deben
# contar como texto (ver EXPERIMENTS.md: el "-" del ground truth, y la columna
# Abstract de Scopus que en realidad es un enlace a scopus.com).
EMPTY_MARKERS = {"", "-", "--", "n/a", "na", "null", "none", "sin informacion",
                 "sin información", "[no disponible]"}
JUNK_PREFIXES = ("http://", "https://", "www.scopus.com")


@dataclass
class Domain:
    key: str
    label: str
    source_csv: Path
    id_column: str
    title_column: str
    # Columnas cuyo texto se concatena y se manda al LLM y a los embeddings.
    # Este es EXACTAMENTE el conjunto que audita el reporte de cobertura.
    text_columns: list[str]
    # Columnas de metadatos que se guardan pero no se embeben.
    metadata_columns: list[str] = field(default_factory=list)
    year_column: str = "year"
    grouping_column: str = ""
    knowledge_area_column: str = ""
    # Columnas que existen en el origen pero se excluyen del texto a proposito,
    # con el motivo. Salen en el reporte de cobertura como excluidas.
    excluded_columns: dict[str, str] = field(default_factory=dict)
    # Una unidad sin ninguna de estas columnas llena no se procesa.
    required_any: list[str] = field(default_factory=list)
    # Universo minimo declarado: una fila entra solo si TODAS estas columnas
    # tienen valor (filter_min_requirements). Vacio = entra todo lo recibido.
    min_required_all: list[str] = field(default_factory=list)

    # --- A que dataset pertenece y como se nombra --------------------------
    dataset: str = "pucp"
    kind: str = "projects"             # "projects" | "publications"
    short_label: str = ""              # "Proyectos", para titulos de reportes
    noun: str = ""                     # "proyectos", para frases
    # Plan contra el que se cruzan las unidades POR DEFECTO (clave de
    # lb_plans). Cualquier dominio se puede cruzar con cualquier plan:
    # ceplan_units.py --plan <clave>.
    plan: str = "pedn2050"

    # --- Texto auxiliar: filas de otro CSV unidas por clave ----------------
    # Para proyectos, el CSV de origen no trae resumen (el export CRIS solo lo
    # tiene para proyectos recientes, que estan fuera de este universo). El
    # unico contenido disponible es el de los RESULTADOS DECLARADOS del
    # proyecto: sus publicaciones. Ojo con lo que eso significa: el tema pasa a
    # describir lo que el proyecto publico, no lo que se propuso.
    aux_csv: Path | None = None
    aux_join_column: str = ""          # columna de union en el CSV auxiliar
    aux_text_columns: list[str] = field(default_factory=list)
    aux_max_rows: int = 5              # cuantos resultados por unidad, como maximo
    aux_label: str = "resultado declarado"
    # Si se declara, el auxiliar es un FALLBACK, no un agregado: solo se usa
    # cuando estas columnas, juntas, no llegan a aux_min_primary_chars. Sin
    # esto, el texto de "lo que el proyecto publico" (aux) se apila siempre
    # encima de "lo que el proyecto dice que es" (p.ej. cris_abstract), aun
    # cuando la segunda ya es una descripcion completa por si sola.
    aux_primary_columns: list[str] = field(default_factory=list)
    aux_min_primary_chars: int = 0


@dataclass(frozen=True)
class Dataset:
    """La institucion detras de un dataset. El pais y el gentilicio van en el
    prompt del verificador del cruce con un plan (lb_plans.Plan.judge_system):
    sin tildes, como el resto de ese prompt."""
    label: str                 # "PUCP"
    country: str               # "Peru"
    demonym: str               # "peruana": "investigacion universitaria peruana"


DATASETS: dict[str, Dataset] = {
    "pucp": Dataset(label="PUCP", country="Peru", demonym="peruana"),
    "ecotec": Dataset(label="ECOTEC", country="Ecuador", demonym="ecuatoriana"),
    # Programa del Estado que cofinancia innovacion, sobre todo de empresas: el
    # gentilicio entra en el prompt del verificador ("investigacion universitaria
    # peruana") y habria que revisarlo antes del primer cruce con un plan.
    "proinnovate": Dataset(label="PROINNÓVATE", country="Peru", demonym="peruana"),
}


def dataset(key: str) -> Dataset:
    if key not in DATASETS:
        raise KeyError(f"dataset desconocido: {key!r}; disponibles: {sorted(DATASETS)}")
    return DATASETS[key]


DOMAINS: dict[str, Domain] = {
    "projects": Domain(
        key="projects",
        label="Proyectos de investigacion PUCP concluidos (2010+, segun CRIS)",
        source_csv=REPO_ROOT / "salidas" / "01_projects_closed_con_cris.csv",
        id_column="project_id",
        title_column="title",
        # 2026-09-30: reducido a estas tres tras el export CRIS del 29-set
        # (cris_abstract paso de 0.9% a 66.3% de los 975 proyectos). Se probo
        # con knowledge_area + research_line* sumados: la mediana de
        # caracteres casi no cambiaba (1547 -> 1569) porque son etiquetas
        # cortas, y quedaban implicitos en cris_keywords de todos modos.
        # cris_fos se dejo fuera a proposito: solo 6 valores posibles en toda
        # la universidad (a veces repetido, "Social sciences||Social
        # sciences"), aporta casi nada. cris_ocde_subject nunca aporto nada
        # (son URIs, ver excluded_columns).
        text_columns=["title", "cris_abstract", "cris_keywords"],
        metadata_columns=[
            "year", "project_type", "knowledge_area", "executing_unit",
            "executing_section", "funding_type", "coordinator_norm",
        ],
        grouping_column="executing_unit",
        knowledge_area_column="knowledge_area",
        excluded_columns={
            "funder": "Nombre del financiador: identifica la fuente de fondos, no el tema.",
            "funding_type": "Interno/externo: administrativo, no tematico.",
            "cris_coinvestigators": "Nombres de personas: introducen ruido de nombres propios.",
            "coordinator_norm": "Idem; se guarda como metadato pero no se embebe.",
            "status": "Constante en este universo (todos cerrados).",
            "cris_fos": "Solo 6 valores posibles en toda la universidad (a veces repetido "
                       "literalmente); casi no discrimina entre proyectos.",
            "cris_ocde_subject": "Son URIs (p.ej. .../ford#5.07.03), no texto: clean_value() las "
                                 "descarta. Nunca aporto un caracter al embedding, en ningun export.",
            "knowledge_area": "Etiqueta corta; con cris_abstract presente aporta poco texto nuevo. "
                              "Se sigue guardando como metadato (knowledge_area_column) para "
                              "mostrarla, solo no se embebe.",
            "research_line_1": "Idem knowledge_area.", "research_line_2": "Idem.",
            "research_line_3": "Idem.", "research_line_4": "Idem.", "research_line": "Idem.",
        },
        required_any=["title", "cris_abstract", "cris_keywords"],
        # 2026-09-29: title + cris_abstract (antes knowledge_area + linea de
        # investigacion, que dejaba 409). Medido por longitud de texto, los
        # proyectos que calificaban SOLO por knowledge_area+linea tenian una
        # mediana de 801 caracteres; los que califican solo por abstract, 1547.
        # Concluido en CRIS + inicio 2010+ ya viene aplicado en el CSV de origen
        # (scripts/addons/build_projects_from_cris.py).
        min_required_all=["title", "cris_abstract"],
        short_label="Proyectos", noun="proyectos",
        aux_csv=REPO_ROOT / "salidas" / "06_project_results_ground_truth.csv",
        aux_join_column="project_id",
        # Orden deliberado: primero el titulo del resultado, luego el mejor
        # resumen disponible. clean_value ya descarta el "-" y las celdas que
        # en realidad son un enlace (la columna Abstract de Scopus lo es).
        aux_text_columns=["result_title", "resumen", "openalex_abstract",
                          "source_abstract", "palabras_clave", "source_keywords"],
        aux_max_rows=5,
        aux_label="resultado declarado del proyecto",
        # Fallback, no agregado: el universo minimo ya exige cris_abstract, asi
        # que esto solo se activa para el puñado de proyectos cuyo abstract es
        # mas corto que un tuit.
        aux_primary_columns=["cris_abstract"],
        aux_min_primary_chars=200,
    ),
    "publications": Domain(
        key="publications",
        label="Publicaciones PUCP (catalogo Scopus+WoS+RI deduplicado)",
        source_csv=REPO_ROOT / "salidas" / "03_publications_master.csv",
        id_column="publication_id",
        title_column="title",
        text_columns=["title", "abstract", "keywords", "journal"],
        metadata_columns=["year", "doi", "journal", "source_count"],
        grouping_column="journal",
        excluded_columns={
            "doi": "Identificador, sin contenido semantico.",
            "master_key": "Clave de deduplicacion interna.",
            "RI": "Banderas de procedencia, no tematicas.",
            "SCOPUS": "Idem.",
            "WOS": "Idem.",
        },
        required_any=["title", "abstract", "keywords"],
        kind="publications", short_label="Publicaciones", noun="publicaciones",
    ),
    # Tercer experimento de EXPERIMENTS.md: solo las publicaciones que son
    # resultado declarado de un proyecto del universo. Es el contraparte
    # directo del dominio "projects" -- responde "que publicaron de verdad
    # nuestros proyectos", con la misma unidad de analisis que ellos.
    # Espacio de temas PROPIO: no se comparan con los de projects ni con los
    # del catalogo completo.
    "publications_linked": Domain(
        key="publications_linked",
        label="Publicaciones derivadas de proyectos del universo (resultados declarados)",
        source_csv=REPO_ROOT / "salidas" / "07_publications_linked_full.csv",
        id_column="publication_id",
        title_column="title",
        text_columns=["title", "abstract", "keywords", "journal"],
        metadata_columns=["journal", "project_id", "abstract_source"],
        grouping_column="journal",
        excluded_columns={
            "abstract_source": "Procedencia del abstract: metadato de auditoria.",
            "project_id": "Proyecto que declaro el resultado; se guarda para trazar.",
        },
        required_any=["title", "abstract", "keywords"],
        # 2026-09-30: title + abstract. Se sacaron keywords (llenas en solo
        # 30.8% de las 1192 candidatas: era el cuello de botella, no una senal
        # de calidad) y que el proyecto padre tambien calificara (acoplaba este
        # universo a un criterio de otro dominio sin necesidad).
        min_required_all=["title", "abstract"],
        kind="publications", short_label="Publicaciones de proyectos", noun="publicaciones",
    ),

    # --- ECOTEC (Ecuador) -------------------------------------------------
    # CSV estandar de scripts/datasets/ecotec.py. El universo es el que entrega
    # ECOTEC: el pipeline no filtra proyectos (63, todos con descripcion).
    "ecotec_projects": Domain(
        key="ecotec_projects",
        label="Proyectos de investigacion ECOTEC (registro entregado por la universidad)",
        source_csv=REPO_ROOT / "salidas" / "datasets" / "ecotec" / "projects.csv",
        id_column="project_id",
        title_column="title",
        text_columns=["title", "abstract", "keywords"],
        metadata_columns=["year", "start_date", "end_date", "research_line"],
        grouping_column="research_line",
        knowledge_area_column="research_line",
        excluded_columns={
            "amount": "Monto concedido: administrativo, no tematico.",
            "start_date": "Fecha: se guarda como metadato, no es tematica.",
            "end_date": "Idem.",
            "research_line": "Etiqueta corta (5 lineas institucionales, a veces cortada en "
                             "\"(+1 mas)\"); se muestra como agrupacion, no se embebe.",
        },
        required_any=["title", "abstract", "keywords"],
        dataset="ecotec", short_label="Proyectos", noun="proyectos", plan="pnd_ec_2025",
    ),
    # Los articulos llegan solo con titulo; el abstract se recupero por titulo
    # (OpenAlex / Semantic Scholar / Crossref, verificado por lb_titles). Como
    # en PUCP, sin abstract no hay texto suficiente para extraer temas: entra
    # la publicacion con title + abstract (95 de 144 al 2026-10-28).
    "ecotec_publications": Domain(
        key="ecotec_publications",
        label="Articulos de proyectos ECOTEC (declarados por la universidad)",
        source_csv=REPO_ROOT / "salidas" / "datasets" / "ecotec" / "publications.csv",
        id_column="publication_id",
        title_column="title",
        text_columns=["title", "abstract", "keywords", "journal"],
        metadata_columns=["year", "doi", "journal", "abstract_source"],
        grouping_column="journal",
        excluded_columns={
            "openalex_keywords": "Generadas por OpenAlex, no por los autores, y a veces "
                                 "equivocadas (\"travel permits\" en un articulo de learning "
                                 "analytics). Decision del 2026-10-28.",
            "doi": "Identificador, sin contenido semantico.",
            "abstract_source": "Procedencia del abstract: metadato de auditoria.",
        },
        required_any=["title", "abstract", "keywords"],
        min_required_all=["title", "abstract"],
        dataset="ecotec", kind="publications", short_label="Publicaciones de proyectos",
        noun="publicaciones", plan="pnd_ec_2025",
    ),

    # --- PROINNÓVATE (Peru) ----------------------------------------------
    # CSV estandar de scripts/datasets/proinnovate.py: proyectos finalizados
    # desde 2010 sin becas, bootcamps, fotografia, misiones ni pasantias (6 130
    # al corte 07/07/2026). Los datos abiertos traen solo el TITULO: el texto de
    # cada unidad es el titulo y nada mas (decision del 2026-12-04, sabiendo que
    # rinde menos temas por unidad que un resumen). Unos 500 titulos son solo el
    # nombre de un emprendimiento ("JOINNUS") y no sostienen ningun tema.
    "proinnovate_projects": Domain(
        key="proinnovate_projects",
        label="Proyectos financiados por PROINNÓVATE, finalizados (2010+)",
        source_csv=REPO_ROOT / "salidas" / "datasets" / "proinnovate" / "projects.csv",
        id_column="project_id",
        title_column="title",
        text_columns=["title"],
        # Solo el año va al prompt: el fondo y la convocatoria ("MEJORA DE LA
        # CALIDAD - INDIVIDUAL") dirian el instrumento, no el tema del proyecto.
        metadata_columns=["year"],
        grouping_column="fund",
        excluded_columns={
            "fund": "Fondo (FIDECOM, FINCyT...): instrumento, no tema; es la agrupacion.",
            "call": "Convocatoria: instrumento, no tema.",
            "applicant": "Entidad solicitante, casi siempre una empresa: no tematico.",
            "department": "Ubicacion del solicitante: no tematico.",
            "amount": "Monto de recursos no reembolsables: administrativo.",
            "start_date": "Fecha: metadato, no tematica.",
            "end_date": "Idem.",
        },
        required_any=["title"],
        min_required_all=["title"],
        dataset="proinnovate", short_label="Proyectos", noun="proyectos", plan="pedn2050",
    ),
}


def get(key: str) -> Domain:
    if key not in DOMAINS:
        raise KeyError(f"dominio desconocido: {key!r}; disponibles: {sorted(DOMAINS)}")
    return DOMAINS[key]


def clean_year(value):
    """"2010.0" -> 2010. El Excel exporta el anio como float y la columna de la
    base es INTEGER, asi que el texto crudo no se puede insertar tal cual."""
    text = clean_value(value)
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def clean_value(value) -> str:
    """Normaliza un valor de celda a texto util, o cadena vacia.

    Filtra los marcadores de vacio y los valores que son en realidad un enlace
    (la columna Abstract de Scopus lo es en todas sus filas; ver EXPERIMENTS.md).
    """
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in EMPTY_MARKERS:
        return ""
    if text.lower().startswith(JUNK_PREFIXES):
        return ""
    return text


def read_source(domain: Domain) -> list[dict]:
    if not domain.source_csv.exists():
        raise FileNotFoundError(
            f"No existe {domain.source_csv}. Los CSV de salidas/ no estan versionados; "
            "hay que traerlos desde S3 (etapa 00) o regenerarlos con scripts/run_all.py.")
    # Los abstracts pueden ser largos; el limite por defecto de csv rompe.
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    with domain.source_csv.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def qualifying_project_ids(rows: list[dict] | None = None) -> set[str]:
    """project_id de los proyectos PUCP que cumplen el universo minimo
    declarado (``min_required_all`` del dominio "projects")."""
    domain = get("projects")
    if rows is None:
        rows = read_source(domain)
    kept, _ = filter_min_requirements(domain, rows)
    return {clean_value(r.get(domain.id_column)) for r in kept}


def filter_min_requirements(domain: Domain, rows: list[dict]) -> tuple[list[dict], int]:
    """Aplica el universo minimo declarado del dominio (``min_required_all``).

    Esto es una decision sobre CALIDAD de dato, declarada por dominio y
    separada de ``required_any`` (que solo evita unidades sin texto en
    absoluto). Un proyecto o publicacion puede tener texto suficiente para
    `to_units()` y aun asi no cumplir el universo minimo declarado. Los motivos
    de cada criterio estan junto a su declaracion en DOMAINS.
    """
    if not domain.min_required_all:
        return rows, 0
    kept = [r for r in rows if all(clean_value(r.get(c)) for c in domain.min_required_all)]
    return kept, len(rows) - len(kept)


def load_aux(domain: Domain) -> dict[str, list[dict]]:
    """Agrupa las filas del CSV auxiliar por su clave de union."""
    if not domain.aux_csv or not domain.aux_csv.exists():
        return {}
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    grouped: dict[str, list[dict]] = {}
    with domain.aux_csv.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = clean_value(row.get(domain.aux_join_column))
            if key:
                grouped.setdefault(key, []).append(row)
    return grouped


def aux_text(domain: Domain, aux_rows: list[dict]) -> tuple[list[str], list[str]]:
    """Texto aportado por las filas auxiliares de una unidad.

    Se ordenan poniendo delante las que traen resumen, para que el recorte por
    ``aux_max_rows`` conserve los resultados con contenido real en vez de los
    que solo tienen titulo.
    """
    def richness(row):
        return sum(len(clean_value(row.get(c))) for c in domain.aux_text_columns)

    parts, sources = [], []
    for index, row in enumerate(sorted(aux_rows, key=richness, reverse=True)[:domain.aux_max_rows]):
        for column in domain.aux_text_columns:
            value = clean_value(row.get(column))
            if not value:
                continue
            # El openalex_abstract emparejado por titulo sin verificar es de otra
            # obra en ~3 de cada 4 casos (hallazgo 2026-10-10): solo se usa si
            # vino por DOI o el titulo de la obra coincide con el declarado.
            if column == "openalex_abstract" and not lb_titles.openalex_abstract_is_valid(
                    row, clean_value(row.get("result_title"))):
                continue
            parts.append(value)
            sources.append(f"aux:{column}")
            # Un solo resumen por resultado: en cuanto hay uno bueno, no se
            # apilan las tres variantes de la misma publicacion.
            if column in ("resumen", "openalex_abstract", "source_abstract"):
                break
    return parts, sources


def build_text(domain: Domain, row: dict, max_chars: int = 0,
               extra: tuple[list[str], list[str]] | None = None) -> tuple[str, list[str]]:
    """Concatena las columnas de texto del dominio. Devuelve (texto, fuentes).

    Las columnas vacias se omiten en vez de rellenarse con un marcador: meter
    "Sin informacion" en el texto le da al modelo de embeddings una senal
    espuria compartida por todas las filas incompletas, y esas filas terminan
    agrupandose entre si por su falta de datos y no por su tema.
    """
    parts, sources = [], []
    for column in domain.text_columns:
        value = clean_value(row.get(column))
        if not value:
            continue
        parts.append(value)
        sources.append(column)
    if extra:
        parts.extend(extra[0])
        sources.extend(extra[1])
    text = ". ".join(parts)
    if max_chars and len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0]
    return text, sources


def to_units(domain: Domain, rows: list[dict], max_chars: int = 0,
             use_aux: bool = True) -> tuple[list[dict], list[dict]]:
    """Convierte filas crudas en unidades. Devuelve (unidades, descartadas)."""
    aux = load_aux(domain) if use_aux else {}
    units, dropped = [], []
    for row in rows:
        unit_id = clean_value(row.get(domain.id_column))
        if not unit_id:
            dropped.append({"unit_id": "", "reason": "sin id"})
            continue
        aux_rows = aux.get(unit_id, [])
        if domain.aux_primary_columns:
            primary_chars = sum(len(clean_value(row.get(c))) for c in domain.aux_primary_columns)
            if primary_chars >= domain.aux_min_primary_chars:
                aux_rows = []  # la fuente primaria ya alcanza: no apilar el fallback
        extra = aux_text(domain, aux_rows) if aux_rows else None
        if domain.required_any and not any(
                clean_value(row.get(c)) for c in domain.required_any) and not extra:
            dropped.append({"unit_id": unit_id,
                            "reason": f"ninguna de {domain.required_any} tiene valor"})
            continue
        text, sources = build_text(domain, row, max_chars, extra)
        if not text:
            dropped.append({"unit_id": unit_id, "reason": "texto vacio tras limpieza"})
            continue
        units.append({
            "unit_id": unit_id,
            "title": clean_value(row.get(domain.title_column)),
            "year": clean_year(row.get(domain.year_column)),
            "grouping": clean_value(row.get(domain.grouping_column)) if domain.grouping_column else "",
            "knowledge_area": (clean_value(row.get(domain.knowledge_area_column))
                               if domain.knowledge_area_column else ""),
            "text": text,
            "text_sources": sources,
            "aux_rows_used": min(len(aux_rows), domain.aux_max_rows),
            "source_row": {c: clean_value(row.get(c)) for c in domain.metadata_columns},
        })
    return units, dropped
