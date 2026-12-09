"""Tela de verificação da extração dos autos de infração do Cerberus."""

import datetime as dt
from decimal import Decimal
from collections.abc import Callable
from typing import Any

import pandas as pd
import psycopg
import streamlit as st

from auditoria_cerberus.infra import db
from auditoria_cerberus.destaque import Resultado, destacar, situacao
from auditoria_cerberus import montagem as montagem_mod
from auditoria_cerberus.mapa import dados_mapa, exibir_mapa
from auditoria_cerberus.ficha_acoes import ficha_com_acoes
from auditoria_cerberus.selecao_texto import selecionar_trecho, trecho_selecionado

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


def formatar(valor: Any, *, markdown: bool = True) -> str:
    """Valor para exibição; com ``markdown``, escapado para ser mostrado literalmente."""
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
        return "; ".join(formatar(v, markdown=markdown) for v in valor)
    texto = str(valor).replace("\n", " ")
    # st.table interpreta Markdown: escapa o texto para mostrar o valor literal.
    return texto.translate(_MARKDOWN_ESPECIAIS) if markdown else texto


def rotulo(campo: str) -> str:
    return ROTULOS.get(campo, campo.replace("_", " ").capitalize())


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
        linha = {"Campo": rotulo(campo), "Valor": formatar(valor)}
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


def correcoes_do_processo(processo_id: str) -> dict[str, dict[str, Any]]:
    """Correções feitas na tela, por campo: ``valor`` (``None`` = apagado), ``inicio`` e ``fim``.

    Ficam só na sessão, como o rascunho dos polígonos: ainda não são gravadas no banco.
    """
    return st.session_state.setdefault("correcoes", {}).setdefault(processo_id, {})


def ficha_extraida(
    campos: dict[str, Any],
    *,
    alt: str,
    origem: dict[str, str],
    destaque: Resultado | None,
    correcoes: dict[str, dict[str, Any]],
    chave: str,
) -> None:
    """Campos extraídos com as ações de cada linha: corrigir (coletar do texto) e apagar.

    O valor mostrado já tem as ``correcoes``; a linha corrigida ou apagada perde a
    cor do destaque, que é do valor extraído.
    """
    linhas = []
    for campo, valor in campos.items():
        cor = None
        if campo in correcoes:
            valor = correcoes[campo]["valor"]
            fonte = "corrigido" if valor is not None else "apagado"
        else:
            fonte = origem.get(CHAVE_NA_RESPOSTA.get(campo, campo), "")
            if destaque is not None:
                cor, _ = situacao(destaque, CAMINHO_NO_TEXTO.get(campo, campo))
        linhas.append({
            "campo": campo,
            "rotulo": rotulo(campo),
            "valor": formatar(valor, markdown=False),
            "origem": fonte,
            "cor": cor,
            "apagavel": not (valor is None or valor == "" or valor == []),  # nada a apagar: sem botão
        })
    chave_clique = f"acoes_{chave}"
    ficha_com_acoes(
        linhas, alt=alt, key=chave_clique, on_acao=lambda: acao_no_campo(chave_clique, correcoes)
    )


def acao_no_campo(chave_clique: str, correcoes: dict[str, dict[str, Any]]) -> None:
    """Corrigir guarda o campo clicado (o diálogo abre no corpo do script); apagar já apaga."""
    clique = st.session_state[chave_clique].acao or {}
    campo = clique.get("campo")
    if not campo:
        return
    if clique.get("acao") == "apagar":
        correcoes[campo] = {"valor": None, "inicio": None, "fim": None}
        st.toast(f"{rotulo(campo)} apagado.", icon=":material/delete:")
    else:
        st.session_state["campo_a_corrigir"] = campo


