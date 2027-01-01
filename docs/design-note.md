# Design note: SECOP Contracts API

This note records every significant design decision: what we chose, what else we considered,
why the choice fits *this* project, and what we give up. It's written to be read top to bottom
by someone new to the project, including future me.

Every decision so far, D1 to D13, is made. D8 will grow with the deployment (milestone 4). What is
built, what comes next and what is deferred is tracked in the [plan](plan.md); this note keeps the
decisions and their trade-offs.

Last updated: Jan 1, 2027 (the API online, D7; publishing the image, D8). Milestone 3 added D5 (API keys), D6 (tests) and D8
(CI and the Docker image). Earlier, an outside review of D1–D4 and D7 (Nov 11, 2026) changed: an
explanation of what `uv` replaces (D1); the slice caveat and `scope` field, the exact row count, and
the size check (D3); an honest framing for cursor pagination and limits on its size (D4); and the
verified Neon storage limit and Aiven wording (D7).

---

## 0. The data source

### Which dataset

| Candidate (datos.gov.co id) | Rows (Nov 11, 2026) | Fields | Notes |
|---|---|---|---|
| **SECOP II – Contratos Electrónicos** (`jbjy-vk9h`) | 5,687,382 | 97 | Official, updated daily, one row per contract |
| SECOP Integrado (`rpmr-utcd`) | 22,987,823 | 22 | Merges SECOP I and II, but has far fewer fields |
| SECOP I – Procesos de Compra Pública (`f789-7hwg`) | – | – | The legacy system, organized by process rather than by contract |

**Choice: SECOP II – Contratos Electrónicos.** It's the current national system, has one row per
contract with a contract ID, and includes everything the endpoints need: entity, signing date, amount,
status, type and supplier. It's published by Colombia Compra Eficiente under **CC BY-SA 4.0**, so the
README must credit the source.

Access is through the Socrata SODA API:
`https://www.datos.gov.co/resource/jbjy-vk9h.json`, which supports SQL-like `$select`, `$where`,
`$order`, `$limit` and `$offset`. An optional free *app token* raises the rate limits.

### What the data looks like (profiled Nov 11, 2026)

These numbers come from the full dataset and a sample of 2,000 contracts signed in 2025.

- **IDs are almost unique.** There are 5,687,110 distinct `id_contrato` values across 5,687,382 rows,
  so 272 rows repeat an ID. The importer must handle repeats.
- **67,101 contracts have no signing date** (`fecha_de_firma`).
- **"No Definido" is used instead of empty values.** For example, `ciudad` is "No Definido" in 67%
  of the sample.
- **Inconsistent capitalization:** `estado_contrato` mixes "Cerrado" with "terminado" and "cedido".
- **Amounts:** in the sample, 4% are zero, the median is COP 29M, and the largest is COP 138 billion.
  Amounts can have decimals.
- **Inconsistent dates:** some contracts end before they start, and some start years before they were
  signed. We keep these rows but never assume dates are consistent.
- **Entities:** `codigo_entidad` identifies an entity uniquely. `nit_entidad` doesn't, because several
  entities can share one tax ID (NIT).
- **Free text:** `objeto_del_contrato` (what the contract is for) is capped at 500 characters.
  `urlproceso` arrives as an object `{url: ...}`, not a string.
- **Personal data:** the dataset includes individuals' ID numbers, bank account numbers, and the
  names and ID numbers of supervisors and other officials. See D2 for what we deliberately leave out.

**Contracts per signing year** (the sample design uses these counts):
2021: 560k · 2022: 708k · 2023: 835k · 2024: 882k · 2025: 1,017k · 2026 so far: 953k.

---

## D1. Web framework and project structure

**Choice: FastAPI, with SQLAlchemy 2.0 for database access and Alembic for migrations. Python 3.13
and the `uv` package manager. A small, layered package.**

| Option | Pros | Cons |
|---|---|---|
| **FastAPI** ✅ | Generates OpenAPI docs automatically (a "done when" item). Validates input from type hints with Pydantic. Popular in data and backend job ads | Less built in than Django, so we assemble the pieces ourselves |
| Flask | Very simple and well known | Validation and API docs need extra libraries, which means more glue code |
| Django + DRF | Everything included: ORM, admin, auth | Too much for 4 endpoints. More concepts to learn than the project needs |

**Why it fits:** two of our required features, input validation and generated documentation, come
free with FastAPI. Every endpoint declares its parameters with types, and FastAPI rejects bad input
before our code runs.

**Database access:** we use SQLAlchemy 2.0, with tables defined in Python and queries written with
`select()`. The alternative was raw SQL with `psycopg`. Raw SQL is more direct, but our list endpoint
has up to five optional filters, and building that SQL by gluing strings together is error-prone.
SQLAlchemy builds it safely and still lets us read the generated SQL. **Alembic** keeps the schema
under version control as migrations, the same way Git does for code.

**Sync, not async:** endpoints are plain functions, not `async`. Async only pays off under heavy
concurrent I/O, and it's a common source of beginner bugs. A host can also run more copies of the
API. We can revisit this in the scale note.

**Tooling:** `uv` **replaces `pip` and virtual environments** with one tool. It installs the Python
version, creates and manages the project's virtual environment (`.venv`), installs dependencies, and
writes a lockfile (`uv.lock`) with the exact version of every package, so CI and Docker install
exactly what runs on my machine. The alternative was `pip` + `venv` + `requirements.txt`. It's more
familiar, but it takes three separate tools, it's slower, and it has no real lockfile.
*Trade-off:* `uv` is newer, so some tutorials assume `pip`. Under the hood it still uses standard
`pyproject.toml` and standard packages, so switching back is easy.

**Structure:**

```
secop-contracts-api/
├── app/
│   ├── main.py          # builds the FastAPI app: routers, error handlers, logging
│   ├── config.py        # settings read from environment variables
│   ├── db.py            # database engine and per-request session
│   ├── models.py        # SQLAlchemy tables (the schema in Python)
│   ├── schemas.py       # Pydantic models: what requests and responses look like
│   ├── auth.py          # API keys: making, hashing and checking them (D5)
│   ├── limits.py        # requests per key and minute (D5)
│   ├── pagination.py    # cursor encoding/decoding (D4)
│   ├── days.py          # Colombian days as ranges of moments (D2)
│   ├── errors.py        # one shape for every error (D9)
│   ├── logs.py          # JSON logs and request IDs (D9)
│   ├── scope.py         # what the summaries cover, from the latest import (D3, D13)
│   └── routers/
│       ├── health.py    # GET /health, GET /health/ready
│       ├── contracts.py # GET /contracts, GET /contracts/{id}
│       └── summaries.py # GET /summaries/by-entity, /by-month, /by-type
├── scripts/
│   ├── import_secop.py  # download and load the sample (D3)
│   ├── api_keys.py      # create, list and revoke API keys (D5)
│   └── check_api.py     # send real requests to a running API (D8)
├── migrations/          # Alembic migration files
├── tests/
├── docs/                # this note, the architecture diagram, the scale note
├── docker-compose.yml   # local PostgreSQL, and the API's image when asked for
├── Dockerfile           # the API's image (D8)
├── start.sh             # how the API starts inside its image (D8)
└── pyproject.toml
```

**Trade-off:** organizing files by layer (models, schemas, routers) is the clearest layout for a small
app. If the app grew to many features, organizing by feature would scale better. That's a note for
the scale document.

**Built in milestone 2, step 1 (Dec 8, 2026).** `uv run uvicorn app.main:app --reload` starts the
API, and `/docs` serves the generated documentation. What was settled while building:
- **`main.py` only assembles.** It creates the application and attaches routers; endpoints live in
  `app/routers/`, one file per subject.
- **One database session per request.** `get_session` in `app/db.py` opens a session when an
  endpoint asks for one and closes it when the response is done, even after an error. Endpoints
  ask by declaring a parameter (`session: SessionDep`), so no endpoint opens or closes connections
  itself, and tests can later swap in a different database.
- **Two health endpoints, because "is it up?" is two questions.** `GET /health` answers as long as
  the process runs and never touches the database. `GET /health/ready` runs `SELECT 1` and answers
  503 if the database can't be reached. Anything that checks the service every few seconds uses the
  first: a check that queried the database would keep Neon's compute awake and spend its free hours
  (D7), and would report the API as dead whenever the database is slow to wake.
  *Trade-off:* `/health` can say "ok" while the database is down. That's what `/health/ready` is for.
- **The data scope is in the API's description**, so it's the first thing on the docs page (D3).
- Tested by hand: both endpoints answer 200; with the database stopped, `/health` still answers 200
  and `/health/ready` answers 503; after the database starts again, `/health/ready` recovers without
  restarting the API (`pool_pre_ping` replaces the dead connections).
- **New connections time out after 10 seconds** (`connect_timeout`, set on the engine in
  `app/db.py`). A stopped database refuses connections at once, so its 503 was always immediate. A
  database that doesn't answer at all (tested by freezing the container with `docker pause`) left
  `/health/ready` with no answer; it now answers 503. Ten seconds leaves room for a suspended Neon
  database to wake (D7). The limit applies to each address the host name resolves to, and
  `localhost` has two, so the local wait measured 20 seconds, and 10 with `127.0.0.1`.
  *Trade-off:* too short a limit would turn a slow wake-up into a false 503; too long keeps a
  client waiting. Revisiting the value is in the [plan](plan.md) (deferred work, item 4).
- **Connections that are already open** had no time limit when this was built. They do since step 8
  (D9, "Time limits").

