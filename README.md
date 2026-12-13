# CyberScope

Telegram bot for searching public web mentions and public profile pages by username or profile URL.

## Important scope
CyberScope is designed for public-source discovery only. It does not accept contact cards or phone numbers and does not search for home addresses, apartment details, private chats, passwords, private account data, or other sensitive personal information. Search matches are not identity verification.

## Deploy to Railway

1. Create a Telegram bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Create a Railway project from this GitHub repository.
3. Add variables in Railway:
   - `BOT_TOKEN` — Telegram bot token.
   - `BRAVE_API_KEY` — Brave Search API key.
   - `DB_PATH=/data/cyberscope.db`
4. Add a Railway Volume and mount it at `/data` to persist search history.
5. Deploy. Railway starts the FastAPI health server and Telegram polling worker in the same service.
6. Open `/health` on your Railway public domain. It should return `status: healthy`.

## Local run

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env`, fill in keys, then load variables in your shell and run:

```bash
uvicorn main:app --host 0.0.0.0 --port 8080
```

## Commands
- `/start` — welcome and menu
- `/help` — usage
- `/rules` — acceptable use

## Supported public profile URL hosts
Telegram, Instagram, TikTok, YouTube, X/Twitter, GitHub, VK.

## Notes
- A Brave Search API subscription/key is required for web search.
- The bot uses polling; do not run multiple replicas with the same bot token.
- Set Railway replicas to 1.
- Never commit `.env` or paste tokens into source code.
