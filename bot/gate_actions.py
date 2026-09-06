"""
Brama N + Szlaban open logic, schedule-aware. Shared by both adapters.

Rules (per site owner):
  05:45–16:00 on a working day:
    • Brama N is held open by gate-scheduler → a message must NOT send LoRa to N
      (a pulse would toggle the scheduled-open gate SHUT). Just inform the user.
    • Szlaban works normally on its own (single pulse), no coupling.
  Off-hours / weekend / holiday (both gates closed):
    • Opening Brama N also opens the Szlaban, and vice-versa (bidirectional).
    • Brama N auto-closes ~30 s after it opened; the Szlaban auto-closes itself.

Callers pass:
  notify(text)  -> awaitable sending a message to the user
  on_log(gate_id, gate_name, success, ack, note) -> records an AccessLog row
     (opens its own DB session; the background coupling task outlives the request)

Phase 1 (toggle firmware): open and close are both the gate's 0x01 pulse.
"""
import asyncio
import logging

from gates_config import GATES
from mqtt_handler import send_downlink_and_wait_ack
from schedule_utils import in_open_window

log = logging.getLogger(__name__)

COUPLE_DELAY_SEC = 4
AUTOCLOSE_SEC = 30


async def _pulse(gate):
    return await send_downlink_and_wait_ack(
        dev_eui=gate["dev_eui"], payload_b64=gate["payload_b64"],
        fport=gate["fport"], confirmed=gate["confirmed"])


async def open_brama_n(notify, on_log):
    n = GATES["gate_n"]
    if in_open_window():
        await notify("Brama Główna jest już otwarta wg harmonogramu (05:45–16:00).")
        on_log("gate_n", n["name"], True, True, "in-window: N on schedule, no LoRa sent")
        return
    await notify("Otwieram Bramę Główną i szlaban...")
    ack = await _pulse(n)
    on_log("gate_n", n["name"], True, ack, "off-hours open (N requested)")
    if not ack:
        await notify("Brama Główna: brak potwierdzenia od bramy.")
    # off-hours: also open szlaban (+4s), then auto-close N (+30s from now)
    asyncio.create_task(_offhours_couple(notify, on_log, also="szlaban"))


async def open_szlaban(notify, on_log):
    sz = GATES["szlaban"]
    if in_open_window():
        await notify("Otwieram szlaban...")
        ack = await _pulse(sz)
        await notify("Szlaban otwarty." if ack else "Szlaban: brak potwierdzenia od urządzenia.")
        on_log("szlaban", sz["name"], True, ack, "in-window: szlaban alone")
        return
    await notify("Otwieram szlaban i Bramę Główną...")
    ack = await _pulse(sz)
    on_log("szlaban", sz["name"], True, ack, "off-hours open (szlaban requested)")
    if not ack:
        await notify("Szlaban: brak potwierdzenia od urządzenia.")
    # off-hours: also open N (+4s), then auto-close N (+30s)
    asyncio.create_task(_offhours_couple(notify, on_log, also="gate_n"))


async def _offhours_couple(notify, on_log, also):
    """+COUPLE_DELAY open the coupled gate; then auto-close Brama N at ~AUTOCLOSE."""
    try:
        n = GATES["gate_n"]
        await asyncio.sleep(COUPLE_DELAY_SEC)
        coupled = GATES[also]
        ack = await _pulse(coupled)
        if also == "szlaban":
            await notify("Szlaban otwarty." if ack else "Szlaban: brak potwierdzenia od urządzenia.")
            on_log("szlaban", coupled["name"], True, ack, "off-hours coupling: szlaban")
        else:
            await notify("Brama Główna otwarta; zamknie się automatycznie po ~30 s."
                         if ack else "Brama Główna: brak potwierdzenia od bramy.")
            on_log("gate_n", coupled["name"], True, ack, "off-hours coupling: N")

        await asyncio.sleep(AUTOCLOSE_SEC - COUPLE_DELAY_SEC)
        if in_open_window():
            log.info("open window started during auto-close wait — leaving Brama N open")
            on_log("gate_n", n["name"], True, True, "auto-close skipped: window started")
            return
        ack_close = await _pulse(n)
        on_log("gate_n", n["name"], True, ack_close, "off-hours auto-close")
        log.info("Brama N auto-closed (ack=%s)", ack_close)
    except Exception:
        log.exception("off-hours coupling task failed")
