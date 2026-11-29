"""Turn matched Madden ratings into a standardized rating for every player-season on our rosters.

Standardizing: each overall rating becomes standard deviations from the average at its position in
that edition (z), plus a percentile check version. Raw overall isn't comparable across editions
(ratings drift) or positions (kickers sit high). Fullbacks are kept apart from tailbacks, and long
snappers are graded against other snappers (Madden files most of them under C, TE or FB).

Filling: every roster player-season 2000-2026 gets a value, flagged by how it was made:
    rated        Madden rated him that season
    hole         rated before and after: interpolated between the nearest seasons
    edge         rated on one side only (often a rookie year, or a season with no edition): carried
                 from the nearest season, adjusted by the typical yearly change at his experience
                 level (learned from players rated in back-to-back seasons)
    never_rated  never in any edition: replacement level for his position (10th percentile)
    ls_average   a long snapper never rated: average snapper (older editions don't rate snappers at
                 all, so missing means unmodeled, not bad)
Holdout check (hide 10% of real ratings and refill): holes 0.92 correlation, edges 0.81.
"""
import duckdb
import pandas as pd

FIRST_SEASON, LAST_SEASON = 2000, 2026
COUNTED_STATUSES = ('ACT', 'RES', 'INA', 'PUP', 'DEV')
REPLACEMENT_PERCENTILE = 0.10
MAX_EXPERIENCE = 12  # Experience years beyond this share one yearly-change estimate
GROUP = {  # Madden position -> standardizing group
    'QB': 'QB', 'HB': 'RB', 'FB': 'FB', 'WR': 'WR', 'TE': 'TE', 'LT': 'OL', 'LG': 'OL', 'C': 'OL', 'RG': 'OL',
    'RT': 'OL', 'LE': 'DL', 'RE': 'DL', 'DT': 'DL', 'LEDG': 'DL', 'REDG': 'DL', 'LOLB': 'LB', 'ROLB': 'LB',
    'MLB': 'LB', 'WILL': 'LB', 'MIKE': 'LB', 'SAM': 'LB', 'CB': 'CB', 'FS': 'S', 'SS': 'S', 'K': 'K', 'P': 'P',
    'LS': 'LS',
}
ROSTER_GROUP = {  # Our roster positions -> the same groups, for players Madden never rated
    'QB': 'QB', 'RB': 'RB', 'HB': 'RB', 'FB': 'FB', 'WR': 'WR', 'TE': 'TE', 'T': 'OL', 'G': 'OL', 'C': 'OL',
    'OT': 'OL', 'OG': 'OL', 'OL': 'OL', 'DE': 'DL', 'DT': 'DL', 'NT': 'DL', 'DL': 'DL', 'LB': 'LB', 'ILB': 'LB',
    'OLB': 'LB', 'MLB': 'LB', 'CB': 'CB', 'DB': 'CB', 'S': 'S', 'SS': 'S', 'FS': 'S', 'SAF': 'S', 'K': 'K',
    'PK': 'K', 'P': 'P', 'LS': 'LS',
}


