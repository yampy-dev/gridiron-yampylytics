"""Season Approximate Value (AV): combine the three sources into one table linked to yamplayer_id.

For programmatic use:
    from gridiron_yampylytics.processors.pfr_av import process_pfr_av
    result = process_pfr_av()

Runs after yamplayer_id hydration (it reads the hydrated pfr_rosters, players and rosters_weekly CSVs
in data/nflverse/). Each season comes from one source, the first that has it (see loaders/pfr_av.py):
    nflverse   nflverse's pfr_rosters (2002-2021). Relocated teams appear twice there (the Rams as
               both LA and STL), so rows are deduped on season, PFR team code and player.
    manual     PFR roster exports saved by hand in data/raw/pfr_av/<season>/<code>.xls (2025 on)
    edge       theedgepredictor's files in data/raw/pfr_av/<season>.csv (2000-01, 2022-24). A season
               whose AV is all 0 (scraped before PFR posted it) is skipped.
PFR's team codes (CRD, RAV, RAI...) stay the same through relocations, so pfr_team is already a franchise.

The manual exports have no player ids, so they're linked in tiers, most certain first:
    1 name_birth   accent-free name + birth date, unique among nflverse players
    2 edge_id      PFR id from theedgepredictor's list of that season's players (same name and team)
    3 name_team    name unique on that team's roster that season
    4 last_birth   last name + birth date, unique among nflverse players (nicknames: Olu, Sam, Bam)
Writes data/pfr/season_av.csv (gitignored) and, to data/reference/pfr_av/, season_summary.csv and
unmatched.csv.
"""
import io
import unicodedata
from pathlib import Path
from typing import Any
import pandas as pd
from gridiron_yampylytics.processors.madden import nflverse_connection

COLUMNS = ['season', 'pfr_team', 'pfr_player_id', 'player', 'pos', 'g', 'gs', 'av', 'yamplayer_id', 'source', 'match']
PFR_TO_NFL = {  # current team codes, for linking manual exports (2025 on) to nflverse rosters
    'CRD': 'ARI', 'ATL': 'ATL', 'RAV': 'BAL', 'BUF': 'BUF', 'CAR': 'CAR', 'CHI': 'CHI', 'CIN': 'CIN', 'CLE': 'CLE',
    'DAL': 'DAL', 'DEN': 'DEN', 'DET': 'DET', 'GNB': 'GB', 'HTX': 'HOU', 'CLT': 'IND', 'JAX': 'JAX', 'KAN': 'KC',
    'RAI': 'LV', 'SDG': 'LAC', 'RAM': 'LA', 'MIA': 'MIA', 'MIN': 'MIN', 'NWE': 'NE', 'NOR': 'NO', 'NYG': 'NYG',
    'NYJ': 'NYJ', 'PHI': 'PHI', 'PIT': 'PIT', 'SFO': 'SF', 'SEA': 'SEA', 'TAM': 'TB', 'OTI': 'TEN', 'WAS': 'WAS',
}
SUFFIX = r' (jr|sr|ii|iii|iv|v)$'
PUNCTUATION = r"[.'\u2019]"  # periods, apostrophes and curly apostrophes (D.J. -> dj)


def fold_accents(name: str) -> str:
    """Drop accents so Piñeiro matches Pineiro.

    :param name: A player name
    :return: The name with accented letters replaced by plain ones
    """
    return unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode()


def name_key(names: pd.Series) -> pd.Series:
    """Full-name match key: lowercase, no accents, punctuation, spaces or generational suffix.

    :param names: Player names
    :return: Keys like 'dkmetcalf' for 'D.K. Metcalf' and 'DK Metcalf'
    """
    folded = names.fillna('').map(fold_accents).str.lower().str.replace(PUNCTUATION, '', regex=True)
    folded = folded.str.replace(r'[-\s]+', ' ', regex=True).str.strip()
    return folded.str.replace(SUFFIX, '', regex=True).str.replace(' ', '')


def last_key(names: pd.Series) -> pd.Series:
    """Last-name match key: the last word after dropping accents, punctuation and suffixes.

    :param names: Player names
    :return: Keys like 'fashanu' for 'Olu Fashanu'
    """
    folded = names.fillna('').map(fold_accents).str.lower().str.replace(PUNCTUATION, '', regex=True).str.strip()
    return folded.str.replace(SUFFIX, '', regex=True).str.split().str[-1]


