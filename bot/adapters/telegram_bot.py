import logging
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, filters, ContextTypes

from config import TELEGRAM_TOKEN, ADMIN_CONTACT
from database import SessionLocal, Member, AccessLog
from gates_config import find_gate, gate_allowed
from mqtt_handler import send_downlink_and_wait_ack
from adapters.base import BaseAdapter

log = logging.getLogger(__name__)


async def _handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return

    user       = update.effective_user
    telegram_id = str(user.id)
    text        = (update.message.text or "").strip()

    db = SessionLocal()
    try:
        member = db.query(Member).filter(
            Member.telegram_id == telegram_id,
            Member.active == True,
        ).first()

        if not member:
            await update.message.reply_text(
                "Brak dostępu. Skontaktuj się z administratorem.\n"
                f"{ADMIN_CONTACT}"
            )
            _log(db, None, telegram_id, None, None, text, False, False, "telegram",
                 "unknown user")
            return

        gate = find_gate(text)
        if not gate:
            await update.message.reply_text(
                "Nie rozpoznano komendy.\n"
                "Wyślij *1* lub *Brama SE* aby otworzyć bramę biuro.",
                parse_mode="Markdown",
            )
            return

        if not gate_allowed(gate["id"], member.gates):
            await update.message.reply_text(
                f"Nie masz dostępu do: {gate['display_name']}.\n{ADMIN_CONTACT}"
            )
            _log(db, member.id, telegram_id, gate["id"], gate["name"], text, False, False,
                 "telegram", "gate not in member permissions")
            return

        await update.message.reply_text(f"Wysyłam komendę: {gate['display_name']}...")

        ack = await send_downlink_and_wait_ack(
            dev_eui     = gate["dev_eui"],
            payload_b64 = gate["payload_b64"],
            fport       = gate["fport"],
            confirmed   = gate["confirmed"],
        )

        if ack:
            await update.message.reply_text(
                f"Otwarto: {gate['display_name']}. Komenda potwierdzona."
            )
        else:
            await update.message.reply_text(
                f"Komenda wysłana, brak potwierdzenia od urządzenia w ciągu 20s.\n"
                f"Jeśli nie otworzyło się: {ADMIN_CONTACT}"
            )

        _log(db, member.id, telegram_id, gate["id"], gate["name"], text, True, ack, "telegram")

    except Exception as e:
        log.exception(e)
        await update.message.reply_text(f"Błąd systemu. {ADMIN_CONTACT}")
    finally:
        db.close()


async def _start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Witaj w systemie kontroli bram.\n\n"
        "Wyślij jedną z komend:\n"
        "  *1* lub *Brama SE* — brama biuro (SE)\n\n"
        "Dostęp tylko dla zarejestrowanych użytkowników.",
        parse_mode="Markdown",
    )


def _log(db, member_id, identifier, gate_id, gate_name, raw_command,
         success, ack_received, channel, note=None):
    entry = AccessLog(
        member_id    = member_id,
        identifier   = identifier,
        gate_id      = gate_id,
        gate_name    = gate_name,
        raw_command  = raw_command,
        success      = success,
        ack_received = ack_received,
        channel      = channel,
        note         = note,
    )
    db.add(entry)
    db.commit()


class TelegramAdapter(BaseAdapter):
    def __init__(self):
        self._app = (
            Application.builder()
            .token(TELEGRAM_TOKEN)
            .build()
        )
        self._app.add_handler(CommandHandler("start", _start_cmd))
        self._app.add_handler(CommandHandler("help",  _start_cmd))
        self._app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, _handle_message))

    async def start(self):
        log.info("Telegram adapter starting...")
        await self._app.initialize()
        await self._app.start()
        await self._app.updater.start_polling(drop_pending_updates=True)
        log.info("Telegram adapter polling.")

    async def stop(self):
        log.info("Telegram adapter stopping...")
        await self._app.updater.stop()
        await self._app.stop()
        await self._app.shutdown()
