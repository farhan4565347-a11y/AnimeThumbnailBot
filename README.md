# AnimeThumbnailBot

Professional Telegram Anime Thumbnail Maker & Designer Information Card Bot powered by **AniList GraphQL** and **TMDB v3 API**.

## Features
- **Saved Reference Template**: Generates 1920×1080 HD thumbnails with a tilted neon-glow poster card, official TMDB transparent PNG title logos, glassmorphic 4-column metadata bar (`RATING`, `RUNTIME`, `LANGUAGE`, `RATED`), genre pills, 3-line synopsis, and vibrant CTA button.
- **Designer Information Card**: Automatically builds a 1200×1500 Bento-grid Designer Information Card image alongside a formatted Unicode Small-Caps (`ʜᴇʟʟᴏ` style) Telegram post caption.
- **Live Step-by-Step Progress**: Displays real-time progress steps before delivering final outputs.
- **1-Click Channel Publishing**: Configure any target channel with `/setchannel @YourChannel` and publish thumbnails + info cards directly.
- **Customizable Saved Template**: Customize watermark (`@ToonFlix_Hindi`), accent color theme, CTA text, default language, and toggle options via `/template`.
- **Render + UptimeRobot Ready**: Built-in `aiohttp` health server (`/`, `/health`, `/ping`) so free-tier Render stays awake via UptimeRobot.

## Commands
- `/start` — Studio welcome & quick actions
- `/search <anime>` — Search any anime (or simply type the anime name)
- `/template` — Customize your saved template
- `/setchannel <@channel or -100id>` — Set default channel for publishing
- `/status` — Bot & API health status
- `/help` — Usage guide

## Deploy on Render (Free Tier + UptimeRobot)
1. Click **New + → Blueprint** (or **Web Service**) on [Render](https://dashboard.render.com/) and connect this GitHub repository.
2. Add Environment Variables:
   - `BOT_TOKEN`: Your Telegram Bot Token from `@BotFather`
   - `TMDB_API_KEY`: Your TMDB v3 API Key
   - `DEFAULT_CHANNEL` *(optional)*: Default target channel username/ID
3. Once deployed, copy your Render URL (e.g., `https://anime-thumbnail-bot.onrender.com`) and add `https://anime-thumbnail-bot.onrender.com/health` as an **HTTP(s)** monitor in **UptimeRobot** (5-minute interval).
