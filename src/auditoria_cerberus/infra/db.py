"""Consultas somente leitura ao banco CERBERUS (Postgres/PostGIS).

- ``silver.*``: dados como vieram do Cerberus.
- ``auto_infracao.*``: dados extraídos do texto do auto (regex + LLM).
"""

import datetime as dt
import json
import re
from typing import Any, LiteralString, cast

import pandas as pd
import streamlit as st

from auditoria_cerberus.infra.conexao import ConexaoCerberusPostgres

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
    "Com pontos": "st_numgeometries(a.pontos) <= 2 and a.poligonos is null",
    "Mais de 3 pontos": "st_numgeometries(a.pontos) > 3 and a.poligonos is null",
    "Com polígonos": "a.poligonos is not null",
    "Só polígonos": "a.poligonos is not null and a.pontos is null",
    "Pontos e polígonos": "a.pontos is not null and a.poligonos is not null",
    "Sem geometria": "a.pontos is null and a.poligonos is null",
}


# Datuns em que o mapa pode ser exibido (nome na tela -> SRID). As geometrias ficam
# gravadas em SIRGAS 2000 (4674); a conversão é feita só na leitura (st_transform).
DATUM_PADRAO = "SIRGAS 2000"
DATUNS = {
    "SIRGAS 2000": 4674,
    "SAD 69": 4618,
    "WGS 84": 4326,
    "Córrego Alegre": 4225,  # EPSG "Corrego Alegre 1970-72"
}
# Datuns oferecidos em cada camada do mapa.
DATUNS_EXTRACAO = ("SIRGAS 2000", "SAD 69", "WGS 84")
DATUNS_CERBERUS = ("SIRGAS 2000", "SAD 69", "WGS 84", "Córrego Alegre")


