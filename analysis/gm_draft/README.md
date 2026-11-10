# GM Draft Analysis

How well did each GM turn draft capital into players who stick? Version 1 asks the simplest
question: **what did you do with your draft capital?** Did your picks stay on your roster longer
than picks from the same draft slots usually do, and did your trades bring back more seasons
than they cost?

## Run it

```bash
uv run python analysis/gm_draft/run.py                      # baseline settings → output/baseline/
uv run python analysis/gm_draft/run.py --label ps --include-practice-squad
uv run python analysis/gm_draft/run.py --help               # all settings
```

Each run writes to `output/<label>/`:

| File | What's in it |
|---|---|
| `gm_scores.csv` | One row per credit type × value chart × executive |
| `pick_outcomes.csv` | Every pick: who got credit, seasons with team, expected seasons |
| `trade_ledger.csv` | Every asset in every trade, valued in seasons, from each team's side |
| `run_config.json` | The exact settings that produced the files above |

Results are committed, so `git diff` shows how a settings or override change moved things.

## How it works

The SQL in `sql/` runs in order. Each file can also be run by hand in Harlequin after setting the
same variables (`SET VARIABLE pick_window = 6;` etc.).

1. **`00_franchise_map`**: one franchise code for every team abbreviation (OAK → LV, STL/SL → LA, GNB → GB, ARZ → ARI, ...).
2. **`01_picks`**: every pick since 2000, credited via `reference.draft_gms` (both `gm_title` and `final_say`).
3. **`02_roster_seasons`**: seasons each pick spent with the franchise that drafted him.
4. **`03_trade_prep`**: trade rows (2002+), plus seasons a drafted player spent with the team he was traded to.
5. **`04_pick_outcomes`**: actual vs expected seasons per pick, plus draft capital under each value chart.
6. **`05_trade_ledger`**: every traded asset valued in seasons, from both sides.
7. **`06_gm_scores`**: draft and trade results rolled up per executive.

### What counts as a season with the team

Any season where the player held a counted status for **at least 2 weeks**:
`ACT` (active), `RES` (IR and other reserve lists), `INA` (game-day inactive), `PUP`.
There's no snap requirement, so a QB who sits a year (Jordan Love) still counts. Practice squad
(`DEV`) is off by default (see data notes). Leaving and later returning still counts.

### Expected seasons

Each pick is compared to picks within **±6 slots in the same draft class**, over the same
number of seasons. Because the comparison is within a class, every class averages ~0
seasons over expected. That cancels out roster-data changes between eras and the fact that
recent picks have had fewer seasons to stick.

### Trades

Everything is valued in the same currency, **seasons with the team**, so trades and picks add up:

- **Picks**, on both sides, are worth their slot's expected seasons. Whoever *uses* the pick is then
  graded on it like any other pick (actual minus expected).
- **Players**, on both sides, are worth the seasons they actually spend with the new team (until
  that team trades them again). The giving team loses exactly what the receiving team gains.
- **Drafted players who get traded** keep counting for the pick that drafted them, including their
  seasons with the new team. The drafting GM isn't blamed when a successor trades a good player.
  The GM who made the trade is charged those seasons in the ledger. If the same GM drafted and
  traded the player, the post-trade seasons cancel out.
- Trades are credited to whoever ran that calendar year's draft (`reference.draft_gms`).

Both picks and players are zero-sum across the league, and every draft class averages 0.

### Scores (`gm_scores.csv`)

| Column | Meaning |
|---|---|
| `credit_type` | `gm_title` or `final_say` (see `reference.draft_gms`) |
| `chart` | Draft value chart used for `capital` (fitzgerald_spielberger is the default) |
| `draft_soe` | Picks used: seasons beyond what those slots usually give |
| `trade_net` | Seasons received minus seasons given up across all trades |
| `total_soe` | `draft_soe + trade_net`. The headline number. |
| `total_per_draft` | Same, per draft run. Better for comparing short and long tenures. |
| `total_ci90_low/high` | Rough 90% range on the total (from pick variance only; trade values taken as-is) |
| `seasons_per_1000_capital` | Raw "capital in, seasons out" for picks used, with no slot adjustment |

## Data notes

- **IR is undercounted before 2016.** Weekly rosters show about 51 players per team-week before
  2016 and about 59 after, with the gap mostly in reserve lists. Comparing within draft class
  keeps this from favoring recent GMs, but older GMs' raw season counts run lower.
- **2016 week 1 includes offseason roster leftovers**: about 20 extra players per team who never appear
  again. The 2-week minimum filters them out.
- **Practice squad barely appears before 2017** (about 100–300 rows a year, versus 5,000+ after), so
  counting it would favor recent drafts. Use `--include-practice-squad` only for 2017+ comparisons.
- Weekly rosters start in 2002. The 2000–2001 seasons use season-level rosters.

- **Trade data starts in 2002**, so 2000–2001 drafts are graded on picks only.
- **Seasons on the roster barely separate high picks from mid picks.** Nearly every early pick
  sticks through his rookie deal (in 2023, #1, #9 and #61 are all worth about 3.6–3.8 seasons so far), so in
  this currency trading down almost always wins. That's honest to v1's question, and the
  starter- or snap-weighted versions will value top picks properly.
- **Future picks (drafts after the latest season) are worth 0 for now**, which flatters recent trades
  that sent future picks away. `future_picks_moved` flags GMs affected.
- 72 traded players (about 6%) have no yamplayer_id, so their seasons after the trade count as 0.

## Not yet included

- Starter or depth-chart weighting, snap share, EPA, and "played well somewhere else."
- Free agency, which sits outside draft capital by design.
