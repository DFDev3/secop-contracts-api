# Plan: SECOP Contracts API

What is built, what comes next, and what has been deliberately left for later. The reasons behind
each decision are in the [design note](design-note.md); this document only tracks the work.

Last updated: Dec 30, 2026.

## Where things stand

| Milestone | Content | State |
|---|---|---|
| 1 | Data and foundations | ✅ Done (Dec 3, 2026) |
| 2 | The core API | ✅ Done (Dec 17, 2026) |
| 3 | Tests, CI, authentication and Docker | ✅ Done (Dec 20, 2026) |
| 4 | Deployment | 🚧 Steps 1 and 2 of 6 done |
| 5 | A small demo page | Not started |

**Next:** milestone 4, step 3 (the first deployment, by hand).

## How the work is organized

A milestone is broken into steps, and a step into batches. A batch is one small, coherent piece
(usually one file or one idea) that is built, checked and explained before the next one starts.
Each batch is its own commit, made and pushed as soon as it is built and its checks pass, so its date
is the day the work was done. The explanation follows, and any change it leads to is a new commit. The
last batch of a step is its documentation. The step is then reviewed as a whole, and only then does
the next one begin. (Until milestone 2, each step was one commit.)

Anything noticed along the way that belongs to a later step goes into "Deferred work" below, so it
is planned and not just remembered.

---

## Milestone 1: data and foundations ✅

The sample loads into PostgreSQL with one command and passes its data checks. The design note
numbers the last three steps (6 to 8); the earlier ones are listed here by what they delivered.

| Delivered | Date | Design note |
|---|---|---|
| README, license, and the design note with decisions D1–D4 and D7 | Nov 11, 2026 | all |
| Python project with `uv`: dependencies, lockfile, ruff, pytest | Nov 11, 2026 | D1 |
| Local PostgreSQL in Docker; settings from environment variables | Nov 11, 2026 | D7 |
| Step 6: the schema (`entities`, `contracts`) and the first migration | Nov 19, 2026 | D2 |
| Step 7: the import script and the cleaning rules; first load | Nov 29, 2026 | D3 |
| Step 8: data checks, and what the loaded data showed | Dec 2–3, 2026 | D3 |
| `signed_on`, the Colombian calendar day, as a generated column | Dec 4, 2026 | D2 |

Result: 50,724 contracts from 81 entities, 0 rows rejected.

---

## Milestone 2: the core API ✅

| Step | Content | State |
|---|---|---|
| 1 | Application skeleton: the app, routers, one database session per request, health endpoints | ✅ Done (Dec 8, 2026) |
| 2 | Response schemas and `GET /contracts/{id}` | ✅ Done (Dec 8, 2026) |
| 3 | `GET /contracts` with filters: entity, date range, amount, contract type | ✅ Done (Dec 8, 2026) |
| 4 | Cursor pagination (`app/pagination.py`, D4) | ✅ Done (Dec 12, 2026) |
| 5 | `GET /summaries/by-entity`, with the `scope` object | ✅ Done (Dec 12, 2026) |
| 6 | `GET /summaries/by-month`, and `GET /summaries/by-type` (item 23) | ✅ Done (Dec 12, 2026) |
| 7 | `EXPLAIN` on every endpoint's query; add an index only where one is shown to be needed | ✅ Done (Dec 13, 2026) |
| 8 | Error responses and logging (D9) | ✅ Done (Dec 17, 2026) |

### Step 1, as built

| Batch | Content |
|---|---|
| 1 | `app/main.py` and `GET /health` |
| 2 | `get_session` in `app/db.py`: one database session per request |
| 3 | `GET /health/ready`: runs `SELECT 1`, answers 503 when the database can't be reached |
| 4 | README ("Run it locally") and design note |
| Extra | A 10-second timeout on new database connections |
| Extra | This plan, split out of the design note |

Checked by hand against a running server; there are no automated tests yet (see "Deferred work").

### Step 2, as built

| Batch | Content |
|---|---|
| 1 | `app/schemas.py`: the JSON shape of a contract and its entity; money as text |
| 2 | `Contract.entity`, a relationship in `app/models.py`; loading it in the same query |
| 3 | `GET /contracts/{id}` in `app/routers/contracts.py`, with a 404 for an unknown ID; moments always written in UTC |
| 4 | Design note (D11, and supplier names in D2), this plan |

Two items were raised and closed inside the step: how moments are written (always UTC, D11), and
recording that suppliers' names are published (D2). One was raised and deferred: item 20 (closed in step 8).
Checked by hand; no automated tests yet.

### Step 3, as built

