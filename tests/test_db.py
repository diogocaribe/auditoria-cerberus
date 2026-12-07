"""Testes do módulo db sem banco: ``psycopg.connect`` é substituído por um mock."""

from unittest.mock import MagicMock

from auditoria_cerberus import conexao, db


def test_consultar_modulo_usa_a_classe(monkeypatch):
    conn = MagicMock(name="conn")
    monkeypatch.setattr(conexao.psycopg, "connect", MagicMock(return_value=conn))
    cur = conn.cursor.return_value.__enter__.return_value
    cur.execute.return_value.fetchall.return_value = [{"sigla": "AIMU"}]

    assert db._consultar("select sigla") == [{"sigla": "AIMU"}]
    conn.commit.assert_called_once()
    conn.close.assert_called_once()
