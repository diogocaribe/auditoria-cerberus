"""Tela de verificação da extração dos autos de infração do Cerberus (somente leitura)."""

import datetime as dt
from decimal import Decimal
from collections.abc import Callable
from typing import Any

import pandas as pd
import psycopg
import streamlit as st

from auditoria_cerberus.infra import db
from auditoria_cerberus.destaque import Resultado, destacar, situacao
from auditoria_cerberus.mapa import montar_mapa
ALTURA_PAINEL = 820

st.set_page_config(
    page_title="Validação da extração · Auditoria Cerberus",
    page_icon=":material/fact_check:",
    layout="wide",
)

# ---------------------------------------------------------------- formatação

_MARKDOWN_ESPECIAIS = str.maketrans({c: "\\" + c for c in "\\`*_[]<>|~#$"})

ROTULOS = {
    "numero": "Número",
    "tipo_auto": "Tipo do auto",
    "data_formacao": "Data de formação",
    "municipio": "Município",
    "uf": "UF",
    "num_procedimento_sei": "Procedimento SEI",
    "numero_sei": "Número SEI",
    "qtd_documentos_sei": "Documentos SEI",
    "emitido": "Emitido",
    "fundamento_legal": "Fundamento legal",
    "disposicao_infringida": "Disposição infringida",
    "orgao_autuante": "Órgão autuante",
    "dt_lavratura": "Data de lavratura",
    "dt_constatacao": "Data de constatação",
    "hr_constatacao": "Hora de constatação",
    "gravidade": "Gravidade",
    "conduta": "Conduta",
    "autuado_nome": "Autuado",
    "endereco_autuado": "Endereço do autuado",
    "local_infracao": "Local da infração",
    "municipio_infracao": "Município da infração",
    "area_hectare": "Área (ha)",
    "nro_lacre": "Nº de lacre",
    "especie_citada": "Espécies citadas",
    "sistema_referencia_espacial": "Sistema de referência",
    "nro_notificacao": "Nº da notificação",
    "valor_multa": "Valor da multa",
    "tipo_multa": "Tipo de multa",
    "reincidente": "Reincidente",
    "fiel_depositario": "Fiel depositário",
    "destinacao": "Destinação",
    "obra_demolida": "Obra demolida",
    "area_restricao_legal_uso": "Área de restrição legal de uso",
    "qtd_fornos": "Qtd. de fornos",
    "tipo_forno": "Tipo de forno",
    "capacidade_por_forno": "Capacidade por forno",
    "situacao_forno": "Situação do forno",
    "modalidade": "Modalidade",
    "objeto_embargado": "Objeto embargado",
    "atividade_interditada": "Atividade interditada",
    "excecao_interdicao": "Exceção à interdição",
    "condicao": "Condição",
}

# Campo exibido -> chave da resposta da extração (usada em campos_regex/campos_llm).
CHAVE_NA_RESPOSTA = {
    "autuado_nome": "autuado",
    "endereco_autuado": "autuado",
    "local_infracao": "local_infracao",
    "municipio_infracao": "local_infracao",
}

# Campo exibido -> caminho na resposta usado pelo destaque do texto.
CAMINHO_NO_TEXTO = {
    "autuado_nome": "autuado.nome",
    "endereco_autuado": "autuado.endereco",
    "municipio_infracao": "local_infracao.municipio",
}

# Tabela exibida -> prefixo das colunas na resposta (ex.: coordenada.latitude).
PREFIXO_TABELA = {
    "autuados": "autuado",
    "coordenadas": "coordenada",
    "bens": "bem_apreendido",
    "exigencias": "exigencia",
}


def formatar(valor: Any) -> str:
    if valor is None or valor == "" or valor == []:
        return "—"
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, dt.datetime):
        return valor.strftime("%d/%m/%Y %H:%M")
    if isinstance(valor, dt.date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, dt.time):
        return valor.strftime("%H:%M")
    if isinstance(valor, Decimal):
        return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if isinstance(valor, (list, tuple)):
        return "; ".join(formatar(v) for v in valor)
    # st.table interpreta Markdown: escapa o texto para mostrar o valor literal.
    return str(valor).translate(_MARKDOWN_ESPECIAIS).replace("\n", " ")


