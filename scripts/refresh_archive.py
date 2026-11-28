"""Explicit, recoverable metadata-only update; never invokes the video pipeline."""

import argparse
import fcntl
import json
import sqlite3
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import Application
from breviarium.models import QualityModels
from breviarium.store import Store
from breviarium.obsidian import export_linked


def refresh(*, apply=False, export_notes=False):
    data = ROOT / "data"
    if not (data / "archive.sqlite3").is_file():
        raise SystemExit("Nessun archivio da aggiornare.")
    with (data / "instance.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Chiudi breviarium prima di aggiornare l’archivio.")
        store = Store(data)
        try:
            items = [
                i
                for i in store.items()
                if i.get("result") and i["status"] not in ("queued", "running", "duplicate")
            ]
            if not apply:
                print(
                    json.dumps(
                        {"analyses": len(items), "export": export_notes, "apply": False}, indent=2
                    )
                )
                return
            backup = data / "maintenance" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup.mkdir(parents=True)
            with sqlite3.connect(backup / "archive.sqlite3") as target:
                store.db.backup(target)
            app = Application.__new__(Application)
            app.store = store
            app.data = data
            app.settings_file = data / "settings.json"
            app.settings = json.loads(app.settings_file.read_text())
            app.config_lock = threading.RLock()
            app.model = QualityModels(ROOT)
            app.model.start()
            if not app.model.status["ready"]:
                raise SystemExit(app.model.status["message"])
            report = []
            try:
                for item in items:
                    row = {"id": item["id"], "title": item["title"]}
                    before = {
                        k: item["result"].get(k)
                        for k in (
                            "summary",
                            "points",
                            "lists",
                            "frames",
                            "processing_seconds",
                            "stage_seconds",
                        )
                    }
                    try:
                        if (
                            item["source_kind"] == "link"
                            and item["source_url"]
                            and item.get("description_origin") != "manual"
                        ):
                            try:
                                item = app.refresh_description(item)
                                row["description"] = "retrieved"
                            except Exception as error:
                                row["description_error"] = str(error)[:300]
                        elif item.get("description"):
                            item = app.save_description(item, item["description"], analyze=True)
                        else:
                            row["description"] = "file_without_post_description"
                        item = app.prepare_export(store.get(item["id"]))
                        if any(item["result"].get(k) != v for k, v in before.items()):
                            raise RuntimeError("Contenuto del video cambiato: controlla il backup.")
                        if export_notes:
                            settings = app.get_settings()
                            if not settings["vault_path"]:
                                raise ValueError("Configura prima il vault Obsidian.")
                            path = export_linked(
                                app.model,
                                item,
                                data,
                                settings["vault_path"],
                                settings["export_folder"],
                            )
                            store.update(item["id"], obsidian_path=path)
                            row["exported"] = True
                        row["passed"] = True
                    except Exception as error:
                        row.update(passed=False, error=str(error)[:300])
                    report.append(row)
                    (backup / "report.json").write_text(
                        json.dumps(report, ensure_ascii=False, indent=2)
                    )
                    print(json.dumps(row, ensure_ascii=False), flush=True)
            finally:
                app.model.stop()
            if any(not r["passed"] for r in report):
                raise SystemExit(
                    "Alcune operazioni richiedono attenzione: consulta il report locale."
                )
        finally:
            store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--export", action="store_true", dest="export_notes")
    refresh(**vars(parser.parse_args()))
