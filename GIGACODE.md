# pikabu_video_downloader_bot — GIGACODE Context

## Project Overview

A Telegram bot that downloads video posts from **pikabu.ru** and redistributes them via a Telegram channel. Users send a Pikabu story URL to the bot; the bot fetches the page, extracts the embedded video, downloads it, uploads it to a Telegram channel, then forwards it to the user.

- **Live bot:** https://t.me/pikabu_video_downloader_bot
- **Redistribution channel:** https://t.me/pikabu_videos
- **Language:** Python 3.11.5
- **Framework:** aiogram 3.x (async Telegram Bot API)
- **Database:** SQLite (via aiosqlite)
- **HTTP:** pycurl for page/video fetching, aiohttp/aiofiles as supporting deps
- **Video inspection:** OpenCV (headless) for dimensions; BeautifulSoup for HTML parsing

## Architecture

```
┌──────────────┐     ┌──────────────┐
│   bot.py     │     │ downloader.py│
│  (polling)   │     │  (worker)    │
│              │     │              │
│ dp.message   │────▶│  queue (DB)  │
│  scheduler   │     │              │
└──────┬───────┘     └──────┬───────┘
       │                    │
       └────────┬───────────┘
                │
        ┌───────▼───────┐
        │  SQLite (DB)  │
        │  process +    │
        │   files tables│
        └───────┬───────┘
                │
       ┌────────▼────────┐
       │  Telegram API    │
       │  (forward via   │
       │   channel)       │
       └─────────────────┘
```

Two Docker containers run side-by-side:
1. **bot** — long-running poller handling `/start`, `/info`, and incoming URL messages.
2. **downloader** — background worker that drains the processing queue, fetches pages/videos via pycurl, and signals completion.

The bot's `scheduler()` loop polls the DB for in-progress items and handles status updates, file cleanup, and channel uploads.

### Key files

| File | Purpose |
|------|---------|
| `sources/bot.py` | Main entry point; Telegram message handlers, scheduler, channel upload logic |
| `sources/downloader.py` | Queue worker; fetches HTML and video via pycurl |
| `sources/module/async_database.py` | All SQLite operations (queue management, status updates, file records) |
| `sources/module/env.py` | Environment variable loader (`.env` via python-dotenv) |
| `sources/module/log.py` | Simple timestamped logger |
| `sources/module/find_video.py` | BeautifulSoup-based HTML parser for video links (unused by downloader which uses raw string search) |
| `docs/ddl.sql` | Database schema (`process` and `files` tables) |
| `docs/process_status.md` | Status code reference (0-13) |
| `deploy/Dockerfile` | Python 3.11.5-slim image, installs pycurl with OpenSSL |
| `deploy/docker-compose.yml` | Two services: `bot` + `downloader` |
| `run.sh` / `stop.sh` | Convenience scripts to build/start/stop via Docker |

### Environment variables

Required in `.env` (see `docs/.env-sample`):

| Variable | Description |
|----------|-------------|
| `BOT_TOKEN` | Telegram bot token from @BotFather |
| `DATABASE_FILE` | Path to SQLite DB (e.g. `/db/data.db`) |
| `CH_ID` | Telegram channel ID for redistribution |
| `BOT_VERSION` | Version string shown by `/info` |
| `FILES_PATH` | Host path mounted into container for temp files |

### Database schema

**`process`** - tracks each download job:
- `id` (auto), `status_id`, `link_page`, `from_id` (user TG ID), `message_id` (bot reply msg)

**`files`** - caches successfully uploaded files:
- `id` (auto), `link_page`, `message_id` (channel message ID)

### Status codes (process.status_id)

| Code | Meaning |
|------|---------|
| 0 | Added to queue |
| 1 | Finding video link |
| 2 | Downloading video |
| 3 | Downloaded (ready to upload) |
| 4 | Uploading to Telegram |
| 5 | Video >50MB (rejected) |
| 6 | TG message error (stale) |
| 7 | No video link found in page |
| 10 | Upload error |
| 11 | Page download error |
| 12 | Video download error |
| 13 | Bot message edit failed (deleted) |

## Building and Running

### Prerequisites
- Docker + Docker Compose
- `.env` file with all required variables

### Quick start
```bash
# Full build + start
./run.sh

# Stop
./stop.sh

# Manual Docker commands
docker build -t pvd_bot_image -f ./deploy/Dockerfile .
docker compose -f ./deploy/docker-compose.yml build
docker compose -f ./deploy/docker-compose.yml up -d
```

### Directory permissions
```bash
chmod 666 db
chmod 666 files
```

## Development Notes

- **No test suite exists.** The project currently has no automated tests.
- **No linter/formatter configured.** Code style is informal; follow existing patterns when editing.
- **Two-process model:** `bot.py` and `downloader.py` share the same DB and filesystem. The downloader inserts status-0 rows; the bot picks them up.
- **pycurl** is compiled with OpenSSL support in the Dockerfile (`--with-openssl`). Do not remove without updating the Dockerfile.
- **50MB limit:** Videos larger than 50MB are rejected (status 5) because Telegram has that upload constraint for direct videos.
- **Duplicate detection:** `url_exist()` checks `files` table before queuing - already-downloaded stories are forwarded instantly.
- **find_video.py** uses BeautifulSoup + lxml but is **not imported** by `downloader.py` (which uses raw string parsing). It may be legacy code.

## Security / Secrets

- `.env` is excluded from Docker builds via `.dockerignore`.
- Never commit `.env` or database files containing user IDs.
- Bot token and channel ID must never appear in code or version control.
