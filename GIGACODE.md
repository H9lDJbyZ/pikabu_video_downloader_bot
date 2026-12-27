# GIGACODE.md — pikabu_video_downloader_bot

## Project Overview

A Telegram bot that downloads videos from Pikabu.ru posts and re-posts them through a Telegram channel. The bot accepts a Pikabu story URL, downloads the page, extracts the video URL (via Playwright SPA rendering or BS4 static parsing), downloads the MP4 file, and forwards it to the user from a designated Telegram channel.

**Key architecture:**
- **Three Docker services** running on `host` network: `tor` (proxy), `bot` (Telegram poller), `downloader` (queue processor)
- **Tor with obfs4 bridges** for all outbound traffic (anti-blocking)
- **SQLite** (`aiosqlite`) for persistent queue/state storage
- **Video extraction**: Playwright spider (SPA, network interception, embedded JSON) → BS4 fallback (static HTML)
- **File download**: pycurl with retry logic and 50 MB size limit
- **Video upload**: OpenCV for metadata (dimensions), Telegram `send_video` API

**Tech stack:** Python 3.11, aiogram 3.7, Playwright, pycurl, OpenCV, BeautifulSoup4, aiosqlite, Docker.

## Running the Project

```bash
# Full rebuild & restart (uses run.sh)
bash run.sh

# Manual steps:
chmod 666 db files
docker build -t pvd_bot_image -f ./deploy/Dockerfile .
docker compose -f ./deploy/docker-compose.yml up -d
```

**Environment variables** (`.env` file, see `docs/.env-sample`):
| Variable | Description |
|---|---|
| `BOT_TOKEN` | Telegram bot token from @BotFather |
| `DATABASE_FILE` | Path to SQLite DB (e.g. `/db/data.db`) |
| `CH_ID` | Telegram channel ID for re-posting |
| `BOT_VERSION` | Version string for `/info` command |
| `FILES_PATH` | Directory for temporary HTML/MP4 files |

**Status codes** in the `process` table:
| ID | Meaning |
|---|---|
| 0 | Queued (waiting) |
| 1 | Finding video |
| 2 | Downloading video |
| 3 | Downloaded (uploading) |
| 4 | Uploading to channel |
| 5 | File too large (>50 MB) |
| 7 | Video link not found |
| 10 | Upload error |
| 11 | Page download error |
| 12 | Video download error |
| 13 | Bot message not found (edit failed) |

## Directory Structure

```
sources/
  bot.py              # Telegram bot (aiogram dispatcher, scheduler, channel forwarding)
  downloader.py       # Queue processor (page download, video extraction, video download)
  module/
    async_database.py # SQLite CRUD operations (aiosqlite)
    env.py            # .env loader (dotenv)
    find_video.py     # BS4-based video link extractor (static HTML)
    pikabu_spider.py  # Playwright-based video link extractor (SPA, network interception)
    log.py            # Simple timestamped logger
deploy/
  Dockerfile          # Python 3.11-slim + Chromium + pycurl + Playwright
  docker-compose.yml  # 3 services: tor, bot, downloader
  torrc               # Tor config with obfs4 bridges
docs/
  ddl.sql             # Database schema (process, files tables)
  .env-sample          # Environment variable template
db/                   # SQLite database (mounted volume)
files/                # Temp files: .html pages, .mp4 videos (mounted volume)
```

## Development Conventions

- **Async-first**: All I/O uses `asyncio` + `aiosqlite`/`aiogram`/`playwright.async_api`
- **No linter/formatter configured**: No `pyproject.toml`, `setup.cfg`, `ruff`, `black`, or `mypy` found. Code uses 4-space indentation, docstrings in Google/NumPy hybrid style.
- **Error handling**: Broad `try/except` blocks with status code updates in DB; logs via `print()` with timestamp.
- **No tests**: No `tests/` directory or test framework found.
- **Database**: Raw SQL via `aiosqlite` (no ORM). Tables defined in `docs/ddl.sql`.
- **Proxy**: All external traffic goes through Tor SOCKS5 on `127.0.0.1:9050`. Bot waits for Tor bootstrap on startup (up to 30 attempts × 5s).
- **File cleanup**: HTML and MP4 temp files deleted after successful upload to channel.

## Key Implementation Details

### Video Extraction Pipeline (`downloader.py` → `pikabu_spider.py` / `find_video.py`)
1. Download HTML page via pycurl → save as `{task_id}.html`
2. Try Playwright spider first: launch headless Chromium, intercept network responses, parse embedded JSON (`window.__INITIAL_STATE__`, `script[type="application/json"]`), click "Скачать видео" button as fallback
3. If Playwright unavailable or fails, fall back to BS4 parser: look for `data-source` attributes, `<video>` tags, embedded JSON, regex `.mp4` links
4. Download video via pycurl with 50 MB limit and exponential backoff retry

### Bot Flow (`bot.py`)
1. User sends Pikabu URL → check if already cached in `files` table
2. If cached → forward existing channel message
3. If not → add to `process` queue (status=0), return to user
4. `scheduler()` loop (every 2s): pick next queued task, trigger `downloader.py` logic via status updates, upload to channel when status=3, forward from channel

### Docker Setup
- All services share the same image (`pvd_bot_image`)
- Host networking for Tor port access
- Source code volume-mounted (`../sources:/app`) for hot-reload during development
- DB and files directories volume-mounted for persistence
