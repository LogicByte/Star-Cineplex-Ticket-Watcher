"""Watch Star Cineplex for Avengers: Doomsday showtimes and send Telegram alerts."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
MOVIE_TITLE = "Avengers: Doomsday"
MOVIE_URL = "https://starcineplex.com/movies/avengers-doomsday"
SHOWTIMES_URL = f"{MOVIE_URL}#showtimes"
TIMEZONE = timezone(timedelta(hours=6), name="Asia/Dhaka")
STATE_PATH = Path(__file__).with_name("watcher_state.json")
TIME_PATTERN = re.compile(r"\b\d{1,2}:\d{2}\s*(?:AM|PM)\b", re.IGNORECASE)


def parse_date_tab(label: str, today: date) -> date | None:
    """Parse Star Cineplex's visible tab label such as 'Tomorrow 11 Dec'."""
    match = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3})\b", label)
    if not match:
        return None

    day, month = match.groups()
    candidate = datetime.strptime(f"{day} {month} {today.year}", "%d %b %Y").date()
    if candidate < today and (today - candidate).days > 180:
        candidate = candidate.replace(year=candidate.year + 1)
    elif candidate > today and (candidate - today).days > 180:
        candidate = candidate.replace(year=candidate.year - 1)
    return candidate


def parse_release_date(page_text: str) -> date | None:
    """Prefer the Bangladesh release date, falling back to the international one."""
    for label in ("BD release", "International release"):
        match = re.search(
            rf"{re.escape(label)}\s+([A-Z][a-z]{{2}}\s+\d{{1,2}},\s+\d{{4}})",
            page_text,
            re.IGNORECASE,
        )
        if match:
            try:
                return datetime.strptime(match.group(1), "%b %d, %Y").date()
            except ValueError:
                continue
    return None


def availability_found(showings: list[dict[str, str]]) -> bool:
    """A real time button in a branch card is the site's bookable-show signal."""
    return any(
        item.get("branch", "").strip()
        and TIME_PATTERN.search(item.get("time", ""))
        for item in showings
    )


def showing_key(showing: dict[str, str]) -> str:
    fields = (
        showing.get("date", ""),
        showing.get("branch", ""),
        showing.get("time", ""),
        showing.get("hall", ""),
        showing.get("format", ""),
    )
    return "|".join(field.strip().casefold() for field in fields)


def find_new_showings(
    showings: list[dict[str, str]], already_notified: set[str]
) -> list[dict[str, str]]:
    fresh: list[dict[str, str]] = []
    seen_in_this_run: set[str] = set()
    for showing in showings:
        if not availability_found([showing]):
            continue
        key = showing_key(showing)
        if key not in already_notified and key not in seen_in_this_run:
            fresh.append(showing)
            seen_in_this_run.add(key)
    return fresh


def format_message(showing: dict[str, str]) -> str:
    lines = [f"🎟 {MOVIE_TITLE} tickets may be available"]
    lines.append(f"Branch: {showing['branch']}")
    lines.append(f"Date: {showing['date']}")
    lines.append(f"Time: {showing['time']}")
    if showing.get("hall"):
        lines.append(f"Hall: {showing['hall']}")
    if showing.get("format"):
        lines.append(f"Format: {showing['format']}")
    lines.extend(["", f"Open showtimes: {SHOWTIMES_URL}"])
    return "\n".join(lines)


def load_state(path: Path = STATE_PATH) -> set[str]:
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    keys = data.get("notified", [])
    if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
        raise ValueError(f"Invalid watcher state in {path}")
    return set(keys)


def save_state(keys: set[str], path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"notified": sorted(keys)}
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary_path.replace(path)


def send_telegram(message: str, token: str, chat_id: str) -> None:
    endpoint = f"https://api.telegram.org/bot{token}/sendMessage"
    body = json.dumps({"chat_id": chat_id, "text": message, "disable_web_page_preview": False}).encode()
    request = Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError):
        raise RuntimeError("Telegram send failed due to a network or API error.") from None
    if not result.get("ok"):
        raise RuntimeError("Telegram rejected the alert. Check the bot token and chat ID.")


def extract_current_showings(page: Any, selected_date: date) -> list[dict[str, str]]:
    """Read the rendered showtime cards from the current date selection."""
    return page.evaluate(
        """(dateValue) => [...document.querySelectorAll('#showtimes .rounded-xl')]
          .flatMap(card => {
            const branch = card.querySelector('h3')?.innerText.trim() || '';
            return [...card.querySelectorAll('button.stub')].map(button => {
              const aria = button.getAttribute('aria-label') || '';
              const hall = aria.match(/\\s-\\s(.+)$/)?.[1] || '';
              return {
                branch,
                date: dateValue,
                time: button.querySelector('.stub__time')?.innerText.trim() || '',
                hall,
                format: button.querySelector('[data-testid="show-format-badge"]')
                  ?.getAttribute('data-format') || ''
              };
            });
          }).filter(item => item.branch && item.time)""",
        selected_date.isoformat(),
    )


