# Source Provisioner

I built this project to show, in a small and fully working example, how I like to handle a task that looks simple and is not: creating the same kind of data source again and again, for many accounts.

It is a simple concept recreation of an internal tool I used occasionally, to create many sources at once for accounts that share the same datasets. It is not production software.

## Why I built it

When one kind of data source has to exist for dozens or hundreds of accounts, doing it by hand in a web interface does not hold up. Every source is the same form filled in again with a different account ID. It takes days, and the longer it goes on, the more mistakes creep in: a typo in a name, a setting forgotten on source 63, two sources with the same name, a whole batch of extraction jobs that all start at the same minute. Afterwards nobody can say what was meant, and doing it again in another environment means starting from zero.

I wanted to turn that chore into something I can read, review, rerun and trust.

## Why YAML and not JSON

The list of sources is a file that people edit, so I chose YAML.

- People edit it by hand, and it is easier to read than JSON.
- It allows comments, so a file can say why a value is what it is.
- The diffs are clean in Git: one line per setting, no trailing commas.
- The tool sends JSON to the API. YAML is only what a person writes.

The trade-off is indentation errors. The schema check catches them before anything is sent, and the error shows the path of the field.

## The approach

Instead of thinking in clicks, I think in results: a list of the sources that should exist. Getting to that list takes four steps, and then one more to apply it:

1. **Choose the accounts.** The main way is a list of account ids written by hand in the YAML (`accounts`). The alternative is to **discover** them from the API (`discovery`). A file uses one or the other, never both.
2. **Generate** each source's payload from a template: one definition of what a source looks like, filled in with the values of each account.
3. **Name** every source with a predictable pattern made of the connector, the dataset and the account ID (for example `postgres-orders-acct1042`), so a name says what the source is and a duplicate is easy to spot.
4. **Stagger** the extraction times with a fixed interval (for example the first account at 02:00, the next at 02:05, and so on), so hundreds of jobs do not all start at once. Each dataset has its own window and its own ceiling on how many sources it holds (100 by default).
5. **Sync** the result idempotently. Idempotent here means this: a rerun creates or updates only what differs and leaves the rest unchanged. Running it a second time changes nothing, and a run that failed half way is fixed by running it again.

### The flow

A run goes in this order. The notebook follows it.

1. **Setup.** Read the token and the API address from the environment.
2. **Impersonation.** Act as the customer. The call returns an authorization id, and every call after it is made on the customer's behalf. This is a simplified mock of a step that exists in the original tool.
3. **Load and validate.** The YAML is checked against a schema, including the required fields of each connector and dataset. Nothing is sent yet.
4. **Accounts.** The hand-written list is used as it is, with no call to the API. With `discovery`, the accounts are listed from the API.
5. **Pre-flight check.** Every generated JSON body is validated against the create-source schema in the API's own OpenAPI spec. Problems are reported per account. Nothing is written.
6. **Dry run.** A table of what would be created, updated or left alone. Nothing is written.
7. **Canary.** The first source that needs a change is sent alone. If it fails, the run stops and prints the API's status and message, so I can fix the YAML and run it again.
8. **Apply with retries.** The rest is sent. A failing source never stops the others.
9. **Report.** Counts, a CSV with one row per account, and optionally a retry file with only the failed accounts.

## What is in this repository

This is my own design, built from scratch against a fictional platform API that I wrote for the purpose (FastAPI and SQLite, with token authentication, rate limiting and optional fault injection). A client library and a thin Jupyter notebook sit on top of it.

All five steps are implemented and tested. The YAML file holds the accounts (written by hand, or discovered from the fictional platform) and one template per dataset; the client fills the template for every account, names each source, staggers the start times, and syncs the result idempotently with a pre-flight check, a dry run, a canary, retries with backoff and a report. Sources can still be written by hand in the same file, side by side with generated ones.

The mock API also has a small fictional impersonation endpoint, and an OpenAPI document (served by FastAPI) that the pre-flight check reads.

