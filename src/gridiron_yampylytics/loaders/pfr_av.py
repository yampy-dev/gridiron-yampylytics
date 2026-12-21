"""Download season Approximate Value (AV) files from theedgepredictor/nfl-madden-data on GitHub.

For programmatic use:
    from gridiron_yampylytics.loaders.pfr_av import download_pfr_av
    result = download_pfr_av()

AV is Pro Football Reference's season value for every player (whole numbers, one row per player per
team). It comes from three places, combined by processors/pfr_av.py:
    2002-2021  nflverse's pfr_rosters (load-data), the main source where it exists
    2000-2024  theedgepredictor's season files (this loader), for the seasons nflverse doesn't have.
               They match nflverse for 99.9% of the 2002-21 player-seasons. Their 2025 file was
               scraped mid-season, before PFR posts AV, so every AV in it is 0.
    2025 on    exported by hand from PFR: each team's season roster page
               (pro-football-reference.com/teams/<code>/<season>_roster.htm), Share & Export, saved as
               data/raw/pfr_av/<season>/<code>.xls. Free, no subscription. PFR posts AV once the
               season is over. The exports have no player ids; the team code in the file name is
               the only record of the team.

Files go to data/raw/pfr_av/ (gitignored). Files already on disk are skipped.
"""
import logging
import time
from pathlib import Path
from typing import Any
import requests

logger = logging.getLogger(__name__)

EDGE_URL = 'https://raw.githubusercontent.com/theedgepredictor/nfl-madden-data/main/data/pfr/approximate_value/{season}.csv'
EDGE_SEASONS = range(2000, 2025)  # 2025 exists but has no AV (scraped mid-season)


def download_pfr_av(base_dir: Path | None = None, seasons: range = EDGE_SEASONS, delay: float = 0.5) -> dict[str, Any]:
    """Download theedgepredictor's season AV files, skipping any already on disk.

    :param base_dir: Repo root (default: found from this file)
    :param seasons: Seasons to download
    :param delay: Seconds to wait between requests
    :return: Counts of downloaded and skipped files, and the folder they're in
    """
    base_dir = base_dir or Path(__file__).resolve().parents[3]
    raw_dir = base_dir / 'data' / 'raw' / 'pfr_av'
    raw_dir.mkdir(parents=True, exist_ok=True)
    downloaded, skipped = 0, 0
    for season in seasons:
        path = raw_dir / f'{season}.csv'
        if path.exists():
            skipped += 1
            continue
        response = requests.get(EDGE_URL.format(season=season), timeout=60)
        response.raise_for_status()
        path.write_bytes(response.content)
        downloaded += 1
        logger.info('Downloaded %s', path.name)
        time.sleep(delay)
    return {'downloaded': downloaded, 'skipped': skipped, 'raw_dir': raw_dir}
