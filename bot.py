import asyncio
import logging
import time
from aiohttp import web

from bot_handlers import AnimeBotApp
from config import Config
from services.telegram_api import TelegramAPIError, TelegramClient
from utils.storage import TemplateStorage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("AnimeThumbnailBot")

START_TIME = time.time()


async def start_web_server(storage: TemplateStorage, bot_username_ref: dict) -> web.AppRunner:
    async def health_handler(_request: web.Request) -> web.Response:
        uptime_sec = int(time.time() - START_TIME)
        stats = storage.get_stats()
        return web.json_response({
            "status": "ok",
            "service": "AnimeThumbnailBot",
            "bot": bot_username_ref.get("username", "starting"),
            "uptime_seconds": uptime_sec,
            "stats": stats,
        })

    async def root_handler(_request: web.Request) -> web.Response:
        uptime_sec = int(time.time() - START_TIME)
        bot_user = bot_username_ref.get("username", "starting")
        stats = storage.get_stats()
        html_page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>AnimeThumbnailBot • Status</title>
  <style>
    body {{
      margin: 0; font-family: system-ui, -apple-system, sans-serif;
      background: #0a0f0c; color: #eef4f0;
      display: flex; align-items: center; justify-content: center; min-height: 100vh;
    }}
    .card {{
      background: rgba(255,255,255,0.04); border: 1px solid rgba(66,230,108,0.35);
      border-radius: 20px; padding: 32px 36px; max-width: 440px; width: 90%;
      box-shadow: 0 0 40px rgba(66,230,108,0.12);
    }}
    .badge {{
      display: inline-block; background: #42e66c; color: #07140b;
      font-weight: 800; font-size: 12px; padding: 4px 12px; border-radius: 999px;
      letter-spacing: 0.08em;
    }}
    h1 {{ margin: 14px 0 6px; font-size: 24px; }}
    p {{ color: #a7b8ae; margin: 0 0 20px; font-size: 14px; }}
    .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
    .box {{
      background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.08);
      border-radius: 12px; padding: 12px 14px;
    }}
    .lbl {{ font-size: 11px; color: #8da196; text-transform: uppercase; }}
    .val {{ font-size: 18px; font-weight: 700; margin-top: 4px; color: #42e66c; }}
  </style>
</head>
<body>
  <div class="card">
    <span class="badge">ONLINE • UPTIMEROBOT READY</span>
    <h1>AnimeThumbnailBot</h1>
    <p>Bot: @{bot_user} • Health Endpoint: <code>/health</code></p>
    <div class="grid">
      <div class="box"><div class="lbl">Uptime</div><div class="val">{uptime_sec}s</div></div>
      <div class="box"><div class="lbl">Thumbnails</div><div class="val">{stats['generated_count']}</div></div>
      <div class="box"><div class="lbl">Published</div><div class="val">{stats['published_count']}</div></div>
      <div class="box"><div class="lbl">Engines</div><div class="val">AniList+TMDB</div></div>
    </div>
  </div>
</body>
</html>"""
        return web.Response(text=html_page, content_type="text/html")

    app = web.Application()
    app.router.add_get("/", root_handler)
    app.router.add_get("/health", health_handler)
    app.router.add_get("/ping", health_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, Config.HOST, Config.PORT)
    await site.start()
    logger.info("Web server listening on http://%s:%s (health: /health)", Config.HOST, Config.PORT)
    return runner


async def run_bot() -> None:
    if not Config.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing! Set BOT_TOKEN in .env or environment variables.")

    Config.ensure_dirs()
    storage = TemplateStorage()
    tg = TelegramClient(Config.BOT_TOKEN)
    app = AnimeBotApp(tg, storage)
    bot_info_ref = {"username": "connecting"}

    runner = await start_web_server(storage, bot_info_ref)

    try:
        me = await tg.get_me()
        bot_info_ref["username"] = me.get("username", "bot")
        logger.info("Logged in as @%s (id=%s)", bot_info_ref["username"], me.get("id"))

        await tg.set_my_commands([
            {"command": "start", "description": "Start bot & view studio guide"},
            {"command": "search", "description": "Search anime & create thumbnail"},
            {"command": "template", "description": "Customize saved template"},
            {"command": "setchannel", "description": "Set target channel for publishing"},
            {"command": "status", "description": "Check bot & API status"},
            {"command": "help", "description": "How to use"},
        ])

        offset = 0
        logger.info("Starting Telegram long-polling loop...")
        while True:
            try:
                updates = await tg.get_updates(offset=offset, timeout=30)
                for upd in updates:
                    offset = max(offset, upd["update_id"] + 1)
                    asyncio.create_task(_safe_handle(app, upd))
            except TelegramAPIError as exc:
                logger.warning("Telegram API error: %s", exc.description)
                await asyncio.sleep(3)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Polling loop error: %s", exc)
                await asyncio.sleep(3)
    finally:
        await runner.cleanup()
        await tg.close()


async def _safe_handle(app: AnimeBotApp, update: dict) -> None:
    try:
        await app.handle_update(update)
    except Exception as exc:
        logger.exception("Error handling update: %s", exc)


if __name__ == "__main__":
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user.")
