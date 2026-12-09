import pandas as pd
import pytest

from auditoria_cerberus.montagem import (
    area_ha,
    contorno_simples,
    montar,
    inserir_vertice,
    mover_vertice,
    remover_vertice,
    tabela_do_poligono,
    tabela_vertices,
    vertices_do_rascunho,
)

# Quadrado de ~111 m de lado perto do equador, mais um ponto no meio.
QUADRADO = [(0.0, 0.0), (0.001, 0.0), (0.001, 0.001), (0.0, 0.001)]


def _multipoint(coords):
    return {"type": "MultiPoint", "coordinates": [list(c) for c in coords]}


def _poligono(coords):
    return {"type": "Polygon", "coordinates": [[list(c) for c in [*coords, coords[0]]]]}


def test_tabela_liga_vertices_aos_pontos():
    pontos = _multipoint([*QUADRADO, (0.0005, 0.0005)])
    # contorno sugerido começa pelo 3º ponto
    grupos = [{"grupo": 1, "geom": _poligono(QUADRADO[2:] + QUADRADO[:2])}]

    df = tabela_vertices(pontos, grupos)

    assert df["ponto"].tolist() == [1, 2, 3, 4, 5]
    assert df["ordem"].tolist()[:4] == [3, 4, 1, 2]
    assert df["poligono"].tolist()[:4] == [1, 1, 1, 1]
    assert pd.isna(df.loc[4, "poligono"]) and pd.isna(df.loc[4, "ordem"])  # interior: fora
    assert df.loc[0, ["latitude", "longitude"]].tolist() == [0.0, 0.0]
    assert set(df["origem"]) == {"texto"}


def test_tabela_ponto_repetido_fica_fora():
    pontos = _multipoint([*QUADRADO, QUADRADO[0]])
    df = tabela_vertices(pontos, [{"grupo": 1, "geom": _poligono(QUADRADO)}])
    assert df["ordem"].tolist()[:4] == [1, 2, 3, 4]
    assert pd.isna(df.loc[4, "ordem"])


def test_tabela_do_poligono_extraido():
    triangulo = [(0.01, 0.0), (0.011, 0.0), (0.011, 0.001)]
    multi = {
        "type": "MultiPolygon",
        "coordinates": [_poligono(QUADRADO)["coordinates"], _poligono(triangulo)["coordinates"]],
    }
    df = tabela_do_poligono(multi)
    assert df["ponto"].tolist() == list(range(1, 8))
    assert df["poligono"].tolist() == [1, 1, 1, 1, 2, 2, 2]
    assert df["ordem"].tolist() == [1, 2, 3, 4, 1, 2, 3]
    assert set(df["origem"]) == {"texto"}
    assert montar(df)["area_ha"] == pytest.approx(montar(df)["grupos"][0]["area_ha"] * 1.5, rel=1e-3)


def test_tabela_do_poligono_simples_e_vazio():
    df = tabela_do_poligono(_poligono(QUADRADO))
    assert list(zip(df["longitude"], df["latitude"])) == QUADRADO
    assert tabela_do_poligono(None).empty


def test_area_de_um_quadrado():
    # 0,001° ≈ 111,2 m: ~1,236 ha
    assert area_ha(QUADRADO) == pytest.approx(1.236, rel=0.005)


def test_contorno_cruzado_nao_e_simples():
    assert contorno_simples(QUADRADO)
    assert not contorno_simples([QUADRADO[0], QUADRADO[2], QUADRADO[1], QUADRADO[3]])


def _vertices(linhas):
    df = pd.DataFrame(linhas, columns=["ponto", "poligono", "ordem", "latitude", "longitude"])
    df["origem"] = "texto"
    return df.astype({"ponto": "int64", "poligono": "Int64", "ordem": "Int64", "origem": "string"})


def test_montar_respeita_a_ordem_editada():
    df = _vertices([(i, 1, o, lat, lon) for i, (o, (lon, lat)) in enumerate(zip([1, 3, 2, 4], QUADRADO), 1)])
    resultado = montar(df)
    grupo = resultado["grupos"][0]
    assert grupo["n_vertices"] == 4 and grupo["simples"] is False  # ordem trocada cruza o contorno
    assert resultado["geom"]["coordinates"][0][0][1] == [0.001, 0.001]


