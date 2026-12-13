#!/bin/sh
# Container entrypoint.
#
# The two setup steps are independent and can run in either order:
#   manage.py migrate               -> Django's own tables (auth, admin, sessions)
#   manage.py apply_domain_schema  -> the domain tables, from db/schema.sql
set -e

case "${1:-web}" in
  web)
    echo "==> Applying Django migrations"
    python manage.py migrate --noinput

    echo "==> Applying the domain schema"
    python manage.py apply_domain_schema

    echo "==> Collecting static files"
    python manage.py collectstatic --noinput

    echo "==> Starting gunicorn"
    exec gunicorn mlets.web.config.wsgi:application \
      --worker-class gthread \
      --threads "${WEB_THREADS:-4}" \
      --workers "${WEB_WORKERS:-2}" \
      --bind 0.0.0.0:8000 \
      --access-logfile - \
      --timeout 60
    ;;
  manage)
    # Run a management command against the application, e.g.
    #   docker compose run --rm web manage run_charges --current-period --policy "Demurrage 1%"
    shift
    exec python manage.py "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
