# Soulseek Telegram Bot

A Telegram bot that searches [Soulseek](https://www.slsknet.org) and shows the
results right in the chat — paginated, with live progress, file details and one
tap away from a download.

> **Status:** search is implemented and tested. Sending downloaded files to the
> chat is the next feature (the buttons are already waiting for it).

## How it works

1. Send the bot any query — `daft punk discovery flac` — as a normal message.
2. The bot posts a status message and searches Soulseek while it updates the
   message live ("… 37 unique file(s) so far").
3. When the search window closes you get a numbered, paginated result list with
   inline buttons. Tap a result for a detail card (size, format, bitrate,
   sources, best available peer).
4. Browse with ◀️ Prev / Next ▶️, close with ✖️, or just type a new query.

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

## Configuration

Everything is read from the environment (or a `.env` file next to the
compose file / working directory). All problems are reported in one pass at
startup.

| Variable | Default | Meaning |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | *required* | Token from @BotFather |
| `SOULSEEK_USERNAME` | *required* | Soulseek account name |
| `SOULSEEK_PASSWORD` | *required* | Soulseek account password |
| `TELEGRAM_ALLOWED_USER_IDS` | *(empty)* | Comma-separated Telegram user IDs allowed to use the bot. Empty = everyone |
| `SEARCH_TIMEOUT` | `25` | Seconds to collect results before showing them (1–300) |
| `RESULTS_PER_PAGE` | `5` | Results shown per page (1–10) |
| `MAX_RESULTS` | `200` | Unique results kept per search (10–1000) |
| `SEARCH_MIN_LENGTH` / `SEARCH_MAX_LENGTH` | `3` / `100` | Query length bounds |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `SOULSEEK_HOST` / `SOULSEEK_PORT` | `server.slsknet.org` / `2416` | Soulseek server |
| `SOULSEEK_LISTEN_PORT` | `60000` | Port peers connect back to for search results |
| `SOULSEEK_OBFUSCATED_PORT` | `60001` | Second (obfuscated) listening port |
| `SOULSEEK_UPNP` | `false` | Ask the router to forward the listening ports (useful outside Docker) |

### Listening ports & result delivery

Peers deliver search results **by connecting back to you** on the listening
ports. If those ports are unreachable (NAT, Docker without port publishing,
firewall) the bot still works but receives fewer results. For the fullest
results: forward `SOULSEEK_LISTEN_PORT` and `SOULSEEK_OBFUSCATED_PORT` on your
router, or keep the `ports:` mapping in `docker-compose.yml` and forward the
same ports. `SOULSEEK_UPNP=true` can automate this on home networks when
running outside Docker.

## Tests

145 tests cover configuration parsing, domain models (aggregation, paging),
message formatting, keyboard/callback encoding, the search service, every
handler flow (with fake Telegram/Soulseek doubles) and the Soulseek adapter
(against real `aioslsk` model objects).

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
├── models.py               # Source, FileMatch, SearchSession, Page
├── soulseek/
│   ├── client.py           # SoulseekClient protocol (what the bot needs)
│   └── aioslsk_client.py   # aioslsk adapter + error translation
├── services/
│   ├── search_service.py   # sessions, aggregation, pagination
│   └── store.py            # bounded in-memory session store
└── bot/
    ├── formatting.py       # Telegram HTML messages
    ├── keyboards.py        # inline keyboards + callback codec
    ├── utils.py            # defensive Telegram API helpers
    └── handlers/
        ├── start.py        # /start, /help, unknown commands
        ├── search.py       # query flow + button callbacks
        └── errors.py       # global error handler
tests/                      # mirrors the layout above
```

Design notes:

- The bot only depends on the `SoulseekClient` **protocol**, so tests inject a
  fake and a different backend could be swapped in later.
- Searches run in background tasks (a slow search never blocks other users),
  and results stream in batches so the status message updates live.
- Duplicate offers of the same file (same name, size, folder) from different
  users are aggregated into one match with a source count and a ranked
  "best source" (free slot first, then shortest queue).
- Callback data stays far under Telegram's 64-byte limit
  (`sr:<token>:<index>` style), with sessions kept in a bounded LRU store.

## Roadmap

1. **Downloads** — pick a result, download it and deliver it as a Telegram
   document (note: Bot API caps uploads at 50 MB without a local Bot API server).
2. Per-user rate limiting and search history.
3. Inline-mode search (`@yourbot query`) from any chat.

## Notes

- Be gentle with the Soulseek network: the server bans clients that connect and
  disconnect rapidly. This bot keeps one long-lived session.
- `aioslsk` is GPL-3.0 licensed; this project's own code is MIT.
