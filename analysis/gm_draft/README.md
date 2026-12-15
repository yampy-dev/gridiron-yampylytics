# GM Draft Analysis

**What did each GM do with their draft capital?** Did their picks give the team more than picks
from the same draft slots usually do, and did their trades bring back more than they cost?

"Give the team" is the **measure**, and it's swappable:

| Measure | One season is worth | Question it answers |
|---|---|---|
| `plays` (default) | Snaps vs a typical starter at his position (2013+); `depth` before that | Did you add players who play football? |
| `depth` | Depth-chart level × how much that level plays at his position (2001+) | Same, from depth charts across the whole range |
| `starter` | The share of the season he was a starter (0–1) | Did you draft guys who start? |
| `roster` (v1) | 1 if he was on the roster (incl. IR) for 2+ weeks | Did you draft guys who stick? |
| `av` | PFR Approximate Value earned with the drafting team (career total) | Did your picks produce, OL included? |
| `av_career` | Weighted career AV with any team | Did your picks produce anywhere? |
| `skill_epa` | EPA above a backup, scaled by position (QB/RB/WR/TE picks only) | Were your skill picks good, or just on the field? |
| `madden` | EA Madden launch rating above replacement at his position (2000–2026, gaps filled and flagged) | Were your picks good players, at every position? |

`plays` and `depth` are in units of **a typical starter at his position = 1.0** per season. Backups
and special-teams players earn partial credit, and heavy-usage players (a bell-cow RB, an
every-down DL) can go above 1.

## At a glance

- **Who gets credit:** `data/reference/draft_gms.csv` names two people per team-draft (2000–2026):
  `gm_title` (who held the title) and `final_say` (who actually ran the draft, e.g. Belichick,
  Al Davis). Hand corrections, each tagged sourced / memory / judgment, are in
  `draft_gm_overrides.csv`.
- **How a pick is graded:** its value with the team (and any team it traded him to) minus what
  picks within ±6 slots **in the same class** usually gave over the same seasons. Every class
  averages ~0, so data eras and recency cancel out.
- **Trades:** one currency. Picks are worth their slot's expected value, players what they gave the
  new team. Every trade sums to zero. Trade data starts in 2002.
- **GM score:** draft over expected + trade net, per draft run, with a 90% range from how much
  comparable picks vary.
- **Positional value** (`--position-value market`): seasons weighted by the position's veteran
  salary market (QB 3.17 … LS 0.14), and each pick judged against its own position so drafting a
  QB isn't rewarded by itself. Output: `plays_market`.
- **Composite** (`composite.py`): playing time, production (AV), efficiency (skill EPA, half weight)
  and trades, each standardized, blended raw and shrunk, with ranges and a lens-agreement spread.
  Main version: `output/composite_plays_market/`.
