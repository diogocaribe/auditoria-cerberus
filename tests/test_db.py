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
    resultado = db.poligono_dos_pontos.__wrapped__("123", "SAD 69", 1)

    sql, params = chamadas[0]
    assert "st_transform" in sql and "a.poligonos is null" not in sql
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


def _coord(lat, lon, area, tipo="ponto"):
    return {"tipo": tipo, "area": area, "latitude": lat, "longitude": lon}


def test_ponto_por_area_liga_coordenadas_repetidas_ao_mesmo_ponto():
    # Área 1 fecha no primeiro par; a área 2 começa num par que a 1 também usa.
    coords = [
        _coord("1", "1", 1), _coord("2", "2", 1), _coord("3", "3", 1), _coord("1", "1", 1),
        _coord("3", "3", 2), _coord("4", "4", 2), _coord("5", "5", 2),
    ]
    assert db.ponto_por_area(coords, 5) == [(1, 1), (2, 1), (3, 1), (1, 1), (3, 2), (4, 2), (5, 2)]


def test_ponto_por_area_vertices_vem_depois_dos_pontos():
    coords = [
        _coord("9", "9", 1, "vertice"), _coord("8", "8", None, "vertice"),
        _coord("1", "1", None), _coord("7", "7", 2, "vertice"),
    ]
    # Ordem dos pontos gravados: o ponto (sem área), depois os vértices da área 1 e 2.
    assert db.ponto_por_area(coords, 4) == [(2, 1), (3, 1), (4, 2)]


def test_ponto_por_area_uma_area_so_nao_serve():
    assert db.ponto_por_area([_coord("1", "1", 1), _coord("2", "2", 1), _coord("3", "3", None)], 3) is None


def test_ponto_por_area_conta_diferente_dos_pontos_gravados():
    # Um par não converteu: os índices não batem e as áreas não são usadas.
    assert db.ponto_por_area([_coord("1", "1", 1), _coord("x", "y", 2), _coord("3", "3", 2)], 2) is None


def test_poligono_dos_pontos_automatico_monta_por_area(monkeypatch):
    chamadas = []
    coords = [_coord(str(i), str(i), 1 + (i > 3)) for i in range(1, 7)]

    def consultar(sql, params=None):
        chamadas.append((sql, params))
        if "coordenada_extraida" in sql:
            return [c | {"n_pontos": 6} for c in coords]
        return [_grupo(1, 1.0), _grupo(2, 2.0)]

    monkeypatch.setattr(db, "_consultar", consultar)
    resultado = db.poligono_dos_pontos.__wrapped__("123")

    sql, params = chamadas[1]
    assert "unnest(%(indices)s::int[], %(areas)s::int[])" in sql and "salto" not in sql
    assert params["indices"] == [1, 2, 3, 4, 5, 6] and params["areas"] == [1, 1, 1, 2, 2, 2]
    assert resultado["por_area"] is True and len(resultado["geom"]["coordinates"]) == 2


def test_poligono_dos_pontos_automatico_sem_areas_monta_um(monkeypatch):
    chamadas = []

    def consultar(sql, params=None):
        chamadas.append((sql, params))
        if "coordenada_extraida" in sql:
            return [_coord(str(i), str(i), 1) | {"n_pontos": 4} for i in range(4)]
        return [_grupo(1, 1.0)]

    monkeypatch.setattr(db, "_consultar", consultar)
    resultado = db.poligono_dos_pontos.__wrapped__("123")

    sql, params = chamadas[1]
    assert "salto" in sql and params["n"] == 1 and "indices" not in params
    assert resultado["por_area"] is False


def test_poligono_dos_pontos_areas_sem_poligono_voltam_para_um(monkeypatch):
    chamadas = []

    def consultar(sql, params=None):
        chamadas.append(sql)
        if "coordenada_extraida" in sql:
            return [_coord(str(i), str(i), i) | {"n_pontos": 3} for i in range(1, 4)]
        if "unnest" in sql:
            return [_grupo(1, None, geom=False), _grupo(2, None, geom=False), _grupo(3, None, geom=False)]
        return [_grupo(1, 1.0)]

    monkeypatch.setattr(db, "_consultar", consultar)
    resultado = db.poligono_dos_pontos.__wrapped__("123")

    assert len(chamadas) == 3 and "salto" in chamadas[2]
    assert resultado["por_area"] is False and resultado["geom"] is not None


def test_poligono_dos_pontos_manual_ignora_areas(monkeypatch):
    chamadas = []
    monkeypatch.setattr(db, "_consultar", lambda sql, params=None: chamadas.append(sql) or [_grupo(1, 1.0)])
    db.poligono_dos_pontos.__wrapped__("123", "SIRGAS 2000", 2)
    assert len(chamadas) == 1 and "coordenada_extraida" not in chamadas[0]


def test_filtro_mais_de_tres_pontos(monkeypatch):
    chamadas = []
    monkeypatch.setattr(db, "_consultar", lambda sql, params=None: chamadas.append(sql) or [])

    db.listar_processos.__wrapped__((), "Mais de 3 pontos", False, False, "")
    assert "st_numgeometries(a.pontos) > 3 and a.poligonos is null" in chamadas[0]


