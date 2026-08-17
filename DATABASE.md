# Database

SQLAlchemy models in `backend/app/models/orm.py`.

Internal IDs: UUID strings. Public case numbers: `CYB-POC-{year}-{seq:06d}` via `case_counters`.

Tables: `users`, `cases`, `victims`, `incidents`, `transactions`, `suspects`, `calls`, `transcripts`, `evidence`, `case_events`, `audit_logs`, `ai_decisions`, `case_counters`.

Transcripts keep `original_text` plus optional `translated_text` (never overwrite original).

Local default: SQLite `./data/cyb_poc.db`. Docker: Postgres 16.

Migrations: `create_all` on startup for POC. Alembic not required until schema freeze.
