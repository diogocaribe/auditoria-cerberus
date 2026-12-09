"""Mapa Leaflet (via folium) com as geometrias de um auto de infração.

O HTML gerado é embutido com ``st.iframe``. Por isso nenhum texto vindo do
banco ou do LLM entra no mapa: rótulos e tooltips são montados aqui apenas com
números (índices e coordenadas).
"""

import math
from itertools import combinations
from typing import Any

import folium
from branca.element import MacroElement, Template

COR_PONTO_EXTRAIDO = "#1d4ed8"  # azul
COR_POLIGONO_EXTRAIDO = "#ea580c"  # laranja
COR_PONTO_CERBERUS = "#111827"  # quase preto
COR_POLIGONO_MONTADO = "#7c3aed"  # roxo
COR_MAIOR_DISTANCIA = "#dc2626"  # vermelho

RAIO_TERRA_M = 6_371_008.8  # raio médio (IUGG)

_ESRI_IMAGERY = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
)


class CopiarCoordenada(MacroElement):
    """Botão direito no mapa copia "lat, lon" (6 casas) e mostra um aviso no ponto clicado."""

    _template = Template("""
        {% macro script(this, kwargs) %}
        {{ this._parent.get_name() }}.on("contextmenu", function (e) {
            var texto = e.latlng.lat.toFixed(6) + ", " + e.latlng.lng.toFixed(6);
            var avisar = function (ok) {
                L.popup({closeButton: false, autoClose: true})
                    .setLatLng(e.latlng)
                    .setContent((ok ? "Copiado: " : "Copie: ") + texto + " ({{ this.datum }})")
                    .openOn({{ this._parent.get_name() }});
            };
            var reserva = function () {
                var campo = document.createElement("textarea");
                campo.value = texto;
                document.body.appendChild(campo);
                campo.select();
                var ok = false;
                try { ok = document.execCommand("copy"); } catch (err) {}
                document.body.removeChild(campo);
                avisar(ok);
            };
            if (navigator.clipboard && window.isSecureContext) {
                navigator.clipboard.writeText(texto).then(function () { avisar(true); }, reserva);
            } else {
                reserva();
            }
        });
        {% endmacro %}
    """)

    def __init__(self, datum: str):
        super().__init__()
        self._name = "CopiarCoordenada"
        self.datum = datum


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


def montar_mapa(
    pontos_extraidos: dict[str, Any] | None,
    poligonos_extraidos: dict[str, Any] | None,
    pontos_cerberus: dict[str, Any] | None,
    *,
    altura: int,
    datum_extracao: str = "SIRGAS 2000",
    datum_cerberus: str = "SIRGAS 2000",
    poligono_montado: dict[str, Any] | None = None,
    mostrar_poligono_montado: bool = True,
    base_satelite: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Devolve o HTML do mapa e um resumo das feições desenhadas.

    As geometrias extraídas devem chegar em ``datum_extracao`` e as do Cerberus em
    ``datum_cerberus``; os datuns só aparecem nos tooltips.
    O mapa não reprojeta nada: coordenadas são desenhadas como vêm.

    ``poligono_montado`` são os polígonos montados a partir dos pontos extraídos (em
    ``datum_extracao``); com ``mostrar_poligono_montado=False`` a camada vem desligada.
    Com ``base_satelite``, o mapa abre na imagem de satélite (para conferir o terreno).
    O botão direito do mouse copia a coordenada clicada ("lat, lon") para a área de
    transferência.
    A maior distância é medida entre todos os pontos desenhados (extraídos e do
    Cerberus), já nos datuns exibidos.
    """
    pts = _pontos(pontos_extraidos)
    aneis = _aneis(poligonos_extraidos)
    pts_cerberus = _pontos(pontos_cerberus)
    aneis_montados = _aneis(poligono_montado)
    distancia = maior_distancia(pts + pts_cerberus)

    mapa = folium.Map(
        location=[-12.5, -41.7],  # centro aproximado da Bahia
        zoom_start=6,
        tiles=None,
        control_scale=True,
        height=altura,
    )
    # Só a camada de fundo escolhida começa ligada (as duas ligadas: a última cobre a outra).
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap", show=not base_satelite).add_to(mapa)
    folium.TileLayer(
        _ESRI_IMAGERY, name="Imagem de satélite (Esri)", attr="Tiles © Esri", max_zoom=19, show=base_satelite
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

    if aneis_montados:
        camada_montado = folium.FeatureGroup(
            name=f"Rascunho dos polígonos ({len(aneis_montados)})", show=mostrar_poligono_montado
        )
        for i, anel in enumerate(aneis_montados, start=1):
            folium.Polygon(
                anel,
                color=COR_POLIGONO_MONTADO,
                weight=2,
                dash_array="6 4",
                fill=True,
                fill_opacity=0.15,
                tooltip=f"Rascunho: polígono {i} ({len(anel) - 1} vértices)",
            ).add_to(camada_montado)
        camada_montado.add_to(mapa)

    if distancia:
        metros, a, b = distancia
        camada_distancia = folium.FeatureGroup(name="Maior distância entre os pontos")
        folium.PolyLine(
            [a, b],
            color=COR_MAIOR_DISTANCIA,
            weight=2,
            dash_array="2 6",
            tooltip=f"Maior distância entre os pontos exibidos: {metros:,.0f} m".replace(",", "."),
        ).add_to(camada_distancia)
        camada_distancia.add_to(mapa)

    camada_cerberus = folium.FeatureGroup(name=f"Coordenadas do Cerberus ({len(pts_cerberus)})")
    for i, (lat, lon) in enumerate(pts_cerberus, start=1):
        folium.CircleMarker(
            (lat, lon),
            radius=9,
            color=COR_PONTO_CERBERUS,
            weight=2,
            fill=False,
            dash_array="4 3",
            tooltip=f"Cerberus {i}: {lat:.6f}, {lon:.6f} ({datum_cerberus})",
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
            tooltip=f"Ponto extraído {i}: {lat:.6f}, {lon:.6f} ({datum_extracao})",
        ).add_to(camada_pontos)
    camada_pontos.add_to(mapa)

    folium.LayerControl(collapsed=True).add_to(mapa)
    CopiarCoordenada(datum_extracao).add_to(mapa)

    todos = pts + pts_cerberus + [p for anel in aneis + aneis_montados for p in anel]
    if todos:
        lats = [p[0] for p in todos]
        lons = [p[1] for p in todos]
        mapa.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]], padding=(30, 30), max_zoom=16)

    contagem = {
        "pontos_extraidos": len(pts),
        "poligonos_extraidos": len(aneis),
        "pontos_cerberus": len(pts_cerberus),
        "poligonos_montados": len(aneis_montados),
        "maior_distancia_m": distancia[0] if distancia else None,
    }
    return mapa.get_root().render(), contagem
