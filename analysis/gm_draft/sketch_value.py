"""Sketch: one season value = playing time combined with quality (PLAN.md, step 2).

Usage (from the repo root, after run.py --position-value market --credit tenure --window split
--front-seven split --export-seasons):
    uv run python analysis/gm_draft/sketch_value.py

Ingredients per player-season with a team:
    pt         playing time, 1.0 = a typical starter at his position (today's measure, unweighted)
    q_madden   Madden quality: 0 = replacement level (10th percentile rating at his position that
               season), 1 = an average starter's rating (players with pt >= 0.75), re-graded within
               our position groups (edge / interior / linebacker split)
    q_av       AV quality: his AV per unit of playing time over the stint (drafting team: dr_av;
               after: w_av - dr_av), divided by the typical rate at his position. Drafted players only
    weight     the position's salary weight
Versions (each times the weight):
    pt_only        today
    pt_x_madden    playing time scaled by Madden quality
    pt_x_av        playing time scaled by AV quality
    pt_x_half      playing time scaled by the average of the two
    half_madden    half playing time + half Madden quality (talent counts even without snaps)
"""
import sys
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd

ANALYSIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANALYSIS_DIR.parents[1]
VERSION = 'plays_market_tenure_split_edge'
REPLACEMENT_PERCENTILE = 0.10
STARTER_PT = 0.75
MIN_STINT_PT = 0.5  # AV quality needs at least this much playing time over the stint to mean anything
MIN_EPA_PLAYS = {'QB': 100, 'RB': 30, 'WR': 30, 'TE': 30}
QUALITY_CAP = 3.0  # No single quality reading above 3x an average starter (small-sample blowups)
SAMPLE = ['Deshaun Watson', 'Russell Wilson', 'Mark Sanchez', 'Quenton Nelson', 'Jimmy Garoppolo', 'Matthew Stafford',
          'Carson Palmer', 'Khalil Mack', 'Andy Dalton', 'Chase Daniel', 'Tom Brady', 'Aaron Donald']


def load_playing_time(folder: Path) -> pd.DataFrame:
    """Unweighted playing time per player, season and team, with his group and salary weight.

    :param folder: Run output folder (with player_seasons.csv and position_weights.csv)
    :return: season, franchise, yamplayer_id, grp, weight, pt
    """
    seasons = pd.read_csv(folder / 'player_seasons.csv')
    seasons = seasons[seasons['season'] >= 2000].groupby(['season', 'franchise', 'yamplayer_id'], as_index=False).agg(
        grp=('grp', 'first'), value=('value', 'max'))
    weights = pd.read_csv(folder / 'position_weights.csv').set_index('grp')['market_weight']
    seasons['weight'] = seasons['grp'].map(weights).fillna(1.0)
    return seasons.assign(pt=seasons['value'] / seasons['weight']).drop(columns='value')


def madden_quality(seasons: pd.DataFrame, con: duckdb.DuckDBPyConnection) -> pd.Series:
    """Madden quality per player-season, re-graded within our position groups.

    Filled seasons (holes, edges) carry a z within Madden's own group; they're turned back into an
    overall on that edition's scale first, so every season can be compared within our groups.

    :param seasons: Output of load_playing_time
    :param con: Database connection
    :return: q_madden aligned to seasons' index
    """
    madden = con.sql('SELECT season, yamplayer_id, "group" AS mgroup, overall, z, fill_type FROM madden.player_seasons').df()
    rated = madden[madden['fill_type'] == 'rated']
    scale = rated.groupby(['season', 'mgroup'])['overall'].agg(['mean', 'std']).reset_index().sort_values('season')
    madden = pd.merge_asof(madden.sort_values('season'), scale, on='season', by='mgroup', direction='nearest')  # 2024-25: no edition
    madden['rating'] = madden['overall'].fillna(madden['z'] * madden['std'] + madden['mean'])
    merged = seasons.merge(madden[['season', 'yamplayer_id', 'rating', 'fill_type']], on=['season', 'yamplayer_id'], how='left')
    no_edition = ~merged['season'].isin(merged.loc[merged['fill_type'] == 'rated', 'season'].unique())
    is_rated = (merged['fill_type'] == 'rated') | (no_edition & merged['rating'].notna())  # 2024-25: filled ratings set the bar
    floor = merged[is_rated].groupby(['season', 'grp'])['rating'].quantile(REPLACEMENT_PERCENTILE).rename('floor')
    starter = merged[is_rated & (merged['pt'] >= STARTER_PT)].groupby(['season', 'grp'])['rating'].mean().rename('starter')
    merged = merged.join(floor, on=['season', 'grp']).join(starter, on=['season', 'grp'])
    quality = ((merged['rating'] - merged['floor']) / (merged['starter'] - merged['floor'])).clip(lower=0)
    quality[merged['fill_type'] == 'never_rated'] = 0.0  # Never in any edition: replacement level
    return pd.Series(quality.to_numpy(), index=seasons.index)


