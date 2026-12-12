"""Prototype: what does a team give up when it trades a player away? (PLAN.md, the trade charge)

Usage (from the repo root, after a run with --export-seasons):
    uv run python analysis/gm_draft/trade_charge.py --version plays_market_tenure_split

The receiving team gets what the player actually did for it. What the trading team gave up is a
guess about a future that never happened, so three charges are computed side by side:
    actual      what he went on to do for his new team (today's ledger)
    projected   what he'd likely have kept doing for you: his last three seasons with you (most
                recent weighted heaviest), pulled toward his position's average, then aged forward
                with the typical change for his position and age
    blend       half of each: when a player's value changes after a trade we can't tell whether he
                changed (Watson) or his situation did (Garoppolo, Wilson in Denver)
Each projection runs over a span: the seasons he then spent with the new team (span_actual), or how
long a player at his position, with that many years on his team, usually stayed then (span_tenure).

How hard to pull toward the average is chosen by how well the projection predicts what players who
were NOT traded did the next season with the same team (printed as a check).
"""
import argparse
import sys
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd

ANALYSIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANALYSIS_DIR.parents[1]
WEIGHTS = (5, 4, 3)  # Most recent season first
REGRESS_CHOICES = (0.0, 2.0, 4.0, 6.0, 9.0)  # Phantom weight of position-average seasons
MAX_SPAN = 6
TENURE_BUCKETS = (1, 2, 3, 4, 5, 6)  # Years with the team so far; 6 means 6+
TEST_CASES = ['Deshaun Watson', 'Matthew Stafford', 'Jared Goff', 'Jimmy Garoppolo', 'Khalil Mack', 'DeAndre Hopkins',
              'Russell Wilson', 'Carson Palmer', 'Brett Favre', 'Alex Smith', 'Matt Cassel', 'Matt Schaub', 'Jay Cutler',
              'Kevin Kolb', 'Sam Bradford', 'Jacoby Brissett', 'Richard Seymour']


