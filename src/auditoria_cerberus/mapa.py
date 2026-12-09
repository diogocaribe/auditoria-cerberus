"""Mapa Leaflet com as geometrias de um auto de infração, editável no rascunho.

O mapa é um componente Streamlit v2 (``mapa.js``/``mapa.css``): o Python manda as
camadas como dados e o navegador desenha com Leaflet. Os vértices do rascunho dos
polígonos podem ser movidos, inseridos e removidos no mapa; cada edição volta ao
Python como o gatilho ``edicao`` (veja ``mapa.js``).

Nenhum texto vindo do banco ou do LLM entra no mapa: rótulos e tooltips são
montados apenas com números (índices e coordenadas) e com o nome do datum.
"""

import math
from collections.abc import Callable
from itertools import combinations
from pathlib import Path
from typing import Any

import streamlit as st

RAIO_TERRA_M = 6_371_008.8  # raio médio (IUGG)

_PASTA = Path(__file__).parent
_LEAFLET_CSS = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css"

_COMPONENTE = st.components.v2.component(
    "mapa_auditoria_cerberus",
    html=f'''
<link rel="stylesheet" href="{_LEAFLET_CSS}" />
<div class="mapa-leaflet" role="application" aria-label="Mapa do auto de infração"></div>
''',
    css=(_PASTA / "mapa.css").read_text(encoding="utf-8"),
    js=(_PASTA / "mapa.js").read_text(encoding="utf-8"),
    # Sem shadow DOM: o CSS do Leaflet precisa alcançar o mapa e os painéis dele.
    isolate_styles=False,
)


def _pontos(geojson: dict[str, Any] | None) -> list[tuple[float, float]]:
    """Lista de (lat, lon) de um Point/MultiPoint GeoJSON."""
    if not geojson or not geojson.get("coordinates"):
        return []  # nulo ou vazio (POINT EMPTY)
    coords = geojson["coordinates"]
    if geojson["type"] == "Point":
        coords = [coords]
    elif geojson["type"] != "MultiPoint":
        return []  # outro tipo de geometria: não é desenhado como ponto
    return [(float(lat), float(lon)) for lon, lat, *_ in coords]


def _aneis(geojson: dict[str, Any] | None) -> list[list[tuple[float, float]]]:
    """Anéis externos (lat, lon) de um Polygon/MultiPolygon GeoJSON."""
    if not geojson or not geojson.get("coordinates"):
        return []  # nulo ou vazio (POLYGON EMPTY)
    poligonos = geojson["coordinates"]
    if geojson["type"] == "Polygon":
        poligonos = [poligonos]
    elif geojson["type"] != "MultiPolygon":
        return []  # outro tipo de geometria: não é desenhado como polígono
    return [[(float(lat), float(lon)) for lon, lat, *_ in poligono[0]] for poligono in poligonos if poligono]


