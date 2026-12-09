import pytest

from auditoria_cerberus.mapa import distancia_m, maior_distancia, montar_mapa


def test_distancia_de_um_grau_de_latitude():
    assert distancia_m((-12.0, -38.0), (-13.0, -38.0)) == pytest.approx(111_195, rel=1e-3)


def test_maior_distancia_escolhe_o_par_mais_afastado():
    metros, a, b = maior_distancia([(-12.0, -38.0), (-12.001, -38.0), (-13.0, -38.0)])
    assert {a, b} == {(-12.0, -38.0), (-13.0, -38.0)}
    assert metros == pytest.approx(111_195, rel=1e-3)


def test_maior_distancia_precisa_de_dois_pontos_distintos():
    assert maior_distancia([]) is None
    assert maior_distancia([(-12.0, -38.0), (-12.0, -38.0)]) is None


def test_mapa_mede_a_distancia_entre_todos_os_pontos_exibidos():
    extraidos = {"type": "MultiPoint", "coordinates": [[-38.0, -12.0], [-38.0, -12.001]]}
    cerberus = {"type": "Point", "coordinates": [-38.0, -13.0]}
    montado = {"type": "Polygon", "coordinates": [[[-38, -12], [-38, -12.1], [-37.9, -12.1], [-38, -12]]]}

    html, contagem = montar_mapa(extraidos, None, cerberus, altura=400, poligono_montado=montado)

    assert contagem["maior_distancia_m"] == pytest.approx(111_195, rel=1e-3)
    assert contagem["poligonos_montados"] == 1
    assert "Rascunho: polígono 1 (3 vértices)" in html
    assert "Maior distância entre os pontos exibidos" in html


def test_mapa_abre_so_na_camada_de_fundo_escolhida():
    import re

    for satelite in (False, True):
        html, _ = montar_mapa(None, None, None, altura=300, base_satelite=satelite)
        urls = dict(re.findall(r'var (tile_layer_\w+) = L\.tileLayer\(\s*"([^"]+)', html))
        ligadas = [urls[t] for t in re.findall(r"(tile_layer_\w+)\.addTo", html)]
        assert len(ligadas) == 1
        assert ("arcgisonline" in ligadas[0]) is satelite


def test_botao_direito_copia_a_coordenada():
    html, _ = montar_mapa(None, None, None, altura=300, datum_extracao="SAD 69")

    assert '.on("contextmenu"' in html
    assert "navigator.clipboard.writeText" in html
    assert "(SAD 69)" in html
