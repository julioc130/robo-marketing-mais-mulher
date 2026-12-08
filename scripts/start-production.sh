#!/bin/sh
set -eu
if [ -n "${EVOLUTION_PROVISION_DB_PASSWORD:-}" ]; then
    python scripts/provision-evolution-db.py || true
    unset EVOLUTION_PROVISION_DB_PASSWORD
fi
if [ "${DJANGO_BOOTSTRAP_DATABASE:-0}" = "1" ]; then
    sh scripts/predeploy.sh
    if [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
        python manage.py bootstrap_admin
    fi
fi
exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-10000}" --workers 2 --threads 2 --timeout 60 --graceful-timeout 30 --access-logfile - --error-logfile -
