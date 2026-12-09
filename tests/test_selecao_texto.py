from auditoria_cerberus.selecao_texto import trecho_selecionado

TEXTO = "Autuado: Fulano de Tal. Local: Fazenda Exemplo, Município de Exemplo."


def test_trecho_nas_posicoes_da_selecao():
    inicio = TEXTO.index("Fazenda")
    selecao = {"inicio": inicio, "fim": inicio + 15, "trecho": "Fazenda Exemplo"}
    assert trecho_selecionado(TEXTO, selecao) == {"valor": "Fazenda Exemplo", "inicio": inicio, "fim": inicio + 15}


def test_tira_os_espacos_das_pontas():
    inicio = TEXTO.index(" Fulano")
    selecao = {"inicio": inicio, "fim": inicio + 14, "trecho": " Fulano de Tal"}
    resultado = trecho_selecionado(TEXTO, selecao)
    assert resultado["valor"] == "Fulano de Tal"
    assert TEXTO[resultado["inicio"] : resultado["fim"]] == "Fulano de Tal"


def test_posicao_que_nao_bate_procura_o_trecho_no_texto():
    texto = "😀 " + TEXTO  # o navegador conta o emoji como 2 posições
    selecao = {"inicio": texto.index("Fazenda") + 1, "fim": 0, "trecho": "Fazenda"}
    resultado = trecho_selecionado(texto, selecao)
    assert texto[resultado["inicio"] : resultado["fim"]] == "Fazenda"


def test_ignora_selecao_vazia_ou_fora_do_texto():
    assert trecho_selecionado(TEXTO, None) is None
    assert trecho_selecionado(TEXTO, {"inicio": 0, "fim": 2, "trecho": "  "}) is None
    assert trecho_selecionado(TEXTO, {"inicio": 0, "fim": 5, "trecho": "outro"}) is None
