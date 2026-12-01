# dlt local inventory merge lab

Synthetic JSON → dlt merge → temporary DuckDB, with independent SQL verification.
Python 3.11.3 on Windows; dlt 1.31.0 built from the exact source snapshot;
DuckDB 1.5.6 and pytest 9.2.0. No credentials, cloud services, servers or Docker.

## Reproduce

From this study directory in a checkout of the fork, run these PowerShell commands. Dependency setup may use public package indexes.

```powershell
git -C ../.. archive --format=zip --output="$((Get-Location).Path)/dlt-pinned.zip" b5ed60b07a002da031ee1fb43bdbf71debbd0efd
uv venv .venv --python 3.11
uv pip sync --python .venv/Scripts/python.exe --cache-dir .cache requirements.lock
.venv/Scripts/python.exe -B -m pytest -q
.venv/Scripts/python.exe -B -m pytest -q
```

`requirements.lock` pins the full resolved Windows environment and installs dlt from
the local archive, not the moving package index release. Archive SHA256:
`430360d1adeba86ba2eb880a954a6e971d1963c648e8d78aceb87d3c402d66cd`.
Package metadata alone cannot identify a source revision. `pyproject.toml` describes
the API versions; use the archive and lockfile for this source-exact reproduction.
Dependency licenses are inventoried in [LICENSES.md](LICENSES.md).

Run the demo in a fresh temporary root under the build (database and state stay there):

```powershell
$labRun = Join-Path (Get-Location) ('.runs/demo-' + [guid]::NewGuid())
.venv/Scripts/python.exe -B pipeline.py --root "$labRun" fixtures/batch1.json fixtures/batch2.json fixtures/batch2.json
```

The demo prints structured JSON and writes `<root>/result.json`. It reports each
load's rows, IDs, SQL column nullability, newly detected columns and effective paths.
Tests retain equivalent JSON receipts below `.runs/pytest/` until the next test run.
Only use a dedicated process: isolation changes its environment and working directory,
and the audit guard intentionally lasts for that process's lifetime.

## Contract

Batch one creates A (Anvil, 5) and B (Bolt, 10), with no category column.
Batch two updates B (Bolt revised, 12, hardware), inserts C (Clamp, 3, tools),
and adds nullable `category`. Final IDs are exactly A/B/C; A's category is null.
Replaying batch two preserves those logical values and row count. dlt metadata and
load IDs may change; byte-for-byte idempotence is not claimed for valid replays.

The stable primary key is `id`; disposition is `merge` using dlt's default
delete-insert strategy. Each batch must be a nonempty array of objects with unique,
nonblank string IDs. A whole batch is validated before `pipeline.run`; bad input
leaves every file under the run root byte-for-byte unchanged. Tests include a valid
prefix followed by an invalid row. Other fields follow dlt inference in this lab.

The test contract opens DuckDB directly in read-only mode, rather than using dlt's
dataset API. Two child processes use identical pipeline names in different roots.
Both must independently see the same initial and final data. Deliberately changing
the key to `name` or bypassing validation must fail that same contract.

## Isolation and offline checks

Before importing dlt, the child creates `.dlt/config.toml` with
`[runtime] dlthub_telemetry=false`, isolates HOME/USERPROFILE, XDG and Windows app
directories, temporary files and DLT_PROJECT_DIR/DLT_DATA_DIR/DLT_LOCAL_DIR, and
passes `pipelines_dir` explicitly. Runtime telemetry is also disabled via a local
environment setting, runtime tracing is off, and effective settings are asserted
before loading. No `secrets.toml` or machine-global opt-out is created.

Python audit hooks deny DNS, TCP connects, UDP sends and socket binds, including
urllib3's import-time IPv6 loopback bind probe. An intentional DNS probe proves the
guard is active before dlt imports; ingestion must have zero outbound attempts.
Separate negative checks prove DNS/TCP/UDP and outside-root writes are refused.
The pytest parent also blocks sockets. Python-level file writes are confined to the
run root; native extension operations are not comprehensively sandboxed by Python
audit hooks. DuckDB is explicitly given a database path inside that root.
These guards verify this bounded local case, not arbitrary untrusted library code.

## Provenance and limits

Pinned source: [dlt-hub/dlt b5ed60b](https://github.com/dlt-hub/dlt/commit/b5ed60b07a002da031ee1fb43bdbf71debbd0efd).
This study uses dlt's public Python API and is hosted on a branch based on that
commit. The upstream source and its Apache-2.0 license are inherited. The study files are contributed under the repository's Apache-2.0 license. The inventory fixtures are synthetic, and dependencies are installed
separately from the study files.

References: [merge loading](https://dlthub.com/docs/general-usage/merge-loading),
[schema evolution](https://dlthub.com/docs/general-usage/schema-evolution),
[telemetry](https://dlthub.com/docs/reference/telemetry).
This is not an operational production pipeline. Schema/type conflicts, nested data,
concurrent writers, failure recovery and schema changes outside this tested nullable
column addition are not promised. No external records or sensitive data are used.