async def wait_for_showtime_update(page: Any, previous_text: str) -> None:
    section = page.locator("#showtimes")
    try:
        await page.wait_for_function(
            "previous => document.querySelector('#showtimes')?.innerText !== previous",
            arg=previous_text,
            timeout=1500,
        )
    except Exception:
        # Consecutive dates can legitimately have identical schedules or both be empty.
        # The small settle delay avoids reading the previous date during a quick API fetch.
        await page.wait_for_timeout(900)


async def page_diagnostic(page: Any) -> str:
    """Return a short, credential-free summary to make CI rendering failures debuggable."""
    try:
        title = await page.title()
    except Exception:
        title = "<unavailable>"
    try:
        body = " ".join((await page.locator("body").inner_text(timeout=3000)).split())
    except Exception:
        body = "<empty or unavailable>"
    return f"URL={page.url!r}; title={title!r}; page text={body[:500]!r}"


async def collect_showings(today: date) -> list[dict[str, str]]:
    all_showings: list[dict[str, str]] = []
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await browser.new_context(timezone_id="Asia/Dhaka", locale="en-US")
        page = await context.new_page()
        try:
            await page.goto(MOVIE_URL, wait_until="domcontentloaded", timeout=30_000)
            main_content = page.locator("#main-content")
            try:
                await main_content.wait_for(state="visible", timeout=20_000)
            except Exception as exc:
                details = await page_diagnostic(page)
                raise RuntimeError(f"Star Cineplex main content did not render. {details}") from exc
            page_text = await main_content.inner_text()
            if MOVIE_TITLE.casefold() not in page_text.casefold():
                details = await page_diagnostic(page)
                raise RuntimeError(f"The target movie title was not found. {details}")

            showtime_section = page.locator("#showtimes")
            await page.locator("#showtimes [role='tab']").first.wait_for(
                state="visible", timeout=15_000
            )
            visible_tabs = page.locator("#showtimes [role='tab']")
            tab_dates: list[tuple[int, date]] = []
            for index in range(await visible_tabs.count()):
                label = (await visible_tabs.nth(index).inner_text()).replace("\n", " ")
                parsed = parse_date_tab(label, today)
                if parsed:
                    tab_dates.append((index, parsed))

            # Read every visible date. Current shows often begin tomorrow, not today.
            for index, selected_date in tab_dates:
                tab = visible_tabs.nth(index)
                if await tab.get_attribute("aria-selected") != "true":
                    previous = await showtime_section.inner_text()
                    await tab.click()
                    await wait_for_showtime_update(page, previous)
                all_showings.extend(extract_current_showings(page, selected_date))

            release_date = parse_release_date(page_text)
            if release_date:
                # Also check a short window around the listed release in case bookings open
                # before or just after release day, including dates beyond the visible week.
                release_window = [release_date - timedelta(days=1), release_date, release_date + timedelta(days=1)]
                extra_dates = [
                    day for day in release_window
                    if day >= today and day not in {day_value for _, day_value in tab_dates}
                ]
                date_input = page.locator("#showtimes input[type='date']")
                for selected_date in extra_dates:
                    previous = await showtime_section.inner_text()
                    await date_input.fill(selected_date.isoformat())
                    await wait_for_showtime_update(page, previous)
                    all_showings.extend(extract_current_showings(page, selected_date))

        finally:
            await context.close()
            await browser.close()
    return all_showings


async def check_once(dry_run: bool = False) -> int:
    today = datetime.now(TIMEZONE).date()
    showings = await collect_showings(today)
    keys = load_state()
    fresh = find_new_showings(showings, keys)
    print(
        f"Checked {len(showings)} showtime(s) across the visible dates; "
        f"{len(fresh)} new availability alert(s)."
    )
    if not fresh:
        return 0

    if dry_run:
        for showing in fresh:
            print("\n" + format_message(showing))
        print("Dry run: no Telegram message sent and no alert state saved.")
        return 0

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError(
            "New showtimes were found, but TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are not set. "
            "Configure them before enabling the scheduled workflow."
        )

    for showing in fresh:
        send_telegram(format_message(showing), token, chat_id)
        keys.add(showing_key(showing))
        save_state(keys)
        print(f"Alert sent: {showing['date']} {showing['time']} — {showing['branch']}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--watch", action="store_true", help="Keep checking on this PC.")
    mode.add_argument("--once", action="store_true", help="Check once (the default).")
    parser.add_argument(
        "--interval-seconds", type=int, default=60,
        help="Delay between local checks when using --watch (default: 60).",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print new alerts without sending Telegram messages or saving state.",
    )
    args = parser.parse_args()
    if args.interval_seconds < 15:
        parser.error("--interval-seconds must be at least 15 seconds.")
    return args


def main() -> int:
    args = parse_args()
    try:
        if not args.watch:
            return asyncio.run(check_once(dry_run=args.dry_run))
        while True:
            try:
                asyncio.run(check_once(dry_run=args.dry_run))
            except Exception as exc:
                print(f"Check failed: {exc}", file=sys.stderr)
            time.sleep(args.interval_seconds)
    except KeyboardInterrupt:
        print("Watcher stopped.")
        return 0
    except Exception as exc:
        print(f"Check failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
