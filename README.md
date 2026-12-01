# dlt studies

These experiments exercise dlt with synthetic data in local DuckDB databases.
Each study branch records the dlt commit used for the experiment and includes
reproduction instructions.

| Study | What it covers | dlt source |
| --- | --- | --- |
| [Local inventory merge](https://github.com/royharden/dlt/tree/study/dlt-local-merge-lab/studies/dlt-local-merge-lab) | Updates and inserts by primary key, a new nullable column, and replay verified with independent SQL queries. | [b5ed60b](https://github.com/dlt-hub/dlt/commit/b5ed60b07a002da031ee1fb43bdbf71debbd0efd) |
| [Failed-load resume](https://github.com/royharden/dlt/tree/study/dlt-failed-load-resume/studies/dlt-failed-load-resume) | Resumes an interrupted append and retries a rejected DuckDB load once after correcting the constraint. | [13db571](https://github.com/dlt-hub/dlt/commit/13db5716037352ba46fcdfc825251df3a9fdcc9f) |

For dlt itself, see the [upstream project](https://github.com/dlt-hub/dlt).
See [LICENSE.txt](LICENSE.txt) for the Apache-2.0 license.