@st.dialog("Corrigir campo", width="large", icon=":material/edit:")
def corrigir_campo(
    processo_id: str, campo: str, valor_atual: Any, texto: str, correcoes: dict[str, dict[str, Any]]
) -> None:
    """Coleta o valor do campo do texto do auto: selecione o trecho com o mouse."""
    st.markdown(f"**{rotulo(campo)}** · valor atual: {formatar(valor_atual)}")
    if not texto:
        st.warning("O auto não tem texto para coletar o valor.")
        return
    chave_selecao = f"selecao_{processo_id}_{campo}"
    chave_valor = f"valor_corrigido_{processo_id}_{campo}"
    chave_trecho = f"trecho_corrigido_{processo_id}_{campo}"

    def ao_selecionar() -> None:
        trecho = trecho_selecionado(texto, st.session_state[chave_selecao].selecao)
        if trecho:
            st.session_state[chave_trecho] = trecho
            st.session_state[chave_valor] = trecho["valor"]

    st.caption("Selecione com o mouse, no texto do auto, o trecho com o valor correto.")
    selecionar_trecho(texto, key=chave_selecao, altura=380, on_selecao=ao_selecionar)
    valor = st.text_area(
        "Valor corrigido",
        key=chave_valor,
        placeholder="Selecione um trecho no texto acima",
        help="Vem do trecho selecionado no texto; ajuste se precisar (pontuação nas pontas, por exemplo).",
        height=90,
    )
    with st.container(horizontal=True):
        if st.button("Salvar correção", type="primary", icon=":material/check:", disabled=not valor.strip()):
            trecho = st.session_state.get(chave_trecho) or {}
            # Valor ajustado à mão já não é o trecho selecionado: guarda o trecho só se bater.
            no_texto = trecho.get("valor") == valor.strip()
            correcoes[campo] = {
                "valor": valor.strip(),
                "inicio": trecho.get("inicio") if no_texto else None,
                "fim": trecho.get("fim") if no_texto else None,
            }
            for chave in (chave_valor, chave_trecho):
                st.session_state.pop(chave, None)
            st.rerun()
        if campo in correcoes and st.button("Voltar ao extraído", icon=":material/undo:"):
            del correcoes[campo]
            st.rerun()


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
correcoes = correcoes_do_processo(processo_id)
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
                with st.expander("Descrição no Cerberus", expanded=True):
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

            campos_auto = {
                k: ext.get(k)
                for k in (
                    "tipo_auto", "orgao_autuante", "dt_lavratura", "dt_constatacao",
                    "hr_constatacao", "gravidade", "conduta", "autuado_nome", "endereco_autuado",
                    "local_infracao", "municipio_infracao", "area_hectare", "nro_lacre",
                    "especie_citada", "sistema_referencia_espacial",
                )
            }
            ficha_extraida(
                campos_auto,
                alt="Campos extraídos do texto do auto, com a origem de cada um e as ações corrigir e apagar",
                origem=origem,
                destaque=destaque,
                correcoes=correcoes,
                chave="campos",
            )
            if extraido["detalhes"]:
                st.markdown(f"**Detalhes de {(ext['tipo_auto'] or ext['sigla_tipo'] or 'auto').lower()}**")
                ficha_extraida(
                    extraido["detalhes"],
                    alt="Campos específicos do tipo de auto extraídos do texto, com as ações corrigir e apagar",
                    origem=origem,
                    destaque=destaque,
                    correcoes=correcoes,
                    chave="detalhes",
                )
            if correcoes:
                st.button(
                    f"Desfazer correções dos campos ({len(correcoes)})",
                    icon=":material/undo:",
                    on_click=correcoes.clear,
                    help="Volta todos os campos corrigidos ou apagados ao que veio da extração. "
                    "As correções ainda não são gravadas no banco.",
                )
            if campo := st.session_state.pop("campo_a_corrigir", None):
                valores = campos_auto | extraido["detalhes"]
                atual = correcoes[campo]["valor"] if campo in correcoes else valores.get(campo)
                corrigir_campo(processo_id, campo, atual, (auto or {}).get("texto_auto_infracao") or "", correcoes)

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

