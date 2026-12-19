import asyncio
import gc
import html
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("AnimeThumbnailBot.handlers")

from config import Config
from renderer.helpers import fetch_image
from renderer.infocard import render_info_card
from renderer.thumbnail import render_thumbnail
from services.anilist import AniListClient
from services.telegram_api import TelegramAPIError, TelegramClient
from services.tmdb import TMDBClient
from utils.smallcaps import sc
from utils.storage import ACCENT_THEMES, TemplateStorage


class AnimeBotApp:
    """Interactive Anime Thumbnail Maker & Designer Info Card Bot."""

    def __init__(self, tg: TelegramClient, storage: TemplateStorage) -> None:
        self.tg = tg
        self.storage = storage
        self.anilist = AniListClient()
        self.tmdb = TMDBClient()

        # In-memory short-lived session caches (keyed by short token or user_id).
        self.search_cache: Dict[str, Dict[str, Any]] = {}
        self.job_cache: Dict[str, Dict[str, Any]] = {}
        self.awaiting_input: Dict[int, Dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # Formatting helpers (Unicode Small Caps ʜᴇʟʟᴏ style)
    # ------------------------------------------------------------------

    def _progress_bar(self, step: int, total: int = 5) -> str:
        filled = "▰" * step
        empty = "▱" * (total - step)
        pct = int((step / total) * 100)
        return f"[{filled}{empty}] {pct}%"

    def _build_process_message(
        self,
        title: str,
        template: Dict[str, Any],
        step: int,
        status_line: str,
        extras: Optional[List[str]] = None,
    ) -> str:
        theme_name = ACCENT_THEMES.get(template.get("accent_theme", "neon_green"), {}).get("name", "Neon Green")
        lang_mode = template.get("language_override", "AUTO")
        channel = template.get("target_channel") or "Not Set"
        lines = [
            f"<b>✨ {sc('ANIME THUMBNAIL STUDIO')}</b>",
            f"━━━━━━━━━━━━━━━━━━━━━━",
            f"🎬 <b>{sc('TARGET')}:</b> <code>{html.escape(title)}</code>",
            f"🎨 <b>{sc('TEMPLATE')}:</b> {html.escape(template.get('watermark', '@ToonFlix_Hindi'))} • {sc(theme_name)}",
            f"🌐 <b>{sc('LANGUAGE')}:</b> {sc(lang_mode)}  |  📢 <b>{sc('CHANNEL')}:</b> <code>{html.escape(str(channel))}</code>",
            "",
            f"⚡ <b>{sc('PROCESS STATUS')}:</b> <code>{self._progress_bar(step)}</code>",
            f"▸ {sc(status_line)}",
        ]
        if extras:
            lines.append("")
            for item in extras:
                lines.append(f"  {sc(item)}")
        return "\n".join(lines)

    def build_post_caption(self, anime: Dict[str, Any], template: Dict[str, Any], lang: str, season_lbl: str) -> str:
        title = html.escape(anime.get("title") or "Unknown Anime")
        romaji = html.escape(anime.get("title_romaji") or "")
        rating = html.escape(str(anime.get("tmdb_rating") or anime.get("score_10") or "N/A"))
        runtime = html.escape(str(anime.get("runtime") or anime.get("duration") or 24))
        year = html.escape(str(anime.get("year") or "N/A"))
        status = html.escape(str(anime.get("status") or "COMPLETED"))
        rated = html.escape(str(anime.get("rated") or "TV-14"))
        studio = html.escape(str(anime.get("studio") or "Unknown Studio"))
        episodes = html.escape(str(anime.get("episodes") or "Ongoing"))
        genres = html.escape(" • ".join((anime.get("genres") or ["Anime"])[:4]))
        raw_desc = anime.get("description") or ""
        desc = raw_desc[:210].strip()
        if len(raw_desc) > 210:
            desc += "..."
        watermark = html.escape(template.get("watermark") or "@ToonFlix_Hindi")

        lines = [
            f"<b>🎬 {sc(title)}</b>",
        ]
        if romaji and romaji.lower() != title.lower():
            lines.append(f"<i>{sc(romaji)}</i>")
        lines.extend([
            "━━━━━━━━━━━━━━━━━━━━━━",
            f"⭐ <b>{sc('RATING')}:</b> <code>{rating}/10</code>  |  🔞 <b>{sc('RATED')}:</b> <code>{sc(rated)}</code>",
            f"📅 <b>{sc('YEAR')}:</b> <code>{year}</code>  |  📌 <b>{sc('STATUS')}:</b> <code>{sc(status)}</code>",
            f"🎞 <b>{sc('EDITION')}:</b> <code>{sc(html.escape(season_lbl))}</code>  |  📺 <b>{sc('EPISODES')}:</b> <code>{episodes}</code>",
            f"⏱ <b>{sc('RUNTIME')}:</b> <code>{runtime}m</code>  |  🔊 <b>{sc('AUDIO')}:</b> <code>{sc(html.escape(lang))}</code>",
            f"🏢 <b>{sc('STUDIO')}:</b> <code>{sc(studio)}</code>",
            f"🏷 <b>{sc('GENRES')}:</b> {sc(genres)}",
            "",
            f"📝 <b>{sc('SYNOPSIS')}:</b>",
            f"<blockquote>{html.escape(sc(desc))}</blockquote>",
            "",
            f"⚡ <b>{sc('POWERED BY')} {watermark}</b>",
        ])
        caption = "\n".join(lines)
        if len(caption) > 1000:
            # Trim synopsis safely to stay under Telegram's 1024-char photo caption limit.
            lines[-4] = f"<blockquote>{html.escape(sc(desc[:100]))}...</blockquote>"
            caption = "\n".join(lines)
        return caption

    def _template_text_and_kb(self, user_id: int) -> tuple:
        tpl = self.storage.get_template(user_id)
        theme_key = tpl.get("accent_theme", "neon_green")
        theme_name = ACCENT_THEMES.get(theme_key, {}).get("name", "Neon Green")
        info_flag = "ON ✅" if tpl.get("show_info_card", True) else "OFF ❌"
        logo_flag = "ON ✅" if tpl.get("use_tmdb_logo", True) else "OFF ❌"
        channel = tpl.get("target_channel") or "Not Set (Use /setchannel)"

        text = "\n".join([
            f"<b>🎨 {sc('SAVED TEMPLATE SETTINGS')}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━",
            f"🏷 <b>{sc('WATERMARK')}:</b> <code>{html.escape(str(tpl.get('watermark')))}</code>",
            f"🎨 <b>{sc('ACCENT THEME')}:</b> <code>{sc(theme_name)}</code> (<code>{tpl.get('accent_color')}</code>)",
            f"🔘 <b>{sc('CTA BUTTON')}:</b> <code>{sc(str(tpl.get('cta_text')))}</code>",
            f"🌐 <b>{sc('DEFAULT LANGUAGE')}:</b> <code>{sc(str(tpl.get('language_override')))}</code>",
            f"🪪 <b>{sc('DESIGNER INFO CARD')}:</b> <code>{sc(info_flag)}</code>",
            f"✨ <b>{sc('TMDB OFFICIAL LOGO')}:</b> <code>{sc(logo_flag)}</code>",
            f"📢 <b>{sc('TARGET CHANNEL')}:</b> <code>{html.escape(str(channel))}</code>",
            "",
            f"💡 <i>{sc('TAP ANY OPTION BELOW TO CUSTOMIZE YOUR SAVED TEMPLATE.')}</i>",
        ])

        kb = {
            "inline_keyboard": [
                [
                    {"text": f"🏷 {sc('WATERMARK')}", "callback_data": "tpl:edit:watermark"},
                    {"text": f"🔘 {sc('CTA TEXT')}", "callback_data": "tpl:edit:cta_text"},
                ],
                [
                    {"text": f"🎨 {sc('THEME')}: {sc(theme_name)}", "callback_data": "tpl:cycle:theme"},
                    {"text": f"🌐 {sc('LANG')}: {sc(str(tpl.get('language_override')))}", "callback_data": "tpl:edit:language_override"},
                ],
                [
                    {"text": f"🪪 {sc('INFO CARD')}: {sc(info_flag)}", "callback_data": "tpl:toggle:show_info_card"},
                    {"text": f"✨ {sc('TMDB LOGO')}: {sc(logo_flag)}", "callback_data": "tpl:toggle:use_tmdb_logo"},
                ],
                [
                    {"text": f"📢 {sc('SET CHANNEL')}", "callback_data": "tpl:edit:target_channel"},
                    {"text": f"♻️ {sc('RESET DEFAULT')}", "callback_data": "tpl:reset"},
                ],
            ]
        }
        return text, kb

    # ------------------------------------------------------------------
    # Update dispatcher
    # ------------------------------------------------------------------

    async def handle_update(self, update: Dict[str, Any]) -> None:
        if "message" in update:
            await self.on_message(update["message"])
        elif "callback_query" in update:
            await self.on_callback(update["callback_query"])

    async def on_message(self, msg: Dict[str, Any]) -> None:
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if chat.get("type") != "private":
            # Only respond in private chats unless explicitly addressed with /commands.
            text_raw = (msg.get("text") or "").strip()
            if not text_raw.startswith("/"):
                return

        user = msg.get("from") or {}
        user_id = user.get("id", chat_id)
        text = (msg.get("text") or "").strip()
        if not text:
            return

        # Handle pending interactive input (e.g. template edit or season/language override).
        if user_id in self.awaiting_input and not text.startswith("/"):
            await self._handle_awaited_input(chat_id, user_id, text)
            return

        if text.startswith("/start"):
            await self._cmd_start(chat_id, user)
        elif text.startswith("/help"):
            await self._cmd_help(chat_id)
        elif text.startswith("/template"):
            await self._cmd_template(chat_id, user_id)
        elif text.startswith("/setchannel"):
            arg = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
            await self._cmd_setchannel(chat_id, user_id, arg)
        elif text.startswith("/status"):
            await self._cmd_status(chat_id, user_id)
        elif text.startswith("/search"):
            query = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
            if not query:
                await self.tg.send_message(chat_id, f"🔍 {sc('PLEASE SEND AN ANIME NAME AFTER /search, E.G.')} <code>/search Solo Leveling</code>")
                return
            await self._search_anime(chat_id, user_id, query, msg.get("message_id"))
        elif text.startswith("/"):
            await self.tg.send_message(chat_id, f"❓ {sc('UNKNOWN COMMAND. USE /help OR JUST SEND ANY ANIME NAME!')}")
        else:
            await self._search_anime(chat_id, user_id, text, msg.get("message_id"))

    async def _cmd_start(self, chat_id: int, user: Dict[str, Any]) -> None:
        name = html.escape(user.get("first_name") or "Creator")
        welcome = "\n".join([
            f"<b>⚡ {sc('WELCOME')}, {sc(name)}!</b>",
            f"<b>🎨 {sc('ANIME THUMBNAIL & DESIGNER CARD STUDIO')}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━",
            f"▸ {sc('JUST SEND ANY ANIME NAME TO GENERATE A PROFESSIONAL 1920x1080 THUMBNAIL + DESIGNER INFORMATION CARD USING YOUR SAVED TEMPLATE.')}",
            "",
            f"<b>🛠 {sc('POWERED BY DUAL ENGINE')}:</b>",
            f"• 📡 <b>{sc('ANILIST GRAPHQL')}:</b> {sc('ACCURATE EPISODES, GENRES, STUDIO & SYNOPSIS')}",
            f"• 🎬 <b>{sc('TMDB V3 API')}:</b> {sc('OFFICIAL TRANSPARENT PNG TITLE LOGOS, HD BACKDROPS & RATINGS')}",
            "",
            f"<b>📌 {sc('COMMANDS')}:</b>",
            f"• /search <code>&lt;name&gt;</code> — {sc('SEARCH ANY ANIME')}",
            f"• /template — {sc('CUSTOMIZE SAVED TEMPLATE (WATERMARK, COLOR, CTA, LANG)')}",
            f"• /setchannel <code>@channel</code> — {sc('SET CHANNEL FOR 1-CLICK PUBLISH')}",
            f"• /status — {sc('CHECK BOT & API STATUS')}",
            "",
            f"👇 <b>{sc('TRY SENDING AN ANIME NAME NOW (E.G. LUPIN III, NARUTO, SOLO LEVELING)!')}</b>",
        ])
        kb = {
            "inline_keyboard": [
                [
                    {"text": f"🎨 {sc('OPEN TEMPLATE SETTINGS')}", "callback_data": "tpl:open"},
                    {"text": f"📖 {sc('HOW TO USE')}", "callback_data": "help:open"},
                ]
            ]
        }
        await self.tg.send_message(chat_id, welcome, reply_markup=kb)

    async def _cmd_help(self, chat_id: int) -> None:
        msg = "\n".join([
            f"<b>📖 {sc('HOW TO USE ANIME THUMBNAIL BOT')}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━",
            f"1️⃣ {sc('SEND ANY ANIME NAME IN CHAT (E.G.')} <code>Demon Slayer</code>{sc(').')}",
            f"2️⃣ {sc('CHOOSE THE EXACT ANIME / SEASON FROM THE RESULTS.')}",
            f"3️⃣ {sc('WATCH LIVE STEP-BY-STEP GENERATION PROGRESS.')}",
            f"4️⃣ {sc('RECEIVE YOUR HD THUMBNAIL + DESIGNER INFORMATION CARD + SMALL-CAPS POST CAPTION.')}",
            f"5️⃣ {sc('CLICK PUBLISH TO CHANNEL TO POST DIRECTLY TO YOUR TELEGRAM CHANNEL!')}",
            "",
            f"💡 <b>{sc('PRO TIP')}:</b> {sc('MAKE SURE THIS BOT IS AN ADMIN IN YOUR TARGET CHANNEL WITH POST PERMISSION BEFORE PUBLISHING.')}",
        ])
        await self.tg.send_message(chat_id, msg)

    async def _cmd_template(self, chat_id: int, user_id: int) -> None:
        text, kb = self._template_text_and_kb(user_id)
        await self.tg.send_message(chat_id, text, reply_markup=kb)

    async def _cmd_status(self, chat_id: int, user_id: int) -> None:
        stats = self.storage.get_stats()
        tpl = self.storage.get_template(user_id)
        tmdb_state = "CONNECTED ✅" if Config.TMDB_API_KEY else "MISSING ❌"
        text = "\n".join([
            f"<b>📊 {sc('BOT & ENGINE STATUS')}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━",
            f"• 🤖 <b>{sc('BOT ENGINE')}:</b> <code>{sc('ONLINE ✅')}</code>",
            f"• 📡 <b>{sc('ANILIST API')}:</b> <code>{sc('READY ✅')}</code>",
            f"• 🎬 <b>{sc('TMDB API')}:</b> <code>{sc(tmdb_state)}</code>",
            f"• 🖼 <b>{sc('THUMBNAILS GENERATED')}:</b> <code>{stats['generated_count']}</code>",
            f"• 📢 <b>{sc('CHANNEL PUBLISHES')}:</b> <code>{stats['published_count']}</code>",
            f"• 🏷 <b>{sc('ACTIVE WATERMARK')}:</b> <code>{html.escape(str(tpl.get('watermark')))}</code>",
        ])
        await self.tg.send_message(chat_id, text)

    async def _cmd_setchannel(self, chat_id: int, user_id: int, arg: str) -> None:
        if not arg:
            await self.tg.send_message(
                chat_id,
                f"📢 {sc('USAGE')}: <code>/setchannel @YourChannel</code> {sc('OR')} <code>/setchannel -1001234567890</code>\n"
                f"<i>{sc('MAKE SURE THE BOT IS ADMIN IN THAT CHANNEL.')}</i>",
            )
            return
        await self._verify_and_save_channel(chat_id, user_id, arg)

    async def _verify_and_save_channel(self, chat_id: int, user_id: int, channel_ref: str) -> None:
        channel_ref = channel_ref.strip()
        if channel_ref.startswith("https://t.me/"):
            channel_ref = "@" + channel_ref.split("https://t.me/")[-1].strip("/").split("/")[0]
        try:
            chat_info = await self.tg.get_chat(channel_ref)
            target = f"@{chat_info['username']}" if chat_info.get("username") else str(chat_info["id"])
            self.storage.update_user_template(user_id, target_channel=target)
            title = html.escape(chat_info.get("title") or target)
            await self.tg.send_message(
                chat_id,
                f"✅ <b>{sc('TARGET CHANNEL SAVED!')}</b>\n"
                f"📢 <b>{sc('CHANNEL')}:</b> {title} (<code>{html.escape(target)}</code>)",
            )
        except TelegramAPIError as exc:
            await self.tg.send_message(
                chat_id,
                f"⚠️ <b>{sc('COULD NOT VERIFY CHANNEL')}:</b> <code>{html.escape(exc.description)}</code>\n"
                f"<i>{sc('CHECK THE USERNAME/ID AND ENSURE THE BOT IS ADDED AS ADMIN.')}</i>",
            )

    # ------------------------------------------------------------------
    # Search & Render Pipeline
    # ------------------------------------------------------------------

    async def _search_anime(
        self,
        chat_id: int,
        user_id: int,
        query: str,
        reply_to_id: Optional[int] = None,
    ) -> None:
        status_msg = await self.tg.send_message(
            chat_id,
            f"🔍 <b>{sc('SEARCHING ANILIST & TMDB FOR')}:</b> <code>{html.escape(query)}</code>...",
            reply_to_message_id=reply_to_id,
        )
        status_msg_id = status_msg["message_id"]

        try:
            results = await self.anilist.search_anime(query, limit=6)
        except Exception as exc:
            await self.tg.edit_message_text(
                chat_id,
                status_msg_id,
                f"❌ <b>{sc('ANILIST SEARCH FAILED')}:</b> <code>{html.escape(str(exc))}</code>",
            )
            return

        if not results:
            await self.tg.edit_message_text(
                chat_id,
                status_msg_id,
                f"😕 <b>{sc('NO ANIME FOUND FOR')}:</b> <code>{html.escape(query)}</code>\n"
                f"<i>{sc('TRY ANOTHER SPELLING OR ROMAJI/ENGLISH TITLE.')}</i>",
            )
            return

        token = uuid.uuid4().hex[:8]
        self.search_cache[token] = {
            "user_id": user_id,
            "results": results,
            "created_at": time.time(),
        }
        # Trim old search cache entries.
        if len(self.search_cache) > 80:
            oldest = sorted(self.search_cache.items(), key=lambda kv: kv[1]["created_at"])[:30]
            for k, _ in oldest:
                self.search_cache.pop(k, None)

        buttons = []
        for idx, item in enumerate(results):
            yr = item.get("year") or "N/A"
            fmt = item.get("format") or "TV"
            eps = f"{item['episodes']}ep" if item.get("episodes") else "?"
            label = f"{item['title'][:36]} ({yr} • {fmt} • {eps})"
            buttons.append([{"text": f"🎬 {label}", "callback_data": f"pick:{token}:{idx}"}])

        buttons.append([{"text": f"❌ {sc('CANCEL')}", "callback_data": f"cancel:{token}"}])

        await self.tg.edit_message_text(
            chat_id,
            status_msg_id,
            f"<b>🎯 {sc('SELECT ANIME TO GENERATE THUMBNAIL')}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔎 <b>{sc('QUERY')}:</b> <code>{html.escape(query)}</code>\n"
            f"<i>{sc('TAP A RESULT BELOW TO START THE TEMPLATE RENDERING PROCESS.')}</i>",
            reply_markup={"inline_keyboard": buttons},
        )

    async def _run_generation_pipeline(
        self,
        chat_id: int,
        message_id: int,
        user_id: int,
        anime: Dict[str, Any],
        season_override: Optional[str] = None,
        language_override: Optional[str] = None,
    ) -> None:
        template = self.storage.get_template(user_id)
        title = anime.get("title") or "Anime"

        try:
            # Step 1: AniList verification
            await self.tg.edit_message_text(
                chat_id,
                message_id,
                self._build_process_message(
                    title,
                    template,
                    step=1,
                    status_line="FETCHING ANILIST METADATA & SYNOPSIS...",
                    extras=[
                        f"✓ FORMAT: {anime.get('format')} • YEAR: {anime.get('year') or 'N/A'}",
                        "⋯ MATCHING TMDB OFFICIAL ASSETS NEXT",
                    ],
                ),
            )

            # Step 2: TMDB Match
            await self.tg.edit_message_text(
                chat_id,
                message_id,
                self._build_process_message(
                    title,
                    template,
                    step=2,
                    status_line="MATCHING TMDB OFFICIAL LOGO, BACKDROP & CONTENT RATING...",
                    extras=[
                        "✓ ANILIST METADATA LOADED",
                        "⋯ QUERYING TMDB /SEARCH & /IMAGES",
                    ],
                ),
            )

            tmdb_data = await self.tmdb.match_anime(anime)
            merged = dict(anime)
            merged.update({k: v for k, v in tmdb_data.items() if v is not None})

            logo_found = "YES (OFFICIAL PNG)" if (merged.get("logo_url") and template.get("use_tmdb_logo", True)) else "FALLBACK TYPOGRAPHY"
            rating_found = merged.get("tmdb_rating") or merged.get("score_10") or "N/A"

            # Step 3: Downloading HD assets
            await self.tg.edit_message_text(
                chat_id,
                message_id,
                self._build_process_message(
                    title,
                    template,
                    step=3,
                    status_line="DOWNLOADING HD POSTER, BACKDROP & TITLE LOGO...",
                    extras=[
                        f"✓ TMDB MATCH: #{merged.get('tmdb_id') or 'N/A'} • RATING: {rating_found}",
                        f"✓ TITLE LOGO: {logo_found}",
                    ],
                ),
            )

            poster_url = merged.get("poster_url") or merged.get("tmdb_poster_url")
            backdrop_url = merged.get("backdrop_url") or merged.get("banner_url") or poster_url
            logo_url = merged.get("logo_url") if template.get("use_tmdb_logo", True) else None

            poster_img, backdrop_img, logo_img = await asyncio.gather(
                fetch_image(poster_url),
                fetch_image(backdrop_url),
                fetch_image(logo_url),
            )

            # Step 4: Rendering 1920x1080 Thumbnail
            await self.tg.edit_message_text(
                chat_id,
                message_id,
                self._build_process_message(
                    title,
                    template,
                    step=4,
                    status_line="RENDERING 1920x1080 TEMPLATE THUMBNAIL & GLOW EFFECTS...",
                    extras=[
                        "✓ HD IMAGES LOADED",
                        "⋯ COMPOSITING TILTED POSTER, GLASS BAR & CTA BUTTON",
                    ],
                ),
            )

            job_id = uuid.uuid4().hex[:8]
            thumb_path = Config.OUTPUT_DIR / f"thumb_{job_id}.jpg"
            info_path = Config.OUTPUT_DIR / f"infocard_{job_id}.jpg"

            await asyncio.to_thread(
                render_thumbnail,
                merged,
                template,
                poster_img,
                backdrop_img,
                logo_img,
                thumb_path,
                season_override,
                language_override,
            )

            # Step 5: Rendering Designer Information Card
            show_info_card = bool(template.get("show_info_card", True))
            if show_info_card:
                await self.tg.edit_message_text(
                    chat_id,
                    message_id,
                    self._build_process_message(
                        title,
                        template,
                        step=5,
                        status_line="CREATING 1200x1500 DESIGNER INFORMATION CARD...",
                        extras=[
                            "✓ 1920x1080 THUMBNAIL READY",
                            "⋯ BUILDING BENTO-GRID DESIGNER INFO CARD",
                        ],
                    ),
                )
                await asyncio.to_thread(
                    render_info_card,
                    merged,
                    template,
                    poster_img,
                    backdrop_img,
                    logo_img,
                    info_path,
                    season_override,
                    language_override,
                )

            # Release image buffers immediately to keep RAM low on free-tier hosting.
            del poster_img, backdrop_img, logo_img
            gc.collect()

            tpl_lang = (template.get("language_override") or "AUTO").strip()
            final_lang = language_override or (tpl_lang if tpl_lang.upper() != "AUTO" else (merged.get("language") or "Japanese"))
            final_season = season_override or (
                "MOVIE" if merged.get("format") == "MOVIE"
                else (f"SEASON {merged['season_number']}" if merged.get("season_number") else "SEASON 1")
            )
            post_caption = self.build_post_caption(merged, template, final_lang, final_season)

            self.job_cache[job_id] = {
                "user_id": user_id,
                "anime": merged,
                "thumb_path": thumb_path,
                "info_path": info_path if show_info_card else None,
                "post_caption": post_caption,
                "season_override": season_override,
                "language_override": language_override,
                "created_at": time.time(),
            }
            if len(self.job_cache) > 50:
                oldest = sorted(self.job_cache.items(), key=lambda kv: kv[1]["created_at"])[:20]
                for k, old_job in oldest:
                    self.job_cache.pop(k, None)
                    for p in (old_job.get("thumb_path"), old_job.get("info_path")):
                        if isinstance(p, Path) and p.exists():
                            p.unlink(missing_ok=True)

            self.storage.increment_stat("generated_count")

            # Complete status message and deliver final outputs.
            await self.tg.edit_message_text(
                chat_id,
                message_id,
                self._build_process_message(
                    title,
                    template,
                    step=5,
                    status_line="COMPLETED! SENDING THUMBNAIL & DESIGNER INFORMATION CARD...",
                    extras=[
                        "✓ 1920x1080 THUMBNAIL GENERATED",
                        "✓ DESIGNER INFO CARD & SMALL-CAPS POST READY" if show_info_card else "✓ SMALL-CAPS POST READY",
                    ],
                ),
            )

            action_rows = [
                [
                    {"text": f"📢 {sc('PUBLISH TO CHANNEL')}", "callback_data": f"pub:thumb:{job_id}"},
                    {"text": f"🪪 {sc('PUBLISH + INFO CARD')}", "callback_data": f"pub:both:{job_id}"},
                ],
                [
                    {"text": f"✏️ {sc('EDIT SEASON')}", "callback_data": f"jedit:season:{job_id}"},
                    {"text": f"🌐 {sc('EDIT AUDIO/LANG')}", "callback_data": f"jedit:lang:{job_id}"},
                ],
                [
                    {"text": f"📁 {sc('HD FILE')}", "callback_data": f"hd:{job_id}"},
                    {"text": f"🎨 {sc('TEMPLATE')}", "callback_data": "tpl:open"},
                ],
            ]

            await self.tg.send_photo(
                chat_id,
                thumb_path,
                caption=post_caption,
                reply_markup={"inline_keyboard": action_rows},
            )

            if show_info_card and info_path.exists():
                card_caption = (
                    f"<b>🪪 {sc('DESIGNER INFORMATION CARD')}</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🎬 <b>{sc(html.escape(title))}</b>\n"
                    f"📐 <code>1200x1500 HD</code>  •  🏷 <code>{html.escape(template.get('watermark', '@ToonFlix_Hindi'))}</code>"
                )
                await self.tg.send_photo(chat_id, info_path, caption=card_caption)

            await self.tg.delete_message(chat_id, message_id)
        except Exception as exc:
            logger.exception("Generation pipeline failed for %s: %s", title, exc)
            err_msg = html.escape(str(exc) or exc.__class__.__name__)
            try:
                await self.tg.edit_message_text(
                    chat_id,
                    message_id,
                    f"❌ <b>{sc('GENERATION FAILED')}:</b> <code>{err_msg}</code>\n"
                    f"<i>{sc('PLEASE TRY AGAIN OR SEARCH ANOTHER TITLE.')}</i>",
                )
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Callbacks & Interactive Edits
    # ------------------------------------------------------------------

    async def on_callback(self, cq: Dict[str, Any]) -> None:
        cq_id = cq["id"]
        data = cq.get("data") or ""
        msg = cq.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        message_id = msg.get("message_id")
        user_id = (cq.get("from") or {}).get("id", chat_id)

        if data.startswith("cancel:"):
            token = data.split(":", 1)[1]
            self.search_cache.pop(token, None)
            await self.tg.answer_callback_query(cq_id, sc("CANCELLED"))
            await self.tg.delete_message(chat_id, message_id)
            return

        if data.startswith("pick:"):
            _, token, idx_str = data.split(":")
            entry = self.search_cache.get(token)
            if not entry:
                await self.tg.answer_callback_query(cq_id, sc("SEARCH EXPIRED, PLEASE SEARCH AGAIN."), show_alert=True)
                return
            anime = entry["results"][int(idx_str)]
            await self.tg.answer_callback_query(cq_id, sc("STARTING RENDER PIPELINE..."))
            await self._run_generation_pipeline(chat_id, message_id, user_id, anime)
            return

        if data == "tpl:open":
            await self.tg.answer_callback_query(cq_id)
            text, kb = self._template_text_and_kb(user_id)
            await self.tg.send_message(chat_id, text, reply_markup=kb)
            return

        if data == "help:open":
            await self.tg.answer_callback_query(cq_id)
            await self._cmd_help(chat_id)
            return

        if data == "tpl:cycle:theme":
            keys = list(ACCENT_THEMES.keys())
            cur = self.storage.get_template(user_id).get("accent_theme", "neon_green")
            nxt = keys[(keys.index(cur) + 1) % len(keys)] if cur in keys else keys[0]
            self.storage.update_user_template(user_id, accent_theme=nxt)
            text, kb = self._template_text_and_kb(user_id)
            await self.tg.edit_message_text(chat_id, message_id, text, reply_markup=kb)
            await self.tg.answer_callback_query(cq_id, sc(f"THEME: {ACCENT_THEMES[nxt]['name']}"))
            return

        if data.startswith("tpl:toggle:"):
            field = data.split(":", 2)[2]
            cur_val = bool(self.storage.get_template(user_id).get(field, True))
            self.storage.update_user_template(user_id, **{field: not cur_val})
            text, kb = self._template_text_and_kb(user_id)
            await self.tg.edit_message_text(chat_id, message_id, text, reply_markup=kb)
            await self.tg.answer_callback_query(cq_id, sc("UPDATED!"))
            return

        if data == "tpl:reset":
            self.storage.reset_user_template(user_id)
            text, kb = self._template_text_and_kb(user_id)
            await self.tg.edit_message_text(chat_id, message_id, text, reply_markup=kb)
            await self.tg.answer_callback_query(cq_id, sc("TEMPLATE RESET TO DEFAULT!"))
            return

        if data.startswith("tpl:edit:"):
            field = data.split(":", 2)[2]
            prompts = {
                "watermark": "SEND NEW WATERMARK HANDLE (E.G. @ToonFlix_Hindi):",
                "cta_text": "SEND NEW CTA BUTTON TEXT (E.G. DOWNLOAD NOW OR WATCH NOW):",
                "language_override": "SEND DEFAULT LANGUAGE (E.G. Hindi Dub, Dual Audio, Japanese, OR AUTO):",
                "target_channel": "SEND TARGET CHANNEL USERNAME OR ID (E.G. @MyAnimeChannel):",
            }
            self.awaiting_input[user_id] = {"mode": "tpl", "field": field}
            await self.tg.answer_callback_query(cq_id)
            await self.tg.send_message(chat_id, f"✏️ <b>{sc(prompts.get(field, 'SEND NEW VALUE:'))}</b>")
            return

        if data.startswith("jedit:"):
            _, kind, job_id = data.split(":")
            if job_id not in self.job_cache:
                await self.tg.answer_callback_query(cq_id, sc("SESSION EXPIRED, SEARCH AGAIN."), show_alert=True)
                return
            self.awaiting_input[user_id] = {"mode": "job", "kind": kind, "job_id": job_id}
            await self.tg.answer_callback_query(cq_id)
            prompt = (
                "SEND CUSTOM SEASON BADGE (E.G. SEASON 2, PART 2, OVA):"
                if kind == "season"
                else "SEND CUSTOM AUDIO/LANGUAGE (E.G. Hindi Dub, Dual Audio, Japanese):"
            )
            await self.tg.send_message(chat_id, f"✏️ <b>{sc(prompt)}</b>")
            return

        if data.startswith("hd:"):
            job_id = data.split(":", 1)[1]
            job = self.job_cache.get(job_id)
            if not job or not Path(job["thumb_path"]).exists():
                await self.tg.answer_callback_query(cq_id, sc("FILE EXPIRED, REGENERATE AGAIN."), show_alert=True)
                return
            await self.tg.answer_callback_query(cq_id, sc("SENDING UNCOMPRESSED HD FILE..."))
            await self.tg.send_document(
                chat_id,
                Path(job["thumb_path"]),
                caption=f"📁 <b>{sc(job['anime'].get('title', 'Thumbnail'))}</b> — <code>1920x1080 HD</code>",
            )
            return

        if data.startswith("pub:"):
            _, mode, job_id = data.split(":")
            await self._publish_job(cq_id, chat_id, user_id, job_id, include_info=(mode == "both"))
            return

    async def _handle_awaited_input(self, chat_id: int, user_id: int, value: str) -> None:
        state = self.awaiting_input.pop(user_id, None)
        if not state:
            return

        if state["mode"] == "tpl":
            field = state["field"]
            if field == "target_channel":
                await self._verify_and_save_channel(chat_id, user_id, value)
                return
            self.storage.update_user_template(user_id, **{field: value.strip()})
            await self.tg.send_message(chat_id, f"✅ <b>{sc('TEMPLATE UPDATED!')}</b>")
            await self._cmd_template(chat_id, user_id)
            return

        if state["mode"] == "job":
            job = self.job_cache.get(state["job_id"])
            if not job:
                await self.tg.send_message(chat_id, f"⚠️ {sc('JOB EXPIRED. PLEASE SEARCH THE ANIME AGAIN.')}")
                return
            season_ov = value.strip() if state["kind"] == "season" else job.get("season_override")
            lang_ov = value.strip() if state["kind"] == "lang" else job.get("language_override")
            status = await self.tg.send_message(chat_id, f"🔄 <b>{sc('REGENERATING WITH NEW SETTINGS...')}</b>")
            await self._run_generation_pipeline(
                chat_id,
                status["message_id"],
                user_id,
                job["anime"],
                season_override=season_ov,
                language_override=lang_ov,
            )

    async def _publish_job(
        self,
        cq_id: str,
        chat_id: int,
        user_id: int,
        job_id: str,
        include_info: bool,
    ) -> None:
        job = self.job_cache.get(job_id)
        if not job or not Path(job["thumb_path"]).exists():
            await self.tg.answer_callback_query(cq_id, sc("SESSION EXPIRED, SEARCH AGAIN."), show_alert=True)
            return

        tpl = self.storage.get_template(user_id)
        target_channel = (tpl.get("target_channel") or "").strip()
        if not target_channel:
            await self.tg.answer_callback_query(
                cq_id,
                sc("NO TARGET CHANNEL SET! USE /setchannel @YourChannel FIRST."),
                show_alert=True,
            )
            return

        await self.tg.answer_callback_query(cq_id, sc("PUBLISHING TO CHANNEL..."))
        try:
            sent = await self.tg.send_photo(
                target_channel,
                Path(job["thumb_path"]),
                caption=job["post_caption"],
            )
            if include_info and job.get("info_path") and Path(job["info_path"]).exists():
                await self.tg.send_photo(
                    target_channel,
                    Path(job["info_path"]),
                    caption=f"🪪 <b>{sc('DESIGNER INFORMATION CARD')}</b> — <b>{sc(job['anime'].get('title', ''))}</b>",
                )

            self.storage.increment_stat("published_count")

            # Build direct message link when possible.
            post_link = ""
            sent_chat = sent.get("chat") or {}
            msg_id = sent.get("message_id")
            if sent_chat.get("username") and msg_id:
                post_link = f"\n🔗 https://t.me/{sent_chat['username']}/{msg_id}"
            elif str(sent_chat.get("id", "")).startswith("-100") and msg_id:
                internal_id = str(sent_chat["id"])[4:]
                post_link = f"\n🔗 https://t.me/c/{internal_id}/{msg_id}"

            await self.tg.send_message(
                chat_id,
                f"✅ <b>{sc('SUCCESSFULLY PUBLISHED TO CHANNEL!')}</b>\n"
                f"📢 <b>{sc('TARGET')}:</b> <code>{html.escape(target_channel)}</code>{post_link}",
            )
        except TelegramAPIError as exc:
            await self.tg.send_message(
                chat_id,
                f"❌ <b>{sc('PUBLISH FAILED')}:</b> <code>{html.escape(exc.description)}</code>\n"
                f"<i>{sc('ENSURE THE BOT IS ADMIN IN THE CHANNEL WITH POST PERMISSION.')}</i>",
            )
