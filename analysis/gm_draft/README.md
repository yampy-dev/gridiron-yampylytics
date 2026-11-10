# GM Draft Analysis

How well did each GM turn draft capital into players who stick? Version 1 asks the simplest
question: **did your picks stay on your roster longer than picks from the same draft slots
usually do?**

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
| `run_config.json` | The exact settings that produced the files above |

Results are committed, so `git diff` shows how a settings or override change moved things.

## How it works

The SQL in `sql/` runs in order. Each file can also be run by hand in Harlequin after setting the
same variables (`SET VARIABLE pick_window = 6;` etc.).

1. **`00_franchise_map`**: one franchise code for every team abbreviation (OAK → LV, STL/SL → LA, GNB → GB, ARZ → ARI, ...).
2. **`01_picks`**: every pick since 2000, credited via `reference.draft_gms` (both `gm_title` and `final_say`).
3. **`02_roster_seasons`**: seasons each pick spent with the franchise that drafted him.
4. **`03_pick_outcomes`**: actual vs expected seasons per pick, plus draft capital under each value chart.
5. **`04_gm_scores`**: rolled up per executive.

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

### Scores (`gm_scores.csv`)

| Column | Meaning |
|---|---|
| `credit_type` | `gm_title` or `final_say` (see `reference.draft_gms`) |
| `chart` | Draft value chart used for `capital` (fitzgerald_spielberger is the default) |
| `seasons_over_expected` | Total seasons beyond what those slots usually give. The headline number. |
| `soe_per_pick` | Same, per pick. Better for comparing short and long tenures. |
| `soe_ci90_low/high` | Rough 90% range on the total, treating picks as independent |
| `seasons_per_1000_capital` | Raw "capital in, seasons out" with no slot adjustment |

## Data notes

- **IR is undercounted before 2016.** Weekly rosters show about 51 players per team-week before
  2016 and about 59 after, with the gap mostly in reserve lists. Comparing within draft class
  keeps this from favoring recent GMs, but older GMs' raw season counts run lower.
- **2016 week 1 includes offseason roster leftovers**: about 20 extra players per team who never appear
  again. The 2-week minimum filters them out.
- **Practice squad barely appears before 2017** (about 100–300 rows a year, versus 5,000+ after), so
  counting it would favor recent drafts. Use `--include-practice-squad` only for 2017+ comparisons.
- Weekly rosters start in 2002. The 2000–2001 seasons use season-level rosters.

## Not yet included

- Trades: a pick traded away (or acquired) is credited to whoever made the selection.
- Starter or depth-chart weighting, snap share, EPA, and "played well somewhere else."
