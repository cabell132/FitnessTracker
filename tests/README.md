# Tests

| Command | Scope |
| --- | --- |
| `uv run poe test-unit` | Isolated tests, without coverage overhead |
| `uv run poe test-integration` | Database, filesystem, CLI, and rendering tests |
| `uv run poe test` | Both tiers with combined coverage; also used by CI |

Use `-k` to narrow a tier, for example `uv run poe test-unit -k circuit`.
Plain `pytest` still discovers both tiers. Coverage is checked across the full
suite, not separately for each tier.

## Placement

Keep the existing API, sync, store, and other module ownership below each tier:

- `unit/`: parsers, matching, planning, formatting, validation, and API adapters
  exercised with fake sessions. No real database, network, subprocess, image
  rendering, or filesystem workflow. Simulating retry delays is fine; real sleeps
  are not.
- `integration/`: real repositories and databases, CLI wiring, artifact workflows,
  auth file locking, migrations, and chart rendering. External services remain
  mocked at their boundaries; these tests do not require live service access.

Classify by the behavior exercised, not by speed or the number of imports.
Split mixed files when adding isolated cases alongside integration scenarios.
In-memory SQLite still belongs in integration.

## Database fixtures

The function-scoped `store` fixture in `integration/conftest.py` creates an isolated
in-memory SQLite database and disposes its engine after each test. Prefer it when
all database operations use the supplied Store. Concept2 integration tests retain
their foreign-key-enforcing fixture.

Use a database under `tmp_path` when the test needs a file, passes a database URL
through the CLI, or reopens the database with another engine. Keep persistence and
transaction behavior intact; do not disable SQLite durability globally.

On Linux hosts with slow disk flushes, temporary test files can live in RAM while
still exercising file-backed databases and independent connections:

```bash
TMPDIR=/dev/shm uv run poe test-integration
```

This is optional and platform-specific. The normal commands work without it.
