# Deployment record

Every setting chosen by hand to put the API online: enough to build it again from nothing. Later it
is the specification for the Terraform experiment (plan item 29). The reasons are in the
[design note](design-note.md) (D7, D8).

**No secrets in here,** only their names and where each one is kept.

Last updated: Jan 1, 2027. State: online since that day, deployed by hand, at
<https://secop-contracts-api.onrender.com/docs>.

## The pieces

| Piece | Where | State |
|---|---|---|
| Database | Neon, free plan, N. Virginia | ✅ Created and loaded Dec 24, 2026 |
| API | Render, free plan, Virginia | ✅ Online since Jan 1, 2027: <https://secop-contracts-api.onrender.com> |
| Image | GitHub's registry: `ghcr.io/dfdev3/secop-contracts-api`, one per commit | ✅ Published by CI since Dec 30, 2026 |

## Neon

Account: free plan, no card. The project was created with Neon's command-line tool:

```
neon projects create --name secop-contracts-api --region-id aws-us-east-1 --org-id <organization> --pg-version 17 --no-secrets
```

`--no-secrets` keeps the password out of the output.

| Setting | Value | Chosen or default | Can it change later? |
|---|---|---|---|
| Name | `secop-contracts-api` | Chosen | Yes |
| PostgreSQL | 17 | Chosen; the default is 18 | **No** |
| Region | `aws-us-east-1` (N. Virginia) | Chosen | **No** |
| Branch | `main` | Default | |
| Database | `neondb` | Default | |
| Text sorting | `C.UTF-8`: capitals before lowercase, accents last. The local database uses `en_US.utf8` | Default | Only in a new database |
| Owner | `neondb_owner`, which can change everything. For the commands run by hand | Default | |
| The API's user | `secop_api`, which can only read. Made with SQL: users made in Neon's console can write to every table | Chosen | Yes |
| Compute size | 0.25 CU, fixed | Default | Yes |
| Stops when idle | After 5 minutes | Fixed on the free plan | No |
| History for restoring | 6 hours | Default | |
| Address used | The direct one, without `-pooler` (D9) | Chosen | Yes |

**Commands on the live database.** The address is given to one command at a time. Without the option,
every command uses the local database; either way, the first thing it prints is which one.

```
uv run --env-file .env.neon alembic upgrade head                      # create or update the tables
uv run --env-file .env.neon python -m scripts.import_secop --skip-download  # load data/raw/
uv run --env-file .env.neon python -m scripts.check_data                    # check what was loaded
uv run --env-file .env.neon python -m scripts.api_user .env.neon-api        # the API's user, or a new password for it
```

**What is loaded:** the files downloaded from datos.gov.co on Dec 19, 2026: 50,724 contracts from 81
entities. The load took a minute and a half. Every column of every row was then compared with the
files, with no difference. It takes 58 MB of the free 1 GB. Loading again leaves old copies of the rows
behind until PostgreSQL reuses the space: the local database, loaded more than 20 times, takes 192 MB.

**Checked on Dec 25, 2026,** with the API's image running on the development machine, in Colombia, on
this database and as `secop_api`:

| What | Result |
|---|---|
| `scripts/check_api.py` | All six checks pass |
| The same requests on the local database | The same answers |
| First query with Neon asleep | 2.1 s (measured once), and 0.25 to 0.75 s for the next ones |
| A page of 20 contracts, or a summary | 0.4 to 0.5 s, nearly all of it the trip to Virginia: the queries take up to 45 ms |
| A query that runs too long | Stopped at 5.1 s, so the limit works through the direct address |
| How the queries read the tables | Like the local database: the same kinds of indexes, nothing slow |

**Text sorting** only decides ties in the API (two contracts signed at the same moment, two contract
types with the same total), and the sample has none, so both databases answer in the same order.

## Render

Account: Hobby workspace, free. No card was asked for, neither when signing up nor when creating the
service. Created on Jan 1, 2027, with New > Web Service > Existing Image:

| Setting | Value | Why |
|---|---|---|
| Type | Web service, from an existing image | The image CI checks is the one that runs (D8) |
| Image | `ghcr.io/dfdev3/secop-contracts-api:<commit>`, with no credential | It's public. The first one was `413c813` |
| Name | `secop-contracts-api` | |
| Region | Virginia (US East) | Next to the database. **Can't be changed later** |
| Plan | Free: 0.1 CPU, 512 MB, one copy | D7 |
| Health check | `/health` | It never touches the database, so checking it doesn't keep Neon awake |
| Environment variable | `DATABASE_URL`, the address in `.env.neon-api` | The only one the API needs, as the user that can only read |
| Port | Nothing to set | Render says which one in `PORT`, and `start.sh` reads it |
| Time to stop | 30 seconds, the default | The API needs up to 8 |

**Checked on Jan 1, 2027,** from Colombia:

| What | Result |
|---|---|
| `scripts/check_api.py` | All six checks pass |
| After 17 minutes without visits | It was asleep, and took **17.5 s** to answer (measured once). Render says 50 s or more. So its own health checks don't keep it awake |
| First query after that, Neon asleep too | 0.9 s more |
| Awake: a page of 20 contracts, or a summary | 0.3 to 0.4 s |
| 90 requests at once with one key | 60 answered and 30 refused, so one copy is running |
| A key sent in the URL by mistake | Hidden in Render's logs, which show only what the API writes |

## Secrets

| Secret | What it opens | Where it is kept |
|---|---|---|
| The owner's address, with its password | Everything in the live database | `.env.neon` on the development machine, ignored by Git. **Never on Render** |
| The API's address, with its password | Reading the live database | `.env.neon-api` on the development machine, ignored by Git, and Render's environment variables |
| API keys | The API, 60 requests a minute each | Nowhere: shown once when created. The database keeps only a hash |
| Render's deploy hook | Starting a deployment | From step 4, a GitHub secret |

`.env` holds the **local** database's address, and must never hold the live one. A command uses the
live database only when it is told to.

If an address is ever exposed, change its password. The API's: run `scripts.api_user` again and update
Render. The owner's: reset it in Neon's console and update `.env.neon`. Anyone who can open the Neon
project can also see both passwords there.

## On the development machine

- Neon's command-line tool (`npm i -g neon`), signed in. It can create and delete projects;
  `neon profile remove DEFAULT` signs it out.
- `.neon` says which project the tool works on. `.mcp.json` connects Claude to that project,
  read-only. Neither holds a password, and Git ignores both.

## Not used, can be deleted

- **A second Neon project with the same name, on PostgreSQL 18:** made by Neon's guided setup before
  the version could be chosen. Check the ID before deleting: the one in use is in `.neon`.
- **The Google Cloud project `secop-contracts-api`:** from before the switch to Render. No billing
  account, nothing in it.
