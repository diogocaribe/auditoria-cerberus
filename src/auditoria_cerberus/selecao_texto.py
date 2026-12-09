"""Texto do auto em que quem confere seleciona, com o mouse, o trecho de um campo.

Componente Streamlit v2: o navegador mostra o texto (sempre como texto, nunca como
HTML) e, a cada seleção feita dentro dele, dispara o gatilho ``selecao`` com o
início, o fim e o trecho selecionado. O Python confere o trecho contra o próprio
texto (``trecho_selecionado``), então só volta o que de fato está no auto.
"""

from collections.abc import Callable
from typing import Any

import streamlit as st

_COMPONENTE = st.components.v2.component(
    "selecao_texto_auditoria_cerberus",
    html='<div class="selecao-texto-auto" role="document" aria-label="Texto do auto de infração"></div>',
    css="""
.selecao-texto-auto {
  white-space: pre-wrap;
  line-height: 1.6;
  overflow-y: auto;
  padding: 0.75rem 1rem;
  border: 1px solid var(--st-border-color);
  border-radius: var(--st-base-radius);
  color: var(--st-text-color);
  font-family: var(--st-font);
  cursor: text;
}

.selecao-texto-auto::selection {
  background: var(--st-primary-color);
  color: #ffffff;
}
""",
    js="""
export default function ({ data, parentElement, setTriggerValue }) {
  const caixa = parentElement.querySelector(".selecao-texto-auto");
  if (!caixa) return;
  const texto = data?.texto ?? "";
  // Só reescreve quando o texto muda: assim a seleção feita continua visível.
  if (caixa.textContent !== texto) caixa.textContent = texto;
  caixa.style.maxHeight = `${data?.altura ?? 360}px`;

  const enviar = () => {
    const selecao = window.getSelection();
    if (!selecao || selecao.rangeCount === 0 || selecao.isCollapsed) return;
    const faixa = selecao.getRangeAt(0);
    if (!caixa.contains(faixa.startContainer) || !caixa.contains(faixa.endContainer)) return;
    const antes = document.createRange();
    antes.selectNodeContents(caixa);
    antes.setEnd(faixa.startContainer, faixa.startOffset);
    const inicio = antes.toString().length;
    const trecho = faixa.toString();
    setTriggerValue("selecao", { inicio, fim: inicio + trecho.length, trecho });
  };
  caixa.onmouseup = enviar;
  caixa.onkeyup = enviar;
}
""",
    # Sem shadow DOM: window.getSelection() não enxerga seleções dentro dele.
    isolate_styles=False,
)


def trecho_selecionado(texto: str, selecao: dict[str, Any] | None) -> dict[str, Any] | None:
    """Trecho do ``texto`` indicado pela seleção do navegador, ou ``None``.

    O navegador conta posições em unidades UTF-16 e o Python em caracteres: quando
    as posições não batem com o trecho (texto com emoji, por exemplo), o trecho é
    procurado no texto. Seleção só de espaços, ou que não está no texto, é ignorada.
    Devolve ``valor`` (o trecho sem espaços nas pontas), ``inicio`` e ``fim``.
    """
    if not selecao:
        return None
    trecho = str(selecao.get("trecho") or "")
    if not trecho.strip():
        return None
    inicio = selecao.get("inicio")
    if not isinstance(inicio, int) or texto[inicio : inicio + len(trecho)] != trecho:
        inicio = texto.find(trecho)
        if inicio < 0:
            return None
    # Sem os espaços das pontas, que a seleção com o mouse costuma pegar.
    inicio += len(trecho) - len(trecho.lstrip())
    valor = trecho.strip()
    return {"valor": valor, "inicio": inicio, "fim": inicio + len(valor)}


def selecionar_trecho(
    texto: str,
    *,
    key: str,
    altura: int = 360,
    on_selecao: Callable[[], None] | None = None,
) -> Any:
    """Mostra o ``texto``; cada seleção chama ``on_selecao`` antes da nova execução.

    A seleção do navegador está em ``st.session_state[key].selecao`` (passe-a por
    ``trecho_selecionado``).
    """
    return _COMPONENTE(
        key=key,
        data={"texto": texto, "altura": altura},
        on_selecao_change=on_selecao or (lambda: None),
    )
