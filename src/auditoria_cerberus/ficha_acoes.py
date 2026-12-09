"""Ficha de campos com as ações de cada linha (corrigir e apagar) dentro da célula.

Componente Streamlit v2: uma tabela HTML em que cada linha cresce até caber o texto
inteiro (o ``st.dataframe`` corta o que passa da altura da linha) e que não rola na
horizontal. Os textos entram sempre como texto, nunca como HTML. O clique num botão
dispara o gatilho ``acao`` com o campo e a ação (``"corrigir"`` ou ``"apagar"``).
"""

from collections.abc import Callable
from typing import Any

import streamlit as st

# Ícones Material Symbols (edit e delete), em SVG para não depender da fonte de ícones.
_ICONE_CORRIGIR = (
    "M200-200h57l391-391-57-57-391 391v57Zm-80 80v-170l528-527q12-11 26.5-17t30.5-6q16 0 31 6"
    "t26 18l55 56q12 11 17.5 26t5.5 30q0 16-5.5 30.5T817-647L290-120H120Zm640-584-56-56 56 56Z"
    "m-141 85-28-29 57 57-29-28Z"
)
_ICONE_APAGAR = (
    "M280-120q-33 0-56.5-23.5T200-200v-520h-40v-80h200v-40h240v40h200v80h-40v520q0 33-23.5 "
    "56.5T680-120H280Zm400-600H280v520h400v-520ZM360-280h80v-360h-80v360Zm160 0h80v-360h-80v360Z"
    "M280-720v520-520Z"
)

_COMPONENTE = st.components.v2.component(
    "ficha_acoes_auditoria_cerberus",
    html='<table class="ficha"><thead></thead><tbody></tbody></table>',
    css="""
.ficha {
  width: 100%;
  border-collapse: collapse;
  table-layout: auto;
  font-family: var(--st-font);
  font-size: 0.875rem;
  line-height: 1.5;
  color: var(--st-text-color);
}

.ficha th,
.ficha td {
  padding: 0.35rem 0.5rem;
  border-bottom: 1px solid var(--st-border-color-light, var(--st-border-color));
  font-weight: 400;
  text-align: left;
  vertical-align: top;
  overflow-wrap: anywhere;
}

.ficha th {
  color: color-mix(in srgb, var(--st-text-color) 60%, transparent);
}

.ficha .campo {
  width: 38%;
  color: color-mix(in srgb, var(--st-text-color) 70%, transparent);
}

.ficha .origem {
  width: 1%;
  white-space: nowrap;
  overflow-wrap: normal;
}

.ficha .acao {
  width: 1%;
  padding: 0.1rem 0;
  vertical-align: middle;
}

.ficha button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.75rem;
  height: 1.75rem;
  padding: 0;
  border: none;
  border-radius: var(--st-base-radius);
  background: transparent;
  color: var(--st-text-color);
  cursor: pointer;
}

.ficha button:hover {
  color: var(--st-primary-color);
}

.ficha button:focus-visible {
  outline: 2px solid var(--st-primary-color);
  outline-offset: -2px;
}

.ficha svg {
  width: 1.1rem;
  height: 1.1rem;
  fill: currentColor;
}
""",
    js=f"""
const ICONES = {{ corrigir: "{_ICONE_CORRIGIR}", apagar: "{_ICONE_APAGAR}" }};
const SVG = "http://www.w3.org/2000/svg";

function celula(linha, classe, texto) {{
  const td = document.createElement("td");
  td.className = classe;
  td.textContent = texto ?? "";
  linha.appendChild(td);
  return td;
}}

export default function ({{ data, parentElement, setTriggerValue }}) {{
  const tabela = parentElement.querySelector(".ficha");
  if (!tabela) return;
  tabela.setAttribute("aria-label", data?.alt ?? "");

  const cabecalho = document.createElement("tr");
  for (const [texto, classe] of [["Campo", "campo"], ["Valor", "valor"], ["Origem", "origem"]]) {{
    const th = document.createElement("th");
    th.className = classe;
    th.scope = "col";
    th.textContent = texto;
    cabecalho.appendChild(th);
  }}
  const thAcoes = document.createElement("th");
  thAcoes.colSpan = 2;
  thAcoes.className = "acao";
  const rotuloAcoes = document.createElement("span");
  rotuloAcoes.textContent = "Ações";
  rotuloAcoes.style.cssText = "position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)";
  thAcoes.appendChild(rotuloAcoes);
  cabecalho.appendChild(thAcoes);
  tabela.tHead.replaceChildren(cabecalho);

  const linhas = (data?.linhas ?? []).map((item) => {{
    const tr = document.createElement("tr");
    // A cor do destaque passa pela validação do navegador: valor inválido é ignorado.
    if (item.cor) tr.style.backgroundColor = item.cor;
    const th = document.createElement("th");
    th.scope = "row";
    th.className = "campo";
    th.textContent = item.rotulo ?? "";
    tr.appendChild(th);
    celula(tr, "valor", item.valor);
    celula(tr, "origem", item.origem);
    for (const [acao, titulo, ativa] of [
      ["corrigir", "Corrigir: coletar o valor do texto do auto", true],
      ["apagar", "Apagar: remover o valor extraído", item.apagavel],
    ]) {{
      const td = celula(tr, "acao", "");
      if (!ativa) continue;
      const botao = document.createElement("button");
      botao.type = "button";
      botao.title = titulo;
      botao.setAttribute("aria-label", `${{titulo.split(":")[0]}} ${{item.rotulo ?? ""}}`);
      const svg = document.createElementNS(SVG, "svg");
      svg.setAttribute("viewBox", "0 -960 960 960");
      svg.setAttribute("aria-hidden", "true");
      const path = document.createElementNS(SVG, "path");
      path.setAttribute("d", ICONES[acao]);
      svg.appendChild(path);
      botao.appendChild(svg);
      botao.onclick = () => setTriggerValue("acao", {{ campo: item.campo, acao }});
      td.appendChild(botao);
    }}
    return tr;
  }});
  tabela.tBodies[0].replaceChildren(...linhas);
}}
""",
)


def ficha_com_acoes(
    linhas: list[dict[str, Any]],
    *,
    alt: str,
    key: str,
    on_acao: Callable[[], None],
) -> Any:
    """Mostra as ``linhas`` (``campo``, ``rotulo``, ``valor``, ``origem``, ``cor``, ``apagavel``).

    O clique num botão chama ``on_acao`` antes da nova execução; o clique está em
    ``st.session_state[key].acao`` (``{"campo": ..., "acao": "corrigir" | "apagar"}``).
    """
    return _COMPONENTE(key=key, data={"linhas": linhas, "alt": alt}, on_acao_change=on_acao)
