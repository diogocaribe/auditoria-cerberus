import pytest

from pathlib import Path

from auditoria_cerberus.mapa import dados_mapa, distancia_m, maior_distancia


def test_distancia_de_um_grau_de_latitude():
    assert distancia_m((-12.0, -38.0), (-13.0, -38.0)) == pytest.approx(111_195, rel=1e-3)


def test_maior_distancia_escolhe_o_par_mais_afastado():
    metros, a, b = maior_distancia([(-12.0, -38.0), (-12.001, -38.0), (-13.0, -38.0)])
    assert {a, b} == {(-12.0, -38.0), (-13.0, -38.0)}
    assert metros == pytest.approx(111_195, rel=1e-3)


def test_maior_distancia_precisa_de_dois_pontos_distintos():
    assert maior_distancia([]) is None
    assert maior_distancia([(-12.0, -38.0), (-12.0, -38.0)]) is None


RASCUNHO = [
    {
        "grupo": 1,
        "vertices": [
            {"ponto": 1, "lat": -12.0, "lon": -38.0},
            {"ponto": 2, "lat": -12.1, "lon": -38.0},
            {"ponto": 3, "lat": -12.1, "lon": -37.9},
        ],
    },
    {"grupo": 2, "vertices": [{"ponto": 4, "lat": -12.2, "lon": -37.9}]},
]


def test_mapa_mede_a_distancia_entre_todos_os_pontos_exibidos():
    extraidos = {"type": "MultiPoint", "coordinates": [[-38.0, -12.0], [-38.0, -12.001]]}
    cerberus = {"type": "Point", "coordinates": [-38.0, -13.0]}

    dados, contagem = dados_mapa(extraidos, None, cerberus, altura=400, rascunho=RASCUNHO)

    assert contagem["maior_distancia_m"] == pytest.approx(111_195, rel=1e-3)
    assert dados["distancia"]["texto"] == "111.195"
    assert {tuple(dados["distancia"]["a"]), tuple(dados["distancia"]["b"])} == {(-12.0, -38.0), (-13.0, -38.0)}


def test_rascunho_vai_para_o_mapa_com_o_numero_dos_pontos():
    dados, contagem = dados_mapa(None, None, None, altura=300, rascunho=RASCUNHO, rascunho_editavel=True)

    assert dados["rascunho"]["editavel"] is True
    assert [g["grupo"] for g in dados["rascunho"]["poligonos"]] == [1, 2]
    assert dados["rascunho"]["poligonos"][0]["vertices"][2] == {
        "ponto": 3, "lat": -12.1, "lon": -37.9, "adicionado": False
    }
    assert contagem["poligonos_montados"] == 1  # o polígono 2 ainda não fecha
    assert dados["limites"] == [[-12.2, -38.0], [-12.0, -37.9]]


def test_mapa_converte_geojson_para_lat_lon():
    poligono = {"type": "Polygon", "coordinates": [[[-38, -12], [-38, -12.1], [-37.9, -12.1], [-38, -12]]]}
    dados, contagem = dados_mapa(
        {"type": "Point", "coordinates": [-38.5, -12.5]}, poligono, None, altura=300, datum_extracao="SAD 69"
    )

    assert dados["pontos"] == [[-12.5, -38.5]]
    assert dados["poligonos"][0][1] == [-12.1, -38.0]
    assert dados["datum_extracao"] == "SAD 69"
    assert contagem == {
        "pontos_extraidos": 1,
        "poligonos_extraidos": 1,
        "pontos_cerberus": 0,
        "poligonos_montados": 0,
        "pontos_rascunho": 0,
        "maior_distancia_m": None,
    }


def test_mapa_rascunho_de_pontos():
    dados, contagem = dados_mapa(
        None, None, None, altura=300, rascunho_pontos=[(-12.0, -38.0), (-12.3, -37.8)]
    )

    assert dados["rascunho"]["pontos"] == [[-12.0, -38.0], [-12.3, -37.8]]
    assert dados["rascunho"]["poligonos"] == []
    assert contagem["pontos_rascunho"] == 2
    assert dados["limites"] == [[-12.3, -38.0], [-12.0, -37.8]]


def test_mapa_vazio_nao_tem_limites():
    dados, _ = dados_mapa(None, None, None, altura=300)
    assert dados["limites"] is None
    assert dados["rascunho"]["poligonos"] == []


def test_componente_usa_so_a_imagem_esri_e_copia_a_coordenada():
    js = (Path(__file__).parents[1] / "src" / "auditoria_cerberus" / "mapa.js").read_text()

    assert js.count("L.tileLayer(") == 1 and "arcgisonline" in js
    assert 'on("contextmenu"' in js and "navigator.clipboard.writeText" in js
    assert 'setTriggerValue("edicao"' in js
    assert all(f'acao: "{acao}"' in js for acao in ("mover", "inserir", "remover"))
    assert "Streamlit." not in js  # só a API v2 dos componentes
