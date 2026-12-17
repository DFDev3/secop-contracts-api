# Plan: SECOP Contracts API

What is built, what comes next, and what has been deliberately left for later. The reasons behind
each decision are in the [design note](design-note.md); this document only tracks the work.

Last updated: Dec 17, 2026.

## Where things stand

| Milestone | Content | State |
|---|---|---|
| 1 | Data and foundations | ✅ Done (Dec 3, 2026) |
| 2 | The core API | ✅ Done (Dec 17, 2026) |
| 3 | Tests, CI, authentication and Docker | Next: 5 steps planned |
| 4 | Deployment | Not started |
| 5 | A small demo page | Not started |

**Next:** milestone 3, step 1 (the testing approach and the first tests).

## How the work is organized

A milestone is broken into steps, and a step into batches. A batch is one small, coherent piece
(usually one file or one idea) that is built, checked and explained before the next one starts.
Each batch is its own commit, made once it has been explained and accepted. The last batch of a step
is its documentation. The step is then pushed and reviewed as a whole, and only then does the next
one begin. (Until milestone 2, each step was one commit.)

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

## Milestone 3: tests, CI, authentication and Docker

| Step | Content | Deferred items | State |
|---|---|---|---|
| 1 | Testing approach (D6) and the first tests: cleaning rules, the newest-version rule, cursors, Colombian days | 22, 24, 25, part of 32 and 37 | Next |
| 2 | Endpoint tests: what milestone 2 checked by hand | 3, 35, 36, 40, the rest of 32 and 37 | |
| 3 | CI with GitHub Actions (D8): the linter, the migrations, the tests and the data checks on every push | 12, 28 | |
| 4 | API-key authentication (D5): an `X-API-Key` header, only a hash of each key stored, a script to create keys; docs and health endpoints stay public | 17 | |
| 5 | The API's Docker image (D8), built by CI too | | |

**Why this order.** Tests come first because everything after them changes code that only hand
checks protect. CI comes before authentication so the biggest change is checked on every push. The
image comes last because it packages the finished API, which milestone 4 deploys.

To settle at the start of each step:
- **Step 1:** which database the tests run against.
- **Step 3:** what data `check_data` runs on in CI: made-up contracts or a fresh download.
- **Step 4:** whether each key has a usage limit. And check that a key sent in the URL by mistake
  doesn't end up in the logs, which include query strings (D9).

## Milestone 4: deployment

Not broken into steps yet. What it has to cover:

- The API on Google Cloud Run and the database on Neon's free plan (D7).
- The rest of D8.
- Measuring the cold start: Neon waking up plus Cloud Run starting a container.

## Milestone 5: a small demo page

One static page that uses the API, so a visitor can see the project work without writing a
request (design note D10). It comes last, after the API is finished, tested and deployed.