The steps plug into a `resolve()` stage that runs before the diff: discovery and templating are a *discoverer*, staggering is a *transform*, and the diff, apply and report code does not know the difference between a hand-written and a generated source. The account data comes from a seeded generator inside the fictional API, so it is the same on every run; it is not a connection to any real system.

## A note on what this is

This is a personal project and a worked example of the pattern, not production software. It recreates the idea of an internal tool; it shares no code, names, endpoints or fields with it. The API is fictional, with its own names, schema and endpoints, and all the data is made up. Please do not point it at a real system.

## Quickstart

You need Docker (Colima works) and [uv](https://docs.astral.sh/uv/). From a fresh clone:

```bash
docker compose up -d --build --wait     # 1. start the mock platform API
uv sync                                 # 2. install the client and notebook tools
API_TOKEN=dev-token-change-me uv run jupyter lab notebooks/provision_sources.ipynb   # 3. open the notebook
```

Then choose **Kernel → Restart Kernel and Run All**. The first run creates the four hand-written sources, then sixteen generated ones (two datasets for each of the eight discovered accounts), then three from the hand-written accounts list. Running it again changes nothing.

Notes:

- `dev-token-change-me` is the default token of `docker-compose.yml`. If you set `API_TOKEN` in a `.env` file or your shell, use that same value in step 3.
- Port 8000 busy? Start the API with `API_PORT=8010 docker compose up -d --build --wait` and add `API_BASE_URL=http://localhost:8010` to step 3.
- Prefer no browser? Run the notebook headless:
  `API_TOKEN=dev-token-change-me uv run papermill notebooks/provision_sources.ipynb out.ipynb -k python3 --cwd notebooks`
- Prefer no Docker? `API_TOKEN=dev-token-change-me uv run uvicorn api.mock_platform.main:app_factory --factory` starts the same API on port 8000.
- Stop and clean up: `docker compose down -v`.
- Interactive API docs (Swagger UI) are at <http://localhost:8000/docs> while the API runs.

## What the notebook does

| Step | What you see |
|---|---|
| Impersonation | Acts as the customer (mock) and shows the authorization id it returns. |
| Load and validate | The YAML is checked against a schema; a deliberately broken file shows every problem with its field path. |
| Dry run | A table of what *would* happen. Nothing is written. |
| Apply | Missing sources are created, changed ones updated. |
| Run again | Everything is `unchanged`; an assertion fails the notebook otherwise. |
| Optional update | One source is edited in memory and synced (only that one is `updated`), then restored. Skip it with `RUN_UPDATE_DEMO = False`. |
| Discovered accounts | Lists the discovered accounts, previews the sources to create with their names and start times (dry run), applies them, and applies again with nothing changing. |
| Hand-written accounts | Reads the `accounts` list, runs the pre-flight check and dry run, applies with a canary, applies again, and writes `out/report.csv` and (if something failed) `out/retry.yaml`. |
| Final report | Counts of created / updated / unchanged / deleted / failed for every run. |

Parameters at the top of the notebook (`SOURCES_FILE`, `GENERATED_FILE`, `ACCOUNTS_FILE`, `PARENT_ACCOUNT`, `REPORT_DIR`, `PRUNE`, `RUN_UPDATE_DEMO`, `MAX_ATTEMPTS`) can be overridden with papermill's `-p name value`. The generated sections never prune, so it cannot delete the hand-written sources.

## Desired state file

```yaml
version: 1
sources:
  - name: orders-db            # unique; lowercase letters, digits, - and _
    type: postgres             # postgres | csv | http_api | s3_like
    enabled: true              # optional, default true
    config:                    # free-form, stored as-is
      host: orders.db.example.test
      port: 5432
      secret_ref: ORDERS_DB_PASSWORD   # a reference, never the secret itself
    labels:
      team: sales
```

Unknown fields, bad names, unknown types, duplicate names and unsupported `version` values are rejected before anything is sent. A complete example is in [sources/sources.example.yaml](sources/sources.example.yaml).

### Generating sources from a list of accounts

This is the main path. I write the account ids in the file, and nothing is discovered.

```yaml
version: 1
parent_account: parent-demo        # the customer the run acts for (impersonation)
authorization_id: auth-1234        # optional; an id that was already granted, never a secret
accounts: [acct1001, acct1002, acct1003]
generate:
  - connector: http_api            # the source type
    dataset: insights
    name_pattern: "ads-insights-{account_id}"           # optional; see "Names" below
    template:
      config:
        url: https://api.example.test/accounts/{account_id}/insights
        authorization_id: "{authorization_id}"          # an id, never a secret
      schema:                                           # optional; see "Schema block" below
        - {name: date, type: date}
        - {name: clicks, type: integer}
      labels:
        account: "{account_id}"
    schedule:
      start: "03:00"                   # local time, HH:MM
      timezone: Europe/Prague          # default UTC
      interval_minutes: 5              # default 1
      max_per_window: 100              # default 100: a ceiling, not a quota
```

- A file uses `accounts` or `discovery`, never both. A file with both is rejected.
- `parent_account` and `authorization_id` are references. A token never goes in the YAML, and an unknown key such as `token` is rejected. The token comes from the environment and is not written to labels, logs, the CSV or the retry file.
- `authorization_id` is optional. If it is left out, the id returned by the impersonation step is used. If a template uses `{authorization_id}` and there is no value at all, the run stops before any call.
- With a hand-written list, `{account_name}` is the account id, because the file has no other name for it.

A full example is in [sources/sources.accounts.example.yaml](sources/sources.accounts.example.yaml).

### Names

`name_pattern` sets how each generated source is named. The default is `{connector}-{dataset}-{account_id}`, for example `postgres-orders-acct1042`. A pattern such as `ads-insights-{account_id}` gives `ads-insights-acct1001`. The name is lowercased, invalid characters become `-`, and a result longer than 63 characters is an error, never cut. Two sources with the same name stop the run before anything is sent.

### Required fields

Each connector, and some datasets, need certain keys in `template.config`. They are checked with pydantic when the file is loaded, before any API call, and the error shows the field path (for example `generate.0: template.config.url: required for http_api/insights`).

| Connector / dataset | Required in `template.config` |
|---|---|
| `postgres` | `host`, `database` |
| `csv` | `path` |
| `http_api` | `url` |
| `http_api` / `insights` | `url`, `authorization_id` |
| `s3_like` | `bucket` |

Only generated sources are checked this way. A hand-written source in `sources:` has no dataset and is not checked. Beyond the required keys, `config` is free-form. That is a known limitation (see below).

### Schema block

A template can have an optional `schema` block: a list of columns, each with a `name` and a `type`. It is meant to be copied from the customer's expected schema. It is stored as written, in `config.schema`. It is **not** checked against the API or against the fields the source asks for. Checking it is a possible improvement.

### Generating sources from discovered accounts

This is the alternative. Instead of a list, the file names a parent account and the API is asked which accounts exist.

```yaml
version: 1
discovery:
  parent_account: parent-demo          # which parent account to list accounts for
generate:
  - connector: http_api
    dataset: orders
    template:
      config:
        url: https://api.example.test/accounts/{account_id}/orders
        authorization_id: "{authorization_id}"           # an id, never a secret
      labels:
        account_name: "{account_name}"
    schedule:
      start: "02:00"
      timezone: Europe/Prague
```

The template can use `{account_id}`, `{account_name}`, `{authorization_id}`, `{connector}` and `{dataset}`; anything else is an error when the file is loaded, before the API is called. It is plain text substitution: no expressions, no attribute access. A full example with two datasets is in [sources/sources.generated.example.yaml](sources/sources.generated.example.yaml).

Each generated source is named from the pattern. The start time is written into `config.schedule` as `{start_time, timezone}`.

## Architecture

```mermaid
flowchart LR
    YAML["sources.yaml<br/>desired state"] --> NB

    subgraph Client["Client: src/provisioner"]
        direction TB
        NB["Notebook<br/>orchestrates and reports"] --> SCHEMA["schema<br/>validate YAML"]
        SCHEMA --> RESOLVE["resolve<br/>discover, template,<br/>name, stagger"]
        RESOLVE --> PLAN["plan<br/>diff desired vs actual"]
        PLAN --> APPLY["apply<br/>create / update / delete"]
        APPLY --> HTTP["HTTP client<br/>retries + backoff"]
        APPLY --> REPORT["report"]
        REPORT --> NB
    end

    HTTP -->|"Bearer token"| CHAOS

    subgraph API["Mock platform API: api/mock_platform"]
        direction TB
        CHAOS["fault injection<br/>optional, seeded"] --> AUTH["auth"]
        AUTH --> RATE["rate limit<br/>429 + Retry-After"]
        RATE --> ROUTES["/v1/sources<br/>CRUD"]
        RATE --> ACCTS["/v1/source-accounts<br/>discovery"]
        ROUTES --> DB[("SQLite")]
        ACCTS --> FAKE["seeded fictional<br/>accounts"]
    end

    RESOLVE -. "list accounts" .-> HTTP
    PLAN -. "list current sources" .-> HTTP
```

The diagram shows the discovery path. With an `accounts` list there is no "list accounts" call. After the impersonation step, every call also carries the `X-Acting-As` header. The pre-flight check reads `/openapi.json` from the API.

The notebook contains no logic of its own. Everything it calls is in the `provisioner` package, which is what the tests exercise.

A request passes through the API in this order: fault injection (if enabled), authentication, rate limiting, then the handler. Authentication comes before rate limiting so that rejected callers cannot use up anyone's budget.

## The API

| Method and path | Purpose |
|---|---|
| `GET /health` | Liveness check, no token needed |
| `POST /v1/sources` | Create (201). `409` if the name exists |
| `GET /v1/sources` | List. Query: `limit` (1-200), `offset`, `name` (exact match) |
| `GET /v1/sources/{id}` | Read |
| `PUT /v1/sources/{id}` | Replace the whole source; `version` increases by one |
| `DELETE /v1/sources/{id}` | Delete (204) |
| `POST /v1/impersonation` | Fictional "act as the customer". Body `{"parent_account": ...}`; returns the authorization id (`404` if the parent is unknown) |
| `GET /openapi.json` | The API's own OpenAPI spec (FastAPI), used by the pre-flight check |
| `GET /v1/source-accounts` | Discovery: the accounts reachable under a parent account. Header `X-Parent-Account` (required; `404` if unknown), query `limit` (1-200) and `offset` |

All `/v1` calls need `Authorization: Bearer <token>`. The parent account of the discovery call is sent as a plain header value. After the impersonation call, the client also sends `X-Acting-As: <parent account>`. The mock then accepts a source only if its `config.authorization_id` (when it has one) is in the customer's scope, and answers `403` otherwise. This is a simplified mock of a step that exists in the original tool: it does not change who the token belongs to. Each discovered account carries only the *id* of an authorization that was already granted, never a secret. The accounts are fictional and a pure function of the seed and the parent account.

## Configuration

Set through environment variables (see [.env.example](.env.example)). Docker Compose passes the API settings to the container and has a default for each, so it runs with no `.env` at all; `API_BASE_URL` is read only by the notebook.

| Variable | Default | Meaning |
|---|---|---|
| `API_TOKEN` | required | Bearer token the API accepts and the notebook sends |
| `API_BASE_URL` | `http://localhost:8000` | Where the notebook finds the API |
| `DATABASE_URL` | `sqlite:///./data/platform.db` | SQLite file (a volume in Docker) |
| `RATE_LIMIT_PER_MINUTE` | `120` | Token-bucket refill rate; `0` turns the limit off |
| `RATE_LIMIT_BURST` | `0` | Bucket size; `0` means the same as the per-minute value |
| `CHAOS_RATE` | `0` | Probability (0 to 1) that a `/v1` request is made to fail |
| `CHAOS_SEED` | `42` | Seed for the fault generator |
| `CHAOS_TIMEOUT_S` | `15` | How long an injected timeout hangs before answering 504 |
| `DISCOVERY_SEED` | `1234` | Seed for the fictional accounts; the same seed always gives the same accounts |
| `DISCOVERY_PARENTS` | `parent-demo` | Comma-separated parent accounts the API knows |
| `DISCOVERY_ACCOUNTS` | `8` | Number of source accounts under each parent account |
| `API_PORT` | `8000` | Host port used by Docker Compose |

## Resilience, and how to try it

**Retried:** `429`, `500`, `502`, `503`, `504`, and network errors or timeouts, with exponential backoff and jitter. If the server sends `Retry-After`, that value is used instead (capped at 30 s). Other `5xx` codes such as `501` are not retried.

**Flagged, not retried:** every other `4xx` (`400`, `401`, `403`, `404`, ...). The source is marked `failed` at once, with the API's status and message kept in the report. After a good canary, a `4xx` on a later account is most likely specific to that account (a permission, a deleted account). A failing source never stops the others.

**Canary.** With `canary=True`, the first source that needs a change is sent on its own. If it fails, `CanaryFailed` is raised with the exact status and message, and nothing else is sent. A scope problem with the `authorization_id` shows as `403`, a bad body as `4xx`. I fix the YAML and run again. Because the sync is idempotent, the canary is simply the first thing still missing.

To see it work, start the API with rate limiting and failures turned on:

```bash
RATE_LIMIT_PER_MINUTE=30 RATE_LIMIT_BURST=3 CHAOS_RATE=0.15 CHAOS_SEED=11 CHAOS_TIMEOUT_S=1 \
  docker compose up -d --build --wait
```

and run the notebook as before. The logs show each retry and why it happened, and the final report still has no failures and no duplicates. The injected faults are:

| `X-Chaos` header | What the client sees |
|---|---|
| `error_500` | `500` before the request is handled |
| `unavailable_503` | `503` with `Retry-After: 1` |
| `timeout` | The request hangs, then `504` |
| `lost_response` | The request **is processed**, but the client gets a `500` |

`lost_response` is the interesting one: retrying a `POST` whose first attempt already succeeded gets a `409`, and the sync resolves it instead of failing.

## Reports

`sync()` returns a report. `report.render()` shows it as a table, and `report.to_csv(path)` writes one row per source with `source_name`, `account_id`, `outcome` (`created`, `updated`, `unchanged`, `failed`, or `deleted` when pruning), `http_status` and `message`. `http_status` is the status of the last response, and is empty when nothing was sent (a dry run, or `unchanged`).

`write_retry_file(desired, report, path)` writes a YAML with only the failed accounts, or nothing if nothing failed. Rerunning it is safe because the sync is idempotent. The retry file also carries `schedule_accounts`, the full account list, so a retried account keeps the start time it had. It needs a file that uses `accounts`; for a `discovery` file it refuses and says so, and the way to retry is to run the same file again.

## Design decisions

**Identity: the name, or a key that survives renaming.** A hand-written source is looked up by `name`, which the API keeps unique. A generated source also carries a label, `managed-key`, equal to `connector/dataset/account id`, and is matched by that instead. Someone can then rename a generated source on the platform and later runs neither revert the name nor create a second source: the name is only used when the source is created, and updates send the name it has now. Changing `name_pattern` later therefore does not rename what already exists.

**Only declared fields are compared.** The diff looks at `type`, `enabled`, `config` and `labels`. Server-generated values (id, version, timestamps) never count as a change, and key order inside `config` is irrelevant. `PUT` replaces the whole source, so a key added by hand on the server counts as drift and is removed on the next sync.

**Logic in a package, a thin notebook on top.** Notebooks are hard to test and to review in a diff. The sync logic lives in `src/provisioner` and is covered by tests; the notebook only calls it and shows results. Notebooks are committed without outputs (nbstripout) and run unattended with papermill.

**Plan and apply are separate.** `plan()` is a pure function from "desired" and "actual" to a list of actions, with no I/O. A dry run is simply the plan without the apply step, so what it shows is exactly what a real run would try.

**Each source succeeds or fails on its own.** One rejected source is recorded as `failed` and the rest continue. Because the sync converges on a state, the fix for a partial failure is to run it again.

**Retried writes must not duplicate.** `POST` retries are made safe by the unique name: if the first attempt landed but its response was lost, the retry gets `409`, and the sync looks the source up and updates it if needed. A retried `DELETE` that finds the source already gone (`404`) counts as success. `PUT` is idempotent by nature. There is no idempotency-key header; the unique name does the job in this small API.

**Nothing is deleted by default.** Sources that exist on the platform but not in the file are left alone. Setting `PRUNE = True` (or `prune=True` in `sync()`) deletes them, and the dry run shows those deletions first.

**Extension points before the diff.** `resolve()` is where "what we want" is built before it is compared: *discoverers* add sources (here, one per discovered account, from the template) and *transforms* rewrite them in order (here, the staggering). The diff, apply and report code is unchanged by this. Both must be deterministic, otherwise every run would look like a change; the staggering is a pure function with no clock and no randomness.

**A window per dataset, with a ceiling.** Every dataset starts at its own time and counts its own ceiling, `max_per_window` (100 by default). The ceiling is a maximum, not a quantity to fill: with 70 accounts, 70 sources are created, the first at the start time and the others one interval apart. If a dataset has more accounts than the ceiling, the run stops with an error that says to do a separate run with its own start time; nothing is truncated or spilled into another window. Accounts are ordered by account id, so the result does not depend on the order discovery returned them in.

**Times are local wall-clock times plus a zone name.** A start time is written as `HH:MM` together with an IANA time zone and is never converted to UTC by this code, so a daylight-saving change cannot alter the schedule it computes. A window that would run past midnight is an error instead of wrapping into the next day.

**Template substitution only.** Templates replace `{variable}` placeholders from a fixed list. There is no expression language, so a template cannot run anything, and a misspelt variable is reported when the file is loaded.

**Everything that can be checked is checked before the first write.** Template, naming, duplicate and window errors are raised while the desired state is being built, so a bad file never leaves the platform half changed.

**Separate models on each side.** The client does not import the API's models. They share only the HTTP contract, as with a real remote platform, so either side can change independently.

**Reproducible faults.** Failure injection uses a seeded random generator, so the same seed and the same request sequence give the same failures. Tests can then assert exact behaviour instead of "usually works".

**A static token, compared in constant time.** Enough to demonstrate authentication and to keep the secret out of the repository (it comes from the environment). See the limitations below.

## Implemented and planned

Implemented and tested:

- A hand-written `accounts` list, with `discovery` kept as an alternative (never both).
- Top-level `parent_account` and `authorization_id`; no token in the file.
- A mock impersonation step, and `X-Acting-As` on later calls.
- Required `config` fields per connector and dataset, checked with pydantic before any call.
- An optional `schema` block, copied as written.
- A pre-flight check against the API's OpenAPI spec, per account, with no writes.
- A canary run before the rest.
- Retries on `429` and the listed `5xx` codes; other `4xx` flagged at once.
- A CSV report and an optional retry file.
- `name_pattern`, with an `ads-insights-{account_id}` example.

Planned, not done:

- Checking the `schema` block against the API or the requested fields.
- Validating the rest of `config` per connector.
- A real impersonation flow instead of the mock.
- A retry file for `discovery` files.
- A UI.

## Limitations

This is a demonstration project. Things it deliberately does not do:

- **Concurrent syncs are not coordinated.** `version` increases on every update, but the API does not check it (no `If-Match`), so two syncs running at once can overwrite each other: last write wins.
- **The rate limiter is in memory.** It is correct for a single API process; with several workers or instances, each would count separately. A shared store such as Redis would be needed.
- **One static token.** There are no users, scopes or token rotation.
- **`config` is only partly validated.** Required fields are checked for each connector and dataset (see "Required fields"), but everything else in `config` is free-form, and the API accepts any JSON object for any type.
- **The `schema` block is not checked.** It is copied as written. It is not compared with the API or with the fields a source asks for. Doing so would be a possible improvement.
- **The API and the impersonation are mocks.** The impersonation is a simplified, fictional version of a step in the original tool. It does not change who the token belongs to; it only returns an authorization id and limits which ids a source may use.
- **The pre-flight check only knows the mock's schema.** It validates the body shape the OpenAPI spec describes. It cannot know about rules the API checks only when it handles a request (for example a scope problem, which the canary finds).
- **No UI.** I use a notebook and the Python package.
- **The retry file needs an `accounts` list.** For a `discovery` file, run the file again instead.
- **Secrets are not protected by the platform.** `config` is stored in plain text, and there are no write-only fields. The example refers to secrets by name (`secret_ref`) instead of containing them.
- **Adding an account in the middle shifts the later start times.** Slots follow the sorted account ids, so those sources show up as updates. Reserving fixed slots would avoid it but needs state this project does not keep.
- **A window cannot cross midnight**, and a dataset cannot hold more than its ceiling in one run; both are errors, not wrapping or overflow.
- **The identity label can be lost.** If someone removes `managed-key` but leaves the name alone, the next run finds the source by name and restores the label. If they remove it *and* rename the source, it can no longer be recognised and a new one is created, leaving the old one behind.
- **Labels added by hand are removed.** `PUT` replaces the whole source, so a label that is not in the file is treated as drift.
- **Discovery is simulated.** The accounts are generated from a seed by the fictional API. There is no real account system, and the authorization ids are only labels.
- **Start times are stored, not enforced.** The platform here keeps `config.schedule` as data; nothing in this project runs the extractions.
- **YAML errors show the field path, not the line number.**
- **No command-line interface.** The sync is used through the Python package or the notebook.
- **Only `Retry-After` in seconds is understood**, not the HTTP-date form.
- **Fault injection is only reproducible for a given request order.** With several clients at once, the order (and therefore the failures) can differ.
- **If the platform cannot be listed at all, the sync stops.** Without knowing the current state there is nothing to compare, so after the retries run out the error is raised instead of being added to the report.

## Development

```bash
uv sync                      # install everything: API, client and dev tools
uv run pytest                # tests: API, discovery, client, generation, retries, rate limit, faults
uv run ruff check . && uv run ruff format --check .
uv run pre-commit install    # ruff and nbstripout on every commit
```

The tests run the real client against the real API in memory, plus simulated transports for retry behaviour. They pass on Python 3.12, 3.13 and 3.14; the Docker image uses 3.13. A leaked resource (such as an unclosed database connection) fails the test run.

Dependencies are split so the Docker image only carries what the API needs: the base list is the API, the `client` group is the sync library and notebook (httpx, pandas, rich, ...), and `dev` holds the test and notebook tooling. `uv sync` installs all three; the Dockerfile installs the base only. The tests drive the API through Starlette's `TestClient`, which uses `httpx2` (hence it is a dev dependency), while the client library itself uses `httpx`.

The GitHub Actions workflow in [.github/workflows/ci.yml](.github/workflows/ci.yml) runs lint, formatting, a check that notebooks are committed without outputs, and the tests on 3.12 to 3.14. A second job starts the API with Docker Compose and runs the notebook with papermill, once normally and once with rate limiting and injected failures (the notebook allows 8 attempts per request, set by `MAX_ATTEMPTS`, because under that load a rate limit and an injected fault can use up the default 5).

## Project layout

```
api/mock_platform/        The mock platform: routes, auth, rate limit, fault injection, SQLite
src/provisioner/          The client: schema, plan (diff), sync, HTTP client with retries, report,
                          the generation steps (generate, template, naming, stagger),
                          the pre-flight check (preflight) and the retry file (retry)
notebooks/                provision_sources.ipynb
sources/                  sources.example.yaml (by hand), sources.accounts.example.yaml (accounts
                          list), sources.generated.example.yaml (discovered)
tests/                    api/ and client/
Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```

## License

MIT, see [LICENSE](LICENSE).