def test_filtro_pontos_e_poligonos(monkeypatch):
    chamadas = []
    monkeypatch.setattr(db, "_consultar", lambda sql, params=None: chamadas.append(sql) or [])

    db.listar_processos.__wrapped__((), "Pontos e polígonos", False, False, "")
    assert "a.pontos is not null and a.poligonos is not null" in chamadas[0]


def _busca(monkeypatch, termo):
    chamadas = []
    monkeypatch.setattr(db, "_consultar", lambda sql, params=None: chamadas.append((sql, params)) or [])
    db.listar_processos.__wrapped__((), "Todos", False, False, termo)
    return chamadas[0]


def test_busca_processo_sem_zeros_a_esquerda(monkeypatch):
    sql, params = _busca(monkeypatch, "323401")
    assert "x.processo_id = %(busca_processo)s" in sql
    assert params["busca_processo"] == "0000323401"


def test_busca_trecho_do_sei(monkeypatch):
    sql, params = _busca(monkeypatch, "2023.0022957")
    assert "s.num_procedimento_sei like %(busca_sei)s" in sql
    assert params["busca_sei"] == "%20230022957%"


def test_busca_texto_nao_usa_processo_nem_sei(monkeypatch):
    _, params = _busca(monkeypatch, "AIMU-0615")
    assert "busca_processo" not in params and "busca_sei" not in params
    assert params["busca_like"] == "%AIMU-0615%"


def test_sem_busca_nao_filtra_nem_reordena(monkeypatch):
    sql, params = _busca(monkeypatch, "   ")
    assert "busca" not in params and "busca_like" not in params
    assert "order by x.processo_id" in sql


# --- Processo ---------------------------------------------------------------


def test_busca_processo_completo(monkeypatch):
    sql, params = _busca(monkeypatch, " 0000323401 ")
    assert params["busca"] == "0000323401"
    assert params["busca_processo"] == "0000323401"
    assert "x.processo_id = %(busca)s" in sql


def test_busca_processo_com_parte_dos_zeros(monkeypatch):
    _, params = _busca(monkeypatch, "00323401")
    assert params["busca"] == "00323401"
    assert params["busca_processo"] == "0000323401"


def test_busca_processo_exato_vem_primeiro(monkeypatch):
    sql, _ = _busca(monkeypatch, "323401")
    assert "order by x.processo_id = %(busca_processo)s desc, x.processo_id" in sql


def test_busca_processo_curto_nao_vira_sei(monkeypatch):
    _, params = _busca(monkeypatch, "12345")
    assert params["busca_processo"] == "0000012345"
    assert "busca_sei" not in params


def test_busca_com_mais_de_dez_digitos_nao_vira_processo(monkeypatch):
    sql, params = _busca(monkeypatch, "04605352022002512088")
    assert "busca_processo" not in params
    assert "order by x.processo_id" in sql and "desc" not in sql


# --- Número do auto ---------------------------------------------------------


def test_busca_numero_do_auto(monkeypatch):
    sql, params = _busca(monkeypatch, "aimu-0615/2023")
    assert "s.numero ilike %(busca_like)s" in sql
    assert params["busca_like"] == "%aimu-0615/2023%"
    assert "busca_processo" not in params


def test_busca_escapa_curingas_do_like(monkeypatch):
    _, params = _busca(monkeypatch, r"50%_a\b")
    assert params["busca_like"] == r"%50\%\_a\\b%"


# --- Número SEI -------------------------------------------------------------


def test_busca_sei_completo_com_pontuacao(monkeypatch):
    sql, params = _busca(monkeypatch, "046.0535.2022.0025120-88")
    assert "s.numero_sei ilike %(busca_like)s" in sql
    assert "s.num_procedimento_sei like %(busca_sei)s" in sql
    assert params["busca_like"] == "%046.0535.2022.0025120-88%"
    assert params["busca_sei"] == "%04605352022002512088%"
    assert "busca_processo" not in params


def test_busca_sei_completo_sem_pontuacao(monkeypatch):
    _, params = _busca(monkeypatch, "04605352022002512088")
    assert params["busca_sei"] == "%04605352022002512088%"


def test_busca_sei_com_menos_de_seis_digitos_nao_compara_digitos(monkeypatch):
    sql, params = _busca(monkeypatch, "2022.0")
    assert "busca_sei" not in params
    assert "num_procedimento_sei" not in sql


def test_busca_numero_de_seis_digitos_tenta_processo_e_sei(monkeypatch):
    sql, params = _busca(monkeypatch, "323401")
    assert params["busca_processo"] == "0000323401"
    assert params["busca_sei"] == "%323401%"
    assert sql.count(" or ") >= 3


def test_filtro_com_pontos(monkeypatch):
    chamadas = []
    monkeypatch.setattr(db, "_consultar", lambda sql, params=None: chamadas.append(sql) or [])

    db.listar_processos.__wrapped__((), "Pontos <= 2", False, False, "")
    assert "st_numgeometries(a.pontos) <= 2 and a.poligonos is null" in chamadas[0]
