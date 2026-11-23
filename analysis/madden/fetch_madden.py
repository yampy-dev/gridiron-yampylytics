"""Download Madden NFL ratings spreadsheets from maddenratings.net (one-time, polite).

Usage (from the repo root):
    uv run python analysis/madden/fetch_madden.py --list       # show each edition's spreadsheets
    uv run python analysis/madden/fetch_madden.py              # download launch ratings

Downloads each edition's full-ratings file, or its 32 team files when there's no full file.

Files go to data/madden/raw/<edition>/ (gitignored). Every download is logged to
analysis/madden/sources.csv with its URL, size and time, so the data can be traced and re-fetched.
Already-downloaded files are skipped. Requests are spaced out (--delay) to go easy on the site.
"""

import argparse
import csv
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

SITE = "https://www.maddenratings.net"
REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "madden" / "raw"
SOURCES_LOG = Path(__file__).resolve().parent / "sources.csv"
HEADERS = {"User-Agent": "Mozilla/5.0 (personal football research; low volume)"}
# edition page slug: (edition label, NFL season the launch roster is for)
EDITIONS = {
    **{f"madden-nfl-{year}": (str(year), year - 1) for year in range(2000, 2006)},
    **{f"madden-nfl-{n:02d}": (f"{n:02d}", 2000 + n - 1) for n in range(6, 14)},
    "madden-nfl-14": ("25 (2014)", 2013),  # Madden NFL 25, the 2013 anniversary edition
    **{f"madden-nfl-{n}": (str(n), 2000 + n - 1) for n in range(15, 25)},
    "madden-nfl-27": ("27", 2026),
}
# Not on the site: Madden 2000 and 2001 (pages have no spreadsheets), Madden 25 for the 2024 season
# (its page repeats the 2013 anniversary edition), and Madden 26. Madden 22 has only the end-of-season
# roster, not the launch one.
FULL_RATINGS = re.compile(r"full_?player_?ratings|_player_ratings\.xlsx|final_roster", re.IGNORECASE)
NOT_A_TEAM = re.compile(
    r"free_agent|pro_bowl|canton|all-25|legends|elites|rookies|roster_update|final_ratings|"
    r"goat|frenzy",
    re.IGNORECASE,
)


def parse_args() -> argparse.Namespace:
    """Parse command-line settings.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="Download Madden ratings spreadsheets")
    parser.add_argument("--list", action="store_true", help="Only list each edition's spreadsheets")
    parser.add_argument("--all-files", action="store_true", help="Download every spreadsheet, not just full ratings")
    parser.add_argument("--delay", type=float, default=3.0, help="Seconds to wait between requests")
    return parser.parse_args()


def spreadsheet_links(slug: str) -> list[str]:
    """Find every .xls/.xlsx link on an edition page.

    :param slug: Edition page slug, e.g. 'madden-nfl-2004'
    :return: Site-relative file paths, in page order, without duplicates
    """
    page = requests.get(f"{SITE}/{slug}.html", headers=HEADERS, timeout=30)
    page.raise_for_status()
    links = re.findall(r"""href=["']([^"']+\.xlsx?)["']""", page.text, flags=re.IGNORECASE)
    return list(dict.fromkeys(links))


def download(path: str, edition_dir: Path) -> Path | None:
    """Download one spreadsheet unless it's already on disk, and log it.

    :param path: Site-relative file path
    :param edition_dir: Folder for this edition
    :return: Local path if newly downloaded, else None
    """
    target = edition_dir / path.split("/")[-1]
    if target.exists():
        return None
    url = path if path.startswith("http") else f"{SITE}{path}"
    response = requests.get(url, headers=HEADERS, timeout=60)
    response.raise_for_status()
    edition_dir.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.content)
    is_new_log = not SOURCES_LOG.exists()
    with SOURCES_LOG.open("a", newline="", encoding="utf-8") as log:
        writer = csv.writer(log)
        if is_new_log:
            writer.writerow(["edition_dir", "file", "url", "bytes", "downloaded_utc"])
        writer.writerow(
            [
                edition_dir.name,
                target.name,
                url,
                len(response.content),
                datetime.now(UTC).isoformat(timespec="seconds"),
            ]
        )
    return target


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    settings = parse_args()
    for slug, (label, season) in EDITIONS.items():
        links = spreadsheet_links(slug)
        time.sleep(settings.delay)
        full = [link for link in links if FULL_RATINGS.search(link)][:1]
        teams = [link for link in links if not NOT_A_TEAM.search(link) and not FULL_RATINGS.search(link)]
        chosen = links if settings.all_files else full or teams  # Team files only when there's no full file
        print(f"Madden {label} (season {season}): {len(links)} spreadsheets, {len(chosen)} selected")
        if settings.list:
            for link in links:
                print(f"    {'*' if link in chosen else ' '} {link.split('/')[-1]}")
            continue
        for link in chosen:
            if download(link, RAW_DIR / slug):
                print(f"    downloaded {link.split('/')[-1]}")
                time.sleep(settings.delay)
