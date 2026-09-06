"""
WhatsApp adapter — Meta Cloud API.

Unlike Telegram (long-polling), WhatsApp delivers messages via an inbound
webhook. `router` is mounted onto the main FastAPI app in web/app.py when
WHATSAPP_ENABLED=true. WhatsAppAdapter.start()/stop() are no-ops kept only
to satisfy BaseAdapter, since there's no background loop to run — the work
happens on each webhook POST.

Message routing order: pending fault-report reply -> gate keyword match ->
help/usterka keyword match -> Claude fallback (best-effort) -> unrecognized.
"""
import asyncio
import hashlib
import hmac
import logging
import re
import time

import httpx
from fastapi import APIRouter, BackgroundTasks, Request, Response
from fastapi.responses import PlainTextResponse

from claude_router import classify_intent
from config import (
    ADMIN_CONTACT,
    WHATSAPP_ACCESS_TOKEN,
    WHATSAPP_APP_SECRET,
    WHATSAPP_PHONE_NUMBER_ID,
    WHATSAPP_VERIFY_TOKEN,
)
from database import AccessLog, Member, SessionLocal
from email_utils import send_fault_report
from gates_config import GATES, find_gate, gate_allowed
from mqtt_handler import send_downlink_and_wait_ack
from phone_utils import normalize_phone
from adapters.base import BaseAdapter

log = logging.getLogger(__name__)

GRAPH_URL = f"https://graph.facebook.com/v21.0/{WHATSAPP_PHONE_NUMBER_ID}/messages"

router = APIRouter()

HELP_PATTERNS = {"pomoc", "help", "co potrafisz", "opcje", "komendy", "co umiesz",
                  "hej", "hey", "cześć", "czesc", "siema", "witaj", "witam"}
USTERKA_PATTERNS = {"usterka", "usterke", "usterkę", "awaria", "zgłoś usterkę",
                     "zglos usterke", "zgłoś awarię", "zglos awarie", "problem"}

# in-memory de-dupe for Meta's webhook retries (message id -> first-seen time)
_seen_message_ids: dict[str, float] = {}
_DEDUPE_WINDOW_S = 300

# in-memory fault-report conversation state, keyed by phone number.
# stage "description" -> next message is the fault description
# stage "email"       -> next message is the tenant's contact email
_pending_fault_reports: dict[str, dict] = {}
_PENDING_WINDOW_S = 600

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _looks_like_email(text: str) -> bool:
    return bool(_EMAIL_RE.match(text.strip()))


def _start_fault_report(from_number: str):
    _pending_fault_reports[from_number] = {"stage": "description", "ts": time.time()}


def _is_duplicate(wamid: str) -> bool:
    now = time.time()
    for mid, ts in list(_seen_message_ids.items()):
        if now - ts > _DEDUPE_WINDOW_S:
            _seen_message_ids.pop(mid, None)
    if wamid in _seen_message_ids:
        return True
    _seen_message_ids[wamid] = now
    return False


def _get_pending_fault_report(from_number: str) -> dict | None:
    now = time.time()
    for number, state in list(_pending_fault_reports.items()):
        if now - state["ts"] > _PENDING_WINDOW_S:
            _pending_fault_reports.pop(number, None)
    return _pending_fault_reports.get(from_number)


def _verify_signature(raw_body: bytes, signature_header: str) -> bool:
    if not WHATSAPP_APP_SECRET or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        WHATSAPP_APP_SECRET.encode(), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


async def _send_text(to: str, body: str):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                GRAPH_URL,
                headers={"Authorization": f"Bearer {WHATSAPP_ACCESS_TOKEN}"},
                json={
                    "messaging_product": "whatsapp",
                    "to": to,
                    "type": "text",
                    "text": {"body": body},
                },
            )
            if resp.status_code >= 400:
                log.error("WhatsApp send failed (%s): %s", resp.status_code, resp.text)
    except Exception:
        log.exception("WhatsApp send_text failed")


def _log(db, member_id, identifier, gate_id, gate_name, raw_command,
         success, ack_received, note=None):
    entry = AccessLog(
        member_id    = member_id,
        identifier   = identifier,
        gate_id      = gate_id,
        gate_name    = gate_name,
        raw_command  = raw_command,
        success      = success,
        ack_received = ack_received,
        channel      = "whatsapp",
        note         = note,
    )
    db.add(entry)
    db.commit()


def _member_gates(member: Member) -> dict:
    allowed_ids = [g.strip() for g in (member.gates or "").split(",")]
    return {gid: g for gid, g in GATES.items() if gid in allowed_ids}


async def _send_help(from_number: str, member: Member):
    allowed = _member_gates(member)
    if allowed:
        gate_lines = "\n".join(f"— {g['display_name']}: napisz \"{g['patterns'][0]}\" lub \"{g['name']}\"" for g in allowed.values())
    else:
        gate_lines = "(brak przypisanych bram — skontaktuj się z administratorem)"
    await _send_text(
        from_number,
        "Cześć! Oto co mogę dla Ciebie zrobić:\n\n"
        f"Otwieranie bram:\n{gate_lines}\n\n"
        "Zgłoszenie usterki: napisz \"usterka\", a poproszę o opis i przekażę go administratorowi.\n\n"
        f"Pomoc: {ADMIN_CONTACT}",
    )


