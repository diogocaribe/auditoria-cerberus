"""Testes do módulo db sem banco: ``psycopg.connect`` é substituído por um mock."""

from unittest.mock import MagicMock

from auditoria_cerberus.infra import conexao, db


def test_consultar_modulo_usa_a_classe(monkeypatch):
    conn = MagicMock(name="conn")
    monkeypatch.setattr(conexao.psycopg, "connect", MagicMock(return_value=conn))
    cur = conn.cursor.return_value.__enter__.return_value
    cur.execute.return_value.fetchall.return_value = [{"sigla": "AIMU"}]

    assert db._consultar("select sigla") == [{"sigla": "AIMU"}]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()


def test_geometrias_converte_para_o_datum_na_leitura(monkeypatch):
    chamadas = []

    def consultar(sql, params=None):
        chamadas.append((sql, params))
        return [{"pontos": '{"type":"MultiPoint","coordinates":[[-38.5,-13.0]]}', "poligonos": None, "cerberus": None}]

    monkeypatch.setattr(db, "_consultar", consultar)
    geoms = db.geometrias.__wrapped__("123", "SAD 69", "WGS 84")

    sql, params = chamadas[0]
    assert "st_transform" in sql
    assert params == {"p": "123", "srid_ext": 4618, "srid_cer": 4326}
    assert geoms["pontos"]["coordinates"] == [[-38.5, -13.0]]
    assert geoms["poligonos"] is None and geoms["cerberus"] is None


def test_geometrias_recusa_datum_desconhecido():
    import pytest

    with pytest.raises(KeyError):
        db.geometrias.__wrapped__("123", "Córrego Alegre", "SIRGAS 2000")


def test_geometrias_cerberus_em_corrego_alegre(monkeypatch):
    chamadas = []
    monkeypatch.setattr(db, "_consultar", lambda sql, params=None: chamadas.append(params) or [])

    db.geometrias.__wrapped__("123", "SIRGAS 2000", "Córrego Alegre")
    assert chamadas[0]["srid_cer"] == 4225


def _grupo(grupo, area, geom=True):
    poligono = '{"type":"Polygon","coordinates":[[[-38,-13],[-38,-12.9],[-37.9,-12.9],[-38,-13]]]}'
    return {
        "grupo": grupo, "geom": poligono if geom else None, "metodo": "ordem do texto",
        "n_pontos": 7, "n_distintos": 3 if geom else 1, "area_ha": area, "texto_indica_area": True,
    }


def test_poligono_dos_pontos_le_no_datum_exibido(monkeypatch):
    chamadas = []

    def consultar(sql, params=None):
        chamadas.append((sql, params))
        return [_grupo(1, 1.0)]

    monkeypatch.setattr(db, "_consultar", consultar)
    resultado = db.poligono_dos_pontos.__wrapped__("123", "SAD 69")

    sql, params = chamadas[0]
    assert "st_transform" in sql and "a.poligonos is null" in sql
    assert params["srid"] == 4618 and params["regex"] == db.REGEX_TEXTO_AREA and params["n"] == 1
    assert resultado["geom"]["type"] == "MultiPolygon"
    assert len(resultado["geom"]["coordinates"]) == 1


def test_poligono_dos_pontos_em_varios_grupos(monkeypatch):
    chamadas = []

    def consultar(sql, params=None):
        chamadas.append(params)
        return [_grupo(1, 1.5), _grupo(2, None, geom=False), _grupo(3, 2.0)]

    monkeypatch.setattr(db, "_consultar", consultar)
    resultado = db.poligono_dos_pontos.__wrapped__("123", "SIRGAS 2000", 3)

    assert chamadas[0]["n"] == 3
    assert len(resultado["geom"]["coordinates"]) == 2  # o grupo sem polígono fica de fora
    assert resultado["area_ha"] == 3.5
    assert [g["grupo"] for g in resultado["grupos"]] == [1, 2, 3]


def test_poligono_dos_pontos_recusa_numero_invalido():
    import pytest

    with pytest.raises(ValueError):
        db.poligono_dos_pontos.__wrapped__("123", "SIRGAS 2000", 0)


def test_poligono_dos_pontos_sem_candidato(monkeypatch):
    monkeypatch.setattr(db, "_consultar", lambda sql, params=None: [])
    assert db.poligono_dos_pontos.__wrapped__("123") is None


def test_poligono_dos_pontos_recusa_datum_desconhecido():
    import pytest

    with pytest.raises(KeyError):
        db.poligono_dos_pontos.__wrapped__("123", "Córrego Alegre")


def test_filtro_mais_de_tres_pontos(monkeypatch):
    chamadas = []
    monkeypatch.setattr(db, "_consultar", lambda sql, params=None: chamadas.append(sql) or [])

    db.listar_processos.__wrapped__((), "Mais de 3 pontos", False, False, "")
    assert "st_numgeometries(a.pontos) > 3" in chamadas[0]