- **Biggest caveats:** playing time isn't quality (Stafford-for-Goff scores as a loss); AV is mostly
  playing time too; efficiency sees only skill picks; obvious picks (Luck at #1) count as skill.

## Run it

```bash
uv run python analysis/gm_draft/run.py                      # plays → output/plays/
uv run python analysis/gm_draft/run.py --measure depth      # depth → output/depth/
uv run python analysis/gm_draft/run.py --measure starter    # starter seasons → output/starter/
uv run python analysis/gm_draft/run.py --measure roster     # roster seasons  → output/roster/
uv run python analysis/gm_draft/run.py --measure av         # AV with drafting team → output/av/
uv run python analysis/gm_draft/run.py --measure av_career  # career AV anywhere    → output/av_career/
uv run python analysis/gm_draft/run.py --measure skill_epa  # skill-position EPA    → output/skill_epa/
uv run python analysis/gm_draft/run.py --measure value --position-value market --credit tenure --window split --front-seven split
    # the one season value (playing time x quality, see PLAN.md D11) → output/value_market_tenure_split_edge/
    # add --trade-charge blend: trading teams charged half actual, half projected → ..._edge_blend/
uv run python analysis/gm_draft/run.py --no-position-normalize   # plays vs any starter → output/plays_raw/
uv run python analysis/gm_draft/run.py --position-value market        # salary-weighted → output/plays_market/
uv run python analysis/gm_draft/run.py --position-value market_sqrt   # softer weights → output/plays_market_sqrt/
uv run python analysis/gm_draft/run.py --help               # all settings
```

Each run writes to `output/<label>/` (the label defaults to the measure name):

| File | What's in it |
|---|---|
| `gm_scores.csv` | One row per credit type × value chart × executive |
| `pick_outcomes.csv` | Every pick: who got credit, value with team, expected value |
| `trade_ledger.csv` | Every asset in every trade, valued in the measure, from each team's side |
| `depth_weights.csv` | `depth`/`plays` only: the weight learned for each position × depth level |
| `position_weights.csv` | `--position-value` runs only: each position's salary-market weight |
| `run_config.json` | The exact settings that produced the files above |

Results are committed, so `git diff` shows how a settings or override change moved things.
(Column names say "seasons" for both measures. Under `starter` they mean starter seasons.)

## How it works

The SQL in `sql/` runs in order. Each file can also be run by hand in Harlequin after setting the
same variables (`SET VARIABLE measure = 'starter';` etc.).

1. **`00_franchise_map`**: one franchise code for every team abbreviation (OAK → LV, STL/SL → LA, GNB → GB, ARZ → ARI, ...).
2. **`01_picks`**: every pick since 2000, credited via `reference.draft_gms` (both `gm_title` and `final_say`).
3. **`02_roster_seasons`**: roster seasons and starter seasons per player, franchise and season.
   **`02a_playing_time`**: depth-weighted and snap-based seasons, plus the learned depth weights.
   **`02a_skill_epa`**: skill-position EPA above a backup, scaled by position.
   **`02a_value_quality`**: the one season value: playing time x quality (Madden + AV on the drafting team, else EPA for QBs).
   **`02b_season_value`**: picks the chosen measure and lines it up with each pick.
4. **`03_trade_prep`**: trade rows (2002+), plus value a drafted player gave the team he was traded to.
5. **`04_pick_outcomes`**: actual vs expected value per pick, plus draft capital under each value chart.
   **`03b_trade_charge`**: traded players' stints, and what the trading team gave up (`--trade-charge blend`: half actual, half projected; `--charge-span control`: over his years of control, from contracts). `--traded-picks credit`: a traded-away pick is graded over its whole span, credited with the charge.
6. **`05_trade_ledger`**: every traded asset valued in the measure, from both sides.
. **`07_season_ledger`**: every player-season with its value, ingredients, how he arrived (draft / trade / other) and who gets the credit.
. **`08_pick_grades`**: traded-away picks all told: seasons before the trade plus a projection-weighted share of what the trade brought back, against the slot's full expectation (`pick_grades.csv`).

### Playing time (`plays` and `depth`)

Every play counts the same: offense, defense or special teams.

- **Typical starter:** the top players at each position per team-game by snaps (1 QB, 1 RB, 3 WR,
  1 TE, 5 OL, 4 DL, 3 LB, 3 CB, 2 S, 1 K, 1 P, 1 LS), averaged per season. Normalizing by
  position and season keeps RBs from being penalized for playing fewer snaps than tackles, and
  adjusts for league trends. `--no-position-normalize` compares everyone to the average starter
  at any position instead.
- **`plays` (2013+):** each game's snaps divided by the typical starter's at his position, capped
  at 1.5 per game (`--plays-cap`) so one fluky game can't dominate, averaged over the team's games.
  Seasons before 2013 use `depth`.
- **`depth` (2001+):** each week's depth-chart level times that level's weight. Weights are learned
  every run from 2013–2024, where weekly depth charts and snap counts overlap: how much a 2nd- or
  3rd-stringer at each position plays relative to that position's starter (backup QB ≈ 0.13,
  backup OL ≈ 0.27, backup RB ≈ 0.73). Backups are capped at 1. Backup K/P/LS are too rare to measure and
  get the reserve weight. See `depth_weights.csv`.
- **Weeks on the roster without playing time** (IR, inactive, not on the depth chart) earn the
  **reserve weight**, about 0.34: what active players who aren't on the depth chart typically
  play. GMs still get some credit for injured players, since injuries are mostly out of their hands.
- Position labels from every source (150+ variants like `WILL`, `$LB`, `NICKE`, `LEO`) map to
  groups via `position_group()` in `00_franchise_map.sql`.

### Approximate Value (`av`, `av_career`)

