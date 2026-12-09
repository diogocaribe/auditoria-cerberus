"""Testes da ConexaoCerberus sem banco: ``psycopg.connect`` é substituído por um mock."""

from unittest.mock import MagicMock

import pytest

from auditoria_cerberus.infra import conexao
from auditoria_cerberus.infra.conexao import ConexaoCerberusPostgres


@pytest.fixture
def conexao_falsa(monkeypatch: pytest.MonkeyPatch) -> tuple[MagicMock, MagicMock]:
    """Troca ``psycopg.connect`` por um mock e devolve (connect, conexão)."""
    conn = MagicMock(name="conn")
    connect = MagicMock(name="connect", return_value=conn)
    monkeypatch.setattr(conexao.psycopg, "connect", connect)
    return connect, conn


def test_enter_abre_conexao_somente_leitura_com_dados_do_ambiente(monkeypatch, conexao_falsa):
    connect, conn = conexao_falsa
    monkeypatch.setenv("PG_HOST", "servidor")
    monkeypatch.setenv("PG_PORT", "6543")
    monkeypatch.setenv("PG_DB", "base")
    monkeypatch.setenv("PG_USER", "usuario")
    monkeypatch.setenv("PG_PASSWORD", "segredo")

    with ConexaoCerberusPostgres(timeout=7) as banco:
        assert banco.conn is conn

    connect.assert_called_once_with(
        host="servidor",
        port="6543",
        dbname="base",
        user="usuario",
        password="segredo",
        options="-c default_transaction_read_only=on",
        connect_timeout=7,
    )


def test_enter_usa_padroes_sem_variaveis_de_ambiente(monkeypatch, conexao_falsa):
    connect, _ = conexao_falsa
    for nome in ("PG_HOST", "PG_PORT", "PG_DB", "PG_USER", "PG_PASSWORD"):
        monkeypatch.delenv(nome, raising=False)

    with ConexaoCerberusPostgres():
        pass

    kwargs = connect.call_args.kwargs
    assert kwargs["host"] == "localhost"
    assert kwargs["port"] == "5432"
    assert kwargs["dbname"] == "cerberus"
    assert kwargs["user"] == "cerberus"
    assert kwargs["password"] == ""
    assert kwargs["connect_timeout"] == 5


def test_exit_sem_erro_confirma_e_fecha(conexao_falsa):
    _, conn = conexao_falsa

    with ConexaoCerberusPostgres() as banco:
        pass

    conn.commit.assert_called_once()
    conn.rollback.assert_not_called()
    conn.close.assert_called_once()
    assert banco.conn is None


def test_exit_com_erro_desfaz_fecha_e_propaga(conexao_falsa):
    _, conn = conexao_falsa

    with pytest.raises(ValueError, match="falhou"):
        with ConexaoCerberusPostgres() as banco:
            raise ValueError("falhou")

    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert banco.conn is None


def test_exit_fecha_mesmo_se_commit_falhar(conexao_falsa):
    _, conn = conexao_falsa
    conn.commit.side_effect = RuntimeError("commit falhou")

    with pytest.raises(RuntimeError, match="commit falhou"):
        with ConexaoCerberusPostgres() as banco:
            pass

    conn.close.assert_called_once()
    assert banco.conn is None


def test_exit_sem_conexao_aberta_nao_faz_nada():
    banco = ConexaoCerberusPostgres()
    assert banco.__exit__(None, None, None) is None
    assert banco.conn is None


def test_consultar_executa_sql_com_parametros(conexao_falsa):
    _, conn = conexao_falsa
    cur = conn.cursor.return_value.__enter__.return_value
    cur.execute.return_value.fetchall.return_value = [{"um": 1}]

    with ConexaoCerberusPostgres() as banco:
        linhas = banco.consultar("select %(x)s as um", {"x": 1})

    assert linhas == [{"um": 1}]
    conn.cursor.assert_called_once_with(row_factory=conexao.dict_row)
    cur.execute.assert_called_once_with("select %(x)s as um", {"x": 1})


def test_consultar_sem_parametros_envia_dicionario_vazio(conexao_falsa):
    _, conn = conexao_falsa
    cur = conn.cursor.return_value.__enter__.return_value

    with ConexaoCerberusPostgres() as banco:
        banco.consultar("select 1")

    cur.execute.assert_called_once_with("select 1", {})


def test_consultar_fora_do_with_gera_erro():
    with pytest.raises(RuntimeError, match="Conexão fechada"):
        ConexaoCerberusPostgres().consultar("select 1")


def test_consultar_apos_sair_do_with_gera_erro(conexao_falsa):
    with ConexaoCerberusPostgres() as banco:
        pass

    with pytest.raises(RuntimeError, match="Conexão fechada"):
        banco.consultar("select 1")
