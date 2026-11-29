"""Download EA Madden NFL launch ratings from maddenratings.net (one-time, polite).

For programmatic use:
    from gridiron_yampylytics.loaders.madden import download_madden
    result = download_madden()

Each edition's full-ratings spreadsheet is downloaded, or its 32 team files when there's no full
file. Files go to data/madden/raw/<edition page>/ (gitignored); every download is logged to
data/reference/madden/sources.csv with its URL, size and time. Files already on disk are skipped,
and requests are spaced out so a full first run takes about 15 minutes.

Coverage: seasons 2001-2023 and 2026. Not on the site: Madden 2000 and 2001 (pages have no
spreadsheets), Madden 25 for the 2024 season (its page repeats the 2013 anniversary edition) and
Madden 26. Madden 22 has only the end-of-season roster, not the launch one.
"""
import csv
import logging
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
import requests

logger = logging.getLogger(__name__)

SITE = 'https://www.maddenratings.net'
HEADERS = {'User-Agent': 'Mozilla/5.0 (personal football research; low volume)'}
# Edition page slug: (edition label, NFL season the launch roster is for). Madden NN launches in
# August for the season that starts that fall, so Madden 2004 is the 2003 season.
EDITIONS = {
    **{f'madden-nfl-{year}': (str(year), year - 1) for year in range(2000, 2006)},
    **{f'madden-nfl-{n:02d}': (f'{n:02d}', 2000 + n - 1) for n in range(6, 14)},
    'madden-nfl-14': ('25 (2014)', 2013),  # Madden NFL 25, the 2013 anniversary edition
    **{f'madden-nfl-{n}': (str(n), 2000 + n - 1) for n in range(15, 25)},
    'madden-nfl-27': ('27', 2026),
}
FULL_RATINGS = re.compile(r'full_?player_?ratings|_player_ratings\.xlsx|final_roster', re.IGNORECASE)
NOT_A_TEAM = re.compile(
    r'free_agent|pro_bowl|canton|all-25|legends|elites|rookies|roster_update|final_ratings|goat|frenzy', re.IGNORECASE
)


def spreadsheet_links(slug: str) -> list[str]:
    """Find every .xls/.xlsx link on an edition page.

    :param slug: Edition page slug, e.g. 'madden-nfl-2004'
    :return: Site-relative file paths, in page order, without duplicates
    """
    page = requests.get(f'{SITE}/{slug}.html', headers=HEADERS, timeout=30)
    page.raise_for_status()
    links = re.findall(r'''href=["']([^"']+\.xlsx?)["']''', page.text, flags=re.IGNORECASE)
    return list(dict.fromkeys(links))


def choose_files(links: list[str], all_files: bool = False) -> list[str]:
    """Pick the launch-ratings files from an edition page's spreadsheets.

    :param links: Every spreadsheet link on the page
    :param all_files: Take every spreadsheet (roster updates, Pro Bowl teams, ...) instead
    :return: The full-ratings file, or the team files when there's no full file
    """
    if all_files:
        return links
    full = [link for link in links if FULL_RATINGS.search(link)][:1]
    teams = [link for link in links if not NOT_A_TEAM.search(link) and not FULL_RATINGS.search(link)]
    return full or teams


def download_file(path: str, edition_dir: Path, sources_log: Path) -> Path | None:
    """Download one spreadsheet unless it's already on disk, and log it.

    :param path: Site-relative file path
    :param edition_dir: Folder for this edition
    :param sources_log: CSV log of every download
    :return: Local path if newly downloaded, else None
    """
    target = edition_dir / path.split('/')[-1]
    if target.exists():
        return None
    url = path if path.startswith('http') else f'{SITE}{path}'
    response = requests.get(url, headers=HEADERS, timeout=60)
    response.raise_for_status()
    edition_dir.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.content)
    is_new_log = not sources_log.exists()
    sources_log.parent.mkdir(parents=True, exist_ok=True)
    with sources_log.open('a', newline='', encoding='utf-8') as log:
        writer = csv.writer(log)
        if is_new_log:
            writer.writerow(['edition_dir', 'file', 'url', 'bytes', 'downloaded_utc'])
        timestamp = datetime.now(UTC).isoformat(timespec='seconds')
        writer.writerow([edition_dir.name, target.name, url, len(response.content), timestamp])
    return target


def download_madden(
    base_dir: Path | None = None, list_only: bool = False, all_files: bool = False, delay: float = 3.0
) -> dict[str, Any]:
    """Download every edition's launch ratings (skipping files already on disk).

    :param base_dir: Repo root (default: found from this file)
    :param list_only: Only print each edition's spreadsheets, download nothing
    :param all_files: Download every spreadsheet on each page, not just launch ratings
    :param delay: Seconds between requests
    :return: Summary with downloaded and skipped counts
    """
    base_dir = base_dir or Path(__file__).resolve().parents[3]
    raw_dir = base_dir / 'data' / 'madden' / 'raw'
    sources_log = base_dir / 'data' / 'reference' / 'madden' / 'sources.csv'
    downloaded = skipped = 0
    for slug, (label, season) in EDITIONS.items():
        links = spreadsheet_links(slug)
        time.sleep(delay)
        chosen = choose_files(links, all_files)
        print(f"Madden {label} (season {season}): {len(links)} spreadsheets, {len(chosen)} selected")
        if list_only:
            for link in links:
                print(f"    {'*' if link in chosen else ' '} {link.split('/')[-1]}")
            continue
        for link in chosen:
            if download_file(link, raw_dir / slug, sources_log):
                downloaded += 1
                print(f"    downloaded {link.split('/')[-1]}")
                time.sleep(delay)
            else:
                skipped += 1
    return {'downloaded': downloaded, 'skipped': skipped, 'raw_dir': raw_dir}