def av_quality(seasons: pd.DataFrame, con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """AV quality per player-season: AV per unit of playing time over the stint, vs his position's norm.

    :param seasons: Output of load_playing_time
    :param con: Database connection
    :return: q_av (NaN for undrafted players or tiny stints) and av_stint ('drafted' / 'after'), aligned
        to seasons' index
    """
    con.execute("SET VARIABLE front_seven = 'split'")
    con.execute((ANALYSIS_DIR / 'sql' / '00_franchise_map.sql').read_text(encoding='utf-8'))  # franchise_map
    picks = con.sql("""
        SELECT dp.yamplayer_id, any_value(fm.franchise) AS draft_team
            , any_value(coalesce(dp.dr_av, 0)) AS dr_av, any_value(coalesce(dp.w_av, 0)) AS w_av
        FROM nflverse.draft_picks AS dp
        JOIN franchise_map AS fm ON fm.code = dp.team
        WHERE dp.yamplayer_id IS NOT NULL
        GROUP BY dp.yamplayer_id
    """).df()
    merged = seasons.reset_index().merge(picks, on='yamplayer_id', how='left')
    merged['stint'] = np.where(merged['franchise'] == merged['draft_team'], 'drafted', 'after')
    stint_pt = merged.groupby(['yamplayer_id', 'stint'])['pt'].transform('sum')
    stint_av = np.where(merged['stint'] == 'drafted', merged['dr_av'], (merged['w_av'] - merged['dr_av']).clip(lower=0))
    merged['rate'] = np.where(stint_pt >= MIN_STINT_PT, stint_av / stint_pt.clip(lower=MIN_STINT_PT), np.nan)
    drafted = merged[(merged['stint'] == 'drafted') & (stint_pt >= 3)].drop_duplicates('yamplayer_id')
    norm = drafted.groupby('grp')['rate'].median()
    quality = merged['rate'] / merged['grp'].map(norm)
    return pd.DataFrame({'q_av': quality.to_numpy(), 'av_stint': merged['stint'].to_numpy()}, index=merged['index'])


def epa_quality(seasons: pd.DataFrame, con: duckdb.DuckDBPyConnection) -> pd.Series:
    """EPA quality per skill player-season: EPA above a backup per play, vs an average starter's.

    0 = backup level (or worse, floored), 1 = an average starter at his position that season.
    Needs MIN_EPA_PLAYS plays (pass attempts + sacks + carries + targets) to count.

    :param seasons: Output of load_playing_time (franchise_map must already exist on con)
    :param con: Database connection
    :return: q_epa aligned to seasons' index (NaN for non-skill players and small samples)
    """
    con.execute((ANALYSIS_DIR / 'sql' / '02a_skill_epa.sql').read_text(encoding='utf-8').split('SELECT\n      ab.season')[0]
                .replace('CREATE OR REPLACE TEMP TABLE skill_epa_seasons AS', 'CREATE OR REPLACE TEMP TABLE epa_parts AS')
                + 'SELECT ab.*, ss.spread FROM above_backup AS ab JOIN starter_spread AS ss ON ss.season = ab.season AND ss.grp = ab.grp')
    parts = con.sql("SELECT season, franchise, yamplayer_id, grp, plays, epa_above_backup, is_starter FROM epa_parts").df()
    parts['rate'] = parts['epa_above_backup'] / parts['plays']
    starters = parts[parts['is_starter']]
    norm = (starters.groupby(['season', 'grp'])['epa_above_backup'].sum() / starters.groupby(['season', 'grp'])['plays'].sum()).rename('norm')
    parts = parts.join(norm, on=['season', 'grp'])
    enough = parts['plays'] >= parts['grp'].map(MIN_EPA_PLAYS)
    parts['q_epa'] = np.where(enough, (parts['rate'] / parts['norm']).clip(lower=0, upper=QUALITY_CAP), np.nan)
    merged = seasons.reset_index().merge(parts[['season', 'franchise', 'yamplayer_id', 'q_epa']],
                                         on=['season', 'franchise', 'yamplayer_id'], how='left')
    return pd.Series(merged['q_epa'].to_numpy(), index=merged['index'])


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    with duckdb.connect(str(REPO_ROOT / 'gridiron_yampylytics.db'), read_only=True) as con:
        table = load_playing_time(ANALYSIS_DIR / 'output' / VERSION)
        table['q_madden'] = madden_quality(table, con)
        table[['q_av', 'av_stint']] = av_quality(table, con)
        table['q_epa'] = epa_quality(table, con)
        names = con.sql("SELECT yamplayer_id, any_value(display_name) AS player FROM nflverse.players GROUP BY 1").df()
    table = table.merge(names, on='yamplayer_id', how='left')
    q_half = table[['q_madden', 'q_av']].mean(axis=1)
    # The standard (12/11): Madden + a second opinion. AV on the drafting team (AV after it is unreliable
    # until we have season-level AV), else EPA for skill players, else Madden alone.
    drafted_team = table['q_av'].notna() & (table['av_stint'] == 'drafted')
    second = table['q_av'].where(drafted_team).fillna(table['q_epa'])
    table['second_source'] = np.select([drafted_team, table['q_epa'].notna()], ['av', 'epa'], 'none')
    table['quality'] = np.where(second.notna(), (table['q_madden'].fillna(second) + second) / 2, table['q_madden'])
    table['standard'] = table['weight'] * table['pt'] * table['quality'].fillna(0)
    table['pt_only'] = table['weight'] * table['pt']
    table['pt_x_madden'] = table['weight'] * table['pt'] * table['q_madden']
    table['pt_x_av'] = table['weight'] * table['pt'] * table['q_av'].fillna(table['q_madden'])
    table['pt_x_half'] = table['weight'] * table['pt'] * q_half
    table['half_madden'] = table['weight'] * (table['pt'] + table['q_madden']) / 2
    versions = ['pt_only', 'pt_x_madden', 'pt_x_av', 'pt_x_half', 'standard']
    print("League totals (each version's sum over every player-season):",
          {v: round(table[v].sum()) for v in versions})
    sample = table[table['player'].isin(SAMPLE)].sort_values(['player', 'season'])
    stints = sample.groupby(['player', 'franchise'], sort=False).agg(
        seasons=('season', lambda s: f"{s.min()}-{s.max()}"), grp=('grp', 'first'), pt=('pt', 'sum'),
        q_madden=('q_madden', 'mean'), q_av=('q_av', 'mean'), q_epa=('q_epa', 'mean'), second=('second_source', 'first'), **{v: (v, 'sum') for v in versions})
    print(stints.round(2).to_string())
    table.to_csv(ANALYSIS_DIR / 'output' / VERSION / 'sketch_value.csv', index=False)
