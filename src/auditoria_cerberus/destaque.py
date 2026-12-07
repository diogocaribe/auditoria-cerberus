"""Destaca, no texto original do auto, os trechos que correspondem ao que foi extraído.

A busca é tolerante à formatação: compara apenas a sequência de "palavras"
(letras e dígitos), ignorando pontuação, espaços, sinais e símbolos entre elas.
Assim ``-10,28249°`` casa com ``10,28249° S`` e ``SAD 69`` casa com ``SAD69``.
Datas, horas e números ganham variantes de escrita comuns nos autos.
"""

import html
import re
from dataclasses import dataclass, field
from typing import Any

# Chaves da resposta que não são texto do auto (geometrias derivadas, metadados).
CHAVES_IGNORADAS = {"pontos", "poligonos", "tipo", "area", "reincidente"}

MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]

# Fundos translúcidos: funcionam em tema claro e escuro (o texto mantém a cor do tema).
PALETA = [
    "rgba(59,130,246,.30)",  # azul
    "rgba(234,88,12,.30)",  # laranja
    "rgba(22,163,74,.30)",  # verde
    "rgba(168,85,247,.30)",  # violeta
    "rgba(234,179,8,.40)",  # amarelo
    "rgba(236,72,153,.30)",  # rosa
    "rgba(20,184,166,.30)",  # turquesa
    "rgba(100,116,139,.35)",  # cinza
]

_TOKEN = re.compile(r"[^\W_]+")
_SEP = r"[\W_]*"
_DATA_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_HORA = re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2})?$")


@dataclass
class Resultado:
    html: str
    cores: dict[str, str] = field(default_factory=dict)  # grupo do campo -> cor
    encontrados: dict[str, int] = field(default_factory=dict)  # campo -> trechos destacados
    nao_encontrados: list[str] = field(default_factory=list)


def _folhas(valor: Any, caminho: str = "") -> list[tuple[str, Any]]:
    """Valores escalares da resposta, com o caminho do campo (``coordenada[2].latitude``)."""
    if isinstance(valor, dict):
        return [
            item
            for chave, v in valor.items()
            if chave not in CHAVES_IGNORADAS
            for item in _folhas(v, f"{caminho}.{chave}" if caminho else chave)
        ]
    if isinstance(valor, list):
        return [item for i, v in enumerate(valor) for item in _folhas(v, f"{caminho}[{i}]")]
    if valor is None or isinstance(valor, bool) or valor == "":
        return []
    return [(caminho, valor)]


def _por_tokens(texto: str) -> str | None:
    tokens = _TOKEN.findall(texto)
    if not tokens or sum(len(t) for t in tokens) < 3:
        return None  # curto demais: casaria em qualquer lugar
    # Valores longos podem ter sido cortados no meio de uma palavra (alerta campo_no_limite):
    # nesse caso a última palavra pode ser só o começo da palavra no texto.
    fim = "" if len(texto) > 40 else r"(?![^\W_])"
    return r"(?<![^\W_])" + _SEP.join(re.escape(t) for t in tokens) + fim


def _numero(valor: float | int) -> list[str]:
    inteiro = int(valor)
    variantes = [str(inteiro) if valor == inteiro else str(valor)]
    if valor != inteiro or inteiro >= 1000:
        # 5000.0 -> "5.000,00" / 10.91 -> "10,91"
        br = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        variantes += [br, br.removesuffix(",00")]
    return variantes


def _padroes(valor: Any) -> list[str]:
    """Expressões regulares que localizam o valor no texto."""
    if isinstance(valor, (int, float)):
        candidatos = _numero(valor)
    else:
        s = str(valor).strip()
        if m := _DATA_ISO.match(s):
            ano, mes, dia = int(m[1]), int(m[2]), int(m[3])
            if not (1 <= mes <= 12 and 1 <= dia <= 31):
                return []  # data inválida (ex.: "2024-13-05"): não há como localizá-la no texto
            return [
                rf"(?<!\d)0?{dia}\s*[/.-]\s*0?{mes}\s*[/.-]\s*(?:{ano}|{ano % 100:02d})(?!\d)",
                rf"(?<!\d)0?{dia}(?!\d)\D{{0,60}}?\b{MESES[mes - 1]}\b\D{{0,15}}?{ano}",
            ]
        if m := _HORA.match(s):
            hora, minuto = int(m[1]), m[2]
            return [rf"(?<!\d)0?{hora}\s*(?:h|:)\s*:?\s*{minuto}(?:\s*min)?(?!\d)"]
        candidatos = [s]
    return [p for c in candidatos if (p := _por_tokens(c))]


