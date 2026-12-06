#!/bin/sh
set -eu
# Execute somente após backup e autorização para aplicar as migrações.
python manage.py migrate --noinput
python manage.py createcachetable
python manage.py check --deploy
