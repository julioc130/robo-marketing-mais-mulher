FROM python:3.12-slim-bookworm AS builder
RUN apt-get update && apt-get install -y --no-install-recommends build-essential default-libmysqlclient-dev pkg-config && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY requirements-core.txt requirements-mysql.txt requirements-production.txt ./
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir --require-hashes -r requirements-production.txt

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libmariadb3 libpq5 ca-certificates && rm -rf /var/lib/apt/lists/* && useradd --create-home --uid 10001 app
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=10000
WORKDIR /app
RUN chown app:app /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app . .
USER app
# Valores sintéticos só para collectstatic; não são credenciais de execução.
RUN DJANGO_PRODUCTION=1 DJANGO_DEBUG=0 DJANGO_SECRET_KEY=synthetic-collectstatic-build-key-never-use-at-runtime-000000 MYSQL_PASSWORD=unused-build-only python manage.py collectstatic --noinput
CMD ["sh", "scripts/start-production.sh"]
