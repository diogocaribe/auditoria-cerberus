# Auditoria Cerberus

Tela Streamlit para conferir, processo a processo, a extração dos autos de infração do Cerberus.
Ela só lê o banco: nada é gravado.

## Estrutura

```text
src/auditoria_cerberus/
├── app.py        # tela Streamlit: filtros, lista de processos e detalhes do auto
├── infra/        # acesso ao banco
│   ├── conexao.py  # ConexaoCerberus: conexão com o Postgres, somente leitura
│   └── db.py       # consultas ao banco (silver.* e auto_infracao.*), com cache
├── destaque.py   # destaca no texto do auto os trechos que foram extraídos
├── selecao_texto.py # texto do auto em que se seleciona o trecho que corrige um campo
├── ficha_acoes.py  # ficha dos campos extraídos com corrigir e apagar na célula
├── montagem.py   # rascunho editável dos polígonos montados com os pontos
├── mapa.py       # mapa Leaflet (componente Streamlit v2) com os pontos e polígonos do auto
├── mapa.js       # frontend do mapa: Leaflet, vértices do rascunho arrastáveis
└── mapa.css
tests/
├── test_conexao.py   # ConexaoCerberus, sem banco (psycopg.connect simulado)
├── test_db.py        # db usa a ConexaoCerberus, sem banco
├── test_destaque.py  # destaque do texto
├── test_selecao_texto.py  # trecho selecionado no texto do auto
└── test_smoke.py     # o app abre sem erro
```

## Desenvolvimento

```bash
docker compose up -d --build     # sobe o app em http://localhost:8502
docker compose logs -f app       # acompanha os logs
docker compose exec app pytest   # roda os testes
docker compose down              # derruba o ambiente
```

- O código em `src/` e `tests/` é montado no container: salvar um arquivo recarrega o app.
- Porta do host: defina `APP_PORT` no `.env` (padrão 8502).
- Nova dependência: `poetry add <pacote>` e depois `docker compose up -d --build`.

## Banco de dados

O app usa o Postgres/PostGIS `cerberus` do container `postgres`, na rede Docker externa `inema`.
Copie `.env.example` para `.env` e preencha as credenciais `PG_*`. No compose, `PG_HOST` vira `postgres`;
fora do Docker, use `localhost`.

A conexão fica em `infra/conexao.py`. Para fazer uma consulta fora das funções de `infra/db.py`, use a classe com `with`:

```python
from auditoria_cerberus.infra.conexao import ConexaoCerberus

with ConexaoCerberus() as banco:
    linhas = banco.consultar("select sigla, nome from dominio.tipo_ato where sigla = %(s)s", {"s": "AIMU"})
```

Cada linha volta como um dicionário. Ao sair do `with`, a transação é confirmada, ou desfeita se houve erro,
e a conexão é fechada. A sessão é somente leitura, e o tempo limite de conexão é de 5 segundos
(`ConexaoCerberus(timeout=...)` muda esse valor).