def roster_grid(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Every player-season on a roster, with the player's rookie season and roster position.

    :param con: Connection with nflverse.rosters, nflverse.rosters_weekly and nflverse.players
    :return: season, yamplayer_id, rookie_season, roster_position (LS whenever our player table calls him a
             long snapper, since older rosters list snappers as C or TE)
    """
    statuses = ', '.join(f"'{status}'" for status in COUNTED_STATUSES)
    return con.sql(f"""
        WITH seasons AS (
            SELECT season, yamplayer_id, position FROM nflverse.rosters
            WHERE status IN ({statuses}) AND yamplayer_id IS NOT NULL
            UNION ALL
            SELECT season, yamplayer_id, position FROM nflverse.rosters_weekly
            WHERE status IN ({statuses}) AND yamplayer_id IS NOT NULL
        )
        SELECT s.season, s.yamplayer_id
             , CASE WHEN any_value(p.position) = 'LS' THEN 'LS' ELSE mode(s.position) END AS roster_position
             , coalesce(min(p.rookie_season), min(min(s.season)) OVER (PARTITION BY s.yamplayer_id)) AS rookie_season
        FROM seasons AS s
        LEFT JOIN nflverse.players AS p USING (yamplayer_id)
        WHERE s.season BETWEEN {FIRST_SEASON} AND {LAST_SEASON}
        GROUP BY s.season, s.yamplayer_id
    """).fetchdf()


def standardize(matched: pd.DataFrame, grid: pd.DataFrame) -> pd.DataFrame:
    """One rating per player-season, standardized within position group and edition.

    :param matched: Output of match_madden
    :param grid: Roster player-seasons with roster_position (from roster_grid)
    :return: season, yamplayer_id, group, overall, z, percentile
    """
    rated = matched[matched['status'] == 'matched'].copy()
    rated['group'] = rated['position'].str.upper().map(GROUP)
    snappers = grid.loc[grid['roster_position'].str.upper() == 'LS', ['season', 'yamplayer_id']].assign(is_ls=True)
    rated = rated.merge(snappers, on=['season', 'yamplayer_id'], how='left')
    rated.loc[rated['is_ls'].eq(True), 'group'] = 'LS'
    rated['overall'] = pd.to_numeric(rated['overall'], errors='coerce')
    rated = rated.dropna(subset=['group', 'overall'])
    rated = rated.sort_values('overall', ascending=False).drop_duplicates(['season', 'yamplayer_id'])
    by_slot = rated.groupby(['season', 'group'])['overall']
    rated['z'] = (rated['overall'] - by_slot.transform('mean')) / by_slot.transform('std')
    rated['percentile'] = by_slot.rank(pct=True)
    return rated[['season', 'yamplayer_id', 'group', 'overall', 'z', 'percentile']]


def yearly_change(rated_seasons: pd.DataFrame) -> pd.Series:
    """Average change in z from one season to the next, by years of experience.

    :param rated_seasons: Rated player-seasons with experience
    :return: Mean z change into each experience year (index: experience of the later season)
    """
    ordered = rated_seasons.sort_values(['yamplayer_id', 'season'])
    step = ordered.groupby('yamplayer_id')[['season', 'z']].diff()
    consecutive = ordered[step['season'] == 1].assign(dz=step.loc[step['season'] == 1, 'z'])
    return consecutive.groupby(consecutive['experience'].clip(upper=MAX_EXPERIENCE))['dz'].mean()


def fill_player(player: pd.DataFrame, change: pd.Series) -> pd.DataFrame:
    """Fill one player's unrated seasons from his rated ones (holes interpolated, edges carried).

    :param player: One player's roster seasons with z where rated
    :param change: Typical z change by experience year (from yearly_change)
    :return: The seasons with z and fill_type set ('never_rated' if he has no rating at all)
    """
    player = player.sort_values('season').copy()
    known = player[player['fill_type'] == 'rated']
    if known.empty:
        return player.assign(fill_type='never_rated')
    for index, row in player[player['fill_type'].isna()].iterrows():
        before = known[known['season'] < row['season']].tail(1)
        after = known[known['season'] > row['season']].head(1)
        if len(before) and len(after):
            first, last = before.iloc[0], after.iloc[0]
            share = (row['season'] - first['season']) / (last['season'] - first['season'])
            player.loc[index, ['z', 'fill_type']] = [first['z'] + share * (last['z'] - first['z']), 'hole']
        else:
            anchor = (before if len(before) else after).iloc[0]
            low, high = sorted((int(anchor['experience']), int(row['experience'])))
            drift = sum(change.get(min(year, MAX_EXPERIENCE), 0.0) for year in range(low + 1, high + 1))
            direction = 1 if row['season'] > anchor['season'] else -1
            player.loc[index, ['z', 'fill_type']] = [anchor['z'] + direction * drift, 'edge']
    return player


def fill_values(grid: pd.DataFrame, rated: pd.DataFrame) -> pd.DataFrame:
    """Give every roster player-season a z, flagged by how it was made.

    :param grid: Roster player-seasons (from roster_grid)
    :param rated: Standardized Madden ratings (from standardize)
    :return: grid with group, overall, z, percentile, experience, fill_type
    """
    table = grid.merge(rated, on=['season', 'yamplayer_id'], how='left')
    table['experience'] = (table['season'] - table['rookie_season']).clip(lower=0)
    table['fill_type'] = pd.Series('rated', index=table.index).where(table['z'].notna())
    rated_rows = table[table['fill_type'] == 'rated']
    change = yearly_change(rated_rows)
    career_group = rated_rows.groupby('yamplayer_id')['group'].agg(lambda groups: groups.mode().iloc[0])
    table['group'] = table['group'].fillna(table['yamplayer_id'].map(career_group))
    table['group'] = table['group'].fillna(table['roster_position'].str.upper().map(ROSTER_GROUP))
    players = [fill_player(player, change) for _, player in table.groupby('yamplayer_id', sort=False)]
    table = pd.concat(players, ignore_index=True)
    replacement = rated_rows.groupby('group')['z'].quantile(REPLACEMENT_PERCENTILE)
    never = table['fill_type'] == 'never_rated'
    table.loc[never, 'z'] = table.loc[never, 'group'].map(replacement).fillna(replacement.min())
    snapper = never & (table['group'] == 'LS')  # Older editions don't rate snappers at all: neutral, not bad
    table.loc[snapper, ['z', 'fill_type']] = [0.0, 'ls_average']
    return table.drop(columns=['roster_position'])


def fill_summary(values: pd.DataFrame) -> pd.DataFrame:
    """Count player-seasons by season and fill type.

    :param values: Output of fill_values
    :return: One row per season with a count per fill type and the rated share
    """
    summary = values.pivot_table(index='season', columns='fill_type', values='yamplayer_id', aggfunc='count')
    summary = summary.fillna(0).astype(int)
    summary['rated_share'] = (summary.get('rated', 0) / summary.sum(axis=1)).round(3)
    return summary.reset_index()
