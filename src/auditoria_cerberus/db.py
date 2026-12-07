"""Consultas somente leitura ao banco CERBERUS (Postgres/PostGIS).

- ``silver.*``: dados como vieram do Cerberus.
- ``auto_infracao.*``: dados extraídos do texto do auto (regex + LLM).
"""

import datetime as dt
import json
from typing import Any, LiteralString, cast

import pandas as pd
import streamlit as st

from auditoria_cerberus.conexao import ConexaoCerberus

# Tabela de detalhes de cada tipo de auto (nomes fixos: nunca vêm do usuário).
TABELA_POR_TIPO = {
    "AIAD": "auto_advertencia",
    "AIAP": "auto_apreensao",
    "AIDF": "auto_destruicao_fornos",
    "AIDM": "auto_demolicao",
    "AIDP": "auto_destruicao_produtos",
    "AIEM": "auto_embargo",
    "AIIN": "auto_interdicao",
    "AIMU": "auto_multa",
}

GEOMETRIA_FILTROS = {
    "Todos": "",
    "Com pontos": "a.pontos is not null",
    "Com polígonos": "a.poligonos is not null",
    "Sem geometria": "a.pontos is null and a.poligonos is null",
}


def _consultar(sql: LiteralString, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    # Uma conexão por consulta: o volume é baixo e os resultados ficam em cache.
    with ConexaoCerberus() as banco:
        return banco.consultar(sql, params)


def _geojson(valor: str | None) -> dict[str, Any] | None:
    return json.loads(valor) if valor else None


@st.cache_data(ttl=3600, show_spinner=False)
def tipos_ato() -> pd.DataFrame:
    return pd.DataFrame(
        _consultar("select sigla, nome from dominio.tipo_ato order by sigla"), columns=["sigla", "nome"]
    )


@st.cache_data(ttl=3600, show_spinner=False)
def intervalo_formacao() -> tuple[dt.date | None, dt.date | None]:
    """Primeira e última data de formação entre os processos extraídos."""
    linha = _consultar(
        """
        select min(s.data_formacao)::date as inicio, max(s.data_formacao)::date as fim
          from auto_infracao.extracao x
          join silver.auto_infracao s on s.processo_id = x.processo_id
        """
    )[0]
    return linha["inicio"], linha["fim"]


SEM_MUNICIPIO = "(Sem município)"


@st.cache_data(ttl=3600, show_spinner=False)
def municipios() -> list[str]:
    """Municípios dos processos extraídos, em ordem alfabética."""
    linhas = _consultar(
        """
        select distinct s.municipio
          from auto_infracao.extracao x
          join silver.auto_infracao s on s.processo_id = x.processo_id
         where s.municipio is not null
         order by s.municipio
        """
    )
    return [linha["municipio"] for linha in linhas]


@st.cache_data(ttl=600, show_spinner="Buscando processos…", max_entries=50)
def listar_processos(
    siglas: tuple[str, ...],
    geometria: str,
    somente_alertas: bool,
    somente_erro_llm: bool,
    busca: str,
    formacao_de: dt.date | None = None,
    formacao_ate: dt.date | None = None,
    municipios: tuple[str, ...] = (),
    limite: int = 1000,
) -> tuple[pd.DataFrame, int]:
    """Processos extraídos que atendem aos filtros, e o total sem o limite.

    ``formacao_de`` e ``formacao_ate`` são inclusivos (dias inteiros).
    """
    condicoes: list[str] = []
    params: dict[str, Any] = {"limite": limite}
    if municipios:
        nomes = [m for m in municipios if m != SEM_MUNICIPIO]
        alternativas = ["s.municipio = any(%(municipios)s)"] if nomes else []
        if SEM_MUNICIPIO in municipios:
            alternativas.append("s.municipio is null")
        condicoes.append("(" + " or ".join(alternativas) + ")")
        params["municipios"] = nomes
    if formacao_de:
        condicoes.append("s.data_formacao >= %(formacao_de)s")
        params["formacao_de"] = formacao_de
    if formacao_ate:
        # data_formacao é timestamp: inclui o dia final inteiro.
        condicoes.append("s.data_formacao < %(formacao_ate)s")
        params["formacao_ate"] = formacao_ate + dt.timedelta(days=1)
    if siglas:
        condicoes.append("a.sigla_tipo = any(%(siglas)s)")
        params["siglas"] = list(siglas)
    if GEOMETRIA_FILTROS.get(geometria):
        condicoes.append(GEOMETRIA_FILTROS[geometria])
    if somente_alertas:
        condicoes.append("cardinality(x.alertas) > 0")
    if somente_erro_llm:
        condicoes.append("x.erro_llm is not null")
    if busca.strip():
        condicoes.append("(x.processo_id = %(busca)s or s.numero ilike %(busca_like)s)")
        termo = busca.strip()
        params["busca"] = termo
        params["busca_like"] = "%" + termo.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
    where = ("where " + " and ".join(condicoes)) if condicoes else ""
    linhas = _consultar(
        cast(LiteralString, f"""
        select x.processo_id, s.numero, a.sigla_tipo,
               cardinality(x.alertas) as qtd_alertas,
               count(*) over () as total
          from auto_infracao.auto_infracao a
          join auto_infracao.extracao x on x.id = a.extracao_id
          join silver.auto_infracao s on s.processo_id = x.processo_id
          {where}
         order by x.processo_id
         limit %(limite)s
        """),
        params,
    )
    df = pd.DataFrame(linhas, columns=["processo_id", "numero", "sigla_tipo", "qtd_alertas", "total"])
    total = int(df["total"].iat[0]) if len(df) else 0
    return df.drop(columns="total"), total


@st.cache_data(ttl=600, show_spinner=False, max_entries=200)
def dados_cerberus(processo_id: str) -> dict[str, Any]:
    """Registro do Cerberus (silver) com clientes e coordenadas."""
    auto = _consultar(
        """
        select processo_id, numero, sigla_tipo, tipo_auto, data_formacao, uf, municipio,
               codigo_ibge, num_procedimento_sei, numero_sei, link_sei, qtd_documentos_sei,
               emitido, fundamento_legal, disposicao_infringida, descricao, qtd_pontos,
               texto_auto_infracao, st_asgeojson(geom) as geom, atualizado_em
          from silver.auto_infracao
         where processo_id = %(p)s
        """,
        {"p": processo_id},
    )
    clientes = _consultar(
        """
        select c.cliente, c.cpf, c.cnpj, c.rg
          from silver.processo_cliente pc
          join silver.cliente c on c.cliente_id = pc.cliente_id
         where pc.processo_id = %(p)s
           -- CRA (órgão autuante) vem vinculado a quase todo processo: não é cliente.
           and c.cliente_id <> '0000000196'
         order by pc.gerador_acao desc nulls last, c.cliente
        """,
        {"p": processo_id},
    )
    coordenadas = _consultar(
        """
        select situacao, latitude_origem, longitude_origem, latitude, longitude
          from silver.auto_infracao_coordenada
         where processo_id = %(p)s
         order by coordenadas_id
        """,
        {"p": processo_id},
    )
    registro = auto[0] if auto else {}
    if registro:
        registro["geom"] = _geojson(registro["geom"])
    return {
        "auto": registro,
        "clientes": pd.DataFrame(clientes),
        "coordenadas": pd.DataFrame(coordenadas),
    }


@st.cache_data(ttl=600, show_spinner=False, max_entries=200)
def dados_extraidos(processo_id: str) -> dict[str, Any]:
    """Resultado da extração do texto do auto, com tabelas relacionadas."""
    auto = _consultar(
        """
        select v.id, v.sigla_tipo, v.tipo_auto, v.orgao_autuante, v.dt_lavratura,
               v.dt_constatacao, v.hr_constatacao, v.gravidade, v.conduta, v.autuado_nome,
               v.endereco_autuado, v.local_infracao, v.municipio_infracao, v.area_hectare,
               v.nro_lacre, v.especie_citada, v.sistema_referencia_espacial,
               st_asgeojson(v.pontos) as pontos, st_asgeojson(v.poligonos) as poligonos,
               v.modelo, v.erro_llm, v.alertas, v.extraido_em,
               x.campos_regex, x.campos_llm, x.resposta
          from auto_infracao.vw_auto_infracao v
          join auto_infracao.extracao x on x.processo_id = v.processo_id
         where v.processo_id = %(p)s
        """,
        {"p": processo_id},
    )
    if not auto:
        return {}
    registro = auto[0]
    registro["pontos"] = _geojson(registro["pontos"])
    registro["poligonos"] = _geojson(registro["poligonos"])
    auto_id = registro["id"]

    detalhes: dict[str, Any] = {}
    tabela = TABELA_POR_TIPO.get(registro["sigla_tipo"])
    if tabela:
        linhas = _consultar(
            cast(LiteralString, f"select * from auto_infracao.{tabela} where auto_infracao_id = %(id)s"),
            {"id": auto_id},
        )
        if linhas:
            detalhes = {k: v for k, v in linhas[0].items() if k != "auto_infracao_id"}

    autuados = _consultar(
        """
        select pe.nome, pe.tipo_documento, pe.nro_documento
          from auto_infracao.autuado au
          join auto_infracao.pessoa pe on pe.id = au.pessoa_id
         where au.auto_infracao_id = %(id)s
         order by pe.id
        """,
        {"id": auto_id},
    )
    bens = _consultar(
        """
        select descricao, quantidade, unidade, valor_avaliado, identificacao
          from auto_infracao.bem_produto_autuado
         where auto_infracao_id = %(id)s order by id
        """,
        {"id": auto_id},
    )
    exigencias = _consultar(
        """
        select descricao, prazo_dias
          from auto_infracao.exigencia
         where auto_infracao_id = %(id)s order by id
        """,
        {"id": auto_id},
    )
    coordenadas = _consultar(
        """
        select tipo, area, latitude, longitude, fuso_utm
          from auto_infracao.coordenada_extraida
         where auto_infracao_id = %(id)s order by id
        """,
        {"id": auto_id},
    )
    return {
        "auto": registro,
        "detalhes": detalhes,
        "autuados": pd.DataFrame(autuados),
        "bens": pd.DataFrame(bens),
        "exigencias": pd.DataFrame(exigencias),
        "coordenadas": pd.DataFrame(coordenadas),
    }