def numero_br(valor: float | Decimal, casas: int) -> str:
    """Número com separadores brasileiros (1.234,56)."""
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def ficha(
    campos: dict[str, Any],
    *,
    alt: str,
    origem: dict[str, str] | None = None,
    destaque: Resultado | None = None,
) -> None:
    """Tabela campo → valor.

    Com ``origem``, acrescenta a origem da extração (regex/LLM). Com ``destaque``,
    pinta cada linha com a cor do trecho correspondente no texto original.
    """
    linhas, cores = [], []
    for campo, valor in campos.items():
        linha = {"Campo": ROTULOS.get(campo, campo.replace("_", " ").capitalize()), "Valor": formatar(valor)}
        if origem is not None:
            linha["Origem"] = origem.get(CHAVE_NA_RESPOSTA.get(campo, campo), "")
        cor = None
        if destaque is not None:
            cor, _ = situacao(destaque, CAMINHO_NO_TEXTO.get(campo, campo))
        linhas.append(linha)
        cores.append(cor)
    df = pd.DataFrame(linhas).set_index("Campo")
    if destaque is None:
        st.table(df, border="horizontal", alt=alt)
        return
    fundo = pd.DataFrame(
        [[f"background-color: {c}" if c else "" for _ in df.columns] for c in cores],
        index=df.index,
        columns=df.columns,
    )
    st.table(df.style.apply(lambda _: fundo, axis=None), border="horizontal", alt=alt)


def tabela(
    df: pd.DataFrame,
    *,
    vazio: str,
    alt: str,
    destaque: Resultado | None = None,
    prefixo: str = "",
) -> None:
    """Dataframe; com ``destaque``, pinta as colunas localizadas no texto original."""
    if df.empty:
        st.caption(vazio)
        return
    cores = {}
    if destaque is not None:
        for coluna in df.columns:
            cor, achou = situacao(destaque, f"{prefixo}.{coluna}")
            if cor and achou == "localizado":
                cores[coluna] = cor
    if not cores:
        st.dataframe(df, hide_index=True, alt=alt)
        return
    estilo = df.style.apply(lambda col: [f"background-color: {cores[col.name]}"] * len(col), subset=list(cores))
    st.dataframe(estilo, hide_index=True, alt=alt)


# ---------------------------------------------------------------- filtros

# Título à esquerda; o seletor de processo é preenchido à direita depois dos filtros.
col_titulo, col_processo = st.columns([1, 1.4], vertical_alignment="bottom")
with col_titulo:
    st.title("Validação da extração")
    st.caption("Compare o registro do Cerberus com o que foi extraído do texto do auto. Tela somente de leitura.")