def distancia_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distância (m) entre dois pontos (lat, lon) pela fórmula de haversine.

    Esfera de raio médio: difere da geodésica no elipsoide em menos de 0,5%.
    """
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * RAIO_TERRA_M * math.asin(math.sqrt(min(1.0, h)))


def maior_distancia(
    pontos: list[tuple[float, float]],
) -> tuple[float, tuple[float, float], tuple[float, float]] | None:
    """Maior distância entre dois pontos do conjunto, e o par que a define."""
    distintos = list(dict.fromkeys(pontos))
    if len(distintos) < 2:
        return None
    a, b = max(combinations(distintos, 2), key=lambda par: distancia_m(*par))
    return distancia_m(a, b), a, b


def dados_mapa(
    pontos_extraidos: dict[str, Any] | None,
    poligonos_extraidos: dict[str, Any] | None,
    pontos_cerberus: dict[str, Any] | None,
    *,
    altura: int,
    datum_extracao: str = "SIRGAS 2000",
    datum_cerberus: str = "SIRGAS 2000",
    rascunho: list[dict[str, Any]] | None = None,
    rascunho_editavel: bool = False,
    rascunho_pontos: list[tuple[float, float]] | None = None,
    mostrar_rascunho: bool = True,
    vista: str = "",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Dados do mapa (para ``exibir_mapa``) e um resumo das feições desenhadas.

    As geometrias extraídas devem chegar em ``datum_extracao`` e as do Cerberus em
    ``datum_cerberus``; os datuns só aparecem nos tooltips.
    O mapa não reprojeta nada: coordenadas são desenhadas como vêm.

    ``rascunho`` são os polígonos montados a partir dos pontos extraídos (em
    ``datum_extracao``), como ``montagem.vertices_do_rascunho`` os devolve: ``grupo``
    e ``vertices`` ({ponto, lat, lon, adicionado}) na ordem do contorno. Com
    ``rascunho_editavel`` os vértices podem ser movidos, inseridos e removidos; com
    ``mostrar_rascunho=False`` a camada começa desligada. ``rascunho_pontos`` são
    coordenadas (lat, lon) que, no rascunho, ficam como pontos (os vértices de um
    polígono extraído que na verdade são pontos), em ``datum_extracao``.
    ``vista`` identifica o enquadramento: quando muda, o mapa volta a enquadrar as
    feições; enquanto é o mesmo, zoom e posição ficam onde quem confere deixou.
    O mapa base é só a imagem de satélite da Esri, e o botão direito do mouse copia
    a coordenada clicada ("lat, lon") para a área de transferência.
    A maior distância é medida entre todos os pontos desenhados (extraídos e do
    Cerberus), já nos datuns exibidos.
    """
    pts = _pontos(pontos_extraidos)
    aneis = _aneis(poligonos_extraidos)
    pts_cerberus = _pontos(pontos_cerberus)
    poligonos_rascunho = [
        {
            "grupo": int(g["grupo"]),
            "vertices": [
                {
                    "ponto": int(v["ponto"]),
                    "lat": float(v["lat"]),
                    "lon": float(v["lon"]),
                    "adicionado": bool(v.get("adicionado", False)),
                }
                for v in g["vertices"]
            ],
        }
        for g in rascunho or []
        if g["vertices"]
    ]
    pontos_rascunho = [(float(lat), float(lon)) for lat, lon in rascunho_pontos or []]
    vertices = [(v["lat"], v["lon"]) for g in poligonos_rascunho for v in g["vertices"]] + pontos_rascunho
    distancia = maior_distancia(pts + pts_cerberus)

    todos = pts + pts_cerberus + [p for anel in aneis for p in anel] + vertices
    limites = None
    if todos:
        lats = [p[0] for p in todos]
        lons = [p[1] for p in todos]
        limites = [[min(lats), min(lons)], [max(lats), max(lons)]]

    dados = {
        "altura": altura,
        "vista": vista,
        "limites": limites,
        "datum_extracao": datum_extracao,
        "datum_cerberus": datum_cerberus,
        "pontos": [list(p) for p in pts],
        "poligonos": [[list(p) for p in anel] for anel in aneis],
        "cerberus": [list(p) for p in pts_cerberus],
        "rascunho": {
            "poligonos": poligonos_rascunho,
            "pontos": [list(p) for p in pontos_rascunho],
            "editavel": rascunho_editavel,
            "mostrar": mostrar_rascunho,
        },
        "distancia": (
            {"a": list(distancia[1]), "b": list(distancia[2]), "texto": f"{distancia[0]:,.0f}".replace(",", ".")}
            if distancia
            else None
        ),
    }
    contagem = {
        "pontos_extraidos": len(pts),
        "poligonos_extraidos": len(aneis),
        "pontos_cerberus": len(pts_cerberus),
        "poligonos_montados": sum(len({(v["lat"], v["lon"]) for v in g["vertices"]}) >= 3 for g in poligonos_rascunho),
        "pontos_rascunho": len(pontos_rascunho),
        "maior_distancia_m": distancia[0] if distancia else None,
    }
    return dados, contagem


def exibir_mapa(
    dados: dict[str, Any],
    *,
    key: str,
    on_edicao: Callable[[], None] | None = None,
) -> Any:
    """Monta o mapa com os ``dados`` de ``dados_mapa``.

    A cada edição do rascunho no mapa, ``on_edicao`` é chamado antes da nova execução
    do script; a edição está em ``st.session_state[key].edicao``: ``acao`` "mover"
    ({ponto, lat, lon}), "inserir" ({grupo, depois_de, lat, lon}) ou "remover" ({ponto}).
    """
    return _COMPONENTE(
        key=key,
        data=dados,
        height=dados["altura"],
        on_edicao_change=on_edicao or (lambda: None),
    )