def read_nflverse(nflverse_dir: Path) -> pd.DataFrame:
    """nflverse pfr_rosters seasons that have AV, deduped, already linked by PFR id.

    :param nflverse_dir: data/nflverse
    :return: Season AV rows in COLUMNS order
    """
    path = nflverse_dir / 'pfr_rosters.csv'
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    rosters = pd.read_csv(path, dtype={'pfr_player_id': str, 'yamplayer_id': str}, low_memory=False)
    rosters = rosters[rosters['pfr_player_id'].notna() & rosters.groupby('season')['av'].transform('count').gt(0)]
    rosters = rosters.drop_duplicates(['season', 'pfr', 'pfr_player_id'])
    rosters = rosters.rename(columns={'pfr': 'pfr_team'}).assign(source='nflverse', match='pfr_id')
    rosters['match'] = rosters['match'].where(rosters['yamplayer_id'].notna())
    return rosters[COLUMNS]


def read_edge(raw_dir: Path) -> pd.DataFrame:
    """theedgepredictor's season files, deduped, skipping seasons with no AV posted yet.

    :param raw_dir: data/raw/pfr_av
    :return: Rows with season, pfr_team, pfr_player_id, player, av and source (all seasons on disk)
    """
    frames = []
    for path in sorted(raw_dir.glob('*.csv')):
        frames.append(pd.read_csv(path, dtype={'player_id': str}))
    if not frames:
        return pd.DataFrame(columns=['season', 'pfr_team', 'pfr_player_id', 'player', 'av', 'source', 'has_av'])
    edge = pd.concat(frames).rename(columns={'player_id': 'pfr_player_id', 'name': 'player', 'approximate_value': 'av'})
    edge['pfr_team'] = edge['team'].str.upper()
    edge = edge.drop_duplicates(['season', 'pfr_team', 'pfr_player_id'])
    edge['has_av'] = edge.groupby('season')['av'].transform('sum').gt(0)
    return edge[['season', 'pfr_team', 'pfr_player_id', 'player', 'av', 'has_av']].assign(source='edge')


def read_manual(raw_dir: Path) -> pd.DataFrame:
    """PFR roster exports saved by hand, one folder per season and one file per team.

    :param raw_dir: data/raw/pfr_av
    :return: Rows with season, pfr_team, player, birth_date, pos, g, gs, av and source
    """
    frames = []
    for path in sorted(raw_dir.glob('*/*.xls')):
        table = pd.read_html(io.StringIO(path.read_text(encoding='utf-8')))[0]
        frames.append(table.assign(season=int(path.parent.name), pfr_team=path.stem.upper()))
    if not frames:
        return pd.DataFrame(columns=['season', 'pfr_team', 'player', 'birth_date', 'pos', 'g', 'gs', 'av', 'source'])
    manual = pd.concat(frames).rename(columns={'Player': 'player', 'Pos': 'pos', 'G': 'g', 'GS': 'gs', 'AV': 'av'})
    manual = manual[manual['player'].ne('Team Total')]
    birth_dates = pd.to_datetime(manual['BirthDate'], format='%m/%d/%Y', errors='coerce')
    manual['birth_date'] = birth_dates.dt.strftime('%Y-%m-%d')
    return manual[['season', 'pfr_team', 'player', 'birth_date', 'pos', 'g', 'gs', 'av']].assign(source='manual')