def editar_rascunho_no_mapa() -> None:
    """Leva para a tabela do rascunho a edição feita no mapa da execução anterior."""
    edicao = st.session_state["mapa"].edicao
    chave = st.session_state.get("rascunho_em_edicao")
    if not edicao or not chave or chave not in st.session_state:
        return
    rascunho = st.session_state[chave]
    vertices = rascunho["vertices"]
    try:
        match edicao["acao"]:
            case "mover":
                vertices = montagem_mod.mover_vertice(vertices, edicao["ponto"], edicao["lat"], edicao["lon"])
            case "inserir":
                vertices = montagem_mod.inserir_vertice(
                    vertices, edicao["grupo"], edicao["depois_de"], edicao["lat"], edicao["lon"]
                )
            case "remover":
                vertices = montagem_mod.remover_vertice(vertices, edicao["ponto"])
            case _:
                return
    except KeyError:
        return  # vértice de um rascunho que já não está na tela
    rascunho["vertices"] = vertices
    rascunho["versao"] += 1  # os editores recomeçam da tabela editada no mapa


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
        for camada, (rotulo_datum, descricao, opcoes_datum, tem_geometria) in seletores.items():
            if tem_geometria:
                st.segmented_control(
                    rotulo_datum,
                    options=list(opcoes_datum),
                    default=datuns[camada],
                    required=True,
                    key=f"datum_{camada}",
                    help=f"Datum das {descricao}. Só para exibição: o banco continua em SIRGAS 2000.",
                )

    # O mapa e a legenda ficam acima dos controles, mas dependem das respostas da
    # validação abaixo deles: reserva os lugares agora e desenha no fim.
    lugar_mapa = st.container()
    lugar_legenda = st.container()
    # Rascunho que o mapa desta execução vai editar (definido em montar_poligono).
    st.session_state["rascunho_em_edicao"] = None

    # A validação depende do arranjo do que foi extraído do texto.
    n_pontos = len((geoms["pontos"] or {}).get("coordinates") or [])
    tem_poligono = bool(geoms["poligonos"])
    montagem: dict[str, Any] | None = None  # polígonos montados dos pontos, se for o caso
    rascunho_pontos: list[tuple[float, float]] | None = None  # vértices que ficam como pontos

    def pergunta(rotulo: str, opcoes: list[str], chave: str, ajuda: str | None = None) -> str | None:
        # Resposta guardada por processo: voltar a um processo mostra o que já foi respondido.
        return st.segmented_control(rotulo, options=opcoes, key=f"{chave}_{processo_id}", help=ajuda)

    def coerencia_com_terreno() -> dict[str, Any] | None:
        """Perguntas de coerência com o terreno; devolve o rascunho do polígono, se corrigido."""
        corrigido = None
        relacao = pergunta(
            "O polígono tem relação com o terreno?", ["Sim", "Não"], "geom_poligono_terreno",
            "Veja na imagem de satélite se o contorno acompanha o que aparece no terreno "
            "(área desmatada, cerca, construção…).",
        )
        if relacao == "Não":
            corrigido = corrigir_poligono_extraido()
        pergunta(
            "Os pontos têm coerência com o terreno?" if n_pontos > 1 else "O ponto tem coerência com o terreno?",
            ["Sim", "Não"], "geom_ponto_terreno",
            "Veja na imagem de satélite se o ponto cai no local descrito no auto.",
        )
        return corrigido

    def montar_poligono(sugerido: dict[str, Any], *, passo_a_passo: bool) -> dict[str, Any]:
        """Rascunho dos polígonos montados com os pontos, editável na tela.

        ``passo_a_passo`` (auto com pontos e polígono): número de polígonos, depois a
        ordem dos vértices e por último as coordenadas, cada um com a sua pergunta.
        Sem ele (auto só com pontos): número de polígonos e uma tabela única de edição.
        """
        if passo_a_passo:
            st.markdown("**1. Número de polígonos**")
        maximo = max(1, n_pontos // 3)
        # Sugestão automática: um polígono por área numerada no texto, ou um só.
        automatico = min(maximo, len(sugerido["grupos"])) if sugerido["por_area"] else 1
        n_poligonos = st.number_input(
            "Quantos polígonos os pontos formam?",
            min_value=1,
            max_value=maximo,
            value=automatico,
            step=1,
            key=f"n_poligonos_{processo_id}",
            help="Os pontos, na ordem do texto, são divididos nos maiores saltos entre "
            "pontos consecutivos; cada trecho vira um polígono (cada um precisa de 3 pontos).",
            width=260,
        )
        if n_poligonos != automatico:
            sugerido = do_banco(db.poligono_dos_pontos, processo_id, datuns["extracao"], int(n_poligonos)) or sugerido
        # As edições valem para um número de polígonos e um datum: mudando, recomeçam.
        chave_rascunho = f"rascunho_{processo_id}_{n_poligonos}_{datuns['extracao']}"
        vertices, sufixo = abrir_rascunho(
            chave_rascunho, lambda: montagem_mod.tabela_vertices(geoms["pontos"], sugerido["grupos"])
        )
        colunas = colunas_rascunho(int(n_poligonos))

        if not passo_a_passo:
            return tabela_rascunho(
                vertices, colunas, chave_rascunho, sufixo,
                "Pontos extraídos com o polígono e a ordem no rascunho, todos editáveis",
            )

        st.markdown("**2. Ordem dos vértices**")
        ordem_ok = pergunta(
            "A ordem dos vértices está correta?", ["Sim", "Não"], "geom_ordem_ok",
            "O contorno roxo do mapa liga os pontos na ordem da tabela. Se ele cruza a si "
            "mesmo ou pula pontos, corrija a ordem.",
        )
        if ordem_ok == "Não":
            vertices = st.data_editor(
                vertices,
                column_config=colunas,
                disabled=["ponto", "latitude", "longitude", "origem"],
                hide_index=True,
                num_rows="fixed",
                key=f"editor_ordem_{sufixo}",
                alt="Vértices dos polígonos montados: polígono e ordem editáveis",
            )

        st.markdown("**3. Coordenadas**")
        coordenadas_ok = pergunta(
            "As coordenadas dos vértices estão corretas?", ["Sim", "Não"], "geom_coordenadas_ok",
            "Se algum vértice caiu longe dos demais, corrija a latitude ou a longitude "
            f"(em {datuns['extracao']}, o datum do mapa) ou arraste o vértice no mapa.",
        )
        if coordenadas_ok == "Não":
            vertices = st.data_editor(
                vertices,
                column_config=colunas,
                disabled=["ponto", "poligono", "ordem", "origem"],
                hide_index=True,
                num_rows="fixed",
                key=f"editor_coordenadas_{sufixo}",
                alt="Vértices dos polígonos montados: latitude e longitude editáveis",
            )

        return _fechar_montagem(vertices, chave_rascunho)

    def abrir_rascunho(chave_rascunho: str, original: Callable[[], pd.DataFrame]) -> tuple[pd.DataFrame, str]:
        """Tabela do rascunho (criada com ``original`` na primeira vez) e o sufixo dos editores.

        A tabela corrigida (na tela e no mapa) fica no Session State; uma edição no mapa
        troca a versão, e os editores recomeçam da tabela corrigida.
        """
        if chave_rascunho not in st.session_state:
            tabela = original()
            st.session_state[chave_rascunho] = {"vertices": tabela, "original": tabela, "versao": 0}
        st.session_state["rascunho_em_edicao"] = chave_rascunho
        rascunho = st.session_state[chave_rascunho]
        return rascunho["vertices"], f"{chave_rascunho}_{rascunho['versao']}"

    def colunas_rascunho(n_poligonos: int) -> dict[str, Any]:
        return {
            "ponto": st.column_config.NumberColumn(
                "Ponto", help="Número do vértice (tooltip do mapa): os extraídos na ordem do texto, depois os do mapa"
            ),
            "poligono": st.column_config.NumberColumn("Polígono", min_value=1, max_value=n_poligonos, step=1),
            "ordem": st.column_config.NumberColumn(
                "Ordem", min_value=1, step=1, help="Posição do vértice no contorno. Vazio: fora do polígono."
            ),
            "latitude": st.column_config.NumberColumn("Latitude", format="%.6f", min_value=-90.0, max_value=90.0),
            "longitude": st.column_config.NumberColumn("Longitude", format="%.6f", min_value=-180.0, max_value=180.0),
            "origem": st.column_config.TextColumn(
                "Origem", help="texto: vértice extraído do auto; mapa: vértice inserido no mapa"
            ),
        }

    def tabela_rascunho(
        vertices: pd.DataFrame, colunas: dict[str, Any], chave_rascunho: str, sufixo: str, alt: str
    ) -> dict[str, Any]:
        """Tabela única do rascunho: polígono, ordem e coordenadas editáveis de uma vez."""
        st.markdown("**Coordenadas do rascunho**")
        st.caption(
            "Edite polígono, ordem ou coordenada aqui ou no mapa: arraste um vértice para "
            "movê-lo, a alça no meio de um lado para inserir outro, e use o botão direito "
            "para tirá-lo do polígono. Tabela e mapa andam juntos."
        )
        vertices = st.data_editor(
            vertices,
            column_config=colunas,
            disabled=["ponto", "origem"],
            hide_index=True,
            num_rows="fixed",
            key=f"editor_rascunho_{sufixo}",
            alt=alt,
        )
        return _fechar_montagem(vertices, chave_rascunho)

    def corrigir_poligono_extraido() -> dict[str, Any] | None:
        """Rascunho com os vértices do polígono extraído, para corrigi-lo na tela e no mapa."""
        poligonos = geoms["poligonos"]
        n_poligonos = len(poligonos["coordinates"]) if poligonos["type"] == "MultiPolygon" else 1
        chave_rascunho = f"rascunho_poligono_{processo_id}_{datuns['extracao']}"
        vertices, sufixo = abrir_rascunho(chave_rascunho, lambda: montagem_mod.tabela_do_poligono(poligonos))
        if vertices.empty:
            st.caption("O polígono extraído não tem vértices para corrigir.")
            return None
        return tabela_rascunho(
            vertices, colunas_rascunho(n_poligonos), chave_rascunho, sufixo,
            "Vértices do polígono extraído no rascunho: polígono, ordem e coordenadas editáveis",
        )

    def _fechar_montagem(vertices: pd.DataFrame, chave_rascunho: str) -> dict[str, Any]:
        st.session_state[chave_rascunho]["vertices"] = vertices
        resultado = montagem_mod.montar(vertices)
        resultado["vertices"] = vertices
        if not resultado["geom"]:
            st.warning("Nenhum polígono fecha: cada um precisa de 3 vértices que não estejam em linha.")
        for g in resultado["grupos"]:
            if g["simples"] is False:
                st.warning(f"O contorno do polígono {g['grupo']} cruza a si mesmo: confira a ordem dos vértices.")
        with st.container(horizontal=True):
            st.button(
                "Desfazer correções",
                icon=":material/undo:",
                on_click=desfazer_correcoes,
                args=(chave_rascunho,),
                help="Volta o rascunho ao que veio da extração, descartando o que foi editado na tabela e no mapa.",
            )
            st.button(
                "Finalizar e salvar",
                icon=":material/save:",
                type="primary",
                disabled=True,
                help="Ainda não disponível: gravará os polígonos montados no banco.",
            )
        return resultado

    def desfazer_correcoes(chave_rascunho: str) -> None:
        rascunho = st.session_state[chave_rascunho]
        rascunho["vertices"] = rascunho["original"]
        rascunho["versao"] += 1

    def pontos_formam_poligono(sugerido: dict[str, Any] | None, ajuda: str) -> str | None:
        """Pergunta se os pontos geram polígono; ``None`` também quando não há como montar."""
        if not sugerido or not sugerido["geom"]:
            st.caption(
                f"Os pontos não formam polígono ({n_pontos} ponto(s): são precisos 3 distintos, fora de uma linha)."
            )
            return None
        return pergunta("Os pontos podem gerar um polígono?", ["Sim", "Não"], "geom_pontos_formam", ajuda)

    if n_pontos and tem_poligono:
        with st.container(border=True):
            st.markdown("**:material/rule: Validação das geometrias · pontos e polígono**")
            # Com polígono, a sugestão divide os pontos pelos saltos (as áreas do texto são do polígono).
            sugerido = do_banco(db.poligono_dos_pontos, processo_id, datuns["extracao"])
            formam = pontos_formam_poligono(
                sugerido, "Confira no texto se os pontos delimitam uma área além do polígono extraído."
            )
            if formam == "Sim" and sugerido:
                montagem = montar_poligono(sugerido, passo_a_passo=True)
            elif formam == "Não" or not sugerido or not sugerido["geom"]:
                montagem = coerencia_com_terreno()
    elif tem_poligono:
        with st.container(border=True):
            st.markdown("**:material/rule: Validação das geometrias · só polígono**")
            correto = pergunta(
                "O polígono está correto de acordo com o terreno?", ["Sim", "Não"], "geom_poligono_correto",
                "Veja na imagem de satélite se o contorno acompanha o que aparece no terreno.",
            )
            if correto == "Não":
                problema = pergunta(
                    "Os vértices do polígono são pontos?",
                    ["Sim", "Não, corrigir o polígono"], "geom_poligono_sao_pontos",
                    "Às vezes o texto lista pontos soltos (locais de infração, coletas…) e a extração "
                    "os liga num polígono. Se for o caso, indique que todos os vértices são pontos; "
                    "senão, corrija o polígono no rascunho.",
                )
                if problema == "Sim":
                    vertices = montagem_mod.tabela_do_poligono(geoms["poligonos"])
                    rascunho_pontos = list(zip(vertices["latitude"], vertices["longitude"]))
                    st.caption(f"Os {len(vertices)} vértices do polígono extraído ficarão como tipo ponto.")
                elif problema == "Não, corrigir o polígono":
                    montagem = corrigir_poligono_extraido()
    elif n_pontos > 1:
        with st.container(border=True):
            st.markdown("**:material/rule: Validação das geometrias · pontos**")
            sugerido = do_banco(db.poligono_dos_pontos, processo_id, datuns["extracao"])
            formam = pontos_formam_poligono(
                sugerido, "Confira no texto se os pontos delimitam uma área (vértices, poligonal…)."
            )
            if formam == "Sim" and sugerido:
                montagem = montar_poligono(sugerido, passo_a_passo=False)
            elif formam == "Não":
                st.caption("Ficam só os pontos, como estão no banco.")
    elif n_pontos:
        st.info("Auto com um único ponto: a avaliação é feita em outro fluxo.", icon=":material/alt_route:")

    dados, contagem = dados_mapa(
        geoms["pontos"],
        geoms["poligonos"],
        geoms["cerberus"],
        altura=ALTURA_PAINEL - 60,
        datum_extracao=datuns["extracao"],
        datum_cerberus=datuns["cerberus"],
        rascunho=montagem_mod.vertices_do_rascunho(montagem["vertices"]) if montagem else None,
        rascunho_editavel=montagem is not None,
        rascunho_pontos=rascunho_pontos,
        vista=f"{processo_id}|{datuns['extracao']}|{datuns['cerberus']}",
    )
    legenda = [
        f":blue[● Pontos extraídos: {contagem['pontos_extraidos']}]",
        f":orange[■ Polígonos extraídos: {contagem['poligonos_extraidos']}]",
        f"◌ Coordenadas do Cerberus (tracejado): {contagem['pontos_cerberus']}",
    ]
    if contagem["poligonos_montados"]:
        legenda.append(f":violet[▭ Rascunho dos polígonos: {contagem['poligonos_montados']}]")
    if contagem["pontos_rascunho"]:
        legenda.append(f":violet[○ Rascunho dos pontos: {contagem['pontos_rascunho']}]")
    if contagem["maior_distancia_m"] is not None:
        legenda.append(f":red[┈ Maior distância: {numero_br(contagem['maior_distancia_m'], 0)} m]")

    with lugar_legenda:
        st.caption(" · ".join(legenda))
        if montagem and montagem["geom"]:
            area_texto = extraido["auto"].get("area_hectare") if extraido else None
            st.caption(
                f"**Área do rascunho:** {numero_br(montagem['area_ha'], 4)} ha"
                + (f" · área no texto: {formatar(area_texto)} ha" if area_texto not in (None, "") else "")
            )
            for g in montagem["grupos"]:
                area = f": {numero_br(g['area_ha'], 4)} ha" if g["area_ha"] is not None else " (não fecha)"
                st.caption(f"Polígono {g['grupo']} do rascunho · {g['n_vertices']} vértices{area}")

    with lugar_mapa:
        if not any((contagem["pontos_extraidos"], contagem["poligonos_extraidos"], contagem["pontos_cerberus"])):
            st.info("Nenhuma geometria para este processo.", icon=":material/location_off:")
        exibir_mapa(dados, key="mapa", on_edicao=editar_rascunho_no_mapa)
