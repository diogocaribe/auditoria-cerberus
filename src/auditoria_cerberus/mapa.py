"""Mapa Leaflet (via folium) com as geometrias de um auto de infração.

O HTML gerado é embutido com ``st.iframe``. Por isso nenhum texto vindo do
banco ou do LLM entra no mapa: rótulos e tooltips são montados aqui apenas com
números (índices e coordenadas).
"""

from typing import Any

import folium

COR_PONTO_EXTRAIDO = "#1d4ed8"  # azul
COR_POLIGONO_EXTRAIDO = "#ea580c"  # laranja
COR_PONTO_CERBERUS = "#111827"  # quase preto

_ESRI_IMAGERY = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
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


def montar_mapa(
    pontos_extraidos: dict[str, Any] | None,
    poligonos_extraidos: dict[str, Any] | None,
    pontos_cerberus: dict[str, Any] | None,
    *,
    altura: int,
) -> tuple[str, dict[str, int]]:
    """Devolve o HTML do mapa e a contagem de feições por camada."""
    pts = _pontos(pontos_extraidos)
    aneis = _aneis(poligonos_extraidos)
    pts_cerberus = _pontos(pontos_cerberus)

    mapa = folium.Map(
        location=[-12.5, -41.7],  # centro aproximado da Bahia
        zoom_start=6,
        tiles=None,
        control_scale=True,
        height=altura,
    )
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap").add_to(mapa)
    folium.TileLayer(
        _ESRI_IMAGERY, name="Imagem de satélite (Esri)", attr="Tiles © Esri", max_zoom=19
    ).add_to(mapa)

    camada_poligonos = folium.FeatureGroup(name=f"Polígonos extraídos ({len(aneis)})")
    for i, anel in enumerate(aneis, start=1):
        folium.Polygon(
            anel,
            color=COR_POLIGONO_EXTRAIDO,
            weight=2,
            fill=True,
            fill_opacity=0.25,
            tooltip=f"Polígono extraído {i} ({len(anel) - 1} vértices)",
        ).add_to(camada_poligonos)
    camada_poligonos.add_to(mapa)

    camada_cerberus = folium.FeatureGroup(name=f"Coordenadas do Cerberus ({len(pts_cerberus)})")
    for i, (lat, lon) in enumerate(pts_cerberus, start=1):
        folium.CircleMarker(
            (lat, lon),
            radius=9,
            color=COR_PONTO_CERBERUS,
            weight=2,
            fill=False,
            dash_array="4 3",
            tooltip=f"Cerberus {i}: {lat:.6f}, {lon:.6f}",
        ).add_to(camada_cerberus)
    camada_cerberus.add_to(mapa)

    camada_pontos = folium.FeatureGroup(name=f"Pontos extraídos ({len(pts)})")
    for i, (lat, lon) in enumerate(pts, start=1):
        folium.CircleMarker(
            (lat, lon),
            radius=6,
            color="#ffffff",
            weight=2,
            fill=True,
            fill_color=COR_PONTO_EXTRAIDO,
            fill_opacity=1,
            tooltip=f"Ponto extraído {i}: {lat:.6f}, {lon:.6f}",
        ).add_to(camada_pontos)
    camada_pontos.add_to(mapa)

    folium.LayerControl(collapsed=True).add_to(mapa)

    todos = pts + pts_cerberus + [p for anel in aneis for p in anel]
    if todos:
        lats = [p[0] for p in todos]
        lons = [p[1] for p in todos]
        mapa.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]], padding=(30, 30), max_zoom=16)

    contagem = {
        "pontos_extraidos": len(pts),
        "poligonos_extraidos": len(aneis),
        "pontos_cerberus": len(pts_cerberus),
    }
    return mapa.get_root().render(), contagem