def do_banco[T](consulta: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Executa a consulta; se o banco estiver fora do ar, mostra o aviso e encerra a execução."""
    try:
        return consulta(*args, **kwargs)
    except psycopg.OperationalError as erro:
        st.error(f"Verifique as variáveis PG_* no .env. Detalhe: {erro}", title="Sem conexão com o banco CERBERUS")
        st.stop()


tipos = do_banco(db.tipos_ato)

nome_tipo = dict(zip(tipos["sigla"], tipos["nome"]))

with st.sidebar:
    st.header("Filtros")
    siglas = st.pills(
        "Tipo de auto",
        options=list(nome_tipo),
        selection_mode="multi",
        help="Sem seleção: todos os tipos. " + "; ".join(f"{s} = {n}" for s, n in nome_tipo.items()),
        key="filtro_tipos",
    )
    geometria = st.segmented_control(
        "Geometria extraída",
        options=list(db.GEOMETRIA_FILTROS),
        default="Todos",
        key="filtro_geometria",
    )
    somente_alertas = st.toggle("Somente com alertas", key="filtro_alertas")
    somente_erro_llm = st.toggle("Somente com erro do LLM", key="filtro_erro_llm")
    municipios = st.multiselect(
        "Município",
        options=[db.SEM_MUNICIPIO, *do_banco(db.municipios)],
        placeholder="Todos os municípios",
        help="Sem seleção: todos os municípios. Digite para buscar.",
        key="filtro_municipios",
    )
    formacao_min, formacao_max = do_banco(db.intervalo_formacao)
    periodo = st.date_input(
        "Data de formação",
        value=(),
        min_value=formacao_min,
        max_value=formacao_max,
        format="DD/MM/YYYY",
        help="Sem seleção: todas as datas. Escolha a data inicial e a final (inclusivas).",
        key="filtro_formacao",
    )
    busca = st.text_input(
        "Processo, número do auto ou número SEI",
        placeholder="Ex.: 0000321561, AIMU-0021 ou 046.0535.2022.0025120-88",
        key="filtro_busca",
    )

# Intervalo pode vir vazio, só com o início (seleção em andamento) ou completo.
formacao_de = periodo[0] if len(periodo) > 0 else None
formacao_ate = periodo[1] if len(periodo) > 1 else None

processos, total = do_banco(
    db.listar_processos,
    tuple(siglas), geometria or "Todos", somente_alertas, somente_erro_llm, busca,
    formacao_de=formacao_de, formacao_ate=formacao_ate, municipios=tuple(municipios),
)

if processos.empty:
    st.info("Nenhum processo extraído atende aos filtros.", icon=":material/search_off:")
    st.stop()

opcoes: list[str] = processos["processo_id"].tolist()
rotulo_processo = {
    p: f"{p} · {n or 'sem número'} · {s}" + (f" · {a} alerta(s)" if a else "")
    for p, n, s, a in processos[["processo_id", "numero", "sigla_tipo", "qtd_alertas"]].itertuples(index=False)
}

if st.session_state.get("processo") not in opcoes:
    st.session_state["processo"] = opcoes[0]


def mover(passo: int) -> None:
    i = opcoes.index(st.session_state["processo"])
    st.session_state["processo"] = opcoes[(i + passo) % len(opcoes)]


with col_processo, st.container(horizontal=True, vertical_alignment="bottom"):
    processo_id = st.selectbox(
        "Processo",
        options=opcoes,
        format_func=rotulo_processo.__getitem__,
        key="processo",
        width=520,
    )
    st.button("", icon=":material/chevron_left:", help="Processo anterior", on_click=mover, args=(-1,))
    st.button("", icon=":material/chevron_right:", help="Próximo processo", on_click=mover, args=(1,))
    posicao = opcoes.index(processo_id) + 1
    exibidos = f"{posicao} de {len(opcoes)}"
    st.caption(exibidos + (f" (primeiros {len(opcoes)} de {total} encontrados)" if total > len(opcoes) else ""))

cerberus = do_banco(db.dados_cerberus, processo_id)
extraido = do_banco(db.dados_extraidos, processo_id)
destaque: Resultado | None = None  # preenchido na coluna do Cerberus, usado na da extração

col_cerberus, col_extraido, col_mapa = st.columns([1, 1, 1.15], gap="medium")

# ---------------------------------------------------------------- 1) Cerberus

with col_cerberus:
    st.subheader(":material/database: Dados do Cerberus", divider="gray")
    with st.container(border=False):
        auto = cerberus["auto"]
        if not auto:
            st.warning("Processo não encontrado no Cerberus.")
        else:
            if auto.get("link_sei"):
                st.link_button("Abrir no SEI", auto["link_sei"], icon=":material/open_in_new:")
            ficha(
                {
                    k: auto.get(k)
                    for k in (
                        "numero", "tipo_auto", "data_formacao", "municipio", "uf",
                        "num_procedimento_sei", "numero_sei", "qtd_documentos_sei", "emitido",
                        "fundamento_legal", "disposicao_infringida",
                    )
                },
                alt="Campos do auto de infração como registrados no Cerberus",
            )
            texto = auto.get("texto_auto_infracao") or ""
            with st.container(horizontal=True, vertical_alignment="center"):
                st.markdown("**Texto do auto de infração**")
                st.space("stretch")
                destacar_ativo = st.toggle("Destacar extração", value=True, key="destacar_extracao")
            resposta = extraido["auto"]["resposta"] if extraido else None
            if destacar_ativo and texto and resposta:
                destaque = destacar(texto, resposta)
                with st.container(border=True):
                    st.html(destaque.html)
            else:
                with st.container(border=True):
                    st.text(texto or "—")
            if auto.get("descricao") and auto["descricao"] != auto.get("texto_auto_infracao"):
                with st.expander("Descrição no Cerberus"):
                    st.text(auto["descricao"])

            st.markdown("**Clientes vinculados**")
            tabela(
                cerberus["clientes"],
                vazio="Nenhum cliente vinculado.",
                alt="Clientes vinculados ao processo no Cerberus",
            )
            st.markdown("**Coordenadas no Cerberus**")
            tabela(
                cerberus["coordenadas"],
                vazio="Nenhuma coordenada cadastrada.",
                alt="Coordenadas cadastradas no Cerberus e sua situação",
            )

# ---------------------------------------------------------------- 2) Extração

with col_extraido:
    st.subheader(":material/text_snippet: Dados extraídos", divider="gray")
    with st.container(border=False):
        if not extraido:
            st.warning("Sem extração para este processo.")
        else:
            ext = extraido["auto"]
            origem = {c: "regex" for c in ext["campos_regex"]} | {c: "LLM" for c in ext["campos_llm"]}

            if ext["erro_llm"]:
                primeira_linha = ext["erro_llm"].partition("\n")[0]
                st.error(primeira_linha, title="Erro do LLM", icon=":material/error:")

            ficha(
                {
                    k: ext.get(k)
                    for k in (
                        "tipo_auto", "orgao_autuante", "dt_lavratura", "dt_constatacao",
                        "hr_constatacao", "gravidade", "conduta", "autuado_nome", "endereco_autuado",
                        "local_infracao", "municipio_infracao", "area_hectare", "nro_lacre",
                        "especie_citada", "sistema_referencia_espacial",
                    )
                },
                alt="Campos extraídos do texto do auto, com a origem de cada um",
                origem=origem,
                destaque=destaque,
            )
            if extraido["detalhes"]:
                st.markdown(f"**Detalhes de {(ext['tipo_auto'] or ext['sigla_tipo'] or 'auto').lower()}**")
                ficha(
                    extraido["detalhes"],
                    alt="Campos específicos do tipo de auto extraídos do texto",
                    origem=origem,
                    destaque=destaque,
                )

            st.markdown("**Autuados**")
            tabela(
                extraido["autuados"],
                vazio="Nenhum autuado extraído.",
                alt="Pessoas autuadas extraídas do texto",
                destaque=destaque,
                prefixo=PREFIXO_TABELA["autuados"],
            )
            st.markdown("**Coordenadas extraídas**")
            tabela(
                extraido["coordenadas"],
                vazio="Nenhuma coordenada extraída.",
                alt="Coordenadas extraídas do texto, como escritas no auto",
                destaque=destaque,
                prefixo=PREFIXO_TABELA["coordenadas"],
            )
            if not extraido["bens"].empty:
                st.markdown("**Bens e produtos**")
                tabela(
                    extraido["bens"],
                    vazio="",
                    alt="Bens e produtos autuados extraídos do texto",
                    destaque=destaque,
                    prefixo="produto_destruido" if "produto_destruido" in ext["resposta"] else PREFIXO_TABELA["bens"],
                )
            if not extraido["exigencias"].empty:
                st.markdown("**Exigências**")
                tabela(
                    extraido["exigencias"],
                    vazio="",
                    alt="Exigências e prazos extraídos do texto",
                    destaque=destaque,
                    prefixo=PREFIXO_TABELA["exigencias"],
                )
            with st.expander("Resposta bruta da extração (JSON)"):
                st.json(ext["resposta"], expanded=1)

# ---------------------------------------------------------------- 3) Mapa

with col_mapa:
    st.subheader(":material/map: Mapa", divider="gray")
    # Datum por camada: cada origem (extração e Cerberus) tem o seu seletor, exibido só
    # quando o processo tem geometria dela. A escolha fica em "datuns" para sobreviver à
    # troca de processo (o Streamlit apaga o estado de widgets que deixam de ser exibidos).
    datuns = st.session_state.setdefault("datuns", {"extracao": db.DATUM_PADRAO, "cerberus": db.DATUM_PADRAO})
    for camada in datuns:
        if f"datum_{camada}" in st.session_state:  # valor do seletor (já com o último clique)
            datuns[camada] = st.session_state[f"datum_{camada}"]

    geoms = do_banco(db.geometrias, processo_id, datuns["extracao"], datuns["cerberus"])
    seletores = {
        "extracao": (
            "Datum da extração", "pontos e polígonos extraídos do texto",
            db.DATUNS_EXTRACAO, geoms["pontos"] or geoms["poligonos"],
        ),
        "cerberus": (
            "Datum do Cerberus", "coordenadas cadastradas no Cerberus",
            db.DATUNS_CERBERUS, geoms["cerberus"],
        ),
    }
    with st.container(horizontal=True):
        for camada, (rotulo, descricao, opcoes_datum, tem_geometria) in seletores.items():
            if tem_geometria:
                st.segmented_control(
                    rotulo,
                    options=list(opcoes_datum),
                    default=datuns[camada],
                    required=True,
                    key=f"datum_{camada}",
                    help=f"Datum das {descricao}. Só para exibição: o banco continua em SIRGAS 2000.",
                )

    # O mapa fica acima dos controles e das legendas, mas depende do número de
    # polígonos escolhido abaixo dele: reserva o lugar agora e desenha no fim.
    lugar_mapa = st.container()

    # Auto com vários pontos e sem polígono: monta polígonos com os pontos exibidos.
    # Quem confere indica quantas áreas o texto descreve (cada uma precisa de 3 pontos).
    n_pontos = len((geoms["pontos"] or {}).get("coordinates") or [])
    n_poligonos = 1
    if n_pontos >= 6 and not geoms["poligonos"]:
        n_poligonos = st.number_input(
            "Polígonos a montar com os pontos",
            min_value=1,
            max_value=n_pontos // 3,
            value=1,
            step=1,
            key=f"n_poligonos_{processo_id}",
            help="Os pontos, na ordem do texto, são divididos nos maiores saltos entre pontos "
            "consecutivos; cada trecho vira um polígono.",
            width=260,
        )
    montado = do_banco(db.poligono_dos_pontos, processo_id, datuns["extracao"], int(n_poligonos))

    html_mapa, contagem = montar_mapa(
        geoms["pontos"],
        geoms["poligonos"],
        geoms["cerberus"],
        altura=ALTURA_PAINEL - 60,
        datum_extracao=datuns["extracao"],
        datum_cerberus=datuns["cerberus"],
        poligono_montado=montado["geom"] if montado else None,
    )
    legenda = [
        f":blue[● Pontos extraídos: {contagem['pontos_extraidos']}]",
        f":orange[■ Polígonos extraídos: {contagem['poligonos_extraidos']}]",
        f"◌ Coordenadas do Cerberus (tracejado): {contagem['pontos_cerberus']}",
    ]
    if contagem["poligonos_montados"]:
        legenda.append(f":violet[▭ Polígonos montados dos pontos: {contagem['poligonos_montados']}]")
    if contagem["maior_distancia_m"] is not None:
        legenda.append(f":red[┈ Maior distância: {numero_br(contagem['maior_distancia_m'], 0)} m]")
    st.caption(" · ".join(legenda))

    if montado:
        area_texto = extraido["auto"].get("area_hectare") if extraido else None
        if montado["geom"]:
            st.caption(
                f"**Área montada:** {numero_br(montado['area_ha'], 4)} ha"
                + (f" · área no texto: {formatar(area_texto)} ha" if area_texto not in (None, "") else "")
                + ("" if montado["texto_indica_area"] else " · o texto não diz que os pontos delimitam uma área")
            )
        else:
            st.caption(f"Auto com {montado['n_pontos']} pontos e sem polígono, mas não dá para montar um.")
        for g in montado["grupos"]:
            area = f": {numero_br(g['area_ha'], 4)} ha" if g["area_ha"] is not None else ""
            st.caption(f"Polígono {g['grupo']} · {g['n_distintos']} pontos distintos · {g['metodo']}{area}")

    with lugar_mapa:
        if not any((contagem["pontos_extraidos"], contagem["poligonos_extraidos"], contagem["pontos_cerberus"])):
            st.info("Nenhuma geometria para este processo.", icon=":material/location_off:")
        st.iframe(
            html_mapa,
            height=ALTURA_PAINEL - 60,
            alt="Mapa com pontos e polígonos extraídos do texto e as coordenadas do Cerberus",
        )