def parse_args() -> argparse.Namespace:
    """Parse command-line settings.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="Prototype trade charge: actual, projected, blend")
    parser.add_argument('--version', default='plays_market_tenure_split', help="Run folder exported with --export-seasons")
    parser.add_argument('--db', default=str(REPO_ROOT / 'gridiron_yampylytics.db'), help="DuckDB database path")
    return parser.parse_args()


def load_seasons(folder: Path, db: str) -> pd.DataFrame:
    """Player-season values (2000+), one row per player, season and team, with his age that season.

    :param folder: Run output folder holding player_seasons.csv
    :param db: DuckDB path (for birth dates)
    :return: season, franchise, yamplayer_id, grp, value, age
    """
    seasons = pd.read_csv(folder / 'player_seasons.csv')
    seasons = seasons[seasons['season'] >= 2000].groupby(['season', 'franchise', 'yamplayer_id'], as_index=False).agg(
        grp=('grp', 'first'), value=('value', 'max'))
    seasons['grp'] = seasons['grp'].fillna('OTHER')  # ~0.2% have no listed position
    with duckdb.connect(db, read_only=True) as con:
        births = con.sql("SELECT yamplayer_id, birth_date FROM nflverse.players WHERE birth_date IS NOT NULL").df()
    births = births.drop_duplicates('yamplayer_id').set_index('yamplayer_id')['birth_date']
    born = pd.to_datetime(seasons['yamplayer_id'].map(births), errors='coerce')
    seasons['age'] = (pd.to_datetime(seasons['season'].astype(str) + '-09-01') - born).dt.days // 365
    return seasons


def aging_curve(seasons: pd.DataFrame) -> pd.Series:
    """Typical change in a player's value from one season to the next, by position and age.

    Among players who are in the league both seasons (any team), smoothed over neighboring ages.

    :param seasons: Output of load_seasons
    :return: Mean change, indexed by (grp, age)
    """
    yearly = seasons.groupby(['yamplayer_id', 'season'], as_index=False).agg(value=('value', 'sum'), grp=('grp', 'first'),
                                                                             age=('age', 'first'))
    following = yearly.assign(season=yearly['season'] - 1)[['yamplayer_id', 'season', 'value']]
    pairs = yearly.merge(following, on=['yamplayer_id', 'season'], suffixes=('', '_next')).dropna(subset=['age'])
    pairs['change'] = pairs['value_next'] - pairs['value']
    means = pairs.groupby(['grp', 'age'])['change'].agg(['sum', 'count'])
    smoothed = {}
    for (grp, age) in means.index:
        near = means.loc[[(grp, a) for a in (age - 1, age, age + 1) if (grp, a) in means.index]]
        smoothed[(grp, age)] = near['sum'].sum() / near['count'].sum() if near['count'].sum() >= 30 else 0.0
    return pd.Series(smoothed).rename_axis(['grp', 'age'])


def position_level(seasons: pd.DataFrame) -> pd.Series:
    """Average season value at each position: what a projection is pulled toward.

    :param seasons: Output of load_seasons
    :return: Mean value per grp
    """
    return seasons.groupby('grp')['value'].mean()


def project(history: list[float], grp: str, age: float | None, span: int, curve: pd.Series, level: pd.Series,
            regress: float) -> float:
    """Projected total value over the next `span` seasons from his recent seasons.

    :param history: His recent season values, most recent first (up to three used)
    :param grp: Position group
    :param age: His age in the last season of history (None if unknown: no aging)
    :param span: Seasons to project
    :param curve: Output of aging_curve
    :param level: Output of position_level
    :param regress: Phantom weight of position-average seasons
    :return: Sum of projected season values (each floored at 0)
    """
    used = history[:len(WEIGHTS)]
    weights = WEIGHTS[:len(used)]
    base = (sum(w * v for w, v in zip(weights, used)) + regress * level.get(grp, 0.0)) / (sum(weights) + regress)
    total, current = 0.0, base
    for step in range(span):
        if age is not None and not np.isnan(age):
            current += curve.get((grp, int(age) + step), 0.0)
        total += max(current, 0.0)
    return total


def choose_regress(seasons: pd.DataFrame, curve: pd.Series, level: pd.Series) -> float:
    """Pick the pull toward average that best predicts next season for players who stayed put.

    :param seasons: Output of load_seasons
    :param curve: Output of aging_curve
    :param level: Output of position_level
    :return: The best regress weight (prints the comparison)
    """
    stays = seasons.sort_values('season')
    rows = []
    for (_, _), stint in stays.groupby(['yamplayer_id', 'franchise']):
        values, years, ages, grp = stint['value'].tolist(), stint['season'].tolist(), stint['age'].tolist(), stint['grp'].iloc[0]
        for i in range(1, len(values)):
            if years[i] - years[i - 1] == 1 and years[i] % 3 == 0:  # Every third season keeps this quick
                rows.append((values[i - 1::-1], grp, ages[i - 1], values[i]))
    actual = np.array([row[3] for row in rows])
    print(f"Projection check: {len(rows):,} player-seasons that stayed with the same team")
    naive = np.array([row[0][0] for row in rows])
    print(f"  last season only:  corr {np.corrcoef(naive, actual)[0, 1]:.3f}, mean miss {np.abs(naive - actual).mean():.3f}")
    best, best_miss = 0.0, np.inf
    for regress in REGRESS_CHOICES:
        guess = np.array([project(row[0], row[1], row[2], 1, curve, level, regress) for row in rows])
        miss = np.abs(guess - actual).mean()
        print(f"  regress {regress:3.0f}:        corr {np.corrcoef(guess, actual)[0, 1]:.3f}, mean miss {miss:.3f}")
        best, best_miss = (regress, miss) if miss < best_miss else (best, best_miss)
    return best


def tenure_lookup(seasons: pd.DataFrame, last_season: int) -> pd.DataFrame:
    """How many more seasons players stayed with their team, by position and years there so far.

    Stints still running (ending in the last season) are left out, and so are seasons too recent to
    have a full MAX_SPAN of future seen.

    :param seasons: Output of load_seasons
    :param last_season: Latest season in the data
    :return: season, grp, years (bucketed), remaining (capped at MAX_SPAN)
    """
    ordered = seasons.sort_values(['yamplayer_id', 'franchise', 'season'])
    new_stint = (ordered['yamplayer_id'] != ordered['yamplayer_id'].shift()) | (ordered['franchise'] != ordered['franchise'].shift()) \
        | (ordered['season'] - ordered['season'].shift() != 1)
    ordered['stint'] = new_stint.cumsum()
    ordered['years'] = ordered.groupby('stint').cumcount() + 1
    ordered['remaining'] = ordered.groupby('stint')['season'].transform('max') - ordered['season']
    usable = ordered[ordered['season'] <= last_season - MAX_SPAN]
    return usable.assign(years=usable['years'].clip(upper=TENURE_BUCKETS[-1]), remaining=usable['remaining'].clip(upper=MAX_SPAN))[
        ['season', 'grp', 'years', 'remaining']]


def expected_tenure(lookup: pd.DataFrame, grp: str, years: int, season: int) -> float:
    """Average remaining seasons for players like him around that time (±4 seasons, or the latest usable).

    :param lookup: Output of tenure_lookup
    :param grp: Position group
    :param years: Seasons with the trading team before the trade
    :param season: Trade season
    :return: Expected remaining seasons with the trading team
    """
    center = min(season, lookup['season'].max() - 4)
    near = lookup[(lookup['grp'] == grp) & (lookup['years'] == min(max(years, 1), TENURE_BUCKETS[-1]))
                  & (lookup['season'].between(center - 4, center + 4))]
    return float(near['remaining'].mean()) + 1 if len(near) else 1.0  # +1: the trade season itself


def charges(trades: pd.DataFrame, seasons: pd.DataFrame, curve: pd.Series, level: pd.Series, regress: float,
            lookup: pd.DataFrame, last_season: int) -> pd.DataFrame:
    """Every traded player: what he did for the new team, and what the trading team gave up.

    :param trades: traded_players.csv
    :param seasons: Output of load_seasons
    :param curve: Output of aging_curve
    :param level: Output of position_level
    :param regress: Pull toward the position average
    :param lookup: Output of tenure_lookup
    :param last_season: Latest season in the data
    :return: One row per traded player per trade
    """
    by_player = {pid: group.sort_values('season') for pid, group in seasons.groupby('yamplayer_id')}
    rows = []
    for trade in trades.dropna(subset=['yamplayer_id']).itertuples():
        player = by_player.get(trade.yamplayer_id)
        if player is None:
            continue
        later = trades[(trades['yamplayer_id'] == trade.yamplayer_id) & (trades['gave'] == trade.received)
                       & (trades['trade_date'] > trade.trade_date)]
        end = int((later['trade_season'] - 1 + later['in_season']).min()) if len(later) else last_season
        with_new = player[(player['franchise'] == trade.received) & player['season'].between(trade.trade_season, end)]
        before = player[(player['franchise'] == trade.gave) & (player['season'] < trade.trade_season)]
        before = before if len(before) else player[player['season'] < trade.trade_season]
        history = before.sort_values('season', ascending=False)['value'].tolist()
        grp = player['grp'].mode().iloc[0]
        age = before['age'].iloc[-1] if len(before) else None
        span_actual = max(len(with_new), 1)
        years_there = len(player[(player['franchise'] == trade.gave) & (player['season'] < trade.trade_season)])
        span_tenure = int(round(min(expected_tenure(lookup, grp, years_there, trade.trade_season), last_season - trade.trade_season + 1)))
        actual = with_new['value'].sum()
        projected = project(history, grp, age, span_actual, curve, level, regress) if history else 0.0
        projected_tenure = project(history, grp, age, max(span_tenure, 1), curve, level, regress) if history else 0.0
        rows.append({
            'trade_id': trade.trade_id, 'trade_date': trade.trade_date, 'player': trade.pfr_name, 'gave': trade.gave,
            'received': trade.received, 'grp': grp, 'age': age, 'years_there': years_there,
            'recent': round(history[0], 2) if history else None, 'span_actual': span_actual, 'span_tenure': span_tenure,
            'actual': actual, 'projected': projected, 'projected_tenure': projected_tenure,
            'blend': (actual + projected) / 2, 'blend_tenure': (actual + projected_tenure) / 2,
        })
    return pd.DataFrame(rows)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    settings = parse_args()
    folder = ANALYSIS_DIR / 'output' / settings.version
    seasons = load_seasons(folder, settings.db)
    last_season = int(seasons['season'].max())
    curve, level = aging_curve(seasons), position_level(seasons)
    print("Aging curve, QB and WR (change per season by age):")
    for grp in ('QB', 'WR'):
        print(f"  {grp}: " + ', '.join(f"{age}: {curve.get((grp, age), 0):+.2f}" for age in range(23, 38, 2)))
    regress = choose_regress(seasons, curve, level)
    print(f"Chosen pull toward average: {regress:.0f}")
    lookup = tenure_lookup(seasons, last_season)
    table = charges(pd.read_csv(folder / 'traded_players.csv'), seasons, curve, level, regress, lookup, last_season)
    table.round(2).to_csv(folder / 'trade_charges.csv', index=False)
    cases = table[table['player'].isin(TEST_CASES)].sort_values('trade_date')
    columns = ['trade_date', 'player', 'gave', 'received', 'age', 'years_there', 'recent', 'span_actual', 'span_tenure',
               'actual', 'projected', 'blend', 'projected_tenure', 'blend_tenure']
    print(cases[columns].round(1).to_string(index=False))
    print(f"\nAll {len(table):,} traded players: actual {table['actual'].sum():.0f}, projected {table['projected'].sum():.0f}, "
          f"projected over typical tenure {table['projected_tenure'].sum():.0f}")