def test_montar_varios_poligonos_e_linhas_fora():
    linhas = [(i, 1, i, lat, lon) for i, (lon, lat) in enumerate(QUADRADO, 1)]
    linhas += [(5, 2, 1, 1.0, 1.0), (6, 2, 2, 1.0, 1.001), (7, None, None, 5.0, 5.0)]
    resultado = montar(_vertices(linhas))
    assert [g["grupo"] for g in resultado["grupos"]] == [1, 2]
    assert resultado["grupos"][1]["area_ha"] is None  # só 2 vértices: não fecha
    assert len(resultado["geom"]["coordinates"]) == 1
    assert resultado["area_ha"] == pytest.approx(resultado["grupos"][0]["area_ha"])


def test_montar_coordenada_corrigida_muda_a_area():
    linhas = [(i, 1, i, lat, lon) for i, (lon, lat) in enumerate(QUADRADO, 1)]
    original = montar(_vertices(linhas))["area_ha"]
    linhas[2] = (3, 1, 3, 0.002, 0.002)
    assert montar(_vertices(linhas))["area_ha"] > original


def test_montar_sem_vertices():
    assert montar(_vertices([]))["geom"] is None


def test_vertices_do_rascunho_na_ordem_do_contorno():
    linhas = [(i, 1, o, lat, lon) for i, (o, (lon, lat)) in enumerate(zip([2, 1, 3, 4], QUADRADO), 1)]
    linhas += [(5, 2, 1, 1.0, 1.0), (6, None, None, 5.0, 5.0)]

    rascunho = vertices_do_rascunho(_vertices(linhas))

    assert [g["grupo"] for g in rascunho] == [1, 2]  # o 2 não fecha, mas vai para o mapa
    assert [v["ponto"] for v in rascunho[0]["vertices"]] == [2, 1, 3, 4]
    assert rascunho[0]["vertices"][0] == {"ponto": 2, "lat": 0.0, "lon": 0.001, "adicionado": False}


def test_mover_vertice_troca_so_a_coordenada_do_ponto():
    df = _vertices([(i, 1, i, lat, lon) for i, (lon, lat) in enumerate(QUADRADO, 1)])

    movida = mover_vertice(df, 3, 0.002, 0.003)

    assert movida.loc[2, ["latitude", "longitude"]].tolist() == [0.002, 0.003]
    assert df.loc[2, ["latitude", "longitude"]].tolist() == [0.001, 0.001]  # original intacta
    assert movida.drop(index=2).equals(df.drop(index=2))
    with pytest.raises(KeyError):
        mover_vertice(df, 99, 0.0, 0.0)


def _quadrado():
    return _vertices([(i, 1, i, lat, lon) for i, (lon, lat) in enumerate(QUADRADO, 1)] + [(5, None, None, 9.0, 9.0)])


def test_inserir_vertice_depois_do_ponto():
    df = inserir_vertice(_quadrado(), 1, 2, 0.0005, 0.0015)

    novo = df[df["ponto"] == 6].iloc[0]
    assert novo["origem"] == "mapa" and novo["poligono"] == 1
    assert [v["ponto"] for v in vertices_do_rascunho(df)[0]["vertices"]] == [1, 2, 6, 3, 4]
    assert vertices_do_rascunho(df)[0]["vertices"][2]["adicionado"] is True
    assert montar(df)["grupos"][0]["n_vertices"] == 5
    with pytest.raises(KeyError):
        inserir_vertice(_quadrado(), 1, 5, 0.0, 0.0)  # o ponto 5 não está no polígono


def test_inserir_depois_do_ultimo_fecha_pelo_lado_final():
    df = inserir_vertice(_quadrado(), 1, 4, -0.0005, 0.0005)
    assert [v["ponto"] for v in vertices_do_rascunho(df)[0]["vertices"]] == [1, 2, 3, 4, 6]


def test_remover_ponto_extraido_deixa_a_linha_sem_poligono():
    df = remover_vertice(_quadrado(), 2)

    assert len(df) == 5
    assert pd.isna(df.loc[1, "poligono"]) and pd.isna(df.loc[1, "ordem"])
    assert [v["ponto"] for v in vertices_do_rascunho(df)[0]["vertices"]] == [1, 3, 4]
    assert df.loc[df["ponto"] == 4, "ordem"].item() == 3  # renumerado


def test_remover_vertice_adicionado_tira_a_linha():
    df = remover_vertice(inserir_vertice(_quadrado(), 1, 2, 0.0005, 0.0015), 6)

    assert df["ponto"].tolist() == [1, 2, 3, 4, 5]
    assert montar(df)["area_ha"] == pytest.approx(montar(_quadrado())["area_ha"])
