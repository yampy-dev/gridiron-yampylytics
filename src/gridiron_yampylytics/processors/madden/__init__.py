"""Madden ratings: combine the downloaded spreadsheets, link them to yamplayer_id, and fill every season.

For programmatic use:
    from gridiron_yampylytics.processors.madden import process_madden
    result = process_madden()

Runs after yamplayer_id hydration (it reads the hydrated roster and player CSVs in data/nflverse/).
Writes to data/madden/ (gitignored, rebuilt from the raw spreadsheets):
    madden_ratings.csv         every row of every edition, standard column names
    madden_matched.csv         the same rows with yamplayer_id, match tier and status
    madden_player_seasons.csv  one standardized rating (z) for every roster player-season 2000-2026
And quality reports to data/reference/madden/ (committed): match_summary, unmatched, review,
fill_summary. See docs/madden_ratings.md for the method and checks.
"""
from pathlib import Path
from typing import Any
import duckdb
from gridiron_yampylytics.processors.madden.combine import combine_madden
from gridiron_yampylytics.processors.madden.match import load_people, match_madden, match_reports
from gridiron_yampylytics.processors.madden.values import fill_summary, fill_values, roster_grid, standardize

INTERNAL_COLUMNS = ['row', 'name_key', 'last_key', 'first_canon', 'group', 'suffix']


def nflverse_connection(nflverse_dir: Path) -> duckdb.DuckDBPyConnection:
    """In-memory connection with views over the hydrated roster and player CSVs.

    :param nflverse_dir: data/nflverse
    :return: Connection with nflverse.rosters, nflverse.rosters_weekly and nflverse.players
    """
    con = duckdb.connect()
    con.execute('CREATE SCHEMA nflverse')
    for table in ('rosters', 'rosters_weekly', 'players'):
        path = (nflverse_dir / f'{table}.csv').as_posix()
        con.execute(f"""
            CREATE VIEW nflverse.{table} AS
            SELECT * FROM read_csv('{path}', quote='"', escape='"', sample_size=-1)
        """)
    return con


def process_madden(base_dir: Path | None = None) -> dict[str, Any]:
    """Combine, match and fill Madden ratings, writing the tables and quality reports.

    :param base_dir: Repo root (default: found from this file)
    :return: Summary with row counts, match rate and output paths
    """
    base_dir = base_dir or Path(__file__).resolve().parents[4]
    data_dir = base_dir / 'data'
    madden_dir = data_dir / 'madden'
    reference_dir = data_dir / 'reference' / 'madden'
    raw_dir = madden_dir / 'raw'
    if not any(raw_dir.glob('*/*.xls*')):
        raise FileNotFoundError(f"No Madden spreadsheets in {raw_dir}: run `uv run download-madden` first")
    print("Combining Madden spreadsheets...")
    combined = combine_madden(raw_dir)
    combined.to_csv(madden_dir / 'madden_ratings.csv', index=False)
    print(f"  {len(combined)} rows from {combined['edition'].nunique()} editions")
    print("Matching to yamplayer_id...")
    con = nflverse_connection(data_dir / 'nflverse')
    rosters, players = load_people(con)
    matched = match_madden(combined, rosters, players, reference_dir / 'name_aliases.csv')
    reports = match_reports(matched)
    matched.drop(columns=INTERNAL_COLUMNS).to_csv(madden_dir / 'madden_matched.csv', index=False)
    match_rate = (matched['status'] == 'matched').mean()
    print(f"  {match_rate:.1%} matched, {(matched['status'] == 'review').sum()} for review")
    print("Standardizing and filling every roster season...")
    grid = roster_grid(con)
    con.close()
    values = fill_values(grid, standardize(matched, grid))
    values.round(4).to_csv(madden_dir / 'madden_player_seasons.csv', index=False)
    reports['fill_summary'] = fill_summary(values)
    for name, table in reports.items():
        table.to_csv(reference_dir / f'{name}.csv', index=False)
    print(f"  {len(values)} player-seasons: {values['fill_type'].value_counts().to_dict()}")
    return {'rows': len(combined), 'match_rate': match_rate, 'player_seasons': len(values), 'madden_dir': madden_dir}
