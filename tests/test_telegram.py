import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler

from app import ANALYSIS_MODES, WINDOWS, Application
from breviarium.store import Store
from breviarium.telegram import TelegramError, TelegramInbox, telegram_call

TOKEN = "123456789:" + "a" * 35
TIKTOK = "https://www.tiktok.com/@creator/video/7411000000000000000"
REEL = "https://www.instagram.com/reel/Example_Reel/"
POST_ALIAS = "https://www.instagram.com/p/Example_Reel/?igsh=test"


class TelegramTransportTests(unittest.TestCase):
    def test_bot_requests_disable_system_and_environment_proxies(self):
        with patch("breviarium.telegram.build_opener") as build_opener:
            opener = build_opener.return_value
            opener.open.return_value.__enter__.return_value.read.return_value = (
                b'{"ok": true, "result": {}}'
            )
            self.assertEqual(telegram_call(TOKEN, "getMe", {}), {})
        proxy = next(
            (handler for handler in build_opener.call_args.args if isinstance(handler, ProxyHandler)),
            None,
        )
        self.assertIsNotNone(proxy)
        self.assertEqual(proxy.proxies, {})


class FakeTelegram:
    def __init__(self):
        self.updates = []
        self.sent = []
        self.send_fails = False
        self.next_id = 1

    def add(self, text, chat_id=42, kind="private", sender_id=None):
        number = self.next_id
        self.next_id += 1
        self.updates.append(
            {
                "update_id": number,
                "message": {
                    "message_id": 100 + number,
                    "chat": {"id": chat_id, "type": kind},
                    "from": {"id": chat_id if sender_id is None else sender_id},
                    "text": text,
                },
            }
        )
        return 100 + number

    def __call__(self, token, method, payload):
        if token != TOKEN:
            raise AssertionError("Expected the test credential")
        if method == "getMe":
            return {"is_bot": True, "username": "breviarium_test_bot"}
        if method == "getUpdates":
            self.updates = [u for u in self.updates if u["update_id"] >= payload["offset"]]
            return self.updates
        if method == "sendMessage":
            if self.send_fails:
                raise TelegramError("Connessione interrotta")
            self.sent.append(payload)
            return {"message_id": len(self.sent)}
        raise AssertionError(method)


class TelegramInboxTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        app = Application.__new__(Application)
        app.data = Path(self.folder.name)
        app.store = Store(app.data)
        self.addCleanup(app.store.close)
        app.settings = {"analysis_mode": ANALYSIS_MODES[-1]}
        import threading

        app.config_lock = threading.RLock()
        self.enqueued = []
        app.worker = SimpleNamespace(enqueue=self.enqueued.append)
        self.app = app
        self.api = FakeTelegram()
        self.inbox = self.make_inbox()

    def make_inbox(self):
        return TelegramInbox(self.app.data, self.app.add_link, self.app.store.get, self.api)

    def pair(self):
        url = self.inbox.connect(TOKEN)["pair_url"]
        code = parse_qs(urlsplit(url).query)["start"][0]
        self.api.add("/start " + code)
        self.inbox.step()
        self.inbox.step()
        self.assertTrue(self.inbox.status()["paired"])
        self.api.sent.clear()
        return code

    def queue(self, text):
        message_id = self.api.add(text)
        self.inbox.step()
        self.inbox.step()
        return message_id

    def test_delayed_link_is_enqueued_and_receives_recovery_receipt(self):
        self.pair()
        self.api.add(REEL)
        self.api.updates[-1]["message"]["date"] = int(self.inbox.available_since) - 90
        self.inbox = self.make_inbox()
        self.inbox.step()
        self.inbox.step()
        self.assertEqual(len(self.enqueued), 1)
        self.assertIn(
            "Recuperato dopo il ritorno online del Mac · In coda", self.api.sent[0]["text"]
        )

    def test_resending_failed_download_requeues_same_item(self):
        item, duplicate = self.app.add_link(REEL)
        self.assertFalse(duplicate)
        self.app.store.update(item["id"], status="failed", stage="download")
        retried, duplicate = self.app.add_telegram_link(REEL)
        self.assertFalse(duplicate)
        self.assertEqual(retried["id"], item["id"])
        self.assertEqual(self.enqueued, [item["id"], item["id"]])
        self.assertEqual(len(self.app.store.items()), 1)

    def test_pairing_is_private_expiring_and_one_use(self):
        url = self.inbox.connect(TOKEN)["pair_url"]
        code = parse_qs(urlsplit(url).query)["start"][0]
        self.api.add("/start " + code, kind="group")
        self.api.add("/start " + code, chat_id=42, sender_id=99)
        self.api.add(REEL)
        self.inbox.step()
        self.assertFalse(self.inbox.status()["paired"])
        self.assertEqual(self.enqueued, [])

        self.inbox.save(dict(self.inbox.state, pair_until=0))
        self.api.add("/start " + code)
        self.inbox.step()
        self.assertFalse(self.inbox.status()["paired"])

        code = self.pair()
        self.api.add("/start " + code, chat_id=99)
        self.api.add(TIKTOK, chat_id=99)
        self.inbox.step()
        self.inbox.step()
        self.assertEqual(self.enqueued, [])
        self.assertEqual(self.api.sent, [])
        public = json.dumps(self.inbox.status())
        self.assertNotIn(TOKEN, public)
        self.assertNotIn(code, public)
        if not WINDOWS:
            self.assertEqual(self.inbox.path.stat().st_mode & 0o777, 0o600)

    def test_multi_platform_queue_and_final_replies_reference_original_message(self):
        self.pair()
        message_id = self.queue(f"Ecco i video: {REEL} e {TIKTOK}. {POST_ALIAS}")
        self.assertEqual(len(self.enqueued), 2)
        store = self.app.store
        self.assertEqual([store.get(i)["platform"] for i in self.enqueued], ["instagram", "tiktok"])
        self.assertTrue(all(store.get(i)["analysis_mode"] == ANALYSIS_MODES[-1] for i in self.enqueued))
        self.assertEqual(len(self.api.sent), 2)
        self.assertTrue(all("Ricevuto · In coda" in m["text"] for m in self.api.sent))

        store.complete(
            self.enqueued[0],
            {
                "title": "Argomento del reel",
                "warnings": [],
                "processing_seconds": 125,
                "summary": [{"text": "Testo che deve restare nel Mac.", "sources": ["v0"]}],
            },
        )
        store.update(
            self.enqueued[1], status="failed", message="Accedi a TikTok nelle impostazioni."
        )
        self.inbox.step()
        texts = [m["text"] for m in self.api.sent]
        self.assertIn("✓ Pronto · Argomento del reel · 2 min 05 s", texts[2])
        self.assertIn("Accedi a TikTok", texts[3])
        self.assertNotIn("Testo che deve restare nel Mac.", json.dumps(self.api.sent))
        self.assertTrue(
            all(m["reply_parameters"]["message_id"] == message_id for m in self.api.sent)
        )
        self.assertTrue(all(m["chat_id"] == 42 for m in self.api.sent))

    def test_login_notice_keeps_original_receipt_for_result_after_restart(self):
        self.pair()
        message_id = self.queue(TIKTOK)
        item_id = self.enqueued[0]
        self.app.store.update(item_id, status="waiting_login", stage="download")
        self.inbox.step()
        self.assertIn("In attesa di accesso a TikTok", self.api.sent[-1]["text"])
        self.inbox = self.make_inbox()
        self.inbox.step()
        self.assertEqual(len(self.api.sent), 2)
        self.app.store.update(item_id, status="queued")
        self.inbox.step()
        self.app.store.complete(
            item_id, {"title": "Post di prova", "warnings": [], "processing_seconds": 12}
        )
        self.inbox.step()
        self.assertEqual(len(self.api.sent), 3)
        self.assertIn("✓ Pronto", self.api.sent[-1]["text"])
        self.assertEqual(self.api.sent[-1]["reply_parameters"]["message_id"], message_id)
        self.assertEqual(self.inbox.state["deliveries"], [])

    def test_existing_link_is_not_requeued_and_review_result_is_explicit(self):
        self.pair()
        self.queue(REEL)
        item_id = self.enqueued[0]
        self.app.store.complete(
            item_id,
            {
                "title": "Post di prova",
                "warnings": ["Una scritta non è chiara."],
                "processing_seconds": 10,
            },
        )
        self.inbox.step()
        self.assertIn("Completato · Con avvisi", self.api.sent[-1]["text"])
        self.queue(POST_ALIAS)
        self.assertEqual(self.enqueued, [item_id])
        self.assertIn("Già presente", self.api.sent[-1]["text"])
        self.assertIn("Completato · Con avvisi", self.api.sent[-1]["text"])

    def test_outage_and_restart_keep_order_and_do_not_requeue(self):
        self.pair()
        message_id = self.api.add(REEL)
        self.inbox.step()
        self.api.send_fails = True
        with self.assertRaises(TelegramError):
            self.inbox.step()
        self.assertEqual(self.api.sent, [])
        self.app.store.update(self.enqueued[0], status="interrupted", message="Interrotta")
        self.inbox = self.make_inbox()
        self.api.send_fails = False
        self.inbox.step()
        self.inbox.step()
        self.assertEqual(len(self.enqueued), 1)
        self.assertEqual(len(self.api.sent), 2)
        self.assertIn("In coda", self.api.sent[0]["text"])
        self.assertIn("interrotta", self.api.sent[1]["text"])
        self.assertEqual(self.api.sent[1]["reply_parameters"]["message_id"], message_id)
        self.assertEqual(self.inbox.state["deliveries"], [])

    def test_groups_and_unsupported_urls_do_not_enqueue_and_disconnect_preserves_jobs(self):
        self.pair()
        self.api.add(REEL, kind="group")
        self.queue("https://instagram.com.example/reel/No/ https://www.instagram.com/example/")
        self.assertEqual(self.enqueued, [])
        self.assertEqual(len(self.api.sent), 1)
        self.queue(REEL)
        self.inbox.disconnect()
        self.inbox.step()
        self.assertFalse(self.inbox.path.exists())
        self.assertFalse(self.inbox.status()["configured"])
        self.assertEqual(self.app.store.get(self.enqueued[0])["status"], "queued")