def _consultar(sql: LiteralString, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    # Uma conexão por consulta: o volume é baixo e os resultados ficam em cache.
    with ConexaoCerberusPostgres() as banco:
        return banco.consultar(sql, params)


def _like(termo: str) -> str:
    """Padrão LIKE que acha ``termo`` em qualquer parte, com os curingas escapados."""
    return "%" + termo.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"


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
        termo = busca.strip()
        alternativas = [
            "x.processo_id = %(busca)s",
            "s.numero ilike %(busca_like)s",
            "s.numero_sei ilike %(busca_like)s",
        ]
        params["busca"] = termo
        params["busca_like"] = _like(termo)
        digitos = re.sub(r"\D", "", termo)
        # Processo só com dígitos: aceita sem os zeros à esquerda (323401 -> 0000323401).
        if termo.isdigit() and len(termo) <= 10:
            alternativas.append("x.processo_id = %(busca_processo)s")
            params["busca_processo"] = termo.zfill(10)
        # Número SEI (046.0535.2022.0025120-88): compara só os dígitos, que é como
        # num_procedimento_sei fica gravado; aceita com ou sem pontuação e trechos
        # (a partir de 6 dígitos, para não casar com qualquer número curto).
        if len(digitos) >= 6:
            alternativas.append("s.num_procedimento_sei like %(busca_sei)s")
            params["busca_sei"] = _like(digitos)
        condicoes.append("(" + " or ".join(alternativas) + ")")
    where = ("where " + " and ".join(condicoes)) if condicoes else ""
    # Na busca, o processo de número exato vem antes dos que só contêm o termo.
    primeiro = "x.processo_id = %(busca_processo)s desc, " if "busca_processo" in params else ""
    linhas = _consultar(
        cast(LiteralString, f"""
        select x.processo_id, s.numero, a.sigla_tipo,
               cardinality(x.alertas) as qtd_alertas,
               count(*) over () as total
          from auto_infracao.auto_infracao a
          join auto_infracao.extracao x on x.id = a.extracao_id
          join silver.auto_infracao s on s.processo_id = x.processo_id
          {where}
         order by {primeiro}x.processo_id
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
               texto_auto_infracao, atualizado_em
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
    return {
        "auto": auto[0] if auto else {},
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
               x.modelo, x.erro_llm, x.alertas, x.extraido_em,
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


@st.cache_data(ttl=600, show_spinner=False, max_entries=200)
def geometrias(
    processo_id: str,
    datum_extracao: str = DATUM_PADRAO,
    datum_cerberus: str = DATUM_PADRAO,
) -> dict[str, dict[str, Any] | None]:
    """Geometrias do processo em GeoJSON, convertidas só na leitura.

    - ``pontos`` e ``poligonos``: extraídos do texto do auto, em ``datum_extracao``;
    - ``cerberus``: pontos cadastrados no Cerberus, em ``datum_cerberus``.
    """
    # O SRID nunca vem livre da tela: datum fora das opções da camada é recusado.
    if datum_extracao not in DATUNS_EXTRACAO or datum_cerberus not in DATUNS_CERBERUS:
        raise KeyError(f"Datum não oferecido: {datum_extracao!r} / {datum_cerberus!r}")
    params = {"p": processo_id, "srid_ext": DATUNS[datum_extracao], "srid_cer": DATUNS[datum_cerberus]}
    linhas = _consultar(
        """
        select st_asgeojson(st_transform(a.pontos, %(srid_ext)s::int)) as pontos,
               st_asgeojson(st_transform(a.poligonos, %(srid_ext)s::int)) as poligonos,
               st_asgeojson(st_transform(s.geom, %(srid_cer)s::int)) as cerberus
          from silver.auto_infracao s
          left join auto_infracao.vw_auto_infracao a on a.processo_id = s.processo_id
         where s.processo_id = %(p)s
        """,
        params,
    )
    linha = linhas[0] if linhas else {}
    return {chave: _geojson(linha.get(chave)) for chave in ("pontos", "poligonos", "cerberus")}


# O texto do auto diz que as coordenadas delimitam uma área (polígono, vértices…).
REGEX_TEXTO_AREA = r"(poligon|v[ée]rtice|delimitad|coordenadas[^.;]{0,40}da [áa]rea|[áa]rea[^.;]{0,80}coordenadas)"


def ponto_por_area(coordenadas: list[dict[str, Any]], n_pontos: int) -> list[tuple[int, int]] | None:
    """Liga as coordenadas do texto, com a ``area`` numerada, aos pontos do auto.

    ``coordenadas`` são as linhas de ``coordenada_extraida`` (na ordem do id) de um auto
    sem polígono. Refaz a ordem em que a extração monta ``pontos``: os pares do tipo
    ponto, depois os vértices agrupados por área (vértice sem área fica na do anterior),
    sem repetição. O par repetido é reconhecido pelo texto da latitude e da longitude.

    Devolve ``(índice do ponto, área)``, de 1 em diante, para cada coordenada com área,
    na ordem do texto (o par que se repete, como o que fecha o contorno, aparece de
    novo). ``None`` se as coordenadas têm menos de duas áreas ou se a conta não bate com
    os ``n_pontos`` gravados (algum par não converteu ou dois textos dão o mesmo ponto).
    """
    chaves_pontos: list[tuple[str, str]] = []
    vertices: dict[int, list[tuple[str, str]]] = {}
    por_coordenada: list[tuple[tuple[str, str], int | None]] = []
    area_atual = 1
    for c in coordenadas:
        chave = (str(c["latitude"]).strip(), str(c["longitude"]).strip())
        if c["tipo"] == "ponto":
            chaves_pontos.append(chave)
            por_coordenada.append((chave, c["area"]))
        else:
            area_atual = c["area"] or area_atual
            vertices.setdefault(area_atual, []).append(chave)
            por_coordenada.append((chave, area_atual))
    ordem = chaves_pontos + [chave for lista in vertices.values() for chave in lista]
    indice = {chave: i for i, chave in enumerate(dict.fromkeys(ordem), start=1)}
    if len(indice) != n_pontos:
        return None
    pares = [(indice[chave], area) for chave, area in por_coordenada if area is not None]
    if len({area for _, area in pares}) < 2:
        return None
    return pares


# Divide os pontos, na ordem do texto, nos (n - 1) maiores saltos entre consecutivos.
_GRUPOS_POR_SALTO = """
        pontos as (
            -- salto: distância até o ponto anterior, na ordem do texto
            select d.path[1] as ordem, d.geom,
                   st_distance(d.geom::geography, (lag(d.geom) over (order by d.path[1]))::geography) as salto
              from base b
             cross join lateral st_dump(b.pontos) d
        ),
        cortes as (
            -- os (n - 1) maiores saltos separam um polígono do seguinte
            select ordem, geom,
                   (salto > 0 and row_number() over (order by salto desc nulls last, ordem) < %(n)s) as corta
              from pontos
        ),
        grupos as (
            select ordem, geom,
                   1 + sum(corta::int) over (order by ordem) as grupo
              from cortes
        ),"""

# Um grupo por área numerada no texto: (índice do ponto, área) vêm de ``ponto_por_area``.
_GRUPOS_POR_AREA = """
        grupos as (
            select u.ordem, d.geom, u.grupo
              from unnest(%(indices)s::int[], %(areas)s::int[]) with ordinality as u(indice, grupo, ordem)
              join (select dd.path[1] as indice, dd.geom
                      from base b cross join lateral st_dump(b.pontos) dd) d on d.indice = u.indice
        ),"""


@st.cache_data(ttl=600, show_spinner=False, max_entries=200)
def poligono_dos_pontos(
    processo_id: str,
    datum_extracao: str = DATUM_PADRAO,
    n_poligonos: int | None = None,
) -> dict[str, Any] | None:
    """Polígonos montados a partir dos pontos extraídos.

    Só se aplica quando a extração tem mais de um ponto (``None`` caso contrário),
    tenha ela polígono ou não. Os pontos são lidos já em ``datum_extracao``, os mesmos
    do mapa.

    Sem ``n_poligonos`` (montagem automática): se o auto não tem polígono e as
    coordenadas do texto têm mais de uma ``area`` numerada, monta um polígono por área
    (``por_area``); senão, um só.

    Com ``n_poligonos`` (quem confere disse que o automático não está certo), a
    sequência de pontos (na ordem do texto) é dividida nos ``n_poligonos - 1`` maiores
    saltos entre pontos consecutivos: cada trecho vira um polígono.

    Em cada grupo tenta, nesta ordem: a ordem do texto, a ordem angular em volta do
    centro (desfaz a maioria dos contornos cruzados) e a envoltória convexa.

    Devolve ``geom`` (MultiPolygon GeoJSON, ou ``None`` se nenhum deu para montar),
    ``n_pontos``, ``n_distintos``, ``area_ha`` (soma), ``texto_indica_area``,
    ``por_area`` e ``grupos``: uma linha por polígono (ou área), com ``grupo``,
    ``n_distintos``, ``metodo``, ``area_ha`` e ``geom``.
    """
    if datum_extracao not in DATUNS_EXTRACAO:
        raise KeyError(f"Datum não oferecido: {datum_extracao!r}")
    if n_poligonos is not None and n_poligonos < 1:
        raise ValueError(f"Número de polígonos inválido: {n_poligonos!r}")
    params: dict[str, Any] = {
        "p": processo_id, "srid": DATUNS[datum_extracao], "regex": REGEX_TEXTO_AREA, "n": n_poligonos or 1,
    }
    pares = None
    if n_poligonos is None:
        pares = _pontos_por_area(processo_id)
        if pares:
            params["indices"] = [i for i, _ in pares]
            params["areas"] = [a for _, a in pares]
    resultado = _montar_poligonos(params, _GRUPOS_POR_AREA) if pares else None
    if resultado is not None and resultado["geom"] is not None:
        return resultado | {"por_area": True}
    # Sem áreas numeradas (ou nenhuma delas fecha polígono): divide pelos saltos.
    resultado = _montar_poligonos(params, _GRUPOS_POR_SALTO)
    return resultado | {"por_area": False} if resultado is not None else None


def _pontos_por_area(processo_id: str) -> list[tuple[int, int]] | None:
    """``ponto_por_area`` do auto do processo, se ele tem pontos e nenhum polígono."""
    linhas = _consultar(
        """
        select c.tipo, c.area, c.latitude, c.longitude, st_numgeometries(a.pontos) as n_pontos
          from auto_infracao.auto_infracao a
          join auto_infracao.extracao x on x.id = a.extracao_id
          join auto_infracao.coordenada_extraida c on c.auto_infracao_id = a.id
         where x.processo_id = %(p)s
           and st_numgeometries(a.pontos) > 1
           and a.poligonos is null
         order by c.id
        """,
        {"p": processo_id},
    )
    if not linhas:
        return None
    return ponto_por_area(linhas, linhas[0]["n_pontos"])


def _montar_poligonos(params: dict[str, Any], sql_grupos: LiteralString) -> dict[str, Any] | None:
    linhas = _consultar(
        cast(LiteralString, f"""
        with base as (
            select st_transform(a.pontos, %(srid)s::int)                    as pontos,
                   st_numgeometries(a.pontos)                               as n_pontos,
                   coalesce(s.texto_auto_infracao ~* %(regex)s, false)      as texto_indica_area
              from auto_infracao.vw_auto_infracao a
              join silver.auto_infracao s on s.processo_id = a.processo_id
             where a.processo_id = %(p)s
               and st_numgeometries(a.pontos) > 1
        ),
{sql_grupos}
        centros as (
            select g.*,
                   st_setsrid(st_makepoint(avg(st_x(geom)) over w, avg(st_y(geom)) over w), st_srid(geom)) as centro
              from grupos g
            window w as (partition by grupo)
        ),
        aneis as (
            select grupo,
                   st_collect(geom order by ordem)                                          as pontos,
                   -- na ordem em que as coordenadas aparecem no texto
                   st_removerepeatedpoints(st_makeline(geom order by ordem))                as linha_texto,
                   -- em volta do centro do grupo
                   st_removerepeatedpoints(st_makeline(geom order by st_azimuth(centro, geom), ordem))
                                                                                            as linha_angular,
                   count(distinct st_asbinary(geom))                                        as n_distintos
              from centros
             group by grupo
        ),
        candidatos as (
            select n.grupo, n.n_distintos,
                   case when n.n_distintos >= 3 then st_makepolygon(st_removerepeatedpoints(
                        st_addpoint(n.linha_texto, st_startpoint(n.linha_texto)))) end      as p_texto,
                   case when n.n_distintos >= 3 then st_makepolygon(st_removerepeatedpoints(
                        st_addpoint(n.linha_angular, st_startpoint(n.linha_angular)))) end  as p_angular,
                   st_convexhull(n.pontos)                                                  as p_convexo
              from aneis n
        ),
        escolha as (
            select c.grupo, c.n_distintos,
                   case
                       when c.n_distintos < 3 then null
                       when st_issimple(st_exteriorring(c.p_texto)) and st_area(c.p_texto) > 0 then c.p_texto
                       when st_issimple(st_exteriorring(c.p_angular)) and st_area(c.p_angular) > 0 then c.p_angular
                       when geometrytype(c.p_convexo) = 'POLYGON' then c.p_convexo
                   end as geom,
                   case
                       when c.n_distintos < 3 then 'menos de 3 pontos distintos'
                       when st_issimple(st_exteriorring(c.p_texto)) and st_area(c.p_texto) > 0 then 'ordem do texto'
                       when st_issimple(st_exteriorring(c.p_angular)) and st_area(c.p_angular) > 0
                           then 'ordem angular (texto cruzava)'
                       when geometrytype(c.p_convexo) = 'POLYGON' then 'envoltória convexa'
                       else 'pontos colineares'
                   end as metodo
              from candidatos c
        )
        select x.grupo,
               st_asgeojson(x.geom) as geom,
               x.metodo,
               b.n_pontos,
               x.n_distintos,
               round((st_area(x.geom::geography) / 10000)::numeric, 4) as area_ha,
               b.texto_indica_area
          from base b, escolha x
         order by x.grupo
        """),
        params,
    )
    if not linhas:
        return None
    grupos = [
        {k: linha[k] for k in ("grupo", "n_distintos", "metodo", "area_ha")} | {"geom": _geojson(linha["geom"])}
        for linha in linhas
    ]
    montados = [g["geom"]["coordinates"] for g in grupos if g["geom"]]
    return {
        "geom": {"type": "MultiPolygon", "coordinates": montados} if montados else None,
        "n_pontos": linhas[0]["n_pontos"],
        "n_distintos": sum(g["n_distintos"] for g in grupos),
        "area_ha": sum(g["area_ha"] for g in grupos if g["area_ha"] is not None) if montados else None,
        "texto_indica_area": linhas[0]["texto_indica_area"],
        "grupos": grupos,
    }