def destacar(texto: str, resposta: dict[str, Any] | None) -> Resultado:
    """HTML do texto com ``<mark>`` nos trechos extraídos, e o resumo por campo."""
    trechos: list[tuple[int, int, str]] = []  # início, fim, campo
    buscados: set[str] = set()
    for caminho, valor in _folhas(resposta or {}):
        campo = re.sub(r"\[\d+\]", "", caminho)  # agrupa itens de listas
        padroes = _padroes(valor)
        if not padroes:
            continue  # valor curto demais para localizar com segurança (ex.: "30")
        buscados.add(campo)
        for padrao in padroes:
            achados = [(m.start(), m.end(), campo) for m in re.finditer(padrao, texto, re.IGNORECASE)]
            if achados:
                trechos += achados
                break

    # Trechos podem se aninhar (a área "10,91" dentro da conduta), mas não se cruzar:
    # um trecho que cruza a borda de outro já aceito é descartado.
    trechos.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    escolhidos: list[tuple[int, int, str]] = []
    abertos: list[tuple[int, int, str]] = []
    for trecho in trechos:
        inicio, fim, _ = trecho
        while abertos and abertos[-1][1] <= inicio:
            abertos.pop()
        if abertos and fim > abertos[-1][1]:
            continue
        escolhidos.append(trecho)
        abertos.append(trecho)

    resultado = Resultado(html="")
    for _, _, campo in escolhidos:
        resultado.encontrados[campo] = resultado.encontrados.get(campo, 0) + 1
        resultado.cores.setdefault(grupo(campo), PALETA[len(resultado.cores) % len(PALETA)])
    resultado.nao_encontrados = sorted(buscados - resultado.encontrados.keys())

    partes: list[str] = []
    cursor = 0
    pilha: list[int] = []  # fins dos <mark> abertos

    def fechar_ate(posicao: int) -> None:
        nonlocal cursor
        while pilha and pilha[-1] <= posicao:
            fim_aberto = pilha.pop()
            partes.append(html.escape(texto[cursor:fim_aberto]) + "</mark>")
            cursor = fim_aberto

    for inicio, fim, campo in escolhidos:
        fechar_ate(inicio)
        partes.append(html.escape(texto[cursor:inicio]))
        partes.append(
            f'<mark title="{html.escape(campo)}" style="background:{resultado.cores[grupo(campo)]};'
            'color:inherit;border-radius:3px;padding:0 2px">'
        )
        cursor = inicio
        pilha.append(fim)
    fechar_ate(len(texto))
    partes.append(html.escape(texto[cursor:]))
    resultado.html = '<div style="white-space:pre-wrap;line-height:1.6">' + "".join(partes) + "</div>"
    return resultado


def grupo(campo: str) -> str:
    """Grupo de cor de um campo: ``local_infracao.municipio`` -> ``local_infracao``."""
    return campo.split(".", 1)[0]


def situacao(resultado: Resultado, prefixo: str) -> tuple[str | None, str]:
    """Cor e situação no texto dos campos ``prefixo`` e ``prefixo.*``.

    A situação é "localizado", "não localizado" ou "" (campo vazio ou não buscado).
    """

    def casa(campo: str) -> bool:
        return campo == prefixo or campo.startswith(prefixo + ".")

    if any(casa(c) for c in resultado.encontrados):
        return resultado.cores.get(grupo(prefixo)), "localizado"
    if any(casa(c) for c in resultado.nao_encontrados):
        return None, "não localizado"
    return None, ""
