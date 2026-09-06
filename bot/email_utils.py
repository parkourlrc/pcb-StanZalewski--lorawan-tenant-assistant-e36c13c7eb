import asyncio
import logging
import smtplib
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr

from config import FAULT_REPORT_EMAIL, SMTP_FROM, SMTP_HOST, SMTP_PASS, SMTP_PORT, SMTP_USER

log = logging.getLogger(__name__)


def _send_sync(member_name: str, member_phone: str, description: str, reply_to: str) -> bool:
    if not SMTP_HOST or not SMTP_USER or not SMTP_PASS:
        log.warning("SMTP not configured — cannot send fault report email")
        return False

    msg = MIMEText(
        f"Nowe zgłoszenie usterki od najemcy:\n\n"
        f"Osoba: {member_name}\n"
        f"Telefon: {member_phone}\n"
        f"Email do kontaktu: {reply_to}\n\n"
        f"Opis usterki:\n{description}\n",
        "plain",
        "utf-8",
    )
    msg["Subject"] = f"Zgłoszenie usterki — {member_name}"
    # Display name shows the tenant so the inbox listing reads clearly at a
    # glance; the address itself must stay the authenticated mailbox (SPF/DKIM
    # would reject anything else) — Reply-To below is what actually routes a
    # reply to the tenant in one click.
    msg["From"] = formataddr((str(Header(f"{member_name} (przez Gate Bot)", "utf-8")), SMTP_FROM or SMTP_USER))
    msg["To"] = FAULT_REPORT_EMAIL
    msg["Reply-To"] = reply_to

    try:
        if SMTP_PORT == 465:
            # Implicit SSL/TLS from the first byte of the connection.
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=10) as server:
                server.login(SMTP_USER, SMTP_PASS)
                server.send_message(msg)
        else:
            # Plaintext connection upgraded via STARTTLS (typically port 587 or 25).
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
                server.starttls()
                server.login(SMTP_USER, SMTP_PASS)
                server.send_message(msg)
        return True
    except Exception:
        log.exception("Failed to send fault report email")
        return False


async def send_fault_report(member_name: str, member_phone: str, description: str, reply_to: str) -> bool:
    return await asyncio.to_thread(_send_sync, member_name, member_phone, description, reply_to)
