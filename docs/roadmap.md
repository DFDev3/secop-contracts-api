# Roadmap: the four-project portfolio

All four projects share the same public contracts dataset (SECOP II, see the
[design note](design-note.md), section 0). This repository is Project 1; its own work is tracked
in the [plan](plan.md).

## Project 1: Contracts API (current)

FastAPI, PostgreSQL, Docker, tests, CI, deployed on Render and Neon (Google Cloud Run until Dec 20,
2026: it needs a card, D7). No change to its scope.

## Project 2: ELT pipeline to BigQuery

- Extract the full dataset in batches, land raw files in Cloud Storage, load into BigQuery (ELT),
  and transform inside the warehouse.
- **New:** define the transformations as dbt models, with tests (unique IDs, no missing dates) and
  generated docs.
- **New:** orchestrate the steps with an orchestrator such as Airflow, run locally in Docker (order
  of steps, retries, re-running past dates). Keep a simple Cloud Scheduler version as the deployed
  option.
- Partitioning and clustering with before/after query cost, data-quality checks, and one table
  rebuilt the ETL way for comparison.

## Project 3: Spark on Databricks

PySpark jobs over the raw data, and the same aggregation in pandas, BigQuery SQL and Spark, with a
note on when Spark is worth it.

## Project 4: AI layer

pgvector semantic search, RAG with references, LLM metadata extraction, and structured logs
exported to BigQuery for monitoring.

## Extra experiments

After the four projects. About a week each, and each ends with a one-page write-up.

- **Terraform:** define Project 1's cloud setup as code.
- **Pub/Sub or Kafka:** stream events into BigQuery and explain streaming versus batch.
- **Redis:** cache a slow Project 1 endpoint and measure the difference.
- **Docker Compose:** run the API, database and pipeline locally with one command.

## Study topics (no building)

- SQL window functions
- Data modeling (star schema)
- System design basics

## When a stack counts

A stack counts as mine only when I've built something with it and can explain:

- what it is,
- why I'd choose it over the alternatives,
- one trade-off,
- and what breaks first.
