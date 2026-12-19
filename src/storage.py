import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from src.schema import Scenario


class ScenarioSQLiteStore:
    """Versioned SQLite persistence layer for scenarios alongside JSON seed files."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path), timeout=5.0)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scenarios (
                    id TEXT PRIMARY KEY,
                    schema_version TEXT NOT NULL,
                    name TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def upsert_scenario(self, scenario: Scenario) -> None:
        now = datetime.now(timezone.utc).isoformat()
        payload = scenario.model_dump_json()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO scenarios (id, schema_version, name, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    schema_version = excluded.schema_version,
                    name = excluded.name,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (scenario.id, scenario.schema_version, scenario.name, payload, now),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_scenario(self, scenario_id: str) -> Optional[Scenario]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM scenarios WHERE id = ?",
                (scenario_id,),
            ).fetchone()
        if not row:
            return None
        return Scenario(**json.loads(row[0]))

    def list_scenarios(self) -> List[Scenario]:
        with self._connect() as conn:
            rows = conn.execute("SELECT payload_json FROM scenarios ORDER BY id").fetchall()
        out: List[Scenario] = []
        for (payload,) in rows:
            try:
                out.append(Scenario(**json.loads(payload)))
            except Exception:
                continue
        return out

    def sync_from_json_dir(self, scenarios_dir: Path) -> None:
        if not scenarios_dir.exists():
            return
        for file_path in sorted(scenarios_dir.glob("*.json")):
            try:
                data = json.loads(file_path.read_text(encoding="utf-8"))
                self.upsert_scenario(Scenario(**data))
            except Exception:
                continue

    def delete_scenario(self, scenario_id: str) -> bool:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("DELETE FROM scenarios WHERE id = ?", (scenario_id,))
            conn.commit()
            return cur.rowcount > 0
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