---

## D2. Database schema and indexes

**Choice: two tables, `entities` and `contracts`. Contracts are linked to entities, store amounts as
exact decimals, and leave out personal data the API doesn't need.**

```
entities                                  contracts
───────────────────────────────           ───────────────────────────────────────────
id            bigint  PK  (codigo_entidad) id                text  PK  (id_contrato)
name          text    NOT NULL             entity_id         bigint NOT NULL → entities.id
nit           text                         reference         text
department    text                         process_id        text
city          text                         status            text      (normalized)
level         text    (orden)              contract_type     text
sector        text                         procurement_method text     (modalidad)
branch        text    (rama)               description       text      (objeto_del_contrato)
                                           signed_at         timestamptz NOT NULL
                                           signed_on         date      (generated: Colombian day)
                                           start_date        date
                                           end_date          date
                                           value             numeric(18,2) NOT NULL, ≥ 0
                                           amount_paid       numeric(18,2)
                                           supplier_name     text
                                           supplier_doc_type text
                                           supplier_nit      text      (only when it's a company NIT)
                                           is_sme            boolean   (es_pyme)
                                           url               text
                                           source_updated_at timestamptz
                                           imported_at       timestamptz NOT NULL
```

**Why a separate `entities` table:** summaries are grouped by entity, and users filter by entity.
Storing each entity once means its name lives in one place. Grouping uses a numeric key instead of
long names. The table is also a clean place for Project 4 to attach more entity data, and it maps
directly onto an entity dimension in Project 2's warehouse.
*Alternative:* one flat table mirroring the source. It's simpler (no join), but it repeats the entity
details on every row and makes "list all entities" awkward.
*Trade-off:* the list and detail endpoints need a join. At this size the join is cheap, and the
summaries need it anyway.

**Why suppliers stay inside `contracts`:** no endpoint groups by supplier, so a `suppliers` table would
add complexity we don't use yet. A supplier dimension belongs in Project 2's warehouse, where
spending by supplier is a natural question; this API adds one only if an endpoint needs it.

**Data types:**
- Money is `numeric(18,2)`, never floating point, because floats can't represent decimal amounts
  exactly (0.1 + 0.2 ≠ 0.3). 18 digits covers the largest values in the dataset.
- Categories (status, type, method) are plain `text` with cleaned values, not PostgreSQL `ENUM`s.
  The source adds new values over time, and each new enum value would need a migration.
- `signed_at` is `NOT NULL`. Every query sorts and filters by it, and the import only takes contracts
  with a signing date.
