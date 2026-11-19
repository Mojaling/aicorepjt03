import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.domain import PlanDraft


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, conditions TEXT NOT NULL DEFAULT '{}',
                    messages TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL, status TEXT NOT NULL,
                    request TEXT NOT NULL, result TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS runs_session ON runs(session_id, created_at);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
                    session_id TEXT NOT NULL, kind TEXT NOT NULL, stage TEXT NOT NULL,
                    timestamp TEXT NOT NULL, payload TEXT NOT NULL,
                    FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS plans (
                    id TEXT PRIMARY KEY, body TEXT NOT NULL, starts_at TEXT NOT NULL,
                    ends_at TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, token_address TEXT NOT NULL,
                    pool_address TEXT NOT NULL, observed_at TEXT NOT NULL,
                    observed_ts REAL NOT NULL, body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS snapshots_lookup ON snapshots(token_address, pool_address, observed_ts);
                CREATE TABLE IF NOT EXISTS evaluations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, body TEXT NOT NULL,
                    created_at TEXT NOT NULL, FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS calendar_events (
                    id TEXT PRIMARY KEY, plan_id TEXT NOT NULL UNIQUE, body TEXT NOT NULL,
                    starts_at TEXT NOT NULL, ends_at TEXT NOT NULL, created_at TEXT NOT NULL
                );
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get_session(self, session_id: str | None = None) -> dict:
        session_id = session_id or uuid4().hex
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO sessions(id,updated_at) VALUES (?,?)", (session_id, now_iso()))
            row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        return {"id": row["id"], "conditions": json.loads(row["conditions"]), "messages": json.loads(row["messages"])}

    def update_session(self, session_id: str, conditions: dict, user_message: str, answer: str):
        session = self.get_session(session_id)
        messages = (session["messages"] + [
            {"role": "user", "content": user_message[:4000]},
            {"role": "assistant", "content": answer[:2500]},
        ])[-12:]
        with self.connection() as db:
            db.execute("UPDATE sessions SET conditions=?,messages=?,updated_at=? WHERE id=?",
                       (dump(conditions), dump(messages), now_iso(), session_id))

    def create_run(self, session_id: str, request: dict) -> str:
        run_id = uuid4().hex
        now = now_iso()
        with self.connection() as db:
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)",
                       (run_id, session_id, "pending", dump(request), None, now, now))
        return run_id

    def finish_run(self, run_id: str, status: str, result: dict | None = None):
        with self.connection() as db:
            db.execute("UPDATE runs SET status=?,result=?,updated_at=? WHERE id=?",
                       (status, dump(result) if result is not None else None, now_iso(), run_id))

    def get_run(self, run_id: str) -> dict | None:
        with self.connection() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            return None
        value = dict(row)
        value["request"] = json.loads(value["request"])
        value["result"] = json.loads(value["result"]) if value["result"] else None
        return value

    def list_runs(self, session_id: str | None = None) -> list[dict]:
        with self.connection() as db:
            if session_id:
                rows = db.execute("SELECT id,session_id,status,created_at,updated_at FROM runs WHERE session_id=? ORDER BY created_at DESC LIMIT 100", (session_id,)).fetchall()
            else:
                rows = db.execute("SELECT id,session_id,status,created_at,updated_at FROM runs ORDER BY created_at DESC LIMIT 100").fetchall()
        return [dict(row) for row in rows]

    def append_event(self, event: dict):
        with self.connection() as db:
            db.execute("INSERT INTO events(run_id,session_id,kind,stage,timestamp,payload) VALUES (?,?,?,?,?,?)", (
                event["run_id"], event["session_id"], event["kind"], event["stage"], event["timestamp"], dump(event["payload"]),
            ))

    def get_events(self, run_id: str, include_responses: bool = False) -> list[dict]:
        with self.connection() as db:
            rows = db.execute("SELECT * FROM events WHERE run_id=? ORDER BY id LIMIT 1000", (run_id,)).fetchall()
        events = []
        for row in rows:
            payload = json.loads(row["payload"])
            if not include_responses and "response" in payload:
                payload.pop("response")
                payload["response_url"] = f"/api/runs/{run_id}/outputs/{payload['tool']}?event_id={row['id']}"
            events.append({**dict(row), "payload": payload})
        return events

    def get_tool_response(self, run_id: str, tool_name: str, event_id: int | None = None) -> dict | None:
        with self.connection() as db:
            rows = db.execute("SELECT id,payload FROM events WHERE run_id=? AND kind='tool_response' ORDER BY id DESC", (run_id,)).fetchall()
        for row in rows:
            payload = json.loads(row["payload"])
            if payload.get("tool") == tool_name and (event_id is None or row["id"] == event_id):
                return payload.get("response")
        return None

    def delete_run(self, run_id: str) -> bool:
        with self.connection() as db:
            return db.execute("DELETE FROM runs WHERE id=? AND status NOT IN ('pending','running')", (run_id,)).rowcount > 0

    def list_log_sessions(self) -> list[dict]:
        with self.connection() as db:
            rows = db.execute("SELECT session_id,COUNT(*) AS run_count,MAX(created_at) AS updated_at FROM runs GROUP BY session_id ORDER BY updated_at DESC LIMIT 100").fetchall()
        return [dict(row) for row in rows]

    def delete_session_logs(self, session_id: str) -> bool:
        with self.connection() as db:
            if db.execute("SELECT 1 FROM runs WHERE session_id=? AND status IN ('pending','running')", (session_id,)).fetchone():
                return False
            db.execute("DELETE FROM runs WHERE session_id=?", (session_id,))
        return True

    def list_plans(self) -> list[dict]:
        with self.connection() as db:
            rows = db.execute("SELECT * FROM plans ORDER BY starts_at DESC LIMIT 100").fetchall()
        return [self._plan(row) for row in rows]

    def save_evaluation(self, run_id: str, value: dict):
        with self.connection() as db:
            db.execute("INSERT INTO evaluations(run_id,body,created_at) VALUES (?,?,?)", (run_id,dump(value),now_iso()))

    def latest_evaluation(self, run_id: str) -> dict | None:
        with self.connection() as db:
            row=db.execute("SELECT body FROM evaluations WHERE run_id=? ORDER BY id DESC LIMIT 1",(run_id,)).fetchone()
        return json.loads(row["body"]) if row else None

    def list_calendar_events(self, starts_at: datetime, ends_at: datetime) -> list[dict]:
        with self.connection() as db:
            rows=db.execute("SELECT body FROM calendar_events WHERE starts_at<? AND ends_at>? ORDER BY starts_at",
                            (ends_at.astimezone(timezone.utc).isoformat(),starts_at.astimezone(timezone.utc).isoformat())).fetchall()
        return [json.loads(row["body"]) for row in rows]

    def register_calendar_event(self, event: dict) -> dict:
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO calendar_events VALUES (?,?,?,?,?,?)", (
                event["id"],event["plan_id"],dump(event),event["starts_at"],event["ends_at"],now_iso()))
            row=db.execute("SELECT body FROM calendar_events WHERE plan_id=?",(event["plan_id"],)).fetchone()
        return json.loads(row["body"])

    @staticmethod
    def _plan(row) -> dict:
        body = json.loads(row["body"])
        return {**body, "id": row["id"], "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def get_plan(self, plan_id: str) -> dict | None:
        with self.connection() as db:
            row = db.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
        return self._plan(row) if row else None

    def save_plan(self, draft: PlanDraft, plan_id: str | None = None) -> dict:
        plan_id = plan_id or uuid4().hex
        starts = draft.starts_at.astimezone(timezone.utc).isoformat()
        ends = draft.ends_at.astimezone(timezone.utc).isoformat()
        body = draft.model_dump(mode="json")
        body["sample_count"] = draft.sample_count
        now = now_iso()
        with self.connection() as db:
            overlaps = db.execute("SELECT id,body FROM plans WHERE id<>? AND starts_at<? AND ends_at>?", (plan_id, ends, starts)).fetchall()
            db.execute("""INSERT INTO plans VALUES (?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET body=excluded.body, starts_at=excluded.starts_at,
                ends_at=excluded.ends_at,updated_at=excluded.updated_at""", (plan_id, dump(body), starts, ends, now, now))
        return {"plan": self.get_plan(plan_id), "overlaps": [{"id": row["id"], "title": json.loads(row["body"])["title"]} for row in overlaps]}

    def delete_plan(self, plan_id: str) -> bool:
        with self.connection() as db:
            return db.execute("DELETE FROM plans WHERE id=?", (plan_id,)).rowcount > 0

    def add_snapshot(self, token_address: str, pool: dict, at: datetime):
        at = at.astimezone(timezone.utc)
        body = {key: pool.get(key) for key in ("pool_address", "liquidity_usd", "volume_h24", "volume_h1", "base_symbol", "quote_symbol", "source")}
        with self.connection() as db:
            db.execute("INSERT INTO snapshots(token_address,pool_address,observed_at,observed_ts,body) VALUES (?,?,?,?,?)",
                       (token_address, pool["pool_address"], at.isoformat(), at.timestamp(), dump(body)))

    def snapshot_before(self, token_address: str, pool_address: str, cutoff: datetime, tolerance_seconds: int = 3600) -> dict | None:
        timestamp = cutoff.timestamp()
        with self.connection() as db:
            row = db.execute("SELECT * FROM snapshots WHERE token_address=? AND pool_address=? AND observed_ts<=? AND observed_ts>=? ORDER BY observed_ts DESC LIMIT 1",
                             (token_address, pool_address, timestamp, timestamp - tolerance_seconds)).fetchone()
        return {**json.loads(row["body"]), "token_address": row["token_address"], "observed_at": row["observed_at"]} if row else None
