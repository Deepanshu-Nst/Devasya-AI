from sqlalchemy import create_engine, inspect
import os
import sys

# Credential removed in M1 (was hard-coded). Rotate the Neon password; see docs/milestones/M1.md.
db_url = os.environ["DATABASE_URL"]
try:
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    print("Tables:", tables)
    if "tasks" in tables:
        print("tasks table columns:", [col['name'] for col in inspector.get_columns("tasks")])
except Exception as e:
    print("Error:", e)
