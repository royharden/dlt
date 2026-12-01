# dlt failed-load resume

This study exercises append-only dlt load packages against a local DuckDB
database with synthetic rows. Each test checks the persisted rows through
a separate, read-only DuckDB connection.

- A normalized package left pending is loaded once by the next
  `pipeline.run`. Rows supplied to that call are extracted by a later run.
- A DuckDB `NOT NULL` violation is reported as a failed job, separately
  from a completed package. Once the column allows nulls, the lab retries
  the failed job and checks that each expected row appears exactly once.

The first scenario disables destination restore because dlt's initial sync
can clear a pending package when the destination dataset is empty. The
second uses `retry_failed_job` and a one-worker load. Negative controls
check that the row contract detects both an aborted package and a duplicate
append.

## Reproduce

Use Linux or a Linux WSL distribution with Python 3.10 and libseccomp
(`libseccomp.so.2`). Check out this study branch and run the
following from this directory. Dependency setup may contact public package
indexes. The test runner installs a process-local network guard.

```bash
pin=13db5716037352ba46fcdfc825251df3a9fdcc9f
dlt_src=$(mktemp -d)
git -C ../.. archive "$pin" | tar -x -C "$dlt_src"
python3.10 -m venv .venv
.venv/bin/python -m pip install "$dlt_src[duckdb]" "duckdb==1.5.6" "pytest==9.2.0"
export W89_SCRATCH=$(mktemp -d)
.venv/bin/python -B run_gated.py
```

For WSL, leave scratch on the Linux filesystem. Pytest cleanup and dlt
package locks have failed on Windows-mounted scratch. The guard denies
IPv4 and IPv6 socket creation, keeps Unix-domain IPC for local canaries,
and verifies that a child inherits the restrictions. The study also turns
off dlt telemetry and writes its database and pipeline state under scratch.

## Source and license

The dlt reference is [13db571](https://github.com/dlt-hub/dlt/commit/13db5716037352ba46fcdfc825251df3a9fdcc9f)
from October 29, 2026, whose package version is dlt 1.32.0. The study uses
dlt through its Python APIs. The test runner's seccomp guard adapts the
earlier local typed-boundary study's guard; this version keeps local Unix
IPC and uses a Linux abstract socket for the IPC canary.

The fork's [Apache-2.0 license](../../LICENSE.txt) covers contributions on
this branch. Dependencies are installed independently and retain their
own licenses.
