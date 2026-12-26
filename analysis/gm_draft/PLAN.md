# GM draft analysis: the "one value" redesign

A running plan, started 2026-12-10. Decisions get recorded here as we make them; open questions stay
open until we close them. The README describes what the code does today; this describes where it's
going.

## The model in one paragraph

Every player-season has **one value**, calculated the same way no matter how the player got there.
That value is credited to **the GM who brought him to that team**, for **as long as he's on that
team**. Every way of bringing a player in has a **price** in draft capital. A GM's score is: *what
did you pay, what did you get, and what should you have gotten for that price?*

- **Draft a player:** you paid the pick. You get his seasons with your team. You should have gotten
  what picks in that slot usually deliver *to the team that drafted them* (same measurement).
- **Trade for a player:** you paid the assets you gave. You get his seasons with your team.
- **Trade a player away:** you stop getting his value. You get the assets back.
- **Free agents:** out of scope until we take on cap dollars (their price isn't picks).

## Decisions

| # | Decision | Notes |
|---|---|---|
| D1 | Credit only for the tenure on the team that brought him in. Any departure ends it (FA, release, trade) | Today a drafted player's seasons with the *first team he's traded to* still count for the drafter. That goes. Watson's Cleveland years stop counting for Rick Smith |
| D2 | "Expected" for a pick = what comparable picks delivered to the teams that drafted them | Already true for FA departures; becomes true for trades once D1 lands |
| D3 | No special handling for suspensions | Can't tell them apart before 2020; consistency wins. Injury partial credit (0.34 per idle roster week) stays |
| D4 | One season value used everywhere: draft grades and trades alike | Today the composite grades drafted players on playing time + AV + EPA but traded players on playing time only |
| D5 | Keep switchable versions of the quality piece: AV-based, Madden-based, half of each | AV = steadier, career-style view; Madden = that particular season |
| D6 | Comparison window: ±6 picks in round 1, ±12 in rounds 2–7 | Round-1 value falls too steeply for a wide window (picks 1–3 average ~11 seasons, 17–32 ~4.7). One named setting, not scattered constants |
| D7 | New versions sit beside the old ones; nothing is overwritten | Same as always |
| D8 | Trading away a player someone else brought in (was Q1): the drafter is graded only up to the trade, against what comparable picks gave over the same span; whoever made the trade is charged what he gave up (see Q1b: half projection, half actual) | Decided 12/10. The drafter part is built as `--credit tenure`. The charge was first "what actually happened"; the test runs showed why that's wrong (Q1b) |
| D10 | Front seven split by role: edge rusher (ED), interior (DI), off-ball linebacker (LB), each with its own salary market (OTC ED / IDL / LB) and starter count (2 / 2 / 2) | Built 12/11 as `--front-seven split` (label `_edge`, `sql/00b_front_seven.sql`). Role from PFF (career label), then contract, then depth-chart scheme (88% agreement with PFF), then roster label. Share of front-seven playing time by source: 2011+ ~98% PFF; 2006-10 59% PFF / 38% scheme; 2001-05 16% PFF / 74% scheme; 2000 mostly his scheme role from later seasons. Weights: ED 1.42, DI 1.26, LB 0.86 (was DL 1.39, LB 0.65). Biggest pick changes are 3-4 pass rushers (Suggs, T.J. Watt, Kerrigan, Hali, Matthews +5 to +8). Madden is re-graded within these groups in the value measure (D11) |
| D9 | Per-season AV by stint (was Q3): AV with the drafting team spread over his drafting-team seasons, the rest of his career AV over everything after | Decided 12/10. Keeps Houston-Watson out of Cleveland. Undrafted players fall back to Madden |
| D11 | The one season value (was Q2): **value = salary weight × playing time × quality**, "how good he was, adjusted for whether he made the field". Quality (1.0 = an average starter at his position that season, 0 = replacement) = average of Madden (re-graded within our groups) and a second opinion: AV on the drafting team, else EPA for QBs, else Madden alone | Decided 12/11, built as `--measure value` (`sql/02a_value_quality.sql`; `--quality madden` for Madden alone). EPA only for QBs: per-play EPA agrees with Madden/AV at 0.35-0.48 for QBs but 0.04-0.16 for RB/WR/TE. AV after the drafting team isn't used until we have season-level AV (then AV becomes a toggle again, D5). Share of playing time by second opinion: AV 41%, EPA 1%, Madden alone 58%. Every reading capped at 3× an average starter |
| D12 | **Season AV as its own metric** (one of the page's choices with Madden and, later, WAR; see I2): PFR's AV for each season with each team, as is. No playing-time multiplier (AV already counts it) and no salary weight (AV splits credit by position its own way; readers see "by PFR's measure") | Decided 12/20 (Shay), built as `--measure season_av --position-value none --expected-by slot_position` (`sql/02a_season_av.sql`). Data: `pfr.season_av`, 2000–2025 from nflverse pfr_rosters (2002–21), theedgepredictor (2000–01, 2022–24; matches nflverse on 99.9% of shared rows) and PFR roster exports by hand (2025); loader `download-pfr-av` / `process-pfr-av`. First run vs the Madden-based version (both through 2025): GM rank corr 0.967, pick corr 0.947, same top four. AV rates non-QB stars higher relative to QBs than the salary market does (Kelce, Wayne, Wagner) |
| D13 | **Complete seasons only**: runs stop at the last finished season (2025 now), not the partial current one | Decided 12/20 (Shay). Until then `last_season` defaulted to the latest season in the weekly rosters (2026 through week 8). `--last-season 2025` adds `_thru2025` to the label, so older versions stay. Effect on the Madden-based version: GM rank corr 0.994 |
| D14 | **Each metric in its own units, never converted**: AV in AV, WAR in WAR, the Madden-based measure in Yamps. The page shows one metric at a time: a switch, kept across every tab and page, changes the whole page (board, picks, trades) and its units together. Any cross-metric comparison gets its own page (ranks, not units) | Decided 12/20 (Shay). The metrics are different analyses of a player's worth (AV rewards playing time: a lineman who starts every game scores well even if he's bad), not currencies of one shared worth, so writing one in another's units would claim a common standard that doesn't exist. Their zero points differ too (WAR and Yamps: replacement level; AV: nothing, so a part-time backup still earns 1–2). A Yamp is the Madden-based measure's unit, not a house currency (name kept "for now"; millimadden was floated) |

## Open questions

**Q1. (Decided: D8.) Trading away a player someone else brought in.** If the GM who trades a player away is the one
who brought him in, "you just stop getting his value" is the whole cost. But if a successor trades a
player his predecessor drafted, the stopped value lands on the *predecessor* (his pick ends early),
and the successor gets the assets back for free. (The Raiders trading Khalil Mack: the GM who made
the trade gets two firsts at no cost, and the GM who drafted Mack takes the hit.) Two options:
- **(a)** Leave it. Simple, matches the mental model; the drafter eats departures however they happen.
- **(b)** Grade the drafter only over the seasons before the trade (compared against what comparable
  picks delivered over that same span), and charge whoever made the trade the player's value going
  forward, the same number the receiving GM gets. Same result as (a) when the same GM drafted and
  traded him, and the decision's owner owns the outcome when it's a successor.
  The cutoff is easy: the comparison already sums comparable picks' seasons up to a cutoff.

**Q2. How quality combines with playing time** in the one season value. Candidates to sketch on
sample players (Watson, Sanchez, Nelson, a good backup, a long-time average starter):
- quality scales playing time ("played a lot, *and* played well")
- quality and playing time averaged ("half how much, half how good")
- quality only, with playing time as the gate (no snaps, no value)

**Q3. (Decided: D9, stint split.) Per-season AV.** We only have career totals per drafted player: `dr_av` (with the drafting
team) and `w_av` (career, *weighted*: best season 100%, next 95%, ...; unweighted `car_av` is empty
in our data). Options:
- split by stint: `dr_av` spread over his drafting-team seasons, `w_av − dr_av` over everything after
  (approximate, since `w_av` is weighted; Watson: 52 with Houston, ~6 after)
- one career-average quality for every season (Shay's "same guy, different situation" idea). Caveat:
  Watson's Cleveland seasons would inherit his Houston level, so the trade would look fine
- later: scrape PFR's season-by-season AV, which would make this exact
- undrafted players have no AV at all; they'd fall back to Madden

**Q1b. (Decided 12/10, refines D8.) What the trading team gave up.** Charging what the player
actually did for his new team overcharges GMs who sold backups who then started elsewhere
(Belichick: Garoppolo, Cassel, Brissett; draft score 65.6 → 25.1 under that rule), and anything
built from the new team's results lets the new team's situation leak into the old team's grade
(a great QB traded into a mess makes the trader look like a genius). The charge is a guess about a
future that never happened, so: **½ projection of what he'd have kept doing for you + ½ what he
actually did for the new team.** The projection half keeps the new team's situation out; the
actual half catches what on-field data can't predict (Watson). Prototype: `trade_charge.py`.
- Projection: last three seasons with the trading team weighted 5/4/3, pulled toward the position
  average (weight 2, chosen by predicting the next season of players who stayed put: corr 0.757 vs
  0.744 for last-season-only), aged with a learned position × age curve.
- Span: the seasons he spent with the new team, or (Shay's idea) a tenure lookup: how long players
  at his position with that many years on their team stayed then. Contracts (`nflverse.contracts`)
  are complete only from 2017, so they're a cross-check, not the source.
- First results (playing-time value only): across all 1,200 traded players the projection totals
  1,715 vs 1,636 actual, so it isn't biased up or down overall. It lowers the charge for backups
  sold to be starters (Garoppolo 12.5 → 9.1 blended, Schaub 19.8 → 12.2), as intended.
- **But playing time can't judge the big cases.** Watson, Wilson in Denver, Palmer in Oakland all
  played their snaps, so actual and projected look alike. Those need the quality piece (Q2) first.
- To fix: the tenure lookup should use age, not just years with the team (it gives a 37-year-old
  Favre four more seasons).

**Found while prototyping: edge rushers swing between DL and LB.** The salary weight follows the
team's roster label, so Khalil Mack is worth ~1.9 a season in years he's listed DL and ~0.6 when
listed LB (3-4 outside linebacker), for the same job. OTC's market counts edge rushers as DL.
**Fixed (D10).**

**Q5. What "1.0 season" means for playing time (Shay, 12/11, open).** Today 1.0 = a typical starter
at his position (top N by snaps per team-game), so a lead RB who plays 60% of snaps is a full
starter season, and rotation positions produce more total value per team than positions whose
starters never leave the field. Alternative: a player's share of his position group's snaps, which
(correcting for how many are on the field at once) works out to his share of the team's snaps:
each position's total per team is fixed and split among whoever does the job. It pairs with a salary
weight per snap rather than per starter (today's weights are pay per starter), so the units have to
change together. Probably small effect; worth trying once the one-value table exists.

**Q4. Expected value for young picks** counts only what comparable picks delivered *so far*, so a
trade of recent picks looks cheap now and gets more expensive as they mature. Fine as an accounting
snapshot; worth a note on the page. Not changing it yet.

## Ideas for later (Shay, 12/20)

**I1. GMs with longer or shorter terms, and more or less capital.** Totals favor GMs who stayed
longer and had more picks to spend. Add a normalized view next to the totals (separate columns or a
switch, both kept): per season in charge, and per unit of draft capital spent (the expected value of
the picks they actually used, after trades).
*Update 12/20:* the board is already per draft (per season in charge), which covers term length.
Per capital is **parked until cap spending comes in**: capital is already in each pick's expectation, so
dividing by it again measures efficiency on top of efficiency, and once trades enter, every way of
counting capital (given vs. spent) rewards or punishes a trading style apart from how good the trades
were. With cap spending, the denominator becomes total resources (picks plus cap dollars) and trades
just move resources inside it, so "return on everything he had" works cleanly.

**I2. A metric switch at the top: Madden, AV, WAR.** Compute every performance metric as its own
full version and let the page switch between them, rather than blending them into one. Before
building it, review how each metric's season value is generated so each recipe is as reasonable
as it can be. Each metric needs its own route to the same units:
- Madden rates how good, so it's multiplied by playing time and by position price.
- AV already includes playing time and splits team credit by position with fixed shares (OL get
  5/11 of the offense), so it's divided by an average starter's AV at the position (which cancels
  AV's own position split) and then multiplied by position price.
- WAR (PFF, from about 2006) already includes playing time *and* position, so neither multiplier
  applies; it's converted straight to our units. A WAR board would show PFF's view of what positions
  are worth instead of the market's. Check PFF's terms before WAR-based numbers go on the public page.

**I3. Once WAR is in (later, after this is finished):** WAR by position drafted; WAR added by
replacing a starter; WAR as another way to say what each draft slot is worth.

**Radar (12/20):** the Pro Bowl tab (`pro_bowls.py`) still reads `output/plays`, a run through the partial
2026 season. 2026 picks have no honors yet, so only active GMs' per-draft honors shift slightly. Point it at a
run through 2025 when convenient.

**I4. A homemade third metric (the "spite project", back pocket; 12/21).** PFF is out: WAR and grades
need PFF Pro ($199.99/yr) for the API, WAR comes only from a per-team "leaders" endpoint with no
offensive line or special teams, and the terms (pff.com/terms, 10/12/2026) allow personal use only
(showing even a derived ranking to one other person is "Public Distribution", s14.2/14.4), bar giving
PFF data to generative AI beyond writing code (s1.6), give PFF ownership of anything derived (s14.6)
and require deleting it all on cancelling (s14.11). Open pieces for our own instead, mostly 2016 on:
- nflWAR-style (Yurko, Ventura, Horowitz 2018): win probability added split among players; we have
  play-by-play 1999 on with `wpa`, `air_wpa`/`yac_wpa`, `cpoe`, `xyac_epa`, `pass_oe`. QB/RB/WR/TE only.
- Defensive credit columns in play-by-play: sacks, QB hits, tackles for loss, passes defensed, forced
  fumbles, with player ids; `penalty_player_id` ties holding and false starts to linemen.
- Participation (nflverse, 2016-2025): the 22 players on ~92% of plays, coverage type 2018 on,
  pressure on every play from 2023 (~40% before). Enables on-field plus-minus for every position.
- FTN charting (nflverse, 2022 on): drops, catchable ball, contested and created catches,
  interception-worthy throws, QB-fault sacks, box count, blitzers. License to confirm (believed CC-BY-SA).
- PFR advanced stats (nflverse, ~2018 on; not loaded yet): pressures, hurries, blitzes, missed and
  broken tackles, drops, bad throws.
- Answer key: Big Data Bowl 2023's PFF scouting data (2021 weeks 1-8, pass plays: blocking and rush
  roles, who was beaten, hits/hurries/sacks). Check Kaggle's competition rules before using it.
  Scraped "PFF" dumps elsewhere: no (their terms apply however it was obtained).

## Steps

1. **D1 + D6 + D8**: `run.py --credit tenure --window split` (labels `_tenure`, `_split`). Old
   settings stay the default until the redesign is done.
2. **Sketch the one season value** (Q2, Q3) on sample players; pick what passes the "lol ok no" test.
   Edge-rusher grouping: done (D10). Then rerun
   `trade_charge.py` on the new value and judge the test cases (Watson, Wilson, Palmer, Stafford/
   Goff, Garoppolo, Mack, Hopkins, Favre, Cutler, Schaub, Cassel).
   Sketch done 12/11 (`sketch_value.py`, decided as D11); the trade-charge rerun is next.
3. **Build it modular:** one table of player-season value (team, season, player, who brought him in,
   how, each ingredient and the combined value), then draft and trade scoring both read from it. Cap
   dollars would plug in later as another kind of price.
   Built 12/11: `--measure value` (label `value_market_tenure_split_edge`). Scoring reads it through
   `player_season_value` as before; `sql/07_season_ledger.sql` lays out every season with its
   ingredients, how he arrived (draft / trade / other) and who gets the credit (`season_ledger.csv`
   with `--export-seasons`). Checks: classes average −0.15 to +0.10, trades net to 0, starters'
   average quality 0.94–1.01 at every position, GM rank corr 0.89 with the playing-time version
   (bigger than earlier steps, as expected: Chandler Jones and Trent Williams now count as stars,
   Buckner as a star given away).
   Trade charge (Q1b) built 12/11 as `--trade-charge blend` (label `_blend`, `sql/04b_trade_charge.sql`,
   `trade_charges.csv`): ½ actual + ½ projected over his actual stay with the new team (the "typical
   tenure" span is parked: it needs age and isn't worth the can of worms). No pull toward the position
   average: on the value measure it only hurts (last season alone predicts next at corr 0.80).
   Matches the prototype to rounding. Trades no longer net to zero (decided 12/11: real trades can
   help both sides, e.g. Goff/Stafford +8.2 combined before picks; Watson destroys value). New check:
   charges total close to actual (1,638 vs 1,572 across 1,200 traded players; traded players fall
   short of projection, which suggests trading teams know something). GM rank corr vs the actual
   charge 0.994; biggest moves: McKay +14 places (Schaub), Caserio −8.5 (Watson), Belichick +8.1
   trade net (Garoppolo, Chandler Jones), Holmes +5.4 (Stafford).
   12/14, three views (Shay): the GM ledger, a trade grade (one transaction) and a pick grade (one
   pick, all told); the grades are circles around events and don't add up to the GM total.
   Years of control (`--charge-span control`, label `_control`; the file moved to
   `sql/03b_trade_charge.sql` so 04 can use it): the projection runs over the years the trading team
   still controlled the player: contract at the trade (deals signed before the trade season; first-
   round rookie deals count 5 years, option included, even for busts: Shay, "gets murky otherwise"),
   else rookie deal, else a position x age lookup (nearly a constant 2 years: corr 0.10 with real
   years left). Contracts as written, not as cut (Shay). Sources: contract 696, lookup 296, rookie 163.
   Projection total over control 1,616 vs actual 1,572 (over the stay it was 1,704, so the old gap was
   mostly the span, not trading teams knowing something). Matches the prototype within 0.02.
   Rosen fix (`--traded-picks credit`, label `_credit`): a drafted player traded away by his drafting
   team is graded over the pick's whole span, with the trade charge as one more pick season (later
   seasons back with the drafting team dropped, so traded comparables count the same way). The trader
   pays the same charge, so same-GM trades net out. Rosen's #10: −1.48 → −16.2. Traded-away picks
   average +0.64 over expected either way (no tilt). GM rank corr vs the old blend 0.95; Keim 16th →
   34th, Whaley −29 places (busts later traded), Paton +16; top three unchanged.
   Pick grade (`sql/08_pick_grades.sql`): seasons before the trade + share of the trade's net return
   (received picks at slot value + players received at actual − picks given), shared by projection
   (no seasons: slot value), against the full slot expectation. Rosen −16.1, Mack's #5 +9.9 (two
   firsts), Stafford's #1 +57.5. The report's pick lists use the grade; the class chart and drafts
   score use the ledger line.
   Fixed on the way: a pick's trade value used the pick's expectation cut off at the drafted player's
   own later trade (`seasons_expected_slot`), so trading a pick whose player was later traded looked
   cheap (Winslow's #6: 6.5 → 18.7). Trades now use `seasons_expected_slot_full`. Old (career-credit)
   versions are unchanged by this; tenure versions' trade values change.
4. **Rebuild the composite and the page** on top of it.
   Started 12/11. The composite's lenses now live inside the one value, so `scoreboard.py` replaces
   it: drafts and trades per draft in **Yamps** (1 Yamp = one season from an average starter at an
   average-paid position), raw and shrunk, with 90% ranges and a playing-time-only rank for
   comparison. Only drafts are shrunk (decided 12/11): trade values are already cautious at the
   source, each trade is one decision with a known price, and shrinking them flattened trades for
   everyone (George Paton 32nd → 9th with the Wilson trade pulled to average). This also weights
   trades above drafts, which Shay wanted. The old switches (playing-time versions, AV/Madden, the
   Madden-only quality toggle, which ranks GMs at 0.99 with the standard) are gone from the page.
   New page: `report_v2/` (artifact 18187e58-7b10-405b-a2ed-426056b70de5, private for now); the old
   page stays as it was (artifact ee6ac64a-..., public), apart from a fix for tabs that stayed
   visible.

## Checks to rerun after each step

- Every draft class averages ≈ 0 over expected; every position ≈ 0 (salary-weighted runs)
- Every trade nets to 0 league-wide
- Spot checks: Brady, Cousins (FA cut-off), Watson (both teams), Mack, Garoppolo, a long snapper
- Determinism: rerun gives byte-identical outputs
- Rank movement vs the previous version, with the biggest movers explained
