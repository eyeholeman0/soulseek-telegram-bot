# Soulseek Telegram Bot

A Telegram bot that searches [Soulseek](https://www.slsknet.org) and delivers
the files right in the chat — paginated results with live progress, file
details, and downloads delivered byte-for-byte (music arrives as Telegram
audio with its metadata intact).

> **Status:** search and downloads are implemented and tested. Large files
> (up to 2 GB, e.g. big FLACs) work through an optional local Telegram Bot
> API server — see [Big files](#big-files--local-bot-api-server).

## How it works

1. Send the bot any query — `drake jaded flac` — as a normal message.
2. The bot posts a status message and searches Soulseek while it updates the
   message live ("… 37 unique file(s) so far").
3. When the search window closes — or as soon as `MAX_RESULTS` unique files
   are found, whichever comes first — you get a numbered, paginated result
   list with inline buttons. Tap a result for a detail card (size, format,
   bitrate, sources, best available peer).
4. Browse with ◀️ Prev / Next ▶️, close with ✖️, or just type a new query.
5. Tap ⬇️ Download: the bot fetches the file from the best source (live
   progress: queue position, percent, speed) and delivers it right here —
   music as a Telegram **audio** message, everything else as a document.

## Requirements

- Python **3.11+** (or Docker)
- A **Telegram bot token** — create a bot with [@BotFather](https://t.me/BotFather)
- A **Soulseek account** — register at [slsknet.org](https://www.slsknet.org)

## Quick start (local)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pip install -e .

cp .env.example .env               # then fill in the token + credentials
python -m soulseek_bot
```

## Quick start (Docker)

```bash
cp .env.example .env               # then fill in the token + credentials
docker compose up --build -d
docker compose logs -f bot
```

To run the test suite inside Docker (no local Python needed):

```bash
docker build --target test -t soulseek-bot-test .
docker run --rm soulseek-bot-test
```

## Deploying to a server

`scripts/deploy.sh` (POSIX) and `scripts/deploy.ps1` (PowerShell/Windows) ship
the **committed** tree to a server over SSH and replace the deployed copy in
place — the server needs no git checkout and no git credentials (the old copy
is wiped except for its `.env`):

```bash
scripts/deploy.sh                        # → personal-vps:/opt/soulseek-telegram-bot
scripts/deploy.sh my-host /srv/the-bot   # other host/directory
```

```powershell
scripts\deploy.ps1                                          # → personal-vps:/opt/soulseek-telegram-bot
scripts\deploy.ps1 -SshHost my-host -RemoteDir /srv/the-bot  # other host/directory
```

It runs `git archive HEAD` locally, copies the payload over `scp`, unpacks it
over the old tree on the server, then `docker compose up -d --build`. On the
first deploy, put a filled-in `.env` in the target directory beforehand —
later deploys preserve it.

## Configuration

Everything is read from the environment (or a `.env` file next to the
compose file / working directory). All problems are reported in one pass at
startup.

| Variable | Default | Meaning |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | *required* | Token from @BotFather |
| `SOULSEEK_USERNAME` | *required* | Soulseek account name |
| `SOULSEEK_PASSWORD` | *required* | Soulseek account password |
| `TELEGRAM_ALLOWED_USER_IDS` | *(empty)* | Comma-separated Telegram user IDs allowed to use the bot. Seeds the allowlist on first start (see [Access control](#access-control--admin)) |
| `TELEGRAM_ADMIN_ID` | *(unset)* | Telegram user ID of the bot admin. When unset, the single `TELEGRAM_ALLOWED_USER_IDS` entry becomes the admin |
| `ACCESS_FILE` | `data/access.json` | Where the runtime-managed allowlist is persisted |
| `SEARCH_TIMEOUT` | `25` | Seconds to collect results before showing them (1–300) |
| `RESULTS_PER_PAGE` | `5` | Results shown per page (1–10) |
| `MAX_RESULTS` | `200` | Unique results kept per search (10–1000); the search stops early once reached |
| `SEARCH_MIN_LENGTH` / `SEARCH_MAX_LENGTH` | `3` / `100` | Query length bounds |
| `DOWNLOADS_DIR` | `downloads` | Where finished downloads are stored (and shared back) |
| `MAX_UPLOAD_MB` | `50` | Largest file to deliver (≤ 2000 with a local Bot API server) |
| `DOWNLOAD_RETENTION_MB` | `10240` | Disk budget for the downloads folder; oldest files pruned past it |
| `SHARE_DOWNLOADS` | `true` | Share the downloads folder back with Soulseek (reciprocity) |
| `TELEGRAM_API_BASE_URL` | *(empty)* | Local Bot API server URL, e.g. `http://telegram-bot-api:8081/bot`. Empty = cloud API |
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | — | From [my.telegram.org](https://my.telegram.org); used by the local Bot API container |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `SOULSEEK_HOST` / `SOULSEEK_PORT` | `server.slsknet.org` / `2416` | Soulseek server |
| `SOULSEEK_LISTEN_PORT` | `60000` | Port peers connect back to for search results and transfers |
| `SOULSEEK_OBFUSCATED_PORT` | `60001` | Second (obfuscated) listening port |
| `SOULSEEK_UPNP` | `false` | Ask the router to forward the listening ports (useful outside Docker) |

### Access control & admin

The bot is private: only allowlisted Telegram users can use it. The allowlist
is seeded from `TELEGRAM_ALLOWED_USER_IDS` on first start and afterwards
managed at runtime by the **bot admin** (persisted to `ACCESS_FILE`, so
changes survive restarts). The admin is `TELEGRAM_ADMIN_ID` — or, when that
is unset, the single ID in `TELEGRAM_ALLOWED_USER_IDS` (the common setup: one
allowed id in `.env` that runs the bot).

Admin commands (in a chat with the bot):

| Command | Effect |
| --- | --- |
| `/admin` | Panel: admin, allowlist, usage |
| `/admin list` | Show the allowlist |
| `/admin allow <id\|@username>` | Grant access |
| `/admin disallow <id\|@username>` | Revoke access (the admin cannot be removed) |

Numeric user IDs always work (get one from [@userinfobot](https://t.me/userinfobot));
`@username` is resolved when Telegram can resolve it.

### Listening ports & result delivery

Peers deliver search results **and file transfers by connecting back to you**
on the listening ports. If those ports are unreachable (NAT, Docker without
port publishing, firewall) the bot still works but receives fewer results —
and **downloads usually fail**, because the uploader cannot open the transfer
connection. For full function: forward/open `SOULSEEK_LISTEN_PORT` and
`SOULSEEK_OBFUSCATED_PORT` on your router/firewall, or keep the `ports:`
mapping in `docker-compose.yml` and forward the same ports.
`SOULSEEK_UPNP=true` can automate this on home networks when running outside
Docker.

### Downloads & sharing

Downloads land in `DOWNLOADS_DIR`, which is shared back to the Soulseek
network by default (`SHARE_DOWNLOADS=true`). Sharing is reciprocity, not a
protocol requirement, but some users refuse or deprioritize peers who share
nothing. Other Soulseek users can browse and download whatever is in that
folder — it is pruned to `DOWNLOAD_RETENTION_MB` (oldest files first), which
also bounds what others can see. Set `SHARE_DOWNLOADS=false` to stay private.

### Music metadata

Files are delivered **byte-for-byte**: every embedded tag — artist, title,
album, cover art, embedded lyrics — stays inside the audio file exactly as
the peer shared it. Nothing is rewritten, stripped or sent separately.

Music files additionally go out as Telegram **audio** messages (so the
player shows title, artist, cover and duration instead of a bare filename).
Those display fields are read out of the file's own tags and mirrored into
the audio message; the file itself keeps everything. Telegram refuses an
audio message for some formats — the same bytes then arrive as a document.

### Big files — local Bot API server

Telegram's cloud Bot API caps bot uploads at **50 MB** (Telegram Premium does
not lift this for bots), which is the bot's default (`MAX_UPLOAD_MB=50`).
To deliver larger files (e.g. 100 MB+ FLACs), run the bundled **local
Telegram Bot API server** (up to **2000 MB** per file). It is **disabled by
default** — the `telegram-bot-api` service sits behind the `local-api`
compose profile:

1. Get `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` from
   [my.telegram.org](https://my.telegram.org) and put them in `.env`.
2. Set `TELEGRAM_API_BASE_URL=http://telegram-bot-api:8081/bot` and
   `MAX_UPLOAD_MB=2000`.
3. **One-time move:** call `https://api.telegram.org/bot<token>/logOut` once
   before switching, so the bot receives all updates (see the
   [tdlib/telegram-bot-api docs](https://github.com/tdlib/telegram-bot-api)).
4. `docker compose --profile local-api up -d`.

## Tests

236 tests cover configuration parsing, domain models (aggregation, paging,
downloads), music metadata extraction (every embedded field, cover art,
lyrics), message formatting, keyboard/callback encoding, the search
service, access control, download pruning, every handler flow (with fake
Telegram/Soulseek doubles) and the Soulseek adapter (against real `aioslsk`
model objects).

```bash
pytest              # from the venv
ruff check src tests
ruff format --check src tests
```

## Project layout

```
src/soulseek_bot/
├── app.py                  # Application factory + entry point (main)
├── config.py               # env/.env settings, validated, fail-fast
├── exceptions.py           # one exception hierarchy for the project
├── media.py                # music tag reader (read-only; every embedded field)
├── models.py               # Source, FileMatch, SearchSession, Page, DownloadProgress
├── soulseek/
│   ├── client.py           # SoulseekClient protocol (what the bot needs)
│   └── aioslsk_client.py   # aioslsk adapter + error translation
├── services/
│   ├── access.py           # allowlist + admin, persisted to ACCESS_FILE
│   ├── search_service.py   # sessions, aggregation, pagination
│   ├── storage.py          # downloads-folder pruning (disk budget)
│   └── store.py            # bounded in-memory session store
└── bot/
    ├── formatting.py       # Telegram HTML messages
    ├── keyboards.py        # inline keyboards + callback codec
    ├── utils.py            # defensive Telegram API helpers
    └── handlers/
        ├── start.py        # /start, /help, unknown commands (gated)
        ├── admin.py        # /admin subcommand table (allowlist, …)
        ├── search.py       # query flow + button callbacks + downloads
        └── errors.py       # global error handler
tests/                      # mirrors the layout above
```

Design notes:

- The bot only depends on the `SoulseekClient` **protocol**, so tests inject a
  fake and a different backend could be swapped in later.
- Searches and downloads run in background tasks (a slow transfer never blocks
  other users); both stream progress so the status message updates live.
- Downloads iterate a progress stream until a terminal state; stopping early
  (e.g. cancelling the task) aborts the transfer and removes the partial file.
- Duplicate offers of the same file (same name, size, folder) from different
  users are aggregated into one match with a source count and a ranked
  "best source" (free slot first, then shortest queue).
- Callback data stays far under Telegram's 64-byte limit
  (`sr:<token>:<index>` style), with sessions kept in a bounded LRU store.

## Roadmap

1. Per-user rate limiting and search history.
2. Inline-mode search (`@yourbot query`) from any chat.
3. Resume interrupted downloads across restarts (aioslsk transfer cache).
4. Admin statistics (searches, downloads, activity) behind `/admin`.

## Notes

- Be gentle with the Soulseek network: the server bans clients that connect and
  disconnect rapidly. This bot keeps one long-lived session.
- `aioslsk` is GPL-3.0 licensed; this project's own code is MIT.
