#!/bin/sh
# Starts the API inside its Docker image. Not for local development (see app/main.py).

# The code's default is the local database, which isn't in here. Better not to start, and say why,
# than to start and answer 503 to every request.
: "${DATABASE_URL:?is not set. The API needs the address of its database.}"

# exec: the server replaces this shell, so it's the one that receives the order to stop.
# --port: the host (Render) says which port in PORT.
# --timeout-graceful-shutdown: when told to stop, finish the open requests, for up to 8 seconds.
#   Hosts end the process by force some seconds later (Cloud Run after 10).
# --forwarded-allow-ips: the host receives the HTTPS request and passes it on as HTTP, with a
#   header saying it was HTTPS. Believe it, or our redirects would send clients, and their keys,
#   to an unencrypted address. "*" because every request comes through the host.
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8080}" \
    --timeout-graceful-shutdown 8 \
    --forwarded-allow-ips "*"
