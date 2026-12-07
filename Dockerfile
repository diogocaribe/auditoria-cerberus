FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    POETRY_VERSION=2.5.1 \
    POETRY_VIRTUALENVS_CREATE=false \
    POETRY_NO_INTERACTION=1

RUN pip install "poetry==${POETRY_VERSION}"

WORKDIR /app

# Dependências primeiro, para aproveitar o cache de camadas
COPY pyproject.toml poetry.lock* README.md ./
RUN poetry install --no-root --with dev

# Código do projeto
COPY src ./src
COPY tests ./tests
COPY .streamlit ./.streamlit
RUN poetry install --only-root

EXPOSE 8501

HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')" || exit 1

CMD ["streamlit", "run", "src/auditoria_cerberus/app.py"]