- Plain HTML and JavaScript: no framework and no build step.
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
| 3 | Automated tests for steps 1 to 3: both health endpoints, the 503, that a session is closed after a failed request, `GET /contracts/{id}` (found, not found), that moments come out in UTC whatever the connection's time zone, and `GET /contracts`: each filter, filters combined, the Colombian-day edge (signed late on a month's last day), and every refusal (unknown parameter, bad value, range the wrong way round) | Everything so far was checked by hand and could break without anyone noticing | M3 (testing, D6) | M2 steps 1–3 |
| 4 | Revisit the 10-second connection timeout | The value is an estimate. Too short turns a slow wake-up into a false 503; too long keeps clients waiting | M4, once the cold start is measured | M2 step 1 |
| 17 | Decide how the public demo page authenticates | The endpoints will require an API key, and anything a browser page sends is visible to whoever opens it, so the page can't hold a secret key. One option: a public demo key with tight limits | M3, with the API-key decision (D5) | Planning M5 |
| 22 | Use `httpx2` for the test client | FastAPI's test client warns that using it with `httpx` is deprecated and asks for `httpx2`. Only a warning today, but it would be the first thing met when writing tests | M3 (testing, D6) | M2 step 3 |
| 24 | Treat `No Especificado` as a missing value in the cleaning rules, and reload | One contract has this contract type. The cleaning turns `No Definido` into NULL but doesn't know this placeholder. Check the other category columns for more of them at the same time | Before the first load into Neon (M4), ideally with the cleaning tests in M3 | M2 step 3 |
| 25 | Write the cleaning rules down as a table (field, rule, example in and out), and build the cleaning tests from the same examples | Projects 2 and 3 clean the same data and can reuse the rules and their examples | M3, with the tests | Roadmap |
| 27 | Raw pages saved as one JSON row per line (`.jsonl`) | BigQuery can't load a JSON array, so Project 2 needs this if it reuses this extractor | Before Project 2 | Roadmap |
| 28 | The local database image with pgvector (`pgvector/pgvector:pg17`, the same PostgreSQL) | CI and local development then match when Project 4 adds embeddings | M3, with CI | Roadmap |
| 29 | Record every manual cloud setting while deploying | It becomes the specification for the Terraform experiment | M4 (D8) | Roadmap |
| 30 | A deterministic tie-breaker for two copies of a contract with the same last-updated date | The current rule ("the copy seen last wins", `is_newer` and `newest_wins` in the import) depends on the order rows arrive in, which dbt and Spark don't have | Settled in Project 2; adopted here if it differs | Roadmap |
| 31 | Sign the cursor (HMAC with a secret key) and add a fingerprint of the filters, so a damaged, forged or reused cursor answers 422 | Today a cursor is only a position: any cursor still returns correct public data, just starting elsewhere, so protecting it isn't worth a secret key. That stops being true if the API ever serves private data or per-user results | Only if the API gains private data or logins | M2, step 4 |
| 32 | Automated tests for step 4: the cursor round trip (moment to the microsecond), unreadable cursors refused with a 422, walking every page of a filtered search against SQL (nothing repeated or missing), `next_cursor` `null` on the last page (including when the count equals `limit`), and contracts sharing a signing moment | The checks so far were by hand. The round trip and the page walk are exactly what a later change could break silently | M3 (testing, D6) | M2 step 4 |
| 33 | The import refuses to load a slice different from the last recorded import, unless told to clear the tables first | An import adds and updates but never deletes, so loading another slice into the same database would leave the old contracts, and `scope` would describe only the newer slice. Today the sample is fixed and `check_data` fails on contracts outside the slice; this would make the mistake impossible rather than documented | Not placed yet: only if the API ever loads another slice | M2 step 5 |
| 35 | Automated tests for step 5: the import records itself (and only when it finishes), `scope` from the latest import and the 503 with none, the summary against SQL (count, total, median, order), each filter, `scope` narrowed to the filters, the 422 for dates outside the data, and that `/contracts` keeps its refusals after sharing the filters model | Checked by hand so far. The median and the narrowed `scope` are easy to break without noticing | M3 (testing, D6) | M2 step 5 |
| 36 | Automated tests for step 6: monthly figures against SQL, a contract signed in the evening of a month's last day counted in that month, empty months filled from `scope`'s dates (at the edges too), the 404 for an unknown entity, the summary by type against SQL, and that every listed type works as a `contract_type` filter | Checked by hand so far. The month boundary and the filled months are the parts a later change could break silently | M3 (testing, D6) | M2 step 6 |
| 37 | Automated tests for step 7: a contract signed at 23:59 and at 00:00 Colombian time on a range's edges is in or out as expected, with the connection set to another time zone too; `signed_to` far in the future (`9999-12-31`) doesn't fail; and, optionally, that the list filtered by an old month or a rare type reads a small number of rows (from `EXPLAIN`) | The `signed_at` range must keep meaning "the Colombian day", and nothing checks that the indexes keep being used | M3 (testing, D6) | M2 step 7 |
| 39 | Use Neon's direct address, not the pooled one, and set Cloud Run's request time limit | The time limit on queries is set when a connection opens, which Neon's pooler doesn't accept. Cloud Run's limit answers the client even when the database is frozen; its default is minutes long | M4 | M2 step 8 |
| 40 | Automated tests for step 8: the error shape for each kind of error (unknown URL, 404, 422 with and without `errors`, 503, 500), that the cause never reaches the client, the bad values that used to answer 500, the fields of a request's log line, the request ID matching between response and log, and a slow query cancelled | Checked by hand so far. The log's field names and the error shape are promises to others | M3 (testing, D6) | M2 step 8 |

### Already promised in the design note

Commitments the design note makes about later work, collected here so they aren't lost in it.

| # | Item | Planned for | Design note |
|---|---|---|---|
| 12 | Use `scripts.check_data` as a gate in CI | M3 | D3, data checks |
| 13 | README mentions the slow first request after an idle period | M4 | D7 |
| 14 | Re-check every free-tier limit before creating an account | M4 | D7, free-tier facts |
| 15 | Architecture diagram | Not placed yet | D1, structure |
| 16 | Scale note: sync versus async, files by feature, `COPY` for bulk loads, and an index on `value` (measured in M2 step 7 and not added on the sample: it only helps a search by amount alone that matches few contracts), and a frozen database whose network still answers, which no time limit covers (M2 step 8) | Not placed yet | D1, D2, D3, D9 |

---

## Beyond this project

This is the first of four projects that share the same dataset; the [roadmap](roadmap.md) lists
all four and the experiments after them. Project 1's scope doesn't change: the API stays on the
sample, and the full dataset (5.7 million rows) goes to BigQuery in Project 2, not into this
database.

Decisions here that the later projects depend on are tracked with the rest of the deferred work,
as items 25 and 27 to 30: the cleaning rules as a table, `.jsonl` raw pages, the pgvector
image, recording cloud settings, and a deterministic tie-breaker for duplicate contracts.
The JSON logs (item 26) are built (D9).