[Pro Football Reference's AV](https://www.pro-football-reference.com/about/approximate_value.htm)
puts every position on one scale. Each season, a team's offense and defense earn points from how
well the unit performed, those points are split among players (linemen by games started; skill
players and defenders by production), and Pro Bowls / All-Pros add bonuses. Units are AV points,
not seasons.

Asterisks:
- **Team quality is baked in.** A better unit has more points to hand out.
- **Special teams barely count.** Matthew Slater's career AV is 0.
- **Career totals only, so no trades.** There's no per-season, per-team split, so a traded player's
  value with his new team is unknown. AV scores are draft-only (`trade_net` = 0).
- The current season's AV isn't published until it ends, so the newest class is all 0. Comparing within
  the class keeps that fair.

Comparing `av` with `av_career` shows "drafted guys who balled out elsewhere."

### Skill-position EPA (`skill_epa`)

Only QB, RB, WR and TE picks are scored, and they're only compared with other skill picks (±12
slots in the class, wider than the usual ±6 because only ~40% of picks are skill players).

Each season with the team:
- **EPA:** passing + rushing + receiving EPA (regular season, from `player_stats`, 1999+).
- **Above a backup:** EPA minus what a backup at his position would have produced on the same
  plays (attempts + sacks + carries + targets), using backups' EPA per play that season. Raw EPA
  doesn't work: league-wide RB EPA is negative, so every RB would look like a liability.
- **Scaled by position and season:** divided by the spread among starters at his position, so a
  QB's huge EPA swings don't drown out everyone else.

So **0 = didn't play** (or played like a backup), **positive = better than a backup on his volume,
negative = on the field but worse than a backup.** That's the "were they good, or just on the
field?" question for skill players.

Asterisks: **no OL or defense**; **teammates still matter** (a WR's EPA depends on his QB, and
a QB's on his line and receivers); RB rushing EPA is famously harsh; and **draft-only** (no
trades), since a pick's value depends on which position it's spent on. Samples are small: a GM
might have 10–20 skill picks.

### Draft-day trades

When the team that selected a player trades him before his rookie season (by Aug 31), the
receiving team effectively drafted him. Eli Manning (picked #1 by SD, traded to NYG on draft day)
is graded as the Giants' pick, Philip Rivers (#4) as the Chargers', and the trade is recorded as
the pick swap it was. Seven such trades since 2002; only Eli/Rivers involve players who mattered.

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

**One star can't inflate his neighbors** (`--comparable-cap`, default 0.95): a comparable pick
counts for at most the 95th percentile of picks from its round and class. Without it, Tom Brady
(#199 in 2000) raised what every pick near him was "expected" to do, and JaJuan Seider, a QB taken
six picks later, scored as one of the worst picks in the data (−10.7; now −2.5). The pick's own
value is never capped, so Brady keeps full credit. Each class is then rescaled so it still
averages 0, which spreads Brady's surplus across the whole class. `--comparable-cap 1` turns it off.

With salary weights (below), the expectation is also adjusted for the pick's position
(`--expected-by slot_position`, the default there; `slot` turns it off).

### Positional value (`--position-value`)

Every season is multiplied by what the league pays a starting-caliber player at that position, so
a season of starting QB is worth more than a season of starting long snapper. Works with any
per-season measure (`plays`, `depth`, `starter`, `roster`, `skill_epa`), not AV.

- **Price:** average cap % (APY ÷ cap) of the top 32 × starters veteran contracts at the position
  (32 QBs, 160 OL...), from OverTheCap, averaged over 2017–2025. Rookie deals are left out: they're
  set by draft slot, not the market. Edge and interior DL are both `DL`.
- **One fixed set of weights:** OTC's history is only complete from 2017 on (earlier years have
  mostly the biggest deals), so every season uses the 2017–25 weights.
- **Scale:** the average starter slot (25 per team, including K/P/LS) is 1.0. `market`: QB 3.17,
  DL 1.39, WR 1.11, TE 1.03, OL 1.02, RB 0.88, S 0.85, CB 0.83, LB 0.65, K 0.40, P 0.28, LS 0.14.
  `market_sqrt` is the square root (QB 1.84 ... LS 0.38), a softer version.
- **Judged against his own position:** weights alone reward *drafting a QB* more than drafting a
  good one. A pick is compared with neighbors who are mostly cheaper positions, and bad starting
  QBs still play a lot (teams can't swap them out like a guard), so the average QB pick came out
  +3.9 seasons over expected and Mark Sanchez looked like a hit. So the slot expectation is scaled
  by how that position usually does at that point in the draft: position factor = actual ÷
  expected for every *other* pick of that position and round band (1, 2, 3, 4–5, 6+), pooled over
  all classes, or the position's all-rounds factor if a band has under 30 picks. The weights then
  set the stakes (a QB miss costs 3× a linebacker miss) without rewarding the choice of position.
  Every position averages ≈ 0 over expected, and 38 of 60 first-round QBs (2000–20) are negative.
- **Trades** still value a pick by its slot alone (`seasons_expected_slot`), since what a pick is
  worth in a trade can't depend on who gets drafted with it.
- About 0.6% of value comes from players with no listed position; they keep a weight of 1.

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

## Composite (`composite.py`)

Blends the measures into one score, after they've been run:

```bash
uv run python analysis/gm_draft/composite.py
uv run python analysis/gm_draft/composite.py --weights playing_time=1,production=1,efficiency=0.5,trades=1
```

Writes `output/composite/composite.csv` (plus `composite_config.txt` with the settings used).
`--plays-version plays_market` (or `plays_market_sqrt`) uses a salary-weighted `plays` run for
`playing_time` and `trades`, writing to `output/composite_plays_market/`.

**Lenses**, one measure per question, scored per draft run:

| Lens | From | Default weight |
|---|---|---|
| `playing_time` | `plays`, draft picks only | 1 |
| `production` | `av` | 1 |
| `efficiency` | `skill_epa` (skill picks only, so half weight) | 0.5 |
| `trades` | `plays`, trade results | 1 |

`depth` (≈ `plays`), `av_career`, `roster` and `starter` stay available but aren't blended, to
avoid counting the same thing twice.

**How it's built:**
- **One scale:** each lens becomes standard deviations from the average GM (4+ drafts).
- **Ranges:** each lens's 90% range comes from its pick variance. Trades get one from how much a
  GM's individual trades vary (standard error = √trades × spread of per-trade results).
- **Raw and shrunk:** `*_raw` uses the standardized scores as they are. `*_shrunk` pulls each GM's
  lens score toward average by its own noise, with the same rule for every GM: less evidence, more
  pull. So 12 picks with two stars don't count like a 13-year track record. The weights between
  lenses don't change.
- **Draft vs overall:** `draft_*` blends the three draft lenses, and `overall_*` adds trades.
- **Agreement:** every lens's score, range and rank is included, plus `draft_rank_spread` (worst
  minus best rank across the three draft lenses). Trades are left out of the spread because they're
  a different skill (correlation with the draft lenses ≈ 0).
- **Cautious ranges:** blended ranges assume the lenses' errors move together (they share the
  same picks), which gives wider ranges than treating them as independent.