async def _open_gate(from_number: str, member: Member, gate: dict, text: str, db):
    if not gate_allowed(gate["id"], member.gates):
        await _send_text(from_number, f"Nie masz dostępu do: {gate['display_name']}.\n{ADMIN_CONTACT}")
        _log(db, member.id, from_number, gate["id"], gate["name"], text, False, False,
             "gate not in member permissions")
        return

    await _send_text(from_number, f"Wysyłam komendę: {gate['display_name']}...")

    ack = await send_downlink_and_wait_ack(
        dev_eui     = gate["dev_eui"],
        payload_b64 = gate["payload_b64"],
        fport       = gate["fport"],
        confirmed   = gate["confirmed"],
    )

    if ack:
        await _send_text(from_number, f"Otwarto: {gate['display_name']}. Komenda potwierdzona.")
    else:
        await _send_text(
            from_number,
            f"Komenda wysłana, brak potwierdzenia od urządzenia.\nJeśli nie otworzyło się: {ADMIN_CONTACT}",
        )

    _log(db, member.id, from_number, gate["id"], gate["name"], text, True, ack)


async def _handle_command(from_number: str, text: str):
    db = SessionLocal()
    try:
        member = db.query(Member).filter(
            Member.whatsapp_number == from_number,
            Member.active == True,
        ).first()

        if not member:
            await _send_text(
                from_number,
                f"Brak dostępu. Skontaktuj się z administratorem.\n{ADMIN_CONTACT}",
            )
            _log(db, None, from_number, None, None, text, False, False, "unknown user")
            return

        # Continue an in-progress fault-report conversation, if any.
        pending = _get_pending_fault_report(from_number)
        if pending:
            if pending["stage"] == "description":
                pending["description"] = text
                pending["stage"] = "email"
                pending["ts"] = time.time()
                await _send_text(
                    from_number,
                    "Dziękujemy. Podaj proszę swój adres email, abyśmy mogli się z Tobą "
                    "skontaktować w tej sprawie.",
                )
                return

            # stage == "email"
            if not _looks_like_email(text):
                pending["ts"] = time.time()
                await _send_text(
                    from_number,
                    "To nie wygląda na prawidłowy adres email. Spróbuj ponownie "
                    "(np. jan.kowalski@example.com).",
                )
                return

            _pending_fault_reports.pop(from_number, None)
            contact_email = text.strip()
            sent = await send_fault_report(
                f"{member.name} {member.surname}", member.phone, pending["description"], contact_email,
            )
            if sent:
                await _send_text(
                    from_number,
                    "Dziękujemy, zgłoszenie zostało przekazane administratorowi. "
                    "Odpowie bezpośrednio na podany adres email.",
                )
                _log(db, member.id, from_number, None, None, pending["description"], True, False,
                     f"usterka: przekazano mailem, reply-to={contact_email}")
            else:
                await _send_text(from_number, f"Nie udało się przekazać zgłoszenia. {ADMIN_CONTACT}")
                _log(db, member.id, from_number, None, None, pending["description"], False, False,
                     "usterka: błąd wysyłki maila")
            return

        gate = find_gate(text)
        if gate:
            await _open_gate(from_number, member, gate, text, db)
            return

        lowered = text.lower().strip()
        if lowered in HELP_PATTERNS:
            await _send_help(from_number, member)
            return
        if lowered in USTERKA_PATTERNS:
            _start_fault_report(from_number)
            await _send_text(from_number, "Opisz usterkę, czego dotyczy?")
            return

        classification = await classify_intent(text, _member_gates(member), from_number)
        intent = classification.get("intent", "unrelated")

        if intent == "open_gate":
            gate = GATES.get(classification.get("gate_id", ""))
            if gate:
                await _open_gate(from_number, member, gate, text, db)
                return
        elif intent == "help":
            await _send_help(from_number, member)
            return
        elif intent == "fault_report":
            _start_fault_report(from_number)
            await _send_text(from_number, "Opisz usterkę, czego dotyczy?")
            return

        await _send_text(
            from_number,
            "Nie rozpoznano komendy.\n"
            "Wyślij *1* lub *Brama SE* aby otworzyć bramę, *usterka* aby zgłosić awarię, "
            "lub *pomoc* aby zobaczyć wszystkie opcje.",
        )

    except Exception:
        log.exception("WhatsApp command handling failed")
        await _send_text(from_number, f"Błąd systemu. {ADMIN_CONTACT}")
    finally:
        db.close()


async def _process_payload(payload: dict):
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            messages = value.get("messages")
            if not messages:
                continue  # status/delivery update, not an inbound message
            for msg in messages:
                wamid = msg.get("id")
                if not wamid or _is_duplicate(wamid):
                    continue
                from_number = normalize_phone(msg.get("from", ""))
                if msg.get("type") != "text":
                    continue
                text = msg.get("text", {}).get("body", "").strip()
                await _handle_command(from_number, text)


@router.get("/webhook/whatsapp")
async def verify_webhook(request: Request):
    params = request.query_params
    if (
        params.get("hub.mode") == "subscribe"
        and params.get("hub.verify_token") == WHATSAPP_VERIFY_TOKEN
    ):
        return PlainTextResponse(params.get("hub.challenge", ""))
    return PlainTextResponse("Forbidden", status_code=403)


@router.post("/webhook/whatsapp")
async def incoming_webhook(request: Request, background_tasks: BackgroundTasks):
    raw = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")
    if not _verify_signature(raw, signature):
        log.warning("WhatsApp webhook: invalid or missing signature")
        return Response(status_code=403)

    payload = await request.json()
    background_tasks.add_task(_process_payload, payload)
    return Response(status_code=200)


class WhatsAppAdapter(BaseAdapter):
    async def start(self):
        log.info("WhatsApp adapter active (webhook-driven, routes mounted on FastAPI app).")

    async def stop(self):
        pass