| Batch | Content |
|---|---|
| 1 | `GET /contracts`: the newest contracts inside `{"items": [...]}`, with `limit` |
| 2 | Filters by `entity_id` and `contract_type`; unknown query parameters refused with a 422 |
| 3 | Filters by signing day (`signed_from`, `signed_to`) and by value (`min_value`, `max_value`); ranges the wrong way round refused |
| 4 | Design note (D12), this plan |

One item was raised and closed inside the step: what an unknown query parameter does (refused,
D12). Four were raised and deferred: items 10 (widened), 22, 23 and 24 below. Checked by hand
against direct SQL queries; no automated tests yet.

### Step 4, as built

| Batch | Content |
|---|---|
| 1 | `app/pagination.py`: a position (signing moment and ID) to a token and back; unreadable tokens refused |
| 2 | `GET /contracts` takes `cursor` and returns `next_cursor`; one extra row tells whether there is a next page |
| 3 | Edge cases checked: every page walked against SQL, a shared signing moment, a contract added mid-way, a cursor reused with other filters, damaged and hand-made cursors |
| 4 | Design note (D4), this plan |

One item was raised and closed inside the step: whether the cursor should protect itself (no: it
is a position, not a guarantee, D4). Two were deferred: item 31 (signing it) and item 32 (its
tests). Checked by hand against direct SQL; no automated tests yet.

### Step 5, as built

| Batch | Content |
|---|---|
| 1 | The `imports` table, filled by the import; the `Scope` schema and `get_scope` (`app/scope.py`) |
| 2 | `GET /summaries/by-entity` (`app/routers/summaries.py`): count, total and median per entity, with `scope` |
| 3 | Date and contract-type filters, shared with `GET /contracts`; `scope` narrowed to them; dates outside the data refused |
| 4 | Design note (D3, D13), this plan, README |

Four items were raised and closed inside the step: where `scope` comes from (an `imports` table,
D3), which median (`percentile_disc`, D13), what `scope` says when filtered (narrowed, D13), and
why `/contracts` doesn't refuse dates outside the data (D13). Three were deferred: items 33, 34 and
35. Checked by hand against direct SQL; no automated tests yet.

### Step 6, as built

| Batch | Content |
|---|---|
| 1 | `GET /summaries/by-month`: months on the Colombian calendar, written `YYYY-MM`; an `entity_id` filter; `scope` gained `entity_id` |
| 2 | Every month in `scope`'s dates listed, empty ones as zeros; an unknown entity answers 404 |
| 3 | `GET /summaries/by-type`, which lists the valid contract types (item 23); the summaries' filters written once |
| 4 | Design note (D13, and the December finding in D3 corrected), this plan, README |

Four items were raised and closed inside the step: how a month is written, what an empty month
shows, what an unknown entity answers (all D13), and the December finding, corrected in D3.
Closed by the step: items 5, 7 and 8 (median, `scope`, and the data scope in every endpoint's
description) and item 23 (by type). One was deferred: item 36. Checked by hand against direct
SQL; no automated tests yet.

### Step 7, as built

| Batch | Content |
|---|---|
| 1 | `scripts/explain_queries.py`: every endpoint's real SQL under `EXPLAIN ANALYZE`; rows read against rows returned |
| 2 | Date filters as ranges of `signed_at` (`app/days.py`), so the date index serves them; compared with an index on `signed_on` |
| 3 | An index on `contract_type` (`ix_contracts_type_signed`, a migration); an index on `value` measured and not added |
| 4 | Design note (D2 indexes, D3, D12, D13), this plan, README |

Two items were raised and closed inside the step: which fix for calendar-day queries (a `signed_at`
range, D2) and whether `contract_type` needs an index (yes, D2). Closed by the step: item 10.
Item 16 was narrowed: the index on `value` is measured and not added. One was deferred: item 37.
Checked against the previous behaviour on every day of the data, by hand; no automated tests yet.

### Step 8, as built

| Batch | Content |
|---|---|
| 1 | `app/errors.py`: every error as Problem Details (RFC 9457), in the responses and the docs |
| 2 | `app/logs.py`: one JSON line per request on stdout, and a request ID returned in `X-Request-ID` |
| 3 | 503 on every endpoint when the database can't be reached, 500 for a bug, the cause logged; parameters limited to what their columns hold |
| 4 | Time limits on queries and on connections whose other end has vanished (`app/db.py`) |
| 5 | Design note (D9), this plan, README |

Closed by the step: items 1, 2, 20, 26, 34 and 38 (bad values that answered 500, found in batch 1).
Items 6 and 9, built in earlier steps, left the list too. Deferred: items 39 and 40, and the
frozen-database case, added to item 16. Checked by hand on a running server, with the database
stopped and restarted; no automated tests yet.

