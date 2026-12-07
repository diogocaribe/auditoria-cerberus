from auditoria_cerberus.destaque import destacar

TEXTO = (
    "Aos 22 (vinte e dois) dias do mês de maio de 2023, o INEMA aplica a penalidade "
    "por efetuar supressão de 10,91 hectares, no dia 27/03/2023 às 16h:13min. "
    "Coordenadas: 10,28249° S e 037,92644° W, Datum SAD69. <script>x</script>"
)


def test_formatos_diferentes_sao_localizados():
    r = destacar(
        TEXTO,
        {
            "dt_lavratura": "2023-05-22",
            "dt_constatacao": "2023-03-27",
            "hr_constatacao": "16:13:00",
            "sistema_referencia_espacial": "SAD 69",
            "coordenada": [{"latitude": "-10,28249°", "longitude": "-037,92644°", "tipo": "ponto"}],
        },
    )
    assert r.nao_encontrados == []
    assert set(r.encontrados) == {
        "dt_lavratura", "dt_constatacao", "hr_constatacao",
        "sistema_referencia_espacial", "coordenada.latitude", "coordenada.longitude",
    }


def test_trecho_aninhado_e_valor_divergente():
    r = destacar(
        TEXTO,
        {"conduta": "efetuar supressão de 10,91 hectares", "area_hectare": 10.91, "dt_constatacao": "2020-03-27"},
    )
    assert r.encontrados == {"conduta": 1, "area_hectare": 1}
    assert r.nao_encontrados == ["dt_constatacao"]
    assert r.html.count("<mark") == r.html.count("</mark>") == 2


def test_html_do_texto_e_escapado():
    r = destacar(TEXTO, {"orgao_autuante": "INEMA"})
    assert "<script>" not in r.html
    assert "&lt;script&gt;" in r.html


def test_valor_curto_nao_e_buscado():
    r = destacar("prazo de 30 dias", {"exigencia": [{"prazo_dias": 30}]})
    assert r.encontrados == {} and r.nao_encontrados == []


def test_situacao_por_campo_e_grupo():
    from auditoria_cerberus.destaque import situacao

    r = destacar(
        TEXTO,
        {"local_infracao": {"municipio": "INEMA", "localidade": "Fazenda Nada"}, "dt_constatacao": "2020-03-27"},
    )
    cor, estado = situacao(r, "local_infracao")
    assert estado == "localizado" and cor == r.cores["local_infracao"]
    assert situacao(r, "local_infracao.localidade") == (None, "não localizado")
    assert situacao(r, "dt_constatacao") == (None, "não localizado")
    assert situacao(r, "gravidade") == (None, "")