def unique_lookup(table: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Keep only key combinations that point to exactly one player.

    :param table: Rows with the keys and yamplayer_id
    :param keys: Columns to match on
    :return: One row per unambiguous key combination
    """
    distinct = table.dropna(subset=keys).drop_duplicates([*keys, 'yamplayer_id'])
    return distinct.drop_duplicates(keys, keep=False)[[*keys, 'yamplayer_id']]


def link_manual(manual: pd.DataFrame, edge: pd.DataFrame, players: pd.DataFrame, rosters: pd.DataFrame) -> pd.DataFrame:
    """Link hand-exported rows to yamplayer_id in tiers (see module docstring).

    :param manual: Rows from read_manual
    :param edge: Rows from read_edge (all seasons, used for their PFR ids)
    :param players: nflverse players with yamplayer_id, pfr_id, display_name, birth_date
    :param rosters: nflverse weekly rosters with season, team, full_name, yamplayer_id
    :return: manual with pfr_player_id, yamplayer_id and match filled in
    """
    manual = manual.reset_index(drop=True)
    manual['name_key'], manual['last_key'] = name_key(manual['player']), last_key(manual['player'])
    manual['team'] = manual['pfr_team'].map(PFR_TO_NFL)
    players = players.assign(name_key=name_key(players['display_name']), last_key=last_key(players['display_name']))
    edge_ids = edge.assign(name_key=name_key(edge['player']))
    edge_ids = edge_ids.drop_duplicates(['season', 'pfr_team', 'name_key'], keep=False)
    pfr_to_yamp = players.dropna(subset=['pfr_id']).drop_duplicates('pfr_id').set_index('pfr_id')['yamplayer_id']
    edge_ids = edge_ids.assign(yamplayer_id=edge_ids['pfr_player_id'].map(pfr_to_yamp))
    rosters = rosters.assign(name_key=name_key(rosters['full_name']))
    tiers = [
        ('name_birth', unique_lookup(players, ['name_key', 'birth_date'])),
        ('edge_id', unique_lookup(edge_ids, ['season', 'pfr_team', 'name_key'])),
        ('name_team', unique_lookup(rosters, ['season', 'team', 'name_key'])),
        ('last_birth', unique_lookup(players, ['last_key', 'birth_date'])),
    ]
    manual['yamplayer_id'], manual['match'] = None, None
    for tier, lookup in tiers:
        keys = [column for column in lookup.columns if column != 'yamplayer_id']
        found = manual[keys].merge(lookup, on=keys, how='left')['yamplayer_id']
        fill = manual['yamplayer_id'].isna() & found.notna()
        manual.loc[fill, 'yamplayer_id'] = found[fill]
        manual.loc[fill, 'match'] = tier
    yamp_to_pfr = players.dropna(subset=['pfr_id']).drop_duplicates('yamplayer_id').set_index('yamplayer_id')['pfr_id']
    manual['pfr_player_id'] = manual['yamplayer_id'].map(yamp_to_pfr)
    return manual


def season_summary(season_av: pd.DataFrame) -> pd.DataFrame:
    """Per season: source, rows, total AV, and how much of it is linked to a player.

    :param season_av: The combined table
    :return: One row per season
    """
    is_linked = season_av['yamplayer_id'].notna()
    linked = season_av.assign(linked_av=season_av['av'].where(is_linked, 0), linked=is_linked)
    aggregates = {'rows': ('av', 'size'), 'teams': ('pfr_team', 'nunique'), 'av': ('av', 'sum')}
    aggregates |= {'linked_rows': ('linked', 'sum'), 'linked_av': ('linked_av', 'sum')}
    summary = linked.groupby(['season', 'source']).agg(**aggregates)
    return summary.reset_index().assign(linked_av_share=lambda x: (x['linked_av'] / x['av']).round(4))


def process_pfr_av(base_dir: Path | None = None) -> dict[str, Any]:
    """Combine the season AV sources, link players, and write the table and quality reports.

    :param base_dir: Repo root (default: found from this file)
    :return: Summary with row counts, seasons and output paths
    """
    base_dir = base_dir or Path(__file__).resolve().parents[3]
    data_dir = base_dir / 'data'
    raw_dir, out_dir, reference_dir = data_dir / 'raw' / 'pfr_av', data_dir / 'pfr', data_dir / 'reference' / 'pfr_av'
    out_dir.mkdir(parents=True, exist_ok=True)
    reference_dir.mkdir(parents=True, exist_ok=True)
    nflverse = read_nflverse(data_dir / 'nflverse')
    edge, manual = read_edge(raw_dir), read_manual(raw_dir)
    taken = set(nflverse['season'])
    manual = manual[~manual['season'].isin(taken)]
    taken |= set(manual['season'])
    edge_used = edge[edge['has_av'] & ~edge['season'].isin(taken)].copy()
    con = nflverse_connection(data_dir / 'nflverse')
    players = con.execute('''
        SELECT yamplayer_id, pfr_id, display_name, CAST(birth_date AS DATE)::VARCHAR AS birth_date
        FROM nflverse.players
        WHERE yamplayer_id IS NOT NULL
    ''').df()
    rosters = con.execute('''
        SELECT DISTINCT season, team, full_name, yamplayer_id
        FROM nflverse.rosters_weekly
        WHERE yamplayer_id IS NOT NULL
    ''').df()
    con.close()
    pfr_to_yamp = players.dropna(subset=['pfr_id']).drop_duplicates('pfr_id').set_index('pfr_id')['yamplayer_id']
    edge_used['yamplayer_id'] = edge_used['pfr_player_id'].map(pfr_to_yamp)
    edge_used['match'] = edge_used['yamplayer_id'].notna().map({True: 'pfr_id', False: None})
    if not manual.empty:
        manual = link_manual(manual, edge, players, rosters)
    frames = [frame.reindex(columns=COLUMNS) for frame in (nflverse, edge_used, manual) if not frame.empty]
    season_av = pd.concat(frames).sort_values(['season', 'pfr_team', 'player']).reset_index(drop=True)
    season_av['av'] = pd.to_numeric(season_av['av'], errors='coerce')
    season_av.to_csv(out_dir / 'season_av.csv', index=False)
    summary = season_summary(season_av)
    summary.to_csv(reference_dir / 'season_summary.csv', index=False)
    unmatched = season_av[season_av['yamplayer_id'].isna()].sort_values('av', ascending=False)
    unmatched.to_csv(reference_dir / 'unmatched.csv', index=False)
    print(summary.to_string(index=False))
    seasons = sorted(season_av['season'].unique())
    return {'rows': len(season_av), 'seasons': seasons, 'unmatched': len(unmatched), 'out_dir': out_dir}
