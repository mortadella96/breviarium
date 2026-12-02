import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


QUEUED_TRASH_MESSAGE = "Moved to Trash from the queue"


def is_trashed_queue_item(item):
    return bool(item.get("deleted_at") and item["status"] == "queued"
                and item["message"] == QUEUED_TRASH_MESSAGE)


def now():
    return datetime.now(timezone.utc).isoformat()


def analysis_datetime(value):
    if value:
        local = datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/Rome"))
        return local.strftime("%d/%m/%Y alle %H:%M:%S %Z")
    return ""


def result_status(has_warnings):
    return (
        {"status": "review", "message": "Completed with warnings"}
        if has_warnings
        else {"status": "completed", "message": "Note ready"}
    )


def canonical_video(url):
    from .platforms import canonical_post

    return canonical_post(url)


def fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for part in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.root / "archive.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS items (
              id TEXT PRIMARY KEY, title TEXT NOT NULL, creator TEXT NOT NULL DEFAULT '',
              source_url TEXT NOT NULL DEFAULT '', source_kind TEXT NOT NULL,
              filename TEXT NOT NULL DEFAULT '', media_path TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL, stage TEXT NOT NULL DEFAULT '', progress INTEGER NOT NULL DEFAULT 0,
              message TEXT NOT NULL DEFAULT '', result_json TEXT, attempt INTEGER NOT NULL DEFAULT 0,
              duplicate_of TEXT, obsidian_path TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS source_keys (key TEXT PRIMARY KEY, item_id TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
              id INTEGER PRIMARY KEY, item_id TEXT, kind TEXT NOT NULL, message TEXT NOT NULL,
              created_at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS history (
              id INTEGER PRIMARY KEY, item_id TEXT NOT NULL, attempt INTEGER NOT NULL,
              result_json TEXT NOT NULL, created_at TEXT NOT NULL
            );
        """)
        columns = {r[1] for r in self.db.execute("PRAGMA table_info(items)")}
        for name, definition in {
            "manual_title": "TEXT NOT NULL DEFAULT ''",
            "deleted_at": "TEXT",
            "analysis_mode": "TEXT NOT NULL DEFAULT 'fast'",
            "queued_at": "TEXT",
            "queue_priority": "INTEGER NOT NULL DEFAULT 0",
            "started_at": "TEXT",
            "finished_at": "TEXT",
            "analyzed_at": "TEXT",
            "failure_code": "TEXT",
            "elapsed_seconds": "REAL NOT NULL DEFAULT 0",
            "elapsed_estimated": "INTEGER NOT NULL DEFAULT 0",
            "description": "TEXT NOT NULL DEFAULT ''",
            "description_origin": "TEXT NOT NULL DEFAULT ''",
            "description_checked_at": "TEXT",
            "description_truncated": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if name not in columns:
                self.db.execute(f"ALTER TABLE items ADD COLUMN {name} {definition}")
        if "analyzed_at" not in columns:
            self.db.execute("""
                UPDATE items
                SET analyzed_at = COALESCE(
                    CASE WHEN stage = 'done' AND elapsed_estimated = 0 THEN finished_at END,
                    (SELECT created_at FROM events
                     WHERE events.item_id = items.id AND kind IN ('review', 'completed')
                     ORDER BY id DESC LIMIT 1)
                )
                WHERE result_json IS NOT NULL
            """)
        self.db.commit()

    def waiting_tiktok(self):
        with self.lock:
            return self.db.execute(
                """SELECT id, started_at FROM items
                   WHERE status = 'waiting_login' AND deleted_at IS NULL
                   ORDER BY queued_at, created_at"""
            ).fetchall()

    def get(self, item_id):
        with self.lock:
            row = self.db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
            return self.decode(row) if row else None

    @staticmethod
    def decode(row):
        item = dict(row)
        raw_result = item.pop("result_json")
        item["result"] = json.loads(raw_result) if raw_result else None
        item["has_result"] = bool(item["result"])
        from .platforms import platform_for_url

        try:
            item["platform"] = (
                platform_for_url(item["source_url"]) if item["source_kind"] == "link" else ""
            )
        except ValueError:
            item["platform"] = ""
        from .descriptions import description_signature

        result = item["result"] or {}
        description = item.get("description", "")
        item["description_needs_analysis"] = bool(
            item["result"]
            and (description or result.get("description_used"))
            and result.get("description_signature") != description_signature(description)
        )
        if item.get("started_at") and not item.get("finished_at") and item["status"] == "running":
            item["elapsed_seconds"] = max(
                0,
                (
                    datetime.now(timezone.utc) - datetime.fromisoformat(item["started_at"])
                ).total_seconds(),
            )
        return item

    def items(self, include_deleted=False):
        with self.lock:
            where = "" if include_deleted else " WHERE deleted_at IS NULL"
            return [
                self.decode(row)
                for row in self.db.execute(
                    "SELECT * FROM items" + where + " ORDER BY created_at DESC"
                )
            ]

    def queued_ids(self):
        with self.lock:
            return [
                row[0]
                for row in self.db.execute(
                    """SELECT id FROM items WHERE status='queued' AND deleted_at IS NULL
                       ORDER BY queue_priority, COALESCE(queued_at, created_at), created_at, id"""
                )
            ]

    def move_to_front(self, item_id):
        with self.lock:
            waiting = self.queued_ids()
            if item_id not in waiting:
                return False
            if item_id != waiting[0]:
                self.db.execute(
                    """UPDATE items SET queue_priority=(
                           SELECT MIN(queue_priority) - 1 FROM items
                           WHERE status='queued' AND deleted_at IS NULL
                       ), updated_at=? WHERE id=?""",
                    (now(), item_id),
                )
                self.db.commit()
            return True

    def recent_stage_timings(self, mode, pipeline):
        with self.lock:
            rows = self.db.execute(
                """SELECT json_extract(result_json, '$.stage_seconds')
                   FROM items
                   WHERE analysis_mode=? AND COALESCE(json_extract(result_json, '$.pipeline'), '')=?
                     AND status IN ('completed', 'review') AND deleted_at IS NULL
                     AND json_type(result_json, '$.stage_seconds')='object'
                   ORDER BY analyzed_at DESC LIMIT 24""",
                (mode, pipeline),
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def lookup(self, key):
        with self.lock:
            row = self.db.execute(
                "SELECT k.item_id FROM source_keys k JOIN items i ON i.id=k.item_id WHERE k.key=? AND i.deleted_at IS NULL",
                (key,),
            ).fetchone()
            return self.get(row[0]) if row else None

    def add(
        self,
        *,
        source_kind,
        title,
        creator="",
        source_url="",
        filename="",
        media_path="",
        keys=(),
        analysis_mode="fast",
        description="",
    ):
        from .descriptions import clean_description

        description = clean_description(description)
        with self.lock:
            for key in keys:
                old = self.lookup(key)
                if old:
                    return old, True
            item_id = uuid.uuid4().hex[:16]
            stamp = now()
            self.db.execute(
                """INSERT INTO items
                (id,title,creator,source_url,source_kind,filename,media_path,status,created_at,updated_at,analysis_mode,queued_at)
                VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?)""",
                (
                    item_id,
                    title,
                    creator,
                    source_url,
                    source_kind,
                    filename,
                    media_path,
                    stamp,
                    stamp,
                    analysis_mode,
                    stamp,
                ),
            )
            for key in keys:
                self.db.execute("INSERT OR REPLACE INTO source_keys VALUES (?,?)", (key, item_id))
            self.db.commit()
            if description:
                self.update(
                    item_id,
                    description=description,
                    description_origin="manual",
                    description_checked_at=stamp,
                )
            return self.get(item_id), False

    def bind_keys(self, item_id, keys):
        with self.lock:
            for key in keys:
                found = self.lookup(key)
                if found and found["id"] != item_id:
                    return found
            for key in keys:
                self.db.execute("INSERT OR REPLACE INTO source_keys VALUES (?,?)", (key, item_id))
            self.db.commit()
            return None

    def merge_keys(self, source_id, target_id):
        with self.lock:
            self.db.execute(
                "UPDATE source_keys SET item_id=? WHERE item_id=?", (target_id, source_id)
            )
            self.db.commit()

    def update(self, item_id, **values):
        allowed = {
            "title",
            "manual_title",
            "creator",
            "source_url",
            "filename",
            "media_path",
            "status",
            "stage",
            "progress",
            "message",
            "result_json",
            "attempt",
            "duplicate_of",
            "obsidian_path",
            "deleted_at",
            "analysis_mode",
            "queued_at",
            "queue_priority",
            "started_at",
            "finished_at",
            "analyzed_at",
            "failure_code",
            "elapsed_seconds",
        }
        allowed.add("elapsed_estimated")
        allowed.update(
            ("description", "description_origin", "description_checked_at", "description_truncated")
        )
        if not values or not set(values) <= allowed:
            raise ValueError("Invalid update")
        values["updated_at"] = now()
        with self.lock:
            if values.get("result_json") and "manual_title" not in values:
                row = self.db.execute(
                    "SELECT manual_title FROM items WHERE id=?", (item_id,)
                ).fetchone()
                if row and row["manual_title"]:
                    result = json.loads(values["result_json"])
                    result["title"] = row["manual_title"]
                    values["result_json"] = json.dumps(result, ensure_ascii=False)
            self.db.execute(
                "UPDATE items SET " + ",".join(f"{k}=?" for k in values) + " WHERE id=?",
                (*values.values(), item_id),
            )
            self.db.commit()

    def complete(self, item_id, result):
        with self.lock:
            old = self.get(item_id)
            if old.get("deleted_at"):
                return
            if old["manual_title"]:
                result = dict(result, title=old["manual_title"])
            if old["result"]:
                self.db.execute(
                    "INSERT INTO history (item_id,attempt,result_json,created_at) VALUES (?,?,?,?)",
                    (
                        item_id,
                        old["attempt"] - 1,
                        json.dumps(old["result"], ensure_ascii=False),
                        now(),
                    ),
                )
            stamp = now()
            status = result_status(bool(result.get("warnings")))
            self.update(
                item_id,
                title=result["title"],
                result_json=json.dumps(result, ensure_ascii=False),
                progress=100,
                stage="done",
                obsidian_path=None,
                finished_at=stamp,
                analyzed_at=stamp,
                elapsed_seconds=result.get("processing_seconds", old["elapsed_seconds"]),
                **status,
            )
            self.event(
                item_id,
                status["status"],
                status["message"],
            )

    def event(self, item_id, kind, message):
        with self.lock:
            self.db.execute(
                "INSERT INTO events (item_id,kind,message,created_at) VALUES (?,?,?,?)",
                (item_id, kind, message, now()),
            )
            self.db.commit()

    def events(self):
        with self.lock:
            events = [
                dict(r)
                for r in self.db.execute(
                    "SELECT e.* FROM events e JOIN items i ON i.id=e.item_id WHERE i.deleted_at IS NULL ORDER BY e.id DESC LIMIT 80"
                )
            ]
        for event in events:
            if event["kind"] in ("review", "completed"):
                event["message"] = result_status(event["kind"] == "review")["message"]
        return events

    def trash(self, item_id, *, from_queue=False):
        changes = {"deleted_at": now()}
        if from_queue:
            changes["message"] = QUEUED_TRASH_MESSAGE
        self.update(item_id, **changes)

    def restore(self, item_id, *, requeue=False):
        with self.lock:
            item = self.get(item_id)
            if not item or not item.get("deleted_at"):
                raise ValueError("The analysis is not in the trash.")
            if requeue and not is_trashed_queue_item(item):
                raise ValueError("This video was not removed from the queue.")
            keys = []
            if item["source_url"]:
                keys.append(canonical_video(item["source_url"]))
            if item["media_path"] and Path(item["media_path"]).is_file():
                keys.append("sha256:" + fingerprint(item["media_path"]))
            if any(self.lookup(key) for key in keys):
                raise ValueError("This video is already in the archive. Open its analysis.")
            for key in keys:
                self.db.execute("INSERT OR REPLACE INTO source_keys VALUES (?,?)", (key, item_id))
            status = (
                ("review" if item["result"].get("warnings") else "completed")
                if item["result"]
                else "interrupted"
            )
            if requeue:
                self.update(
                    item_id, deleted_at=None, status="queued", message="Queued",
                    stage="queued", progress=0, queue_priority=0, queued_at=now(),
                )
            else:
                self.update(item_id, deleted_at=None, status=status, message="Analysis restored")
            return self.get(item_id)

    def acknowledge(self):
        with self.lock:
            self.db.execute("UPDATE events SET seen=1")
            self.db.commit()

    def recover(self):
        for item in self.items():
            if item["status"] == "running" and item["stage"] == "queued" and not item["started_at"]:
                self.update(item["id"], status="queued")
                continue
            if item["status"] in ("running", "pausing"):
                pausing = item["status"] == "pausing"
                timing = {}
                if item.get("started_at") and not item.get("finished_at"):
                    recorded = datetime.fromisoformat(item["updated_at"])
                    started = datetime.fromisoformat(item["started_at"])
                    timing = {
                        "finished_at": item["updated_at"],
                        "elapsed_seconds": max(0, (recorded - started).total_seconds()),
                        "elapsed_estimated": 1,
                    }
                self.update(
                    item["id"],
                    status="paused" if pausing else "interrupted",
                    message=(
                        "Paused. Resume when you are ready."
                        if pausing
                        else "Breviarium closed during the analysis. You can retry."
                    ),
                    **timing,
                )
                if not pausing:
                    self.event(
                        item["id"], "interrupted", "Analysis interrupted when Breviarium closed."
                    )

    def close(self):
        with self.lock:
            self.db.close()
