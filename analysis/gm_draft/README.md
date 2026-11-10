# GM Draft Analysis

**What did each GM do with their draft capital?** Did their picks give the team more than picks
from the same draft slots usually do, and did their trades bring back more than they cost?

"Give the team" is the **measure**, and it's swappable:

| Measure | One season is worth | Question it answers |
|---|---|---|
| `starter` (default) | The share of the season he was a starter (0–1), from depth charts | Did you draft guys who start? |
| `roster` (v1) | 1 if he was on the roster (incl. IR) for 2+ weeks | Did you draft guys who stick? |

## Run it

```bash
uv run python analysis/gm_draft/run.py                      # starter seasons → output/starter/
uv run python analysis/gm_draft/run.py --measure roster     # roster seasons  → output/roster/
uv run python analysis/gm_draft/run.py --label ps --measure roster --include-practice-squad
uv run python analysis/gm_draft/run.py --help               # all settings
```

Each run writes to `output/<label>/` (the label defaults to the measure name):

| File | What's in it |
|---|---|
| `gm_scores.csv` | One row per credit type × value chart × executive |
| `pick_outcomes.csv` | Every pick: who got credit, value with team, expected value |
| `trade_ledger.csv` | Every asset in every trade, valued in the measure, from each team's side |
| `run_config.json` | The exact settings that produced the files above |

Results are committed, so `git diff` shows how a settings or override change moved things.
(Column names say "seasons" for both measures. Under `starter` they mean starter seasons.)

## How it works

The SQL in `sql/` runs in order. Each file can also be run by hand in Harlequin after setting the
same variables (`SET VARIABLE measure = 'starter';` etc.).

1. **`00_franchise_map`**: one franchise code for every team abbreviation (OAK → LV, STL/SL → LA, GNB → GB, ARZ → ARI, ...).
2. **`01_picks`**: every pick since 2000, credited via `reference.draft_gms` (both `gm_title` and `final_say`).
3. **`02_roster_seasons`**: what each player gave each franchise per season, under the chosen measure.
4. **`03_trade_prep`**: trade rows (2002+), plus value a drafted player gave the team he was traded to.
5. **`04_pick_outcomes`**: actual vs expected value per pick, plus draft capital under each value chart.
6. **`05_trade_ledger`**: every traded asset valued in the measure, from both sides.
7. **`06_gm_scores`**: draft and trade results rolled up per executive.

### Starter seasons (`starter`)

A player's value each season is the share of the season he was **first on the depth chart**
for the team: weeks listed as a starter divided by the team's weeks.

- **Counts:** offense, defense, kicker, punter, long snapper. **Doesn't:** returners and holders.
  Otherwise every rookie WR who returns punts would count as a starter.
- **2001–2024:** weekly game-day depth charts, regular season (`depth_team = 1`).
- **2025+:** dated depth chart snapshots from September through the first week of January. Ranks
  in this format are per position (WR1, WR2, WR3, each in its own slot), so the starter is the
  top-ranked player in each slot.
- There are no depth charts for 2000, so the 2000 class's rookie season counts as 0 for everyone.
  Comparing within the class keeps that fair.

### Roster seasons (`roster`)

Any season where the player held a counted status for **at least 2 weeks**:
`ACT` (active), `RES` (IR and other reserve lists), `INA` (game-day inactive), `PUP`.
There's no snap requirement, so a QB who sits a year (Jordan Love) still counts. Practice squad
(`DEV`) is off by default (see data notes). Leaving and later returning still counts.

### Expected value

Each pick is compared to picks within **±6 slots in the same draft class**, over the same
number of seasons. Because the comparison is within a class, every class averages ~0
over expected. That cancels out data changes between eras and the fact that
recent picks have had fewer seasons to produce.

### Trades

Everything is valued in the same measure, so trades and picks add up:

- **Picks**, on both sides, are worth their slot's expected value. Whoever *uses* the pick is then
  graded on it like any other pick (actual minus expected).
- **Players**, on both sides, are worth what they actually give the new team (until that team
  trades them again). The giving team loses exactly what the receiving team gains.
- **Drafted players who get traded** keep counting for the pick that drafted them, including what
  they give the new team. The drafting GM isn't blamed when a successor trades a good player.
  The GM who made the trade is charged that value in the ledger. If the same GM drafted and
  traded the player, the post-trade value cancels out.
- Trades are credited to whoever ran that calendar year's draft (`reference.draft_gms`).

Both picks and players are zero-sum across the league, and every draft class averages 0.

### Scores (`gm_scores.csv`)

| Column | Meaning |
|---|---|
| `credit_type` | `gm_title` or `final_say` (see `reference.draft_gms`) |
| `chart` | Draft value chart used for `capital` (fitzgerald_spielberger is the default) |
| `draft_soe` | Picks used: value beyond what those slots usually give |
| `trade_net` | Value received minus value given up across all trades |
| `total_soe` | `draft_soe + trade_net`. The headline number. |
| `total_per_draft` | Same, per draft run. Better for comparing short and long tenures. |
| `total_ci90_low/high` | Rough 90% range on the total (from pick variance only; trade values taken as-is) |
| `seasons_per_1000_capital` | Raw "capital in, value out" for picks used, with no slot adjustment |

## Data notes

- **IR is undercounted before 2016** (roster measure). Weekly rosters show about 51 players per
  team-week before 2016 and about 59 after, with the gap mostly in reserve lists. Comparing within draft
  class keeps this from favoring recent GMs, but older GMs' raw season counts run lower.
- **2016 week 1 includes offseason roster leftovers**: about 20 extra players per team who never appear
  again. The 2-week minimum filters them out.
- **Practice squad barely appears before 2017** (about 100–300 rows a year, versus 5,000+ after), so
  counting it would favor recent drafts. Use `--include-practice-squad` only for 2017+ comparisons.
- Weekly rosters start in 2002. The 2000–2001 seasons use season-level rosters.
- **Trade data starts in 2002**, so 2000–2001 drafts are graded on picks only.
- **Roster seasons barely separate high picks from mid picks.** Nearly every early pick sticks
  through his rookie deal (in 2023, #1, #9 and #61 are all worth about 3.6–3.8 roster seasons so
  far), so trading down almost always wins under `roster`. Starter seasons separate slots much
  better (2015 class: about 4.1 starter seasons for round 1 vs about 0.3 for round 7), though
  they still can't tell a good starter from a great one.
- **Future picks (drafts after the latest season) are worth 0 for now**, which flatters recent trades
  that sent future picks away. `future_picks_moved` flags GMs affected.
- About 55 traded players still have no yamplayer_id (no PFR ID and no unique roster match), so
  their value after the trade counts as 0. Nearly all never appeared on a regular-season roster.

## Not yet included

- Depth-chart weighting (credit for 2nd string), snap share, EPA, and "played well somewhere else."
- Free agency, which sits outside draft capital by design.