---

## Milestone 3: tests, CI, authentication and Docker ✅

| Step | Content | Deferred items | State |
|---|---|---|---|
| 1 | Testing approach (D6) and the first tests: cleaning rules, the newest-version rule, cursors, Colombian days | 22, 24, 25, part of 32, 35 and 37 | ✅ Done (Dec 17, 2026) |
| 2 | Endpoint tests: what milestone 2 checked by hand | 3, 36, 40, the rest of 32, 35 and 37 | ✅ Done (Dec 19, 2026) |
| 3 | CI with GitHub Actions (D8): the linter, the migrations, the tests and the data checks on every push | 12, 41 | ✅ Done (Dec 19, 2026) |
| 4 | API-key authentication (D5): an `X-API-Key` header, only a hash of each key stored, a script to create keys; docs and health endpoints stay public | 17 | ✅ Done (Dec 19, 2026) |
| 5 | The API's Docker image (D8), which CI builds, starts and sends real requests to | | ✅ Done (Dec 20, 2026) |

**Why this order.** Tests come first because everything after them changes code that only hand
checks protect. CI comes before authentication so the biggest change is checked on every push. The
image comes last because it packages the finished API, which milestone 4 deploys.

### Step 1, as built

| Batch | Content |
|---|---|
| 1 | pytest set up, `httpx2`, warnings as errors; tests for the cursors |
| 2 | The cleaning rules as tables (`docs/cleaning/`), and tests that read them |
| 3 | `No Especificado` as a missing value; four gaps closed in the import; `/summaries/by-type` can show contracts with no type; sample reloaded |
| 4 | The test database (`tests/conftest.py`), and tests for Colombian days, the import and the migrations |
| 5 | Design note (D6, D3, D13), this plan, README |

Closed by the step: items 22, 24 and 25. Partly done: 32, 35 and 37, reworded to what is left.
Raised and closed inside the step: the four import gaps (D3).

### Step 2, as built

| Batch | Content |
|---|---|
| 1 | A test client and a database that can't be reached (`tests/conftest.py`); the health endpoints, one contract, the 503, connections given back |
| 2 | `GET /contracts`: filters, refusals, pages |
| 3 | The three summaries and their `scope` |
| 4 | The error shape, what it hides from the client, the log's fields, the request ID, the query time limit |
| 5 | Coverage (`pytest-cov`); design note (D6), this plan, README |

Closed by the step: items 3, 32, 35, 36, 37 and 40, so almost everything milestone 2 checked by
hand now has a test. What the tests still don't cover is listed in D6. One was deferred: item 41.

### Step 3, as built

| Batch | Content |
|---|---|
| 1 | Tests for the import's safety rules: too many rejected rows, files that don't match the manifest, retries |
| 2 | A tiny made-up sample (`tests/sample/`) and the import's `--from-dir`; tests for every data check; a download that finds nothing keeps the previous one; `check_data` reads the slice from the database |
| 3 | The workflow (`.github/workflows/ci.yml`): linter, formatting and tests on every push |
| 4 | The data checks in the workflow, one failure on purpose, the README badge |
| 5 | Design note (D8, D6, D3), this plan, README |

Closed by the step: items 12 and 41. Item 28 (the pgvector image) moved to Project 4.
Raised: item 42 (automatic updates). Since CI only
runs on a push, batches 3 to 5 were built on a branch, `ci`, and merged at the end.

### Step 4, as built

| Batch | Content |
|---|---|
| 1 | The key and its hash (`app/auth.py`), and the `api_keys` table |
| 2 | `scripts/api_keys.py`: create, list and revoke |
| 3 | The check on every endpoint that returns data (401); `key_id` in the request log; keys in a URL covered in the logs |
| 4 | 60 requests a minute per key (`app/limits.py`, 429) |
| 5 | Design note (D5, D6, D9, D10), this plan, README |

Closed by the step: item 17 (the demo page gets a key of its own, treated as public).
Raised: items 43 and 44.
Found while reviewing step 3: CI cancelled a commit's run when a newer commit followed, so now each
one runs to the end.

### Step 5, as built

| Batch | Content |
|---|---|
| 1 | The image (`Dockerfile`, `.dockerignore`), with only the API; `alembic` and `httpx` in a group of their own |
| 2 | `start.sh`: the port from outside, a clean stop, no start without `DATABASE_URL`, redirects that stay on HTTPS; the API as an optional Docker Compose service |
| 3 | `scripts/check_api.py`, and a CI job that builds the image, starts it and sends it real requests |
| 4 | Design note (D8, D6, D1), this plan, README |

