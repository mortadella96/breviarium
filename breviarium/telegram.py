"""Private Telegram inbox with persistent delivery of analysis receipts."""

import hmac
import json
import re
import secrets
import ssl
import threading
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .obsidian import atomic_write
from .store import canonical_video

TOKEN = re.compile(r"[1-9][0-9]{4,19}:[A-Za-z0-9_-]{20,100}")
USERNAME = re.compile(r"[A-Za-z0-9_]{5,32}")
URL = re.compile(r'https?://[^\s<>"“”]+', re.IGNORECASE)
PAIR_SECONDS = 15 * 60
MAX_DELIVERIES = 100
MAX_LINKS = 5
ACTIVE = ("queued", "running", "pausing", "paused", "waiting_login")
LOGIN_NOTICE = (
    "In attesa di accesso a TikTok. Completa l’accesso in Impostazioni su Breviarium. "
    "Il contenuto tornerà in coda e riceverai qui l’esito."
)
POLL_GAP = 30


class TelegramError(Exception):
    """User-facing connection error with no request or credential details."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def telegram_call(token, method, payload):
    if not TOKEN.fullmatch(token):
        raise TelegramError("Il token del bot non è valido.")
    request = Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        mac_certificates = Path("/etc/ssl/cert.pem")
        context = ssl.create_default_context()
        if mac_certificates.is_file():
            context.load_verify_locations(cafile=str(mac_certificates))
        opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context))
        with opener.open(request, timeout=9) as response:
            raw = response.read(512 * 1024 + 1)
        if len(raw) > 512 * 1024:
            raise ValueError()
        data = json.loads(raw)
        if data.get("ok") is not True:
            raise ValueError()
        return data["result"]
    except HTTPError as error:
        messages = {
            401: "Telegram non riconosce il token del bot. Verificalo in BotFather.",
            404: "Telegram non riconosce il token del bot. Verificalo in BotFather.",
            409: "Il bot è già in ascolto altrove. Usa un bot dedicato a breviarium.",
            403: "Apri la chat del bot su Telegram e verifica che possa risponderti.",
            429: "Telegram sta limitando le richieste. Il Mac riproverà.",
        }
        code = error.code
        error.close()
        raise TelegramError(messages.get(code, "Telegram non è raggiungibile.")) from None
    except (OSError, HTTPException, ValueError, KeyError, AttributeError):
        raise TelegramError(
            "Telegram non è raggiungibile. Controlla la connessione del Mac."
        ) from None


def post_links(message):
    text = message.get("text", message.get("caption", ""))
    candidates = URL.findall(text) if isinstance(text, str) else []
    candidates.extend(
        entity["url"]
        for key in ("entities", "caption_entities")
        for entity in message.get(key, [])
        if entity.get("type") == "text_link" and isinstance(entity.get("url"), str)
    )
    links = {}
    for candidate in candidates:
        url = candidate.rstrip("),.;!?]")
        try:
            links.setdefault(canonical_video(url), url)
        except ValueError:
            continue
    return list(links.values())


def analysis_report(item):
    status = item["status"]
    if status in ("completed", "review"):
        label = "✓ Pronto" if status == "completed" else "Completato · Con avvisi"
        title = item["title"].strip()[:180]
        minutes, seconds = divmod(round(item.get("elapsed_seconds") or 0), 60)
        duration = f" · {minutes} min {seconds:02d} s" if minutes else f" · {seconds} s"
        return f"{label} · {title}{duration}\nAppunto disponibile nell’archivio di breviarium."
    if status == "interrupted":
        return "Analisi interrotta. Puoi riprovare dall’archivio di breviarium."
    if status == "failed":
        reason = item.get("message") or "Riapri breviarium per riprovare."
        step = (
            "Recupero dal link non riuscito."
            if item.get("stage") == "download" else "Analisi non riuscita."
        )
        return f"{step} {reason[:350]}"
    if status == "duplicate":
        return "Già presente nell’archivio di breviarium."
    return None


class TelegramInbox:
    def __init__(self, data_dir, add_link, get_item, call=telegram_call):
        self.path = Path(data_dir) / "private" / "telegram.json"
        self.add_link, self.get_item, self.call = add_link, get_item, call
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stopped = False
        self.last_contact = self.available_since = time.time()
        self.error = ""
        self.state = {}
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text())
                if not TOKEN.fullmatch(data["token"]) or not USERNAME.fullmatch(data["username"]):
                    raise ValueError()
                if not isinstance(data["deliveries"], list):
                    raise ValueError()
                self.state = data
        except (OSError, ValueError, TypeError, KeyError):
            self.error = "Configurazione Telegram illeggibile. Collega di nuovo il bot."
        self.thread = threading.Thread(target=self.run, name="telegram", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        with self.lock:
            self.stopped = True
            self.wake.set()

    def status(self):
        with self.lock:
            state = self.state
            return {
                "configured": bool(state),
                "paired": bool(state.get("chat_id")),
                "username": state.get("username", ""),
                "pending_pair": state.get("pair_until", 0) > time.time(),
                "error": self.error,
            }

    def save(self, state):
        self.path.parent.mkdir(exist_ok=True, mode=0o700)
        atomic_write(self.path, json.dumps(state, ensure_ascii=False))
        self.state = state

    def connect(self, token):
        if not isinstance(token, str) or not TOKEN.fullmatch(token.strip()):
            raise ValueError("Incolla il token ricevuto da BotFather.")
        token = token.strip()
        try:
            bot = self.call(token, "getMe", {})
        except TelegramError as error:
            raise ValueError(str(error)) from None
        username = bot.get("username", "")
        if not bot.get("is_bot") or not USERNAME.fullmatch(username):
            raise ValueError("Telegram non ha restituito un bot valido.")
        with self.lock:
            if self.state.get("chat_id"):
                raise ValueError("Scollega prima il bot associato.")
            state = (
                self.state
                if self.state.get("token") == token
                else {"token": token, "username": username, "deliveries": []}
            )
            return self.new_pair(state)

    def pair(self):
        with self.lock:
            if not self.state or self.state.get("chat_id"):
                raise ValueError("Collega prima un bot Telegram.")
            return self.new_pair(self.state)

    def new_pair(self, state):
        code = secrets.token_urlsafe(24)
        self.save(dict(state, pair_code=code, pair_until=time.time() + PAIR_SECONDS))
        self.error = ""
        self.wake.set()
        return {"pair_url": f"https://t.me/{state['username']}?start={code}"}

    def disconnect(self):
        with self.lock:
            self.path.unlink(missing_ok=True)
            self.state = {}
            self.error = ""
            self.wake.set()

    def receive(self, update):
        """Persist receipts before acknowledging delivery to Telegram."""
        state = self.state
        message = update.get("message") or {}
        sender = message.get("from") or {}
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        text = message.get("text", "")
        changes = {}
        deliveries = list(state["deliveries"])
        if chat.get("type") == "private" and chat_id == sender.get("id") and type(chat_id) is int:
            if not state.get("chat_id"):
                code = state.get("pair_code")
                if (
                    code
                    and time.time() < state.get("pair_until", 0)
                    and isinstance(text, str)
                    and hmac.compare_digest(text.encode(), f"/start {code}".encode())
                ):
                    changes.update(chat_id=chat_id, pair_until=0, pair_code="")
                    deliveries.append(
                        {
                            "reply": message["message_id"],
                            "receipt": "Breviarium collegata. Mandami un link TikTok o Instagram.",
                        }
                    )
            elif state["chat_id"] == chat_id:
                links = post_links(message)
                reply = message["message_id"]
                if not links or len(links) > MAX_LINKS:
                    deliveries.append(
                        {
                            "reply": reply,
                            "receipt": "Manda da uno a cinque link a video o post TikTok o Instagram.",
                        }
                    )
                else:
                    for number, url in enumerate(links, 1):
                        prefix = f"Link {number}/{len(links)} · " if len(links) > 1 else ""
                        item, duplicate = self.add_link(url)
                        if duplicate and item["status"] not in ACTIVE:
                            report = analysis_report(item) or "Controlla l’archivio di breviarium."
                            deliveries.append(
                                {"reply": reply, "receipt": prefix + "Già presente. " + report}
                            )
                            continue
                        label = "Ricevuto · In coda"
                        if duplicate:
                            label = {
                                "waiting_login": LOGIN_NOTICE,
                                "pausing": "Già presente · In pausa",
                                "paused": "Già presente · In pausa",
                            }.get(item["status"], "Già in coda o in analisi")
                        sent_at = message.get("date")
                        if (
                            not duplicate
                            and isinstance(sent_at, int)
                            and sent_at + 5 < self.available_since
                        ):
                            label = "Recuperato dopo il ritorno online del Mac · In coda"
                        deliveries.append(
                            {
                                "reply": reply,
                                "receipt": f"{prefix}{label} · {item['title'][:180]}",
                                "prefix": prefix,
                                "item_id": item["id"],
                                "login_notice": item["status"] == "waiting_login",
                            }
                        )
        self.save(
            dict(
                state,
                **changes,
                offset=update["update_id"] + 1,
                last_update=time.time(),
                deliveries=deliveries,
            )
        )

    def next_delivery(self):
        for index, delivery in enumerate(self.state["deliveries"]):
            if delivery.get("receipt"):
                return index, delivery["receipt"], bool(delivery.get("item_id"))
            item = self.get_item(delivery["item_id"])
            if not item or item.get("deleted_at"):
                return index, "Analisi rimossa dall’archivio.", False
            if item["status"] == "duplicate" and item.get("duplicate_of"):
                original = self.get_item(item["duplicate_of"])
                if original and not original.get("deleted_at"):
                    result = analysis_report(original)
                    if result:
                        return index, "Già presente. " + result, False
                    item = original
            if item["status"] == "waiting_login" and not delivery.get("login_notice"):
                return index, LOGIN_NOTICE, True
            result = analysis_report(item)
            if result:
                return index, result, False
        return None

    def step(self):
        # Check outcomes before polling. A short wait keeps both directions responsive.
        for _ in range(8):
            with self.lock:
                if self.stopped or not self.state:
                    return
                selection = self.next_delivery()
                if not selection:
                    break
                state = self.state
                index, text, keep = selection
                delivery = state["deliveries"][index]
            self.call(
                state["token"],
                "sendMessage",
                {
                    "chat_id": state["chat_id"],
                    "text": delivery.get("prefix", "") + text
                    if not delivery.get("receipt")
                    else text,
                    "reply_parameters": {
                        "message_id": delivery["reply"],
                        "allow_sending_without_reply": True,
                    },
                    "link_preview_options": {"is_disabled": True},
                },
            )
            with self.lock:
                if self.stopped or self.state is not state:
                    return
                remaining = list(state["deliveries"])
                if keep:
                    remaining[index] = dict(
                        delivery,
                        receipt="",
                        login_notice=bool(delivery.get("login_notice")) or text == LOGIN_NOTICE,
                    )
                else:
                    remaining.pop(index)
                self.save(dict(state, deliveries=remaining))

        with self.lock:
            state = self.state
            if self.stopped or not state or len(state["deliveries"]) > MAX_DELIVERIES - MAX_LINKS:
                return
            # Telegram can assign a new sequence after a week without updates.
            offset = (
                state.get("offset", 0)
                if time.time() - state.get("last_update", 0) < 6 * 86400
                else 0
            )
        updates = self.call(
            state["token"],
            "getUpdates",
            {
                "offset": offset,
                "timeout": 3,
                "limit": 10,
                "allowed_updates": ["message"],
            },
        )
        with self.lock:
            if self.stopped or self.state is not state:
                return
            now = time.time()
            if now - self.last_contact > POLL_GAP:
                self.available_since = now
            self.last_contact = now
            for update in updates:
                if len(self.state["deliveries"]) > MAX_DELIVERIES - MAX_LINKS:
                    break
                if update["update_id"] >= offset:
                    self.receive(update)
                    offset = update["update_id"] + 1
            self.error = ""

    def run(self):
        while not self.stopped:
            try:
                self.step()
                delay = 0.5 if self.state else 15
            except (
                TelegramError,
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
            ) as error:
                with self.lock:
                    if self.state:
                        self.error = (
                            str(error)
                            if isinstance(error, TelegramError)
                            else ("Il collegamento Telegram è in pausa. Il Mac riproverà.")
                        )
                delay = 10
            self.wake.wait(delay)
            self.wake.clear()
