# Twiggy Genie

## Setup

Needs Python 3.10 or later and a Postgres database (Supabase works).

1. Copy `.env.example` to `.env` and set `DATABASE_URL`.
2. Run these commands in PowerShell from the repo root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ./backend
cd backend
alembic upgrade head
python scripts/seed.py
pytest -v
```

## AI usage log

| Date | Tool | Work done |
|---|---|---|
| 21 Dec 2026 | Claude (Sonnet 5.5) | Created the project skeleton: FastAPI `/health` app, `pyproject.toml`, `.gitignore`, `.env.example`, this README stub, dataset extraction, and the commits. |
| 21 Dec 2026 | Claude (Sonnet 5.5) | Wrote the database models, Alembic migration, seed script, seed tests and setup steps. Checked them on a temporary local Postgres. |
| 21 Dec 2026 | Claude (Sonnet 5.5) | Wrote M1: signup, login, bearer token check, profile routes, eval token route and their tests. Checked them on a temporary local Postgres. |
| 21 Dec 2026 | Claude (Opus 5.5) | Wrote M2: city in profile, guardrails, ETA, restaurant search and menu, cart, order preview and placement with confirmation ids, status simulator, and their tests. Checked them on a temporary local Postgres. |
