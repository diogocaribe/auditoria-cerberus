"""Conexão com o banco CERBERUS (Postgres/PostGIS).

Os dados de acesso vêm das variáveis de ambiente ``PG_*`` (veja ``.env.example``).
"""

import os
from typing import Any, LiteralString

import psycopg
from psycopg.rows import dict_row


class ConexaoCerberusPostgres:
    """Conexão com o banco CERBERUS, para uso com ``with``.

    A sessão é aberta como somente leitura: esta tela não grava nada.

        with ConexaoCerberus() as banco:
            linhas = banco.consultar("select 1 as um")
    """

    def __init__(self, timeout: int = 5) -> None:
        self.timeout = timeout
        self.conn: psycopg.Connection[Any] | None = None

    def __enter__(self) -> "ConexaoCerberusPostgres":
        self.conn = psycopg.connect(
            host=os.environ.get("PG_HOST", "localhost"),
            port=os.environ.get("PG_PORT", "5432"),
            dbname=os.environ.get("PG_DB", "cerberus"),
            user=os.environ.get("PG_USER", "cerberus"),
            password=os.environ.get("PG_PASSWORD", ""),
            options="-c default_transaction_read_only=on",
            connect_timeout=self.timeout,
        )
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: Any) -> None:
        if self.conn is None:
            return
        try:
            # Encerra a transação aberta: desfaz se houve erro, confirma se não.
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
        finally:
            self.conn.close()
            self.conn = None
        # Retorna None: exceções de dentro do ``with`` são propagadas.

    def consultar(self, sql: LiteralString, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if self.conn is None:
            raise RuntimeError("Conexão fechada: use ConexaoCerberus dentro de um bloco with.")
        with self.conn.cursor(row_factory=dict_row) as cur:
            return cur.execute(sql, params or {}).fetchall()
