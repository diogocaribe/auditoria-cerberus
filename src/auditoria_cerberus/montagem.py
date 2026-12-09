"""Montagem, editável na tela, de polígonos a partir dos pontos extraídos.

O banco sugere os polígonos (``db.poligono_dos_pontos``). Aqui essa sugestão vira
uma tabela de vértices (ponto, polígono, ordem, latitude, longitude) que quem confere
pode corrigir, e a tabela corrigida vira de novo polígonos.
"""

import math
from typing import Any

import pandas as pd

from auditoria_cerberus.mapa import RAIO_TERRA_M

COLUNAS = ["ponto", "poligono", "ordem", "latitude", "longitude"]


def _lonlat(geojson: dict[str, Any] | None) -> list[tuple[float, float]]:
    """(lon, lat) dos pontos de um Point/MultiPoint GeoJSON."""
    if not geojson or not geojson.get("coordinates"):
        return []
    coords = geojson["coordinates"]
    if geojson["type"] == "Point":
        coords = [coords]
    return [(float(lon), float(lat)) for lon, lat, *_ in coords]


def tabela_vertices(pontos: dict[str, Any] | None, grupos: list[dict[str, Any]]) -> pd.DataFrame:
    """Uma linha por ponto extraído, com o polígono e a ordem sugeridos.

    ``pontos`` é o MultiPoint dos pontos extraídos e ``grupos`` os polígonos sugeridos
    (``grupo`` e ``geom`` Polygon), no mesmo datum. Cada vértice do contorno sugerido é
    ligado ao ponto de mesma coordenada. Ponto que não entrou em nenhum contorno
    (repetido ou interior à envoltória convexa) fica sem polígono e sem ordem.
    """
    coords = _lonlat(pontos)
    linhas = [
        {"ponto": i, "poligono": None, "ordem": None, "latitude": lat, "longitude": lon}
        for i, (lon, lat) in enumerate(coords, start=1)
    ]
    por_coordenada: dict[tuple[float, float], int] = {}
    for i, c in enumerate(coords):
        por_coordenada.setdefault(c, i)  # repetido: liga ao primeiro
    for g in grupos:
        if not g.get("geom"):
            continue
        anel = g["geom"]["coordinates"][0][:-1]  # sem o vértice que fecha o contorno
        for ordem, (lon, lat, *_) in enumerate(anel, start=1):
            i = por_coordenada.get((float(lon), float(lat)))
            if i is not None and linhas[i]["poligono"] is None:
                linhas[i]["poligono"] = int(g["grupo"])
                linhas[i]["ordem"] = ordem
    df = pd.DataFrame(linhas, columns=COLUNAS)
    return df.astype({"ponto": "int64", "poligono": "Int64", "ordem": "Int64"})


def area_ha(anel: list[tuple[float, float]]) -> float:
    """Área (ha) de um contorno (lon, lat) na esfera de raio médio.

    Fórmula de Chamberlain e Duquette: para áreas de imóveis, difere do elipsoide em
    menos de 0,5%, como a distância do mapa.
    """
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(anel, anel[1:] + anel[:1]):
        total += math.radians(lon2 - lon1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total) * RAIO_TERRA_M**2 / 2 / 10_000


def _cruzam(p1, p2, q1, q2) -> bool:
    """Os segmentos p1–p2 e q1–q2 se cruzam ou se tocam."""

    def lado(a, b, c) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def sobre(a, b, c) -> bool:  # c, colinear com a–b, está no segmento a–b
        return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])

    d1, d2, d3, d4 = lado(q1, q2, p1), lado(q1, q2, p2), lado(p1, p2, q1), lado(p1, p2, q2)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return True
    return (
        (d1 == 0 and sobre(q1, q2, p1)) or (d2 == 0 and sobre(q1, q2, p2))
        or (d3 == 0 and sobre(p1, p2, q1)) or (d4 == 0 and sobre(p1, p2, q2))
    )