Item 42 (automatic updates) now covers the Dockerfile too.

## Milestone 4: deployment

The API on Render's free plan and the database on Neon's free plan, neither with a card (D7),
deployed by CI (D8). Until Dec 20, 2026 the API's host was to be Google Cloud Run; Google requires a
card even for its free tier, so it was dropped before anything was deployed.

| Step | Content | Deferred items | State |
|---|---|---|---|
| 1 | Accounts and limits: check the free limits again; the Render account, and the Neon project in the region closest to Render's; [`docs/deployment.md`](deployment.md), a record of every setting | 14, 29 | ✅ Dec 24, 2026 |
| 2 | The database on Neon: its direct address, the migrations, the sample loaded from the files already downloaded, `check_data`, a read-only user for the API, and the API's image checked on it | 39 (database part), 48 | ✅ Dec 25, 2026 |
| 3 | The first deployment, by hand: CI publishes the image to GitHub's registry once the three jobs pass on `main`; the Render web service from that image, with the database address as a secret setting, its region, its health check and its stop time; keys kept out of its logs; the first real key; `scripts/check_api.py` against the real address, waiting longer than its 30 seconds, since Render takes about a minute to start | 39, 43, 44 | 🚧 Image published |
| 4 | Deploying from CI: once the image is published, CI asks Render to deploy it (a deploy hook, kept as a GitHub secret) and checks the live API | 45 | |
| 5 | Measuring and tuning: the slow first request after an idle period, the connection time limit, the README's note about it, automatic updates, protecting the monthly data allowances of Neon and Render | 4, 13, 42, 46, 49 | |
| 6 | Design note (D7, D8), this plan, README with the live address | | |

**Why this order.** The limits are checked before any account exists. The database comes before
the API, which can't answer anything without it. Deploying by hand comes before automating it, so
each setting is made and understood once, and step 4 copies settings that are known to work.

**Who does what.** Creating accounts and entering payment details is yours: I prepare each step and
record the result. The database's address and other secrets never go through the chat: they are set
as environment variables, as Render's secret settings, or as GitHub secrets.

**Left from the Google plan:** a Google Cloud project, `secop-contracts-api`, created on Dec 20, 2026,
with no billing account linked and nothing in it, and `gcloud` installed on the development machine.
Both can be removed; neither costs anything.

## Milestone 5: a small demo page

One static page that uses the API, so a visitor can see the project work without writing a
request (design note D10). It comes last, after the API is finished, tested and deployed.

- Plain HTML and JavaScript: no framework and no build step.
- It uses an API key of its own, which anyone can see (D5).
- A search box with filters, a results list with a "Load more" button, and one chart of spending
  by month.
- **Changing a filter resets the cursor.** A cursor is only a position: kept across a filter change,
  it would silently skip results (D4).
- Served by the API itself, so the page and the API share one address.
- **Limit: about two days of work.** It is a demo client, not a frontend showcase, and the README
  says so.

---

## Deferred work

Things that are known to be needed and are not built yet. This is the only list of them: the
design note explains decisions and points here for anything still to do. Each item has a place in
the plan, so it is picked up when that step starts. When an item is done, it moves out of this
list and into the step that built it.

### Found while building

