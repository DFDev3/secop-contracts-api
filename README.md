# SECOP Contracts API

[![CI](https://github.com/DFDev3/secop-contracts-api/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/DFDev3/secop-contracts-api/actions/workflows/ci.yml?query=branch%3Amain)

A public REST API to search, filter and summarize Colombian public contracts, built on open data
from [datos.gov.co](https://www.datos.gov.co) (SECOP II).

**Try it:** <https://secop-contracts-api.onrender.com/docs>. It runs on free plans that sleep when
nobody uses them, so **the first visit can take up to a minute**. The documentation is open; the data
needs an API key. A demo page that needs none is planned.

> **Data scope.** This API serves a **sample**, not national data: every SECOP II contract signed
> in 2024–2025 by public entities located in **Norte de Santander** (about 50,000 contracts).
> Totals and summaries are true for that slice only. They are **not** Colombian national totals.

**Status:** 🚧 in development. Milestone 1 (data and foundations) is done: the sample loads into
PostgreSQL with one command and passes its data checks. Milestone 2 (the core API) is done too:
`GET /contracts/{id}` returns a contract, `GET /contracts` lists, filters and pages through them,
and three summaries add up spending by entity, by month and by contract type. Every endpoint's
query has been checked with `EXPLAIN`, every error has the same shape (RFC 9457), and every request
is logged as JSON. Milestone 3 added automated tests, CI, API
keys and a Docker image of the API. Milestone 4 put it online, on Render and Neon; deploying each new
version automatically comes next.
The [plan](docs/plan.md) has the details.

## What it does

- `GET /contracts`: list contracts, filtered by entity, contract type, date range and amount, with
  cursor pagination
- `GET /contracts/{id}`: one contract
- `GET /summaries/by-entity`, `GET /summaries/by-month` and `GET /summaries/by-type`: count, total
  and median value, with a `scope` object saying exactly which slice of the data the numbers cover
- API keys, each with a limit of 60 requests a minute
- Input validation, clear error responses, and generated API docs

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and Docker Desktop.

```
uv sync                                  # install Python and the dependencies
cp .env.example .env                     # local settings (PowerShell: Copy-Item)
docker compose up -d                     # start PostgreSQL
uv run alembic upgrade head              # create the tables
uv run python -m scripts.import_secop    # download and load the sample (about a minute)
uv run python -m scripts.check_data      # check the loaded data
uv run python -m scripts.api_keys create "Me"   # make an API key; it's shown only once
uv run uvicorn app.main:app --reload     # start the API
```

Then open <http://127.0.0.1:8000/docs> for the interactive documentation, and give it your key with
the *Authorize* button. Outside the docs, the key goes in the `X-API-Key` header:

```
curl -H "X-API-Key: <your key>" "http://127.0.0.1:8000/contracts?limit=5"
```

(In PowerShell, write `curl.exe`.)

`uv run python -m scripts.api_keys list` shows the keys that exist, and `revoke <number>` makes one
stop working.

To see how PostgreSQL runs each endpoint's query (which index, and how many rows it reads for
each row it returns):

```
uv run python -m scripts.explain_queries
```

To run the API as its Docker image instead, the way it will run in the cloud, on
<http://127.0.0.1:8080/docs>:

```
docker compose up -d --build api
```

## Run the tests

```
uv run pytest
```

The tests use their own database, `secop_test`, in the same PostgreSQL container, created again on
every run. They never touch the loaded sample. Without Docker, only the tests that need no database
pass. To see which lines no test runs:

```
uv run pytest --cov
```

GitHub runs the same tests on every push, together with the linter and the data checks, which it
runs on a [tiny made-up sample](tests/sample/README.md). It also builds the Docker image, starts it
and sends it real requests.

## Stack

Python 3.13 · FastAPI · SQLAlchemy · Alembic · PostgreSQL · Docker · GitHub Actions · Render · Neon

## Documentation

- [Design note](docs/design-note.md): every design decision, the alternatives, and the trade-offs
- [Plan](docs/plan.md): what is built, what comes next, and what is deferred
- [Deployment record](docs/deployment.md): every setting chosen by hand to put it online
- [Cleaning rules](docs/cleaning/README.md): how raw SECOP values become clean ones, by example

## Data source and license

Contract data: **SECOP II – Contratos Electrónicos** (dataset `jbjy-vk9h`), published by the
*Agencia Nacional de Contratación Pública – Colombia Compra Eficiente* under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Personal data that the API doesn't
need (bank details, individuals' ID numbers) is deliberately left out.

The code in this repository is licensed under the [MIT License](LICENSE).