def _colineares(anel: list[tuple[float, float]]) -> bool:
    a = anel[0]
    b = next((p for p in anel if p != a), a)
    return all((b[0] - a[0]) * (c[1] - a[1]) == (b[1] - a[1]) * (c[0] - a[0]) for c in anel)


def contorno_simples(anel: list[tuple[float, float]]) -> bool:
    """O contorno fechado não cruza a si mesmo (lados não vizinhos não se tocam)."""
    n = len(anel)
    lados = [(anel[i], anel[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # primeiro e último lados são vizinhos
            if _cruzam(*lados[i], *lados[j]):
                return False
    return True


def montar(vertices: pd.DataFrame) -> dict[str, Any]:
    """Polígonos da tabela de vértices: um por número em ``poligono``, na ``ordem``.

    Linhas sem polígono, sem ordem ou sem coordenada ficam de fora; vértice que repete
    o anterior é ignorado. Devolve ``geom`` (MultiPolygon GeoJSON, ``None`` se nenhum
    polígono tem 3 vértices distintos), ``area_ha`` (soma) e ``grupos``: ``grupo``,
    ``n_vertices``, ``area_ha`` (``None`` se não fecha) e ``simples`` (não se cruza).
    """
    grupos, montados = [], []
    for grupo, linhas in _validos(vertices).groupby("poligono", sort=True):
        anel: list[tuple[float, float]] = []
        for lon, lat in zip(linhas["longitude"].astype(float), linhas["latitude"].astype(float)):
            if not anel or anel[-1] != (lon, lat):
                anel.append((lon, lat))
        if len(anel) > 1 and anel[0] == anel[-1]:
            anel.pop()
        fecha = len(set(anel)) >= 3 and not _colineares(anel)
        grupos.append({
            "grupo": int(grupo),
            "n_vertices": len(anel),
            "area_ha": area_ha(anel) if fecha else None,
            "simples": contorno_simples(anel) if fecha else None,
        })
        if fecha:
            montados.append([[list(p) for p in [*anel, anel[0]]]])
    return {
        "geom": {"type": "MultiPolygon", "coordinates": montados} if montados else None,
        "area_ha": sum(g["area_ha"] for g in grupos if g["area_ha"] is not None) if montados else None,
        "grupos": grupos,
    }


def _validos(vertices: pd.DataFrame) -> pd.DataFrame:
    """Linhas com polígono, ordem e coordenada, na ordem do contorno."""
    validos = vertices.dropna(subset=["poligono", "ordem", "latitude", "longitude"])
    return validos.sort_values(["poligono", "ordem", "ponto"])


def vertices_do_rascunho(vertices: pd.DataFrame) -> list[dict[str, Any]]:
    """Vértices do rascunho por polígono, na ordem do contorno, para o mapa editável.

    Cada polígono vem como ``grupo`` e ``vertices`` ({ponto, lat, lon}); diferente de
    ``montar``, inclui os polígonos que ainda não fecham, para poderem ser corrigidos.
    """
    return [
        {
            "grupo": int(grupo),
            "vertices": [
                {"ponto": int(p), "lat": float(lat), "lon": float(lon)}
                for p, lat, lon in zip(linhas["ponto"], linhas["latitude"], linhas["longitude"])
            ],
        }
        for grupo, linhas in _validos(vertices).groupby("poligono", sort=True)
    ]


def mover_vertice(vertices: pd.DataFrame, ponto: int, lat: float, lon: float) -> pd.DataFrame:
    """Cópia da tabela com a coordenada do ``ponto`` trocada (vértice arrastado no mapa)."""
    movida = vertices.copy()
    linha = movida["ponto"] == int(ponto)
    if not linha.any():
        raise KeyError(f"ponto {ponto} não está na tabela")
    movida.loc[linha, ["latitude", "longitude"]] = [float(lat), float(lon)]
    return movida
