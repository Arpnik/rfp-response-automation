"""Developer commands.

    uv run python -m backend.app.manage reset-db   # drop and recreate every table (dev only; deletes data)
    uv run python -m backend.app.manage init-db    # create missing tables
"""

import sys

from sqlmodel import SQLModel

from ai_workflows.persistence.db import engine, init_db


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "reset-db":
        SQLModel.metadata.drop_all(engine())
        init_db()
        with engine().begin() as c:  # LangGraph checkpoints refer to old threads; clear them too
            for t in ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"):
                c.exec_driver_sql(f"DROP TABLE IF EXISTS {t}") if engine().dialect.name == "postgresql" else None
        print("Database reset.")
    elif cmd == "init-db":
        init_db()
        print("Tables created.")
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
