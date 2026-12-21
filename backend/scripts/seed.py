"""Load restaurants and dishes into the database. Safe to run again (upsert by id).

Run from the backend folder: python -m scripts.seed
or:                          python scripts/seed.py
"""

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy.dialects.postgresql import insert  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import Dish, Restaurant  # noqa: E402

DATA_DIR = BACKEND_DIR.parent / "data"
BATCH_SIZE = 500


def load(name: str) -> list[dict]:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def upsert(session: Session, model, rows: list[dict]) -> None:
    for start in range(0, len(rows), BATCH_SIZE):
        statement = insert(model).values(rows[start : start + BATCH_SIZE])
        updates = {c.name: statement.excluded[c.name] for c in model.__table__.columns if c.name != "id"}
        session.execute(statement.on_conflict_do_update(index_elements=["id"], set_=updates))


def main() -> None:
    restaurants = load("restaurants.json")
    dishes = load("dishes.json")
    # one transaction: all rows load, or none
    with Session(engine) as session, session.begin():
        upsert(session, Restaurant, restaurants)  # first, because dishes point to them
        upsert(session, Dish, dishes)
    print(f"Seeded {len(restaurants)} restaurants and {len(dishes)} dishes.")


if __name__ == "__main__":
    main()
