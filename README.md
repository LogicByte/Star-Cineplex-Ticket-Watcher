# Star Cineplex Ticket Watcher

A small Python watcher for [Avengers: Doomsday](https://starcineplex.com/movies/avengers-doomsday). It checks the movie page's rendered showtimes by branch and sends a Telegram message for each newly detected date, branch, and time.

It uses actual clickable showtime buttons in the branch cards as the availability signal. A `Coming Soon` label or the message `Bookings open closer to release` alone does not trigger an alert. It checks every date tab currently visible and a short window around the Bangladesh/international release date, so shows beginning tomorrow or beyond the next week are not missed.

## Free hosted setup (GitHub Actions)

1. Create a Telegram bot by messaging [@BotFather](https://t.me/BotFather) in Telegram and save the bot token privately.
2. Open the new bot and send it `/start`. Retrieve your numeric chat ID from Telegram's `getUpdates` API using the bot token. Keep the token private.
3. Create a **public** GitHub repository named `star-cineplex-ticket-watcher`. The watcher source will be public; credentials are not included in the files.
4. Upload the contents of this folder to the repository's default branch. Ensure the `.github/workflows/watch.yml` file is included.
5. In the repository, open **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `TELEGRAM_BOT_TOKEN` — the token from BotFather
   - `TELEGRAM_CHAT_ID` — your Telegram chat ID
6. Open the **Actions** tab and enable workflows if GitHub prompts you. Run **Avengers Doomsday ticket watcher → Run workflow** once to verify it.

The scheduled workflow checks every five minutes. GitHub can delay scheduled runs during busy periods. When an alert is sent, the workflow saves its deduplication state in `watcher_state.json` so the same showtime does not alert again. The workflow needs repository contents write access to update that file; this is declared in the workflow.

## Run on your Windows PC instead

Use this if you prefer not to use GitHub or want checks roughly once per minute while your PC is on. Do not run the PC watcher and GitHub schedule at the same time; they have separate state files and could send duplicate alerts.

In PowerShell, from this folder:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
$env:TELEGRAM_BOT_TOKEN = "your-token"
$env:TELEGRAM_CHAT_ID = "your-chat-id"
python watcher.py --watch
```

Press `Ctrl+C` to stop. The PC must remain on, connected to the internet, and the terminal window must stay open.

To inspect the current result without sending a message or changing saved state, run:

```powershell
python watcher.py --dry-run
```

## Local checks

```powershell
python -m unittest discover -s tests -v
```

The watcher does not buy tickets or reserve seats. Its Telegram link opens the movie's showtimes section so you can choose a show and complete the purchase yourself.
