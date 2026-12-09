"""Montagem, editável na tela, de polígonos a partir dos pontos extraídos.

O banco sugere os polígonos (``db.poligono_dos_pontos``). Aqui essa sugestão vira
uma tabela de vértices (ponto, polígono, ordem, latitude, longitude, origem) que quem
confere pode corrigir, na tela ou no mapa, e a tabela corrigida vira de novo polígonos.
Os pontos extraídos têm origem "texto"; vértices inseridos no mapa, origem "mapa", e
números depois dos extraídos.
"""

import math
from typing import Any

import pandas as pd

from auditoria_cerberus.mapa import RAIO_TERRA_M

COLUNAS = ["ponto", "origem", "poligono", "ordem", "latitude", "longitude"]
ORIGEM_TEXTO = "texto"
ORIGEM_MAPA = "mapa"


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
        {"ponto": i, "poligono": None, "ordem": None, "latitude": lat, "longitude": lon, "origem": ORIGEM_TEXTO}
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
    return _tipos(pd.DataFrame(linhas, columns=COLUNAS))


def tabela_do_poligono(poligonos: dict[str, Any] | None) -> pd.DataFrame:
    """Uma linha por vértice do polígono extraído, para corrigi-lo no rascunho.

    ``poligonos`` é o Polygon ou MultiPolygon GeoJSON extraído do texto. Cada polígono
    vira um número em ``poligono``, com os vértices do contorno externo na ordem em que
    estão (sem o que fecha o contorno); buracos ficam de fora. Os pontos são numerados
    em sequência, de 1 em diante, e têm origem "texto".
    """
    if not poligonos or not poligonos.get("coordinates"):
        return _tipos(pd.DataFrame([], columns=COLUNAS))
    coords = poligonos["coordinates"]
    if poligonos["type"] == "Polygon":
        coords = [coords]
    linhas = []
    for grupo, aneis in enumerate(coords, start=1):
        anel = [(float(lon), float(lat)) for lon, lat, *_ in aneis[0]]
        if len(anel) > 1 and anel[0] == anel[-1]:
            anel.pop()
        for ordem, (lon, lat) in enumerate(anel, start=1):
            linhas.append({
                "ponto": len(linhas) + 1, "poligono": grupo, "ordem": ordem,
                "latitude": lat, "longitude": lon, "origem": ORIGEM_TEXTO,
            })
    return _tipos(pd.DataFrame(linhas, columns=COLUNAS))


def _tipos(df: pd.DataFrame) -> pd.DataFrame:
    return df.astype({"ponto": "int64", "poligono": "Int64", "ordem": "Int64", "origem": "string"})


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

    Cada polígono vem como ``grupo`` e ``vertices`` ({ponto, lat, lon, adicionado});
    ``adicionado`` marca os vértices inseridos no mapa. Diferente de
    ``montar``, inclui os polígonos que ainda não fecham, para poderem ser corrigidos.
    """
    return [
        {
            "grupo": int(grupo),
            "vertices": [
                {"ponto": int(p), "lat": float(lat), "lon": float(lon), "adicionado": o == ORIGEM_MAPA}
                for p, lat, lon, o in zip(linhas["ponto"], linhas["latitude"], linhas["longitude"], linhas["origem"])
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


def _renumerar(vertices: pd.DataFrame, grupo: int, sequencia: list[int]) -> pd.DataFrame:
    """Ordem 1..n do polígono ``grupo`` na ``sequencia`` de pontos dada."""
    vertices = vertices.copy()
    for ordem, ponto in enumerate(sequencia, start=1):
        vertices.loc[vertices["ponto"] == ponto, "ordem"] = ordem
    return vertices


def _sequencia(vertices: pd.DataFrame, grupo: int) -> list[int]:
    validos = _validos(vertices)
    return validos.loc[validos["poligono"] == grupo, "ponto"].astype(int).tolist()


def inserir_vertice(vertices: pd.DataFrame, grupo: int, depois_de: int, lat: float, lon: float) -> pd.DataFrame:
    """Cópia da tabela com um vértice novo (origem "mapa") no polígono ``grupo``.

    O vértice entra no contorno logo depois do ponto ``depois_de``, com o número
    seguinte ao maior da tabela; a ordem do polígono é renumerada de 1 a n.
    """
    sequencia = _sequencia(vertices, int(grupo))
    if int(depois_de) not in sequencia:
        raise KeyError(f"ponto {depois_de} não está no polígono {grupo}")
    novo = int(vertices["ponto"].max()) + 1 if len(vertices) else 1
    linha = pd.DataFrame(
        [{"ponto": novo, "poligono": int(grupo), "ordem": None, "latitude": float(lat),
          "longitude": float(lon), "origem": ORIGEM_MAPA}],
        columns=COLUNAS,
    )
    vertices = _tipos(pd.concat([vertices, _tipos(linha)], ignore_index=True))
    sequencia.insert(sequencia.index(int(depois_de)) + 1, novo)
    return _renumerar(vertices, int(grupo), sequencia)


def remover_vertice(vertices: pd.DataFrame, ponto: int) -> pd.DataFrame:
    """Cópia da tabela sem o vértice ``ponto`` no contorno.

    Ponto extraído do texto continua na tabela, sem polígono e sem ordem (pode voltar
    pela tabela); vértice inserido no mapa sai da tabela. A ordem do polígono é
    renumerada de 1 a n.
    """
    linha = vertices["ponto"] == int(ponto)
    if not linha.any():
        raise KeyError(f"ponto {ponto} não está na tabela")
    grupo = vertices.loc[linha, "poligono"].iloc[0]
    if vertices.loc[linha, "origem"].iloc[0] == ORIGEM_MAPA:
        vertices = vertices.loc[~linha].reset_index(drop=True)
    else:
        vertices = vertices.copy()
        vertices.loc[linha, ["poligono", "ordem"]] = pd.NA
    if pd.isna(grupo):
        return vertices
    return _renumerar(vertices, int(grupo), _sequencia(vertices, int(grupo)))