| # | Item | Why it matters | Planned for | Found |
|---|---|---|---|---|
| 4 | Revisit the 10-second connection timeout | The value is an estimate. Too short turns a slow wake-up into a false 503; too long keeps clients waiting | M4, once the cold start is measured | M2 step 1 |
| 27 | Raw pages saved as one JSON row per line (`.jsonl`) | BigQuery can't load a JSON array, so Project 2 needs this if it reuses this extractor | Before Project 2 | Roadmap |
| 28 | The local database image with pgvector (`pgvector/pgvector:pg17`, the same PostgreSQL) | Project 4 needs it for embeddings. Moved from M3: nothing uses it yet, CI and local development already match on `postgres:17`, and changing the image may mean reloading the sample | Project 4 | Roadmap |
| 29 | Record every manual cloud setting while deploying | It becomes the specification for the Terraform experiment. Started in [`deployment.md`](deployment.md); each step of M4 adds its settings | M4, until its last step | Roadmap |
| 30 | A deterministic tie-breaker for two copies of a contract with the same last-updated date | The current rule ("the copy seen last wins", `is_newer` and `newest_wins` in the import) depends on the order rows arrive in, which dbt and Spark don't have | Settled in Project 2; adopted here if it differs | Roadmap |
| 31 | Sign the cursor (HMAC with a secret key) and add a fingerprint of the filters, so a damaged, forged or reused cursor answers 422 | Today a cursor is only a position: any cursor still returns correct public data, just starting elsewhere, so protecting it isn't worth a secret key. That stops being true if the API ever serves private data or per-user results | Only if the API gains private data or logins | M2, step 4 |
| 33 | The import refuses to load a slice different from the last recorded import, unless told to clear the tables first | An import adds and updates but never deletes, so loading another slice into the same database would leave the old contracts, and `scope` would describe only the newer slice. Today the sample is fixed and `check_data` fails on contracts outside the slice; this would make the mistake impossible rather than documented. The tiny sample in `tests/sample/` is one more set of files that could be loaded by mistake | Not placed yet: only if the API ever loads another slice | M2 step 5 |
| 39 | A request time limit at the host, if it offers one. (Its first half, Neon's direct address, is done: a 20-second query was stopped at 5.1 s) | A limit at the host answers the client even when the database is frozen | M4 | M2 step 8 |
| 42 | Dependabot: grouped monthly pull requests that update the libraries, the pinned GitHub Actions and the Dockerfile (Python and uv), tested by CI. Also rebuild the image now and then | Versions are fixed on purpose (`uv.lock`, actions pinned to a commit), so security fixes don't arrive on their own. Fixes published under the same Python image tag don't raise a pull request: they arrive only when the image is rebuilt | M4, before the API goes public | M3 steps 3 and 5 |
| 43 | Keep API keys out of the host's own request logs. Render's free plan keeps none ([its docs](https://render.com/docs/logging): they start with the Pro plan). Confirm it on the running service | A host may record every request's full URL, outside our code. Our log covers a key sent in the URL by mistake; the host's doesn't | M4 | M3 step 4 |
| 44 | Keep the API to one copy | Each copy counts requests on its own, so with three copies a key could make 180 requests a minute, not 60. Render's free plan can't run more than one (its form says so). Look at it again if the plan ever changes | M4 step 3 | M3 step 4 |
| 45 | Delete old images from GitHub's registry, keeping the last few, if its storage terms make it necessary | Each deployment stores a new image. The price: an old version can't be taken from the registry, only rebuilt from its commit | M4 step 4 | M4 step 1 |
| 46 | Protect the monthly data allowances: a daily quota per key, or a lower limit for the public key | Everything the API reads from Neon counts toward Neon's 5 GB a month, and everything it sends counts toward Render's 5 GB. A full page of 100 contracts is about 120 KB (measured Dec 25, 2026), so one key at 60 requests a minute could use up Render's in about half a day, and that service would stop until the next month. The price: a second counter, which also starts again when the server restarts. Measure real sizes first | M4 step 5, before the demo page's public key | M4 step 1 |
| 47 | Get the API's logs into BigQuery | Project 4 queries them there. Cloud Run's logs could have gone there directly; Render keeps them in its own log view, so they need a way out. Which one is decided then, since Render's options may change | Project 4 | M4 step 1 |
| 49 | Compress the API's answers (gzip), when the client accepts it | A page of 100 contracts goes from 122 KB to 15 KB (measured), so Render's 5 GB a month last about eight times longer. The price: some of Render's 0.1 CPU for each answer. It changes nothing in what the API reads from Neon, so item 46 is still needed | M4 step 5 | M4 step 2 |

### Already promised in the design note

Commitments the design note makes about later work, collected here so they aren't lost in it.

| # | Item | Planned for | Design note |
|---|---|---|---|
| 13 | README mentions the slow first request after an idle period | M4 | D7 |
| 15 | Architecture diagram | Not placed yet | D1, structure |
| 16 | Scale note: sync versus async, files by feature, `COPY` for bulk loads, and an index on `value` (measured in M2 step 7 and not added on the sample: it only helps a search by amount alone that matches few contracts), and a frozen database whose network still answers, which no time limit covers (M2 step 8) | Not placed yet | D1, D2, D3, D9 |

---

## Beyond this project

This is the first of four projects that share the same dataset; the [roadmap](roadmap.md) lists
all four and the experiments after them. Project 1's scope doesn't change: the API stays on the
sample, and the full dataset (5.7 million rows) goes to BigQuery in Project 2, not into this
database.

Decisions here that the later projects depend on are tracked with the rest of the deferred work,
as items 27 to 30: `.jsonl` raw pages, the pgvector image, recording cloud settings, and a
deterministic tie-breaker for duplicate contracts.
The JSON logs (item 26, D9) and the cleaning rules as tables (item 25, D6) are built.