**Efficiency only sees skill picks.** `skill_epa` covers QB/RB/WR/TE picks only, so a GM whose
hits were skill players and whose misses were elsewhere looks better there than overall. Ryan
Grigson (IND 2012–16) is 4th on efficiency (Luck, Hilton) but 39th on playing time, and his
defensive misses (Bjoern Werner, D'Joun Smith, T.J. Green) don't count in efficiency at all. The
half weight limits this but doesn't remove it; check `draft_rank_spread` when a GM's efficiency
rank stands out.

**Obvious picks count as skill.** A pick is compared with what its slot usually gives, so taking
the consensus #1 (Andrew Luck, 2012) gets the same credit as finding a player nobody else saw.
Grigson's whole draft score is Luck (+11) and Hilton (+7); his other 36 picks total about −11.

**Known quirk:** under `plays`, a full-time long snapper, kicker or punter counts as a full starter
season, the same as a QB, because of position normalization. That mostly shows up in trades
(Mike Maccagnan's best trade by this measure brought in long snapper Thomas Hennessy). A future
positional-value lens is the fix: `--plays-version plays_market` (see Positional value).

## Production lens: AV, Madden, or half (`composite.py --production`)

`--production av` (default) uses Approximate Value, `madden` uses the Madden measure (unweighted,
like AV), and `half` averages the two after standardizing. Every composite carries both sources'
scores and ranks (`production_av_*`, `production_madden_*`). Outputs:
`composite_plays_market` (AV), `composite_plays_market_prod_madden`, `composite_plays_market_prod_half`.
The three overall rankings correlate 0.97–0.99; Thompson is #1 in all three.

## Madden (`--measure madden`)

Built by the Madden loader (`download-madden`, `process-madden`; see `docs/madden_ratings.md`) and read from
the `madden.player_seasons` table. Each roster
season is worth his rating's standard deviations above replacement (10th percentile) at his
position, floored at 0; graded against same-class picks like everything else, trades included.
`--position-value market` adds the salary weights; `--madden-rated-only` counts only real ratings
(filled seasons get replacement level), the check on the gap-filling.

- **Mostly agrees with what we had:** GM-level correlation 0.93 with AV and 0.87 with playing
  time; playing time + AV explain 84% of it. As a whole lens it largely double-counts.
- **What it adds:** quality per season. The picks it rates far above their playing time are
  injury-shortened stars (Jordan Reed, Bob Sanders, Gronkowski, Nick Chubb).
- **Caveats:** Madden's ratings are EA's opinion, partly built from reputation and past stats;
  long snappers before ~2011 aren't rated (treated as average); punters' and kickers' ratings swing.

## Not yet included

- Adjusted plus-minus (participation + play-by-play, 2016+): every position, separated from team.
- **"Other than that, Mrs. Lincoln" view:** each GM's score without his best pick (and without
  his worst), plus hit rate (share of picks over expected). Separates GMs who make consistently
  good picks from ones who hit a few franchise-changers and otherwise waste capital.
- **Consensus vs. off-board picks:** compare each pick with pre-draft consensus (big boards or mock
  drafts) to separate taking the obvious player from going against the grain, and weigh the
  latter more. Needs consensus data, which gets scarce before the mid-2010s.
- **Quality, not just playing time, in player trades:** a starter swapped for a starter looks
  even (Stafford for Goff scores as the Rams' worst trade, −13, though it won them a Super
  Bowl). Valuing traded skill players by `skill_epa` would fix the QB cases.
- Credit for *choosing* valuable positions (e.g. an edge rusher over an RB at #5). The positional
  value runs judge each pick against its own position on purpose, since playing time can't tell a
  good QB from a bad one.
- Free agency, which sits outside draft capital by design.

## Steady or lucky? (`mrs_lincoln.py`)

"Other than that, Mrs. Lincoln, how was the play?" Does a GM's record rest on a few
franchise-changing picks, or on picking well again and again? Not part of the composite.

```bash
uv run python analysis/gm_draft/mrs_lincoln.py   # → output/mrs_lincoln/{playing_time,av,madden}.csv
```

- **Pick value:** value over expected from `plays_market`, `av` or `madden`, divided by the spread
  of its draft class, so every era is on one footing (a 2003 bust has had 20 seasons to pile up).
  Only classes with 3+ seasons; younger ones are mostly noise.
- **Per GM, per pick:** full average, without his best pick, without best and worst, **typical
  pick** (top and bottom 10% trimmed), capped (every pick capped at the league's 5th/95th
  percentile pick), hit rate (share beating the slot), median, top-3 share (how much of his
  surplus came from his three best), the **trim dial** (rank at 0–25% trimmed; `slide` is the
  rank change), and which picks the 25% trim drops from each end (`top_trimmed`, `bottom_trimmed`).
- **Ranges and shrinkage:** typical pick, capped and hit rate get 90% ranges from resampling his
  picks (1,000 draws, fixed seed) and are shrunk toward average by their noise, as in the composite.
  Without it, short records crowd both ends (Holmes on top, Gruden near the bottom).
- **Label:** typical pick × home runs (his three best picks combined), split at the median GM:
  both, steady, home-run hitter, neither.
- **Headline:** Belichick is the clearest home-run hitter. He's 28th on full average, 62nd on typical
  pick and 75th on hit rate (playing time); Brady carries him. Dorsey (Mahomes), McCloughan,
  McKay and McKenzie also slide when the extremes go. Dimitroff, Jerry Jones, Thompson and A.J.
  Smith lead on typical pick.

## Pro Bowls and All-Pros (`pro_bowls.py`)

"GMs who are good at finding Pro Bowlers, even if it wasn't on their team." Not part of the
composite.

```bash
uv run python analysis/gm_draft/pro_bowls.py   # → output/pro_bowls/gm_honors.csv, pick_honors.csv
```

- **Counts:** career Pro Bowls and first-team AP All-Pros per pick, with any team (PFR via nflverse
  `draft_picks`). There's no year or team for each selection, so a player who made it after leaving
  still counts for the drafting GM.
- **Grading:** the same as everything else: each pick is compared with picks within ±6 slots in
  the same class (excluding itself), so young classes aren't penalized. GM totals and per-draft
  rates, with a 90% range from comparable-pick variance.
- **On the report page:** the "Pro Bowl haul" tab.
