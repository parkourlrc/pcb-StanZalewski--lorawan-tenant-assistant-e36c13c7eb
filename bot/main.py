import asyncio
import logging
import uvicorn

from config import WEB_PORT, TELEGRAM_TOKEN, WHATSAPP_ENABLED
from database import init_db
from web.app import create_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger(__name__)

PLACEHOLDER = "PASTE_YOUR_BOT_TOKEN_HERE"


async def main():
    init_db()
    log.info("Database initialised.")

    adapters = []

    if TELEGRAM_TOKEN and TELEGRAM_TOKEN != PLACEHOLDER:
        from adapters.telegram_bot import TelegramAdapter
        adapters.append(TelegramAdapter())
        log.info("Telegram adapter enabled.")
    else:
        log.warning("TELEGRAM_TOKEN not configured — Telegram bot disabled. Set it in .env and restart.")

    if WHATSAPP_ENABLED:
        from adapters.whatsapp_bot import WhatsAppAdapter
        adapters.append(WhatsAppAdapter())

    fastapi_app = create_app()
    config      = uvicorn.Config(fastapi_app, host="0.0.0.0", port=WEB_PORT, log_level="info")
    server      = uvicorn.Server(config)

    for adapter in adapters:
        await adapter.start()

    await server.serve()

    for adapter in adapters:
        await adapter.stop()


if __name__ == "__main__":
    asyncio.run(main())