- `signed_on` is the Colombian calendar day of signing, a **generated column** that PostgreSQL computes
  from `signed_at` (`(signed_at AT TIME ZONE 'America/Bogota')::date`, stored). Days and months in the
  API come from it, so no query can group by the UTC date by mistake (see "What the loaded data
  showed"). Being generated, it can never disagree with `signed_at`, and the import never writes it.
- Constraint: `value >= 0`. The database itself rejects impossible data.

**Personal data we deliberately leave out:** bank names and account numbers. The names and ID numbers
of legal representatives, supervisors and officials who authorize spending. The ID numbers of
individual suppliers (*cédulas*). We keep a supplier's tax ID only when the supplier is a company (NIT).
The source is public, but republishing personal data the API doesn't need is a risk with no benefit.
This is *data minimization*.

**Personal data we do publish: suppliers' names.** 85% of the suppliers in the sample are
individuals, and `supplier_name` is then a person's name. We keep it, and drop that person's ID
number. *Why:* who a contract was awarded to is the core of what public procurement data is for, and
a contract record without its supplier is close to useless. The name is already public in the
source dataset. The ID number is different: the API has no use for it, and it is the piece that
lets a person be matched across other records.
*Trade-off:* the API makes it easier to list a named person's contracts than browsing SECOP does.
That is a use the source's publisher intends, but it's the reason not to add anything about
individuals beyond what a contract needs.

**Indexes:** each one serves a specific query.

| Index | Serves |
|---|---|
| `contracts` primary key on `id` | `GET /contracts/{id}`: finding one contract instantly; also stops duplicates |
| `entities` primary key on `id` | the join from contracts to entities |
| `contracts (entity_id, signed_at DESC, id DESC)` | listing one entity's contracts by date (the most common filter), paginated; also covers the foreign key and the summary by entity |
| `contracts (signed_at DESC, id DESC)` | listing *all* contracts by date, paginated; every date filter, on the list and the summaries (rewritten as `signed_at` ranges in M2 step 7, below) |
| `contracts (contract_type, signed_at DESC, id DESC)` | the `contract_type` filter, on the list and the summaries. Added in M2 step 7, after `EXPLAIN` showed a rare type reading the whole table |

**No index for amount:** an amount filter is almost always combined with an entity or a date,
and those indexes narrow the rows first. Every index slows down writes and takes space, so we add
indexes only when `EXPLAIN` shows a query needs one.
*Measured in M2 step 7:* an index on `value` (1.2 MB) helps only a search by amount *alone* that
matches few contracts: over 50 bn, the table read drops from 50,724 rows to 9. A search by amount
alone that matches many contracts already stops early on the date index (over 1 bn: 73 rows read
for 21 returned). Not added: the slow case is rare and costs a few milliseconds on the sample.
If this table ever held the full dataset, it would need its own index (scale note); the API stays
on the sample, so that's the answer to "what breaks first", not a plan.

**Checked in M2 step 7 (Dec 13, 2026).** `scripts/explain_queries.py` calls every endpoint the way
a client would, records the SQL it sends and runs that SQL under `EXPLAIN ANALYZE`, printing how
each table was read and how many rows were read for each row returned. It found two problems and
both were fixed:

| Query | Before | Fix | After |
|---|---|---|---|
| List, oldest month | 49,214 rows read for 21, 40 ms | Date filters as `signed_at` ranges | 28 rows, 0.09 ms |
| List, a rare type (3 contracts) | the whole table, 50,750 rows | Index on `contract_type` | 84 rows, 0.09 ms |
| Summary by entity, oldest month | the whole table | Both | 1,612 rows, 1.8 ms |
| Summary by month, a rare type | the whole table | Index on `contract_type` | 25 rows, 0.12 ms |

The only queries that still read the whole table are the three summaries of everything (about
60–70 ms each): adding up every contract means reading every contract, and no index changes that.

- **Date filters became `signed_at` ranges** (`app/days.py`). The filters compared `signed_on`, the
  Colombian day, but the indexes are ordered by `signed_at`, so PostgreSQL walked back from the
  newest contract discarding rows until it reached the month asked for. A day in Colombia is
  exactly a range of moments (from its midnight in Bogotá to the next one), so "signed on or after
  Jan 1" became "signed at or after Jan 1, 00:00 Bogotá time", which the existing index serves.
  *Alternative:* an index on `signed_on`. Measured, PostgreSQL didn't use it for the list
  (it still preferred to read in `signed_at` order for the newest-first sort): 49,214 rows, 61 ms.
  *Trade-off:* the condition is less obvious than `signed_on >= ...`, so it lives in one module with
  its reason. Both forms gave identical results on every one of the 731 days, through every
  endpoint, and with the connection set to another time zone (the range names Bogotá explicitly).
  `signed_on` still gives every response its day and the summary by month its months.
- **An index on `contract_type`** (4.2 MB, the size of each other index). A rare type is found
  directly instead of by reading the table. Re-importing the sample takes about half a second
  longer with it (about 12.5 s against 13).

**Why `id` is the last column in the composite indexes:** many contracts share the same signing time,
so `id` breaks ties. That gives a strict order, which cursor pagination needs (D4).

**Built in step 6 (Nov 19, 2026).** The tables are SQLAlchemy classes in `app/models.py`, created by
the first Alembic migration (`migrations/versions/`). Details settled while building:
- **Constraint naming convention:** every key, constraint and index has a predictable name
  (`pk_contracts`, `fk_contracts_entity_id_entities`), so later migrations can refer to them on any
  database.
- **`entities.id` is the source's own code** (a natural key, not auto-numbered), so the import can
  re-run and update the same rows. *Trade-off:* we rely on SECOP never reusing a code.
- **Timestamps are `timestamptz`** (an exact moment, unambiguous across servers and time zones).
  Start and end dates stay plain `date`.
- **Deleting an entity that still has contracts fails** (no `ON DELETE CASCADE`). For copied public
  data, an error is safer than silently deleting contracts. Entities must be loaded before contracts.
- **`imported_at` defaults to `now()` in the database.** The import sets it explicitly on updates,
  where a default doesn't apply.

Migrations are generated from the models, reviewed by hand, and tested both ways (upgrade and
downgrade). `alembic check` confirms the models and the database match.

---

## D3. How to download and load the sample

**Choice: a two-step Python script. Step 1 downloads pages from the SODA API to raw JSON files.
Step 2 cleans the data and *upserts* it into PostgreSQL. The sample is all contracts from one
department signed in 2024 and 2025.**

**Sample design:** about 50,000 contracts should be a slice that *makes sense*, not an arbitrary cut.

| Option | Problem |
|---|---|
| The first 50k rows | Arbitrary and biased (whatever order the API returns) |
| The latest 50k | Only covers about 2–3 weeks, so monthly summaries would be meaningless |
| A random 50k | SODA has no random sampling, and random rows make every entity total wrong |
| **One department, two full years** ✅ | Every contract for those entities in that period, so entity and monthly summaries are *true* numbers |

Department sizes for 2024–2025: Norte de Santander 50,724, Tolima 53,135, Magdalena 53,649,
Meta 45,749. **Default: Norte de Santander**, with 50,724 rows, the closest to the brief's
"about 50,000". After duplicate IDs are merged and invalid rows rejected, the final count will be
slightly lower. The importer prints the exact number, and we record it here. The department and the
date range are script parameters, so changing them doesn't change any code.

**What the slice means:**
- The `departamento` field is the **contracting entity's** department, not where the work is done.
  So the sample is *"every SECOP II contract signed in 2024–2025 by public entities located in
  Norte de Santander"*. It is **not** "all contracts carried out in Norte de Santander", and it is
  **not** national data.
- Entity and monthly totals are true **for that slice only**. To keep anyone from reading them as
  Colombian national totals:
  - The README states the slice in its first lines.
  - Every summary response includes a `scope` object (source dataset, department, date range,
    import date), so the caveat travels with the numbers.
  - The API docs say the same in each endpoint's description.

**Where `scope` comes from (built in milestone 2, step 5, Dec 12, 2026).** Each finished import
writes one row to an `imports` table: dataset, department, date range, when the files were
downloaded, when they were loaded, and how many rows. `scope` reads the latest row.
- **Why a table, not constants in the code:** the slice is defined by the import's options, so
  constants would repeat it, and an import of another slice would leave `scope` describing data
  that isn't there. In the database, the description sits next to the data and travels with it:
  an import into Neon records itself there too. *Alternatives:* constants (simplest, but can lie);
  working the range out from the earliest and latest signing day (reports what happens to be there,
  not what the sample was defined as).
- **Written last, from the manifest.** The row is written only after every contract has loaded, so
  only a finished import leaves a record. The slice is copied from `manifest.json`, which describes
  the files actually loaded; with `--skip-download`, the command's options don't.
- **No import recorded answers 503.** A total without its scope could be read as a national figure,
  so the API refuses rather than answering without it.
- **Known limit: one slice per database.** An import adds and updates contracts but never deletes
  any. Loading a different slice into the same database would leave the old contracts, and `scope`
  would describe only the new slice. Loading another slice needs an empty database. `check_data`
  is the guard: it fails on contracts from another department or outside the dates. Making the
  import refuse it is plan item 33.

**Size check:** the cleaned table is about 25 columns with descriptions of up to 500 characters, which
works out to an estimated **50–150 MB** including indexes. That's well inside Neon's 1 GB limit, and
would even fit under 0.5 GB. **Measured after the local load (Dec 2, 2026):** the `contracts` table
takes 80 MB (67 MB of data and 13 MB of indexes), and the whole database 88 MB. That's inside the
estimate.

**Step 1: download.** Request pages of 5,000 rows, filtered with `$where` on department and
signing date and sorted by `id_contrato` so paging is stable. Save each page to `data/raw/`, which is
excluded from Git. Use the app token if one is set (`SOCRATA_APP_TOKEN`). Retry with a delay if the
API fails.

**Step 2: clean and load.**
- Turn "No Definido", "No Especificado" and empty strings into `NULL`. Trim spaces. Normalize capitalization for
  categories (so "terminado" becomes "Terminado").
- Parse dates and amounts (`Decimal`), and extract the URL from its `{url: ...}` object.
- Drop the personal fields listed in D2.
- Reject rows that break rules (no signing date, negative value), and print a summary of rejected rows.
- **Upsert:** `INSERT ... ON CONFLICT (id) DO UPDATE`. When an ID appears twice, the version with the
  latest `source_updated_at` wins. The script can be re-run safely: running it twice gives the same
  result as running it once. Entities are upserted first.

**Why two steps:** the network is the unreliable part. With raw files on disk, we can fix the cleaning
code and reload in seconds without downloading again. Project 2 keeps the same split (raw files
land first) but transforms after loading, inside BigQuery (ELT); here the cleaning happens in
Python before the load (ETL).

**Built in step 7 (Nov 29, 2026).** `uv run python -m scripts.import_secop` downloads and loads the
sample in about 50 seconds. `--skip-download` reloads from `data/raw/` in about 7 (about 13 on the
machine used since December, so read these as rough, per-machine figures). **Final count:
50,724 contracts from 81 entities, 0 rows rejected** (the source had no duplicate IDs in this slice).
192 contracts have a value of 0 and are kept, since `value >= 0` allows them. The Python total and
PostgreSQL's `sum(value)` match to the cent. What changed or was settled while building:
- **Only the needed fields are requested** (`$select`), so personal data never reaches our disk. A
  supplier's document number is requested only when it's a company NIT (a SoQL `case(...)`). 85% of
  the suppliers in the slice are individuals. *Trade-off:* the raw files aren't a full copy of the
  source, so a new field means downloading again.
- **Pages use a key, not an offset** (`id_contrato > <last id>`). The source updates daily, and an
  offset shifts when rows are added or removed, which skips or repeats rows.
- **Retries only for temporary failures** (429, 5xx, timeouts), waiting 2, 4, 8 and 16 seconds. Other
  errors stop at once. Pages are written to a temporary folder that replaces `data/raw/` only when the
  download is complete, with a manifest (slice, time, row count) that the load checks. A download
  that finds nothing (a misspelled department, for example) stops before replacing anything.
- **Times are read as Colombian time.** SECOP timestamps carry no time zone. Colombia is UTC−5 all
  year, so a fixed offset is exact.
- **"Newest version wins" handles missing dates.** A third of the rows have no last-updated date, and a
  plain `stored < incoming` check is never true when a side is empty, so those rows could never be
  updated. A missing date now counts as the oldest, and on a tie the incoming row wins. The same rule
  runs in Python (within a batch) and in SQL (across batches and runs). Tests run the same
  cases through both (D6).
- **The load stops before writing** if more than 5% of rows are rejected, which would mean the source
  changed format.
- **Changed in milestone 3, step 1 (Dec 17, 2026).** `No Especificado` counts as a missing value; it
  was the type of one contract. A row is now also rejected when it has no contract ID, entity code or
  entity name, when an amount doesn't fit its column, or when a time states its zone. That last one
  would otherwise have been read as Colombian time, five hours off, with no error. None of
  this happens in the sample. Every rule, with examples, is in [docs/cleaning/](cleaning/README.md).

**What the loaded data showed (step 8, Dec 2–3, 2026).** Step 7 proved the data was copied
faithfully. Step 8 looked at whether it makes sense, and found four things the API must handle:
- **Months depend on the time zone.** 520 contracts fall in a different month in UTC than in Colombian
  time (anything signed after 7 pm on a month's last day). **Fixed in the schema:** the generated
  column `signed_on` (D2) holds the Colombian day, and every day or month in the API comes from it.
- **Loans are recorded as contracts.** Two of the eight largest are borrowing (a public credit
  operation of 80 bn COP and a bank loan of 66 bn), so summing `value` mixes spending with debt. The
  API should let users filter or group by `contract_type`.
- **The mean is not a typical contract.** The median is 13.5 M COP and the mean 95.9 M, pulled up by a
  few huge contracts (the top 1% start at 1.4 bn). Summaries should report count, total and median.
- **Spending is concentrated and seasonal.** Three of the 81 entities hold 65.5% of the value, and
  December carries the most value with fewer contracts than most months: the budget year ends on
  December 31. Both are real patterns, worth making visible.
  *Corrected Dec 12, 2026,* from the summary by month (D13): the December peak holds for 2024
  (565 bn, the most of the year, with the 10th-highest number of contracts) but not for 2025, whose
  largest month is June (371 bn). The first finding leaned on a 2,000-contract sample of 2025.

Some rows look odd but are left as the source has them, because they are either real or not ours
to correct: 9 contracts end before they start, 42 were paid more than their recorded value (which may
not include later additions), 170 are worth 0 without being *comodato* (free loans of property), and
9 entity names end in marks such as `*` or `+`. Contracts ending after 2035 looked wrong but are real
(a 10-year public loan, long property loans).

**Data checks:** `uv run python -m scripts.check_data` runs after a load. *Error* checks must find
nothing (every contract inside the slice's dates in Colombian time, every entity in the slice's
department, no entity without contracts); the slice comes from the latest import record, which describes
what the database holds even where the downloaded files don't exist, as in CI. With no import recorded
the command fails, because on an empty database every check would find nothing wrong. *Warning*
checks count the oddities above without blocking. The command exits with code 1 if any error check
fails, so CI can use it as a gate. Constraints check each row as it is written; these checks cover
what constraints can't: the whole dataset, in its context.

**Alternatives:** the CSV export (one big file, but no paging or retries, and an all-or-nothing
download). `pandas` (convenient, but a heavy dependency the API doesn't need). PostgreSQL `COPY`
(the fastest bulk load, but it can't easily upsert). At 50k rows, batched inserts take seconds, so
`COPY` is a note for the scale document.

---

## D4. Pagination style

**Choice: cursor (keyset) pagination, ordered by newest signing date first, with an opaque `cursor`
token.**

How it works: each response returns up to `limit` contracts (default 20, maximum 100) and a
`next_cursor`. The cursor encodes the `(signed_at, id)` of the last item. The next request asks for
"rows that come after this one", and the `(signed_at, id)` index (D2) jumps straight to that point.

| | Offset (`?page=37`) | **Cursor (`?cursor=...`)** ✅ |
|---|---|---|
| Simplicity | Simplest to build and understand | A little more code: encode/decode the cursor |
| Speed on deep pages | Slows down: the database still reads and discards every skipped row | Same speed on page 1 and page 10,000 |
| Data changing between requests | Rows can be skipped or shown twice when new rows arrive | Stable: always continues after the last row seen |
| Jumping to page N, showing a total | Easy | Not possible directly. A count needs a separate query |

**Why cursor for this project:** it is the pattern that keeps working when the data grows or
changes. A page costs the same however deep it is, and a re-import that adds or updates contracts
between two requests doesn't skip or repeat rows. It costs about 40 lines (below), and choosing it
now means the API contract never has to change from `?page=` to `?cursor=`, which would break
every client.

**Honest framing:** for the 50k sample, offset pagination would be fine, and it's the simpler
option. The sample is two closed years, so rows rarely change, and its deepest page is shallow.
The API stays on the sample: the full dataset goes to BigQuery in Project 2, not into this database
(see the [roadmap](roadmap.md)), and it wouldn't fit here anyway (5.7 million rows at the measured
80 MB per 50k is about 9 GB, against Neon's 1 GB). So cursor pagination is chosen as the sound
default and as practice with the pattern, not because this API will face the problems it solves.

*Changed Dec 12, 2026:* this section first justified cursor pagination by Project 2 loading the full
dataset into this database and adding contracts daily. The roadmap moved that work to BigQuery, so
the reason above replaces it. The choice itself didn't change.

**Trade-offs:**
- No "jump to page 37" and no "page 3 of 2,500". The demo page (D10) uses a "Load more" button, which
  suits a search screen anyway.
- More code than offset: encoding and decoding the cursor, and a slightly harder `WHERE` clause.

**Keeping it small:**
- **One** fixed sort order (newest first), with no `sort=` parameter. Each extra sort order would
  need its own cursor format and its own index.
- The cursor is base64 of `signed_at|id`. Base64 hides nothing; the token is opaque by convention:
  the API documents it as something to send back, not to read or build, so its contents can change.
- Paging is a single comparison: `WHERE (signed_at, id) < (:cursor_signed_at, :cursor_id)`.
- All of it lives in one small module, `app/pagination.py`, of about 40 lines, tested since
  milestone 3 (D6).

**Built in milestone 2, step 4 (Dec 12, 2026).** `app/pagination.py` turns a position into a token
and back, and refuses a token it can't read (`InvalidCursor`, answered as a 422). `GET /contracts`
takes `cursor` and returns `next_cursor` beside `items`; that's what the envelope (D12) was for.
- **The moment is written in full,** to the microsecond. Written to the second, 50,680 of the 50,724
  contracts would come back changed, and every such page would start in the wrong place.
- **Is there a next page?** The query asks for one row more than `limit`. If it arrives there is a
  next page; it isn't returned, it only answers the question. Otherwise `next_cursor` is `null`, so
  the client knows it's done without asking for an empty page. *Alternative:* always return a cursor
  and let the client find the end on an empty page; one wasted request per search.
- **What was checked,** by hand against direct SQL: every page of four searches walked to the end
  (the whole table in pages of 100, the largest entity in pages of 37, one type and year in pages
  of 7, and 721 contracts in pages of 1), with nothing repeated or missing and the same order as
  SQL. Five test rows sharing one signing moment came back once each, in ID order. A contract added
  between page 1 and page 2 didn't shift page 2; with `OFFSET`, the last row of page 1 came back.
- **Measured:** a page around row 40,000 read 21 rows in 0.03 ms with the cursor, and 40,021 rows in
  51 ms with `OFFSET 40000`.

**A cursor is a position, not a guarantee.** It says where to continue and nothing more. A client
must resend the same filters with it, and drop it when a filter changes; changing `limit` is fine.
- A cursor reused with other filters is accepted and starts part-way through the new list, so rows
  newer than that point are skipped. Measured: an `Obra` cursor reused on an entity search skipped
  that entity's 3 newest contracts.
- A damaged or hand-made cursor that still decodes is accepted too, and starts near the position it
  names.
- Whatever cursor arrives, the answer is still correct public data: real contracts, matching the
  filters, in order. It can expose nothing and break nothing.

*Alternatives:* a check value inside the token (catches accidental damage only; anyone can
recompute it), or a signed cursor (HMAC with a secret key) plus a fingerprint of the filters
(damage, forgery and reuse all answer 422). *Why not now:* nothing depends on the cursor being
honest while the data is public and there are no per-user results, and a signature brings a secret
to manage, and invalidates every cursor in use when the key changes. *Trade-off:* a client bug that
changes filters but keeps the cursor skips rows silently. The demo page (D10) must reset the cursor
when a filter changes. Revisited if the API gains private data or logins (plan, item 31).

---

## D5. API-key authentication

**Choice (Dec 19, 2026): every endpoint that returns data needs an API key in the `X-API-Key` header.
Only a hash of each key is stored, a command creates and revokes them, and each key may make 60
requests a minute. Health and the docs stay public.** Built in milestone 3, step 4 (`app/auth.py`,
`app/limits.py`, `scripts/api_keys.py`).

**How clients identify themselves:**

| Option | Pros | Cons |
|---|---|---|
| **API keys** ✅ | One header, easy for a program. Says who calls, so a client can be limited or cut off | Whoever has the key can use it until it's revoked |
| No authentication | The data is public anyway | No way to tell clients apart or stop one that floods the API |
| Accounts with login (OAuth, JWT) | Right when people sign in and see different things | Nobody signs in here, and every client sees the same data |

**How a key is stored:**

| Option | Pros | Cons |
|---|---|---|
| **SHA-256 of the key** ✅ | A copy of the database gives nobody a working key. Found with one index lookup | A lost key can't be recovered, only replaced |
| A slow hash with a salt (bcrypt, Argon2) | Right for passwords, which people choose and others can guess | A key is 256 random bits, so there is nothing to guess. It would slow every request, and couldn't be looked up directly |
| The key itself | Could be shown again | A leaked database is a leaked set of keys |

- **A key looks like `secop_` and 43 random characters.** The prefix tells people and leak scanners
  what it is. It's shown once; afterwards only its first 12 characters identify it.
- **The database refuses a key in place of its hash,** with a check on the column's shape.
- **Created by a command, not an endpoint.** Whoever can create keys can let anyone in, so it takes
  access to the database.
- **Revoked, not deleted,** so there is a record of who had access and until when. It takes effect on
  the next request. To replace a key without an interruption: create a second one, switch, revoke
  the first.
- **The check covers whole routers** (`app/main.py`), and a test reads the list of endpoints from the
  API itself, so a new endpoint left open fails the tests.
- **401 before anything else.** The parameters aren't looked at, and without a key the database isn't
  asked. A wrong key and a revoked one get the same answer. If the database can't be reached to check
  a key, the answer is 503, not the data.
- **Keys stay out of our logs.** Headers aren't logged, and a key sent in the URL by mistake is
  covered. Render's logs add nothing of their own (checked Jan 1, 2027). Each request line says which key was used, by
  number.

**The limit: 60 requests a minute per key, then 429 with `Retry-After`.**

| Where to count | Pros | Cons |
|---|---|---|
| **In the server's memory** ✅ | No extra work for the database, no extra service | Starts again when the server restarts; each copy of the server counts on its own |
| In PostgreSQL | Survives restarts, shared by all copies | A write on every request, in an API that only reads |
| In Redis | The usual answer with several copies | One more service to run and pay for |

- **The minute starts with the key's first request.** A key can use the end of one minute and the
  start of the next together, so up to twice the limit in a short moment.
- **Requests without a valid key aren't limited.** Guessing a key isn't realistic, but each wrong one
  costs an index lookup.
- **The count is only right with one copy of the server**, and Render's free plan runs only one. Checked
  online on Jan 1, 2027: of 90 requests at once, 60 were answered. On another plan, look at this again.

**The demo page (D10) gets a key of its own, treated as public.** Anything a browser page sends can be
seen by whoever opens it. That key only reads public data, has the same limit, shared by all visitors,
and can be revoked without touching anyone else's. *Alternative:* leaving the endpoints open to the
page's own address, but that header is easy to fake.

---

## D6. Testing approach

**Choice (Dec 17, 2026): pytest, with two kinds of test. Rules that need no database are tested
alone. Everything that touches data is tested against a real PostgreSQL with made-up contracts, in a
database of its own.** Built in milestone 3, steps 1 and 2 (`tests/`).

**Which database the tests use:**

| Option | Pros | Cons |
|---|---|---|
| **A separate PostgreSQL database, with made-up data** ✅ | The same database as production. Expected results can be worked out by hand | Docker has to be running for those tests |
| SQLite in memory | Fast, no Docker | Can't run the median, the generated time-zone column or our upsert as written: it would test another program |
| The loaded sample | Nothing to set up | Expected results depend on the data, the tests could change it, and CI would have to download it |

- **Built by the real migrations.** Each run drops the test database, creates it and runs every
  migration, so each run also proves they work from nothing. Two more tests check that the tables
  match the models and that every migration can be undone.
- **Every test starts with empty tables.** They are emptied before each test. *Alternative:* undo each
  test's transaction, which is faster, but the import commits its own transactions, so it wouldn't
  be undone.
- **It can't reach real data.** The tests replace the database setting before any of our code loads,
  whatever `.env` says, and refuse to start if the database's name doesn't end in `_test`.
- **No PostgreSQL means errors, not skipped tests.** A skipped test looks like a passing run.
- **Warnings fail the run,** so they get dealt with while small. *Trade-off:* updating a library can
  fail the tests until its warning is handled.

**Documentation that the tests read.** The cleaning rules are tables in
[docs/cleaning/](cleaning/README.md): which field fills each column, and each rule by example. The
tests run every line, so the tables can't drift from the code, and Projects 2 and 3 can run the same
examples against their own cleaning. *Why CSV:* GitHub shows it as a table, and dbt loads it
directly.

**One rule written twice, one set of cases.** "The newest copy of a contract wins" exists in Python
(within an import) and in SQL (across imports). Both run the same six cases.

**How we know the tests can fail.** For each group, the code was broken on purpose, one line at a
time (33 ways in step 1, 55 in step 2, 33 in step 3 and 47 in
step 4), and at least one test failed each time. Done by hand, not
kept as a tool.

### The endpoints (milestone 3, step 2, Dec 19, 2026)

Every endpoint is called through FastAPI's test client, the way a client would call it, without
starting a server.

**Where the expected answers come from:**

| Option | Pros | Cons |
|---|---|---|
| **Worked out by hand, written in the test** ✅ | A reader sees the answer and why it's right | The data has to be small: five contracts for the filters, six for the summaries |
| A second SQL query, compared with the endpoint | Works with any amount of data | Repeats the code's logic, so one mistake can hide in both |

- **The data is chosen to cause trouble:** contracts signed late on a month's last day, which are the
  next month in UTC; 23 contracts sharing 6 signing moments, so pages cut through ties; a month with
  no contracts; a contract with no type.
- **A database that's down is an address where nothing listens.** It fails as a stopped one does,
  without stopping the real one. *Trade-off:* about two seconds per case on Windows, which retries a
  refused connection.
- **A bug and a slow query are endpoints that exist only while a test runs.** The API has no test
  code in it.
- **The log's fields are checked by name and value,** because Project 4 will query them (D9).

**Coverage** (`uv run pytest --cov`) reports which lines no test runs. On Dec 19, 2026 the tests ran
every line of the API (`app/`). It's a report, with no minimum to meet: it says a line *ran*, not that
anything checked its result. Breaking the code on purpose is what checks that.

**The import's safety rules (step 3).** A function answers in place of datos.gov.co, files go to a
temporary folder, and the waits between attempts are written down, not waited. So the retries, the
5% limit and the check against the manifest are tested without the network.

**Not covered:** whether the real datos.gov.co still answers in the format we expect, and
`scripts/explain_queries.py`. `scripts/check_api.py` has no tests of its own either: CI runs it on
the image, and breaking the image on purpose showed it fails when it should (D8). Also, Uvicorn writing a bug's stack trace in our log format: only
checked by hand, since the test client doesn't run Uvicorn. The same goes for noticing a database
whose machine has vanished (D9). The tests don't run the API as it's deployed either: a separate CI
job does that (D8).

---

## D7. Where to host the database and the API (free tier)

**Choice: Neon, free plan.** Limits checked on the official pages on Nov 11, 2026. Re-check them at
signup, because free plans change.

| Host | Free storage | Idle behavior | Other limits |
|---|---|---|---|
| **Neon** ✅ | **1 GB per project**, 20 GB per account | Compute scales to zero after 5 min idle (this can't be turned off on Free) and **starts again on the next query** | 100 CU-hours and 5 GB sent out per project and month; past either, suspended until the next month. No credit card |
| Supabase | 500 MB | A project with too little database activity over a week is **paused**, and you restore it manually | 2 free projects. Also bundles auth and storage, which we don't need |
| Aiven | 1 GB | Aiven *"reserves the right to"* **power off** free services with "no continuative activity", after a notification. No time is given | 20 connections, no connection pooling |

**Storage check, resolved:** some Neon pages mention 0.5 GB. Those are older posts. The current
[plans page](https://neon.com/docs/introduction/plans) and
[pricing page](https://neon.com/pricing) both say *"1 GB/project, 20 GB account total"* (both last
updated Nov 4, 2026). Our estimated 50–150 MB fits even under the old 0.5 GB limit. We confirm on the
sign-up page and with the measured size after loading.

**Why Neon:** this is a portfolio API, so it's idle most of the time and must still work when a
recruiter opens it weeks later. Supabase and Aiven can pause or shut down idle free databases. Neon
only *suspends compute*, and the first query wakes it, so nobody needs to log in and restore anything.
Our data is small: the estimate is about 100–150 MB including indexes (we'll measure it after the
local load). It's also plain PostgreSQL, so moving off Neon later means changing one connection string.

**Trade-off:** the first request after an idle period is slower while the compute wakes up. Neon
says resuming takes
[a few hundred milliseconds](https://neon.com/faqs/best-free-low-cost-managed-postgres-services).
Measured from Colombia on Dec 25, 2026, once: 2.1 s for the first query, with the connection included.
On top of that, the API's host may have to start its container (its own *cold start*): on Render's
free plan, after 15 minutes without traffic, that takes about a minute according to Render (see below). So the first
request after a quiet period is much slower than the rest. For a demo API that's acceptable, and the
README will mention it. The whole of it is measured in milestone 4, step 5. 100 CU-hours a month is far more than
a demo needs.

**Local development** uses PostgreSQL in Docker (`docker-compose.yml`), on the same major version as
Neon, so local and cloud behave the same. Neon's guided setup creates PostgreSQL 18 without asking,
and a project's version can't be changed, so the project was created again on 17 (Dec 24, 2026) rather
than moving the local database and CI to 18.

**Two addresses, two files:** `.env` keeps the local database's address and `.env.neon` the live one;
Git ignores both. Neon's own setup command writes the live address into `.env`, where a command meant
for the local data would change the live data, so that step was skipped. The live address is given to
one command at a time (`uv run --env-file .env.neon ...`), and every command prints which database it
works on before doing anything. *Alternative:* a setting that switches between the two; it's easy to
forget which way it was left.

**The API connects as a user that can only read** (`scripts/api_user.py`, Dec 24, 2026). Neon creates
one user, the owner, and users made in its console can write to every table too. The API only reads,
so it gets its own, made with SQL: a flaw in the API, or its address leaked from the host, can't
change the data. A test calls every endpoint as this user, so an endpoint that starts writing fails
there and not online. *Trade-offs:* a second password to keep, and the user can read every table,
future ones included. If one must stay private, it needs a rule of its own.

### The API: Render, free plan (switched Dec 20, 2026)

**Choice: Render's free web service, running our Docker image.** The plan was Google Cloud Run. It
was dropped before anything was deployed, because Google requires a billing account with a card even
for its free tier, and this project is to run without one.

| Host | Card | Runs our image | Free plan | When idle |
|---|---|---|---|---|
| **Render** ✅ | Not required by its pages; it may ask for one as an identity check | Yes | 512 MB, 0.1 CPU, 750 hours and 5 GB sent a month, one copy | Stops after 15 minutes; **about a minute to start again** |
| Google Cloud Run | **Required**, even within the free tier | Yes | 2 million requests a month; several copies when busy | Stops, and starts again in seconds |
| Vercel | Not mentioned | No: FastAPI runs as a function, without the image | 4 CPU-hours and 100 GB a month; logs kept an hour | Per request |
| Back4app | No | Yes | 256 MB, 0.25 CPU, 100 GB | Not published |

Hugging Face Spaces needs a paid plan for Docker and blocks PostgreSQL's port. Koyeb, Fly.io and
Railway ask for a card or a hold on one.

**Why Render:** the image, its start script and CI's checks stay as they are, and it reads the port
from `PORT` like the image expects. Its free plan runs exactly one copy, so the per-key limit (D5)
holds. *Trade-offs:*
- **A much slower first request.** After 15 minutes without traffic the container stops, and the next
  request waits for it, plus Neon's wake-up. Render says about a minute; the first time we measured it,
  Jan 1, 2027, it was 17.5 s. Cloud Run would take seconds. Measured in
  milestone 4, step 5.
- **5 GB sent a month.** Past it, without a card, Render suspends the service until the next month:
  the same risk as Neon's allowance (plan item 46).
- **Render may restart a free service at any time,** and may ask for a card to verify the account.
- **A short interruption on each deployment.** Replacing the old copy without a gap is for paid plans.
- **Log storage and Project 4.** Cloud Run's logs could flow into BigQuery directly. With Render,
  getting them there is a question for Project 4 (plan item 47).

Sources: [Render free plan](https://render.com/docs/free), [Render pricing](https://render.com/pricing),
[Render and Docker](https://render.com/docs/docker), [Vercel and FastAPI](https://vercel.com/docs/frameworks/backend/fastapi),
[Vercel Hobby plan](https://vercel.com/docs/plans/hobby),
[Back4app containers](https://www.back4app.com/pricing/container-as-a-service),
[Hugging Face Docker Spaces](https://huggingface.co/docs/hub/spaces-overview).

**Regions (decided Dec 24, 2026): both in Virginia,** Render's "Virginia (US East)" and Neon's
`aws-us-east-1`. Render's form offers Virginia on the free plan. The two are separate services, but in
the same area each query travels a short distance. Traffic from Colombia usually reaches the US
through Miami, so São Paulo wouldn't be closer in practice. Neither region can be changed later: it
would take a new service, or a new Neon project and a copy of the data.

---

## D9. Errors and logs

**Choice (Dec 17, 2026): every error answers with the same shape, the Problem Details standard
(RFC 9457). Every request writes one line of JSON to stdout, tied to its response by a request ID.
What went wrong inside goes to the log, never to the client.** Built in milestone 2, step 8
(`app/errors.py`, `app/logs.py`, the limits in `app/db.py` and the parameter types in
`app/schemas.py`).

### The shape of an error

```json
{"title": "Unprocessable Content", "status": 422,
 "detail": "limit: Input should be less than or equal to 100",
 "errors": [{"parameter": "limit", "message": "Input should be less than or equal to 100"}]}
```

| Option | Pros | Cons |
|---|---|---|
| **Problem Details, RFC 9457** ✅ | A published standard; `detail` is always text | Slightly longer; its own content type, `application/problem+json` |
| Our own (`{"error": {"code", "message"}}`) | Short; codes a program can check | One more private format to learn and document |
| FastAPI's default | No code | Two shapes: `detail` is a list for validation errors and text for the rest |

`errors` is an addition the standard allows, present only when parameter validation fails. The
standard's `type` field, a link identifying the kind of error, is left out: the status code and
`detail` say enough here. Endpoints still raise `HTTPException`; handlers turn every kind of error
into a response, unknown URLs included, so the shape is written once. The generated docs show it.

### Which status for which failure

| What happened | Answer | Logged |
|---|---|---|
| A parameter is wrong, unknown, or can't be stored in its column | 422 | The request line |
| The contract, entity or URL doesn't exist | 404 | The request line |
| The API key is missing, wrong or revoked (D5) | 401 | The request line |
| The key used up its requests for this minute (D5) | 429, with `Retry-After` | The request line |
| The database can't be reached, cut the connection, or took too long | 503 | The driver's reason, on one line |
| Anything else: a bug | 500 | The full stack trace |

- **503 and 500 mean different things:** "try again" and "we have a bug". Wrong SQL or a missing
  table stays a 500, because trying again won't help. *Known imprecision:* a wrong database
  password also answers 503, since the driver reports it like any failed connection; the log has
  the reason.
- **No stack trace for a 503.** In an outage every request fails for the same reason.
- **Parameters are limited to what their columns hold:** entity IDs to `bigint`, amounts to
  `numeric(18, 2)`, and no null character in text. Without the limits those values passed
  validation, failed in the query and answered 500 for a client's mistake. *Side effect:* an amount
  with more than two decimals is refused.

### Logs

- **JSON on stdout.** The host collects stdout. Log services such as Google's Cloud Logging read
  `severity`, `message` and `time` from each line. Each request line also has `request_id`, `method`, `path`, `route` (the
  URL's pattern, which groups requests), `query`, `status`, `duration_ms` and `key_id` (the
  number of the API key, never the key). **These names are a
  contract:** Project 4 will query them in BigQuery. *Trade-off:* harder to read in a local
  terminal than Uvicorn's own lines, which they replace.
- **A health check that went well writes nothing.** The host asks `/health` every few seconds, and
  thousands of equal lines a day would bury the real requests. One that fails is logged like any
  other, and `/health/ready` always is. *Trade-off:* the log can't show how often the host asks, or
  someone calling `/health` in excess.
- **A request ID,** returned as `X-Request-ID` and present on every log line of that request, so a
  reported problem can be found. Always generated here: one sent by a client is ignored, so nobody
  can plant misleading IDs.
- **Not logged:** IP addresses (personal data we don't need) and headers (API keys travel in
  one, D5). Query strings are logged, cut at 500 characters, because they say what was asked.
- **Set up when the server starts, not on import,** so scripts that import the app keep clean
  output. *Trade-off:* Uvicorn's first two lines are still plain text.

### Time limits

| Failure | Who notices | Limit | Measured |
|---|---|---|---|
| A new connection gets no answer | Our side | 10 s per address (D1) | 20 s on `localhost`, which has two |
| A query runs too long | PostgreSQL, which cancels it | 5 s (`statement_timeout`) | A 20 s query stopped at 5.0 s |
| The other end of an open connection vanished | Our operating system | About 10 s (TCP keepalives, `tcp_user_timeout`) | 11 s; without the limit, still waiting at 60 s |

- **Why 5 seconds:** the slowest query takes about 75 ms, and about half a second with nothing in
  memory. Reaching 5 s means something is wrong.
- **The last row was measured with `psql` on Linux,** with the same settings, not through the API.
  `tcp_user_timeout` only exists on Linux, where the API is deployed.
- **Consequence for Neon: use the direct address, not the pooled one.** Neon's pooler
  [accepts only a few settings](https://neon.com/docs/connect/connection-errors) when a connection
  opens, and `statement_timeout` isn't among them. The app has its own pool. *Alternative:* set the
  limit inside every transaction, which works with the pooler and costs an extra trip to the
  database per request.
- **Known limit: a frozen database.** If PostgreSQL stops but its machine's network still answers
  (reproduced with `docker pause`), no limit applies and a query waits. Covering it needs a timer of
  our own around every query, for a failure that should be very rare on a managed database. Cloud
  Run's request time limit will at least answer the client (plan items 16 and 39).

---

## D10. A small demo page

**Choice (Dec 8, 2026): one static page that uses the API, built last and kept small.** The project
is an API, and it stays one. The page exists so that a visitor can see it work.

| Option | Pros | Cons |
|---|---|---|
| No page: the generated `/docs` and the README are the demo | No extra work. Normal for a backend project | A visitor who won't write a request sees only JSON |
| **One static page, plain HTML and JavaScript** ✅ | Shows the project in a minute. Makes us the first real client of our own API, which exposes awkward design that tests don't | Time spent outside the backend. A rough page can make the project look worse |
| A frontend framework (React or similar) | The usual way to build a real interface | A second stack to learn and maintain, for something that isn't the point of the project |

**Why it fits:** the people who open a portfolio link mostly won't call an API. A page with a search
box makes the work legible to them, and building it tests the API from the outside.

**Keeping it small:** no framework and no build step; one page with a search, a "Load more" list and
one chart; about two days of work; served by the API itself, so page and API share one address and
no cross-origin (CORS) setup is needed. It is milestone 5 in the [plan](plan.md), after deployment,
so it can't delay the API.

**Trade-offs:**
- It is time not spent on the backend, which is what the portfolio is for. Hence the limit.
- A browser page can't keep a secret, and the endpoints require an API key. So the page gets a key
  of its own that is treated as public (D5).

---

## D11. What a response looks like

**Choice (Dec 8, 2026): responses are described by their own Pydantic models, separate from the
database tables. A contract carries its entity as a nested object, money is written as text, and
moments are written in UTC.** Built in milestone 2, step 2 (`app/schemas.py`,
`app/routers/contracts.py`).

**Why separate models:** `app/models.py` describes tables; `app/schemas.py` describes the JSON. The
tables have columns the API doesn't show (`imported_at`, and `entity_id`, which would repeat the
nested `entity.id`), and the JSON is a promise to the API's users that must be able to stay the same
while the tables change. *Trade-off:* a new column has to be added in two places before it appears.

**The entity is nested** (`"entity": {"id": ..., "name": ...}`), not flattened into `entity_name`,
`entity_nit` and so on. It reads more clearly and the same model serves anywhere an entity appears.
*Trade-off:* every query that returns contracts must load the entity with them. Supplier fields stay
flat, as in the table: there is no suppliers table to mirror (D2).

**Money in JSON:**

| Option | Pros | Cons |
|---|---|---|
| **Text: `"26837922.00"`** ✅ | Arrives exactly as stored. Consistent with `numeric` in the database (D2) | Clients must convert it before doing arithmetic |
| A JSON number: `26837922.00` | Convenient | Most languages, JavaScript included, read JSON numbers as floating point, the inexactness D2 avoids |
| An integer of cents: `2683792200` | Exact and numeric | Unusual for readers, and every client must know to divide by 100 |

**Moments in JSON:**

| Option | Pros | Cons |
|---|---|---|
| **Always UTC: `2024-01-20T15:51:10.373000Z`** ✅ | The usual convention for APIs. Unambiguous | A Colombian reader subtracts five hours |
| Always Colombian time: `...10:51:10.373000-05:00` | Matches the source and `signed_on` | Less conventional; ties the format to one country |

The database returns a moment written in its connection's time zone, so without a rule the same
contract could print differently on another server. `UtcDatetime` in `app/schemas.py` converts every
moment to UTC and refuses a time that carries no zone. Tested with the connection set to UTC, Bogotá
and Tokyo: the response is identical. The Colombian calendar day is still there, as `signed_on`.

**Reading a contract with its entity takes one query.** `Contract.entity` is a relationship: an
attribute SQLAlchemy fills by following `entity_id`, not a column, so it needed no migration. By
default it loads lazily, in a second query the first time it's read. The endpoint asks for it up
front (`joinedload`), which makes it one query with a join. On a list this is the difference between
one query and one per row (the "N+1" problem), so it matters most for `GET /contracts`.

**`GET /contracts/{id}`** answers 404 for an unknown ID. IDs are matched exactly, including
capitals. Its description says that a contract outside the sample answers 404 even though it exists
in SECOP (D3).

Checked by hand against a running server. With the database stopped it answered a bare 500 at first;
since step 8 every endpoint answers 503 (D9).

---

## D12. Listing and filtering contracts

**Choice (Dec 8, 2026): `GET /contracts` returns the newest contracts inside an object
(`{"items": [...]}`), narrowed by six optional filters that combine with AND. Mistakes in the
request are refused, not ignored.** Built in milestone 2, step 3 (`app/routers/contracts.py`,
`ContractFilters` and `ContractList` in `app/schemas.py`).

**The list sits inside an object,** not at the top level. Pagination (D4) has to put the cursor for
the next page beside the list, and a bare list leaves nowhere to add it without breaking clients
that already read the response. *Trade-off:* one more level for clients to read.

**`limit`** is 20 by default and 100 at most, so nobody can ask for the whole table in one request.
There is no way to get the next page until the cursor is built (milestone 2, step 4).

**The filters:**

| Parameter | Keeps contracts... | Compared with |
|---|---|---|
| `entity_id` | signed by this entity | `entity_id` |
| `contract_type` | of exactly this type | `contract_type` |
| `signed_from`, `signed_to` | signed on or between these days, both included | the Colombian day (D2), as a range of `signed_at` (D2, M2 step 7) |
| `min_value`, `max_value` | worth at least / at most this much, both included | `value` |

Each filter adds a condition only when the client sends it. Values travel to the database as
parameters and never become part of the SQL text, which is what makes SQL injection impossible
here and is the reason D1 chose SQLAlchemy over SQL assembled from strings.

**A filter that matches nothing answers 200 with an empty list,** not 404. A 404 says the address
doesn't exist; here the address is fine and the answer is "none".

**How `contract_type` is matched:**

| Option | Pros | Cons |
|---|---|---|
| **Exactly, capitals and accents included** ✅ | Simple and predictable | `obra` or `Prestacion de servicios` returns an empty list with no hint why |
| Ignoring capitals and accents | Forgiving | Accents need a PostgreSQL extension, and more code |
| Exactly, refusing unknown types with the list of valid ones | Strict and helpful | The valid types must be kept or looked up somewhere |

Exact for now. Clients read the 17 valid types from `GET /summaries/by-type` (built in step 6,
D13).

**A parameter the endpoint doesn't know:**

| Option | Pros | Cons |
|---|---|---|
| Ignore it (FastAPI's default) | Common practice. Clients can send extras harmlessly | `?entiy_id=5`, a misspelt filter, returned all 50,724 contracts unfiltered, with a 200 |
| **Refuse it with a 422** ✅ | A mistake is reported, not answered with the wrong data | Stricter than many APIs. The parameters have to be declared as one model |

Silently returning the wrong data is worse than an error. The six filters and `limit` are declared
as one Pydantic model with `extra="forbid"`; the URLs clients write are unchanged.

**A range the wrong way round** (`signed_from` after `signed_to`, or `min_value` above `max_value`)
answers 422 with a message saying which. It can only be a mistake, and an empty list would read as
"no contracts in that period".

**What the query plans showed.** Filtering by a mid-sized entity (138 contracts) uses the entity
index and reads only the rows it returns. Filtering by calendar day doesn't: the indexes are ordered
by `signed_at`, so PostgreSQL walks back from the newest contract discarding rows. The newest month
read 20 rows; the oldest read 49,213, in 32 ms. Tolerable on the sample, which is all this API will
hold. The cost grows with the table, though, so it's the first thing that would break if the table
grew, and a query that reads almost every row to return 20 is worth fixing anyway. *Fixed in
milestone 2, step 7:* the filter is now a range of `signed_at`, and the oldest month reads 28 rows
(D2, "Checked in M2 step 7").

Every filter was checked by hand against a direct SQL query, including a contract signed at 7:15 pm
on January 31 in Colombia (February 1 in UTC): filtering for January 31 finds it.

---

## D13. Summaries

**Choice (Dec 12, 2026): three summaries, by entity, by month and by contract type. Each returns
the number of contracts, their total value and their median value, inside
`{"scope": {...}, "items": [...]}`. They take the date and contract-type filters of
`GET /contracts`, and `scope` narrows to what the numbers cover.** The summary by entity is
described first; the ones by month and by type, which follow the same rules, after it. Built in milestone 2, step 5
(`app/routers/summaries.py`, `app/scope.py`, `SummaryFilters` and `SummaryByEntity` in
`app/schemas.py`).

**Count, total and median, not the mean** (D3, what the data showed: the median contract is
13.5 M COP, the mean 95.9 M). All three are computed by PostgreSQL in one `GROUP BY` query, so
Python receives 81 rows instead of 50,724 contracts.

**Which median.** PostgreSQL has two:

| | `percentile_cont` | **`percentile_disc`** ✅ |
|---|---|---|
| Returns | `double precision`: floating point | `numeric`: exact |
| With an even number of contracts | The average of the two middle values (the textbook median) | The lower of the two: always a real contract's value |
| On this data | Differs for 23 of the 81 entities | |

*Why `percentile_disc`:* money never goes through floating point (D2). For the values
12,345,678,901,234.57 and .58, `percentile_cont` returns .574, neither of them and not exact.
*Trade-off:* with an even count it isn't the textbook median. One entity with two contracts shows
645,300,000 (its smaller contract) instead of 897,650,000 (their average). The field's description
says so.

**Contracts worth 0 count.** The 192 of them, such as loans of property, are real contracts; leaving
them out would make the count lie. They don't move the overall median (13,500,000 either way).

**No pagination.** All 81 entities fit in one response, and the docs say so.

**Filters: the same model as `GET /contracts`.** `SummaryFilters` holds `contract_type`,
`signed_from`, `signed_to`, the date-order check and `extra="forbid"`; `ContractFilters` inherits it
and adds the rest. The rules exist once, so the two endpoints can't drift apart. Entities with no
matching contract are left out, not listed with zeros. *Side effect:* the docs now list the shared
parameters first on `/contracts`.

**`scope` narrows.** The sample's dates are cut to the range asked for, and `contract_type` says
which type was summed (`null` for all). Ask for mid-2023 to March 2024 and `scope` says
2024-01-01 to 2024-03-31, because that's what the numbers cover. The point of `scope` is that the
context travels with the numbers.

**Dates entirely outside the data answer 422,** naming the dates the data covers. A summary of 2023
answered with zeros would read as "nothing was spent in 2023", when 2023 simply isn't loaded.
*Why `GET /contracts` doesn't do the same:* an empty list means "no contracts found here", and
nobody reads it as a measurement; a total of 0 does read as one. Checking there too would cost one
more database read per list request, for no answer that could be misread.

**What the query plan showed.** The summary reads the whole table once, sorts it by entity and
adds up each group: about 41 ms in the database. A summary of everything has to read everything,
so no index can make it skip rows. With a filter, step 7 made the summaries read only the matching
contracts (D2, "Checked in M2 step 7").

### By month (milestone 2, step 6, Dec 12, 2026)

`GET /summaries/by-month`: count, total and median for each month, oldest first, with `scope`.

- **Months follow the Colombian calendar,** from `signed_on` (D2). 520 contracts fall in another
  month in UTC; had the months come from the UTC date, 23 of the 24 monthly counts would be wrong
  (January 2024: 1,513 instead of 1,531).
- **A month is written `"2024-01"`,** as it's read; as text it also sorts in calendar order.
  *Alternative:* the month's first day (`2024-01-01`), a real date, but it suggests a single day.
- **Every month in `scope`'s dates is listed,** even one with no contracts: 0 contracts, a total of
  `0.00`, and a median of `null` (a median of nothing isn't 0). The months come from `scope`, not
  from the data, so they're exactly the ones `scope` says the numbers cover. *Why a 0 is fine here
  and not for 2023:* these months are inside the data, so 0 is a true measurement. A gap in a list
  is easy to miss, and a chart drawn from it would squeeze the gaps together. *Alternative:* list
  only months with contracts, which is what the database returns.
- **One entity at a time:** `entity_id` is a filter of this summary and the one by type (the
  `EntityFilters` model), not of the one by entity, where it would leave one row. An entity that
  isn't in the data answers 404: twenty-four months of zeros would read as "it spent nothing".
  `scope` gained `entity_id` (`null` for every entity).
- **The plan:** the whole table is read, sorted by month and grouped, in about 62 ms. Checked in
  step 7: no index helps a summary of every month, since it needs every contract.

### By contract type (milestone 2, step 6, Dec 12, 2026)

`GET /summaries/by-type`: count, total and median for each contract type, largest total first.
- **It's how clients discover the valid `contract_type` values** (plan item 23, closed): the 17
  names, exactly as the filter matches them. The filter's description points to it. *Alternative:*
  a bare list of names, which only answers "what can I type?".
- **It separates spending from borrowing,** as D3 asked: the 80 bn public credit operation is its
  own row.
- **What it shows:** the largest type by value is *Otro* ("Other"), 1,614 contracts worth 1,630 bn,
  more than the 42,484 service contracts (1,484 bn). Nearly a third of the money sits in a type
  that says nothing about what was bought: a fact about how entities fill in SECOP.
- **One contract has no type.** It said `No Especificado`, which the cleaning now reads as missing
  (D3). It shows as a row with `contract_type` `null`, so the counts still add up to every contract.
  No filter value selects it.

**One place for the summaries' filters.** With three summaries, the filter conditions are written
once (`apply_filters`) and the 404 check once (`entity_must_exist`), in `app/routers/summaries.py`.

**Errors** answered in two shapes when this was built; step 8 gave them one (D9).

---

## D8. CI and the Docker image

**Deployment (decided Dec 20, 2026, built in milestone 4): CI deploys.** When the three jobs pass on
`main`, a fourth publishes the image to GitHub's registry, asks Render to deploy it, then checks the live API.

| Option | Pros | Cons |
|---|---|---|
| **Deploy from CI** ✅ | Nothing goes online without passing the checks, and nobody has to remember to deploy | More to set up: GitHub needs a secret that lets it start a deployment (Render's deploy hook). A mistake on `main` that passes the checks goes online |
| Deploy by hand, with one written command | Nothing to set up between GitHub and Render | Easy to forget, or to deploy something CI never checked |

The first deployment is still made by hand (milestone 4, step 3), so each setting is understood
before CI repeats it.

**Publishing the image (Dec 30, 2026).** The fourth job sends it to GitHub's registry,
`ghcr.io/dfdev3/secop-contracts-api`.

- **The image that was checked is the one published.** The job that checks it saves it, and this one
  uploads that file. Building it again could give a different one. *Trade-off:* about 70 MB passed
  from one job to the other.
- **Its name is its commit,** and is never reused, so it says exactly which code is running. A name
  like `latest` moves with each version. *Trade-off:* every push to `main` leaves an image, even one
  that only changes the docs (plan item 45).
- **No password of ours:** GitHub gives the job a token that ends with it. Only this job can write to
  the registry. *Alternative:* publishing from our machine needs a long-lived personal token.
- **The image is public,** so Render downloads it without a password. It holds the API's code, already
  public, and no secrets.

### CI (milestone 3, step 3, Dec 19, 2026)

**Choice: GitHub Actions, on every push, in three jobs that run at the same time,** and since
milestone 4 a fourth that publishes the image (above)
([.github/workflows/ci.yml](../.github/workflows/ci.yml)). They take about 10, 30 and 40 seconds.

| Job | What it runs |
|---|---|
| Linter and formatting | `ruff check` and `ruff format --check` |
| Tests and data checks | PostgreSQL 17 next to the job; all the tests, which build the database with every migration; then the README's own commands on a tiny sample: migrate, import, `check_data` |
| Docker image (step 5) | Builds the image, starts it next to a database and sends it real requests (below) |

*Alternatives:* GitLab CI or CircleCI do the same, but the code is on GitHub, and its standard
machines are free for public repositories. Checks that run before each commit on our own machine
(pre-commit hooks) are faster to answer, but can be skipped and can't show that the project works on
another machine.

**What data the checks run on:**

| Option | Pros | Cons |
|---|---|---|
| **A tiny made-up sample in the repository** ([tests/sample/](../tests/sample/README.md)) ✅ | Always the same, loads in seconds, includes the awkward cases on purpose | Shows that the commands work, not that the real data is good |
| A fresh download | Checks the real data | CI would fail whenever datos.gov.co is down, with nothing wrong in our code |

The real data is checked by the same command after each real import.

- **Every problem in one push.** The jobs are separate, and the data checks run even if a test
  failed.
- **Actions are pinned to an exact commit,** since a version tag can be moved to other code.
  *Trade-off:* they don't update themselves.
- **The three jobs can only read the code,** and need no secrets: their database disappears with them.
- **`uv.lock` has to match `pyproject.toml`,** or the run fails instead of installing other versions.
- **It reports, it doesn't block.** A failing push to `main` gets a ✗ but still goes in. Enough for
  one person; a team would require CI to pass before merging.
- **We checked that it can fail.** One commit broke it on purpose (an unused import, and a contract
  signed outside the sample's dates): the linter, the tests and the data checks each failed. The next
  commit undoes it.

### The Docker image (milestone 3, step 5, Dec 20, 2026)

**Choice: one image with only the API in it** ([Dockerfile](../Dockerfile)), 70 MB compressed. The same
image runs on our machine, in CI and, from milestone 4, on Render (D7). Only its settings change.

| What goes in | Pros | Cons |
|---|---|---|
| **Only the API** ✅ | Smaller, and less code within reach of the internet | Migrations, the import and the key command run from our machine, against the cloud database |
| Also the migrations and scripts | Those could run in the cloud too | Carries tools the API never uses to answer a request |

The sample is loaded once and migrations are rare, so running them from our machine is enough. Their
libraries (`alembic`, `httpx`) are in a group of their own in `pyproject.toml`, `data`, which the image
leaves out.

**How it's built:**

- **In two stages.** The first installs the libraries, with the exact versions of `uv.lock`. The
  second copies only the result, so the installer isn't in the image.
- **Libraries before code.** Docker repeats only the steps after the first change, and our code
  changes far more often than the libraries.
- **Nothing gets in unless it's listed** (`.dockerignore`). A list of what to leave out could forget a
  secret.
- **The API runs as a user who can't change anything,** not even its own code.
- **On `python:3.13-slim`.** *Alternative:* Alpine is smaller, but uses a different C library, so some
  packages behave differently or have to be compiled. *Trade-off:* the tag isn't pinned to an exact
  copy, so two builds months apart can differ. In exchange, each build gets that day's security fixes
  (plan item 42).

**How it starts** ([start.sh](../start.sh)):

- **Without `DATABASE_URL` it doesn't start, and says why.** The code's default is the local database.
  In the cloud that default would start normally and answer 503 to everything, which is harder to
  understand.
- **The port comes from `PORT`,** which the host sets.
- **Told to stop, it finishes the open requests,** for up to 8 seconds. Render ends it by force
  after 30 ([Render deploys](https://render.com/docs/deploys)).
- **It believes the header that says a request came over HTTPS.** The host receives HTTPS and passes
  the request on as HTTP. Without this, `/contracts/` redirected to an `http://` address, where some
  clients would have sent their key unencrypted. *Trade-off:* anyone who reaches the container without
  going through the host could fake that header. Nothing but redirects depends on it.

**What CI checks.** The tests run the code on a machine with every library, so they can all pass while
the image is broken: a library missing from it, a wrong start command. So CI starts the image with
Docker Compose, loads the tiny sample, and checks that:

- the API reaches its database, refuses a request without a key, and answers one with a key
  (`scripts/check_api.py`, which can be pointed at the deployed API too);
- redirects stay on HTTPS;
- it stops by itself, and doesn't start without a database address.

Each check was seen to fail, by breaking the image in six ways on purpose. On `main`, CI then
publishes that same image (above).

---

## Free-tier facts (checked Dec 20, 2026)

Checked again on the official pages before creating any account. Free plans change:
check again before relying on a number. None of the Google pages shows a date; Neon's do.

**Render, free plan.** Read on its pages the same day; they show no date. Details in D7.

| Limit | Free | When it's reached |
|---|---|---|
| Running time | 750 instance hours a month per workspace; a stopped service uses none | Free services suspended until the next month |
| Data sent | 5 GB a month | Without a card: suspended until the next month |
| Size | 512 MB of memory, 0.1 CPU, one copy | |
| Idle | Stops after 15 minutes without traffic; about a minute to start | |
| Builds | 500 minutes a month | Without a card, no new builds until the next month |

**Google Cloud, no longer used (D7):** kept for reference. Every free amount below is per month.
Cloud Run's and the registry's are shared by every project on one billing account; Logging's is per
project. All of them need a billing account with a card.

| Service | What we use it for | Free each month | Beyond that |
|---|---|---|---|
| Cloud Run, request-based billing | Running the API | 2 million requests, 180,000 vCPU-seconds, 360,000 GiB-seconds, in every region we'd consider. 1 GiB of data sent out within North America | Charged per use. A copy kept always running (minimum instances) is charged for its idle time: we keep none |
| Artifact Registry | Storing the image | 0.5 GiB of storage. Moving the image to Cloud Run in the same region is free | About $0.10 per GiB-month. Each deployment adds an image, so old ones must be deleted |
| Secret Manager | The database's address | 6 active secret versions, 10,000 reads | $0.06 per extra version a month; $0.03 per 10,000 reads |
| Cloud Logging | The API's logs | 50 GiB per project, kept 30 days | $0.50 per GiB |

Sources: [Cloud Run pricing](https://cloud.google.com/run/pricing),
[Cloud Run locations](https://cloud.google.com/run/docs/locations),
[Artifact Registry pricing](https://cloud.google.com/artifact-registry/pricing),
[Secret Manager pricing](https://cloud.google.com/secret-manager/pricing),
[Cloud Logging pricing](https://cloud.google.com/stackdriver/pricing).

**Neon, Free plan** (pages updated Dec 14–19, 2026): no credit card, and not a trial.

| Limit | Free | When it's reached |
|---|---|---|
| Storage | 1 GB per project, 20 GB per account (ours: 58 MB, just loaded) | Writes fail; reads still work |
| Compute | 100 CU-hours per project. A CU-hour is one hour of a 1-CU compute; a smaller one uses less: ours, at 0.25 CPU, can run 400 hours, about 17 days without a pause | The database is **suspended until the next month** |
| Data sent out | 5 GB per project. Everything the API reads from Neon counts, since it crosses the internet | Suspended until the next month |
| Scale to zero | After 5 minutes idle; can't be turned off | |
| PostgreSQL | 14 to 19; new projects default to 18. We choose 17, like local and CI | The version and the region can't be changed later: only a new project and a copy |

Nothing is deleted when a limit is reached. **Neon runs only on Amazon's cloud** (AWS): it no longer
creates projects on Azure, and never offered Google Cloud. Its regions near Colombia are N. Virginia
(`aws-us-east-1`), Ohio (`aws-us-east-2`) and São Paulo (`aws-sa-east-1`). Sources:
[Neon plans](https://neon.com/docs/introduction/plans), [Neon pricing](https://neon.com/pricing),
[Neon regions](https://neon.com/docs/introduction/regions),
[Postgres versions](https://neon.com/docs/postgresql/postgres-version-policy).

**Not checked again**, since D7 is decided: Supabase (500 MB, paused after a week with too little
activity) and Aiven (1 GB, may be powered off), as of Nov 11, 2026.

**Google Cloud signup:** new accounts may be asked for a prepayment or card verification before the
free tier applies.
