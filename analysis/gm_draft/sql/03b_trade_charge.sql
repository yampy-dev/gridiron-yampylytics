-- Traded players: the stint each receiving team got, and what the trading team gave up (PLAN.md Q1b).
-- Runs before 04 so a traded-away draft pick can be credited with the charge (traded_picks = 'credit').
--
-- trade_player_stints: each time a team receives a player, his stint runs from the trade season
-- until that team trades him away again (or last_season).
--
-- trade_charges: the trading team's charge is a guess about a future that never happened, so
--   actual     what he did for the new team over that stint (what the receiving team is credited)
--   projected  what he'd likely have kept doing for the team that traded him: his last three seasons
--              with that team (weights 5/4/3, most recent first; any team if he never played for it),
--              pulled toward his position's average by charge_regress phantom seasons, then aged
--              forward each season by the typical change for his position and age. Each projected
--              season is floored at 0. Projected over span seasons:
--                charge_span = 'stay'     the seasons he then spent with the new team
--                charge_span = 'control'  the seasons the trading team still controlled him (12/14):
--                    what it actually gave up, since keeping him past that was a re-signing decision.
--                    From his contract at the trade (contract_deals; complete from 2017, partial
--                    2011-16), else his rookie deal (5 years for first-rounders, counting the 5th-year
--                    option, which the contract data doesn't list; 4 otherwise), else the typical
--                    seasons left at his position and age in 2017+ (control_lookup; close to 2 years
--                    for everyone, so a fallback, not a prediction). Capped at the seasons played so far.
--   charge     trade_charge = 'blend': half of each (we can't tell whether a player changed after a
--              trade, as Watson did, or his situation did, as for Garoppolo). 'actual': the actual.
-- With 'blend' trades no longer net to zero: value can be created (Goff and Stafford both gave their
-- new teams more than projected) or destroyed (Watson). Prototype and checks: trade_charge.py.

-- Contracts with the seasons each covers. OTC lists an extension under the year it was signed with
-- only its new years (Russell Wilson's 2019 extension: 4 years, 2020-23), so each deal starts at the
-- later of its signing year and the season after the deal before it ends. Contracts as written (the
-- last years of big deals are often cut; that's left alone, 12/14).
CREATE OR REPLACE TEMP TABLE contract_deals AS
WITH RECURSIVE raw AS (
    SELECT DISTINCT
          p.yamplayer_id
        , c.year_signed::INTEGER AS year_signed
        , CASE  -- First-round rookie deals run 5 years: the 5th-year option (2011+) isn't listed
            WHEN c.year_signed = c.draft_year AND c.draft_round = 1 AND c.years = 4 THEN 5
            ELSE c.years::INTEGER
          END AS years
    FROM nflverse.contracts AS c
    JOIN nflverse.players AS p
        ON p.gsis_id = c.gsis_id
    WHERE c.year_signed > 0 AND c.years > 0 AND p.yamplayer_id IS NOT NULL
)
, ordered AS (
    SELECT *, row_number() OVER (PARTITION BY yamplayer_id ORDER BY year_signed, years) AS n
    FROM raw
)
, timeline AS (
    SELECT yamplayer_id, n, year_signed, years, year_signed AS start_season, year_signed + years - 1 AS end_season
    FROM ordered
    WHERE n = 1
    UNION ALL
    SELECT
          o.yamplayer_id
        , o.n
        , o.year_signed
        , o.years
        , greatest(o.year_signed, t.end_season + 1) AS start_season
        , greatest(o.year_signed, t.end_season + 1) + o.years - 1 AS end_season
    FROM timeline AS t
    JOIN ordered AS o
        ON o.yamplayer_id = t.yamplayer_id AND o.n = t.n + 1
)
SELECT yamplayer_id, year_signed, years, start_season, end_season
FROM timeline;

CREATE OR REPLACE TEMP TABLE trade_player_stints AS
SELECT
      tr.trade_id
    , tr.gave
    , tr.received
    , tr.yamplayer_id
    , tr.trade_season AS start_season
    , coalesce(
          (SELECT min(nxt.trade_season - 1 + nxt.in_season)
           FROM trade_rows AS nxt
           WHERE nxt.is_player
               AND nxt.gave = tr.received
               AND nxt.yamplayer_id = tr.yamplayer_id
               AND nxt.trade_date > tr.trade_date)
        , getvariable('last_season')
      ) AS end_season
FROM trade_rows AS tr
WHERE tr.is_player;

CREATE OR REPLACE TEMP TABLE trade_charges AS
WITH team_seasons AS (
    SELECT sv.season, sv.franchise, sv.yamplayer_id, max(sv.value) AS value
    FROM player_season_value AS sv
    WHERE sv.yamplayer_id IS NOT NULL
        AND sv.season >= getvariable('first_draft_year')
    GROUP BY sv.season, sv.franchise, sv.yamplayer_id
)
, births AS (
    SELECT yamplayer_id, any_value(birth_date) AS birth_date
    FROM nflverse.players
    WHERE birth_date IS NOT NULL
    GROUP BY yamplayer_id
)
, seasons AS (
    SELECT
          ts.*
        , coalesce(ppw.grp, career.grp, 'OTHER') AS grp
        , date_diff('day', b.birth_date::DATE, make_date(ts.season, 9, 1)) // 365 AS age
    FROM team_seasons AS ts
    LEFT JOIN player_position_weight AS ppw
        ON ppw.season = ts.season AND ppw.franchise = ts.franchise AND ppw.yamplayer_id = ts.yamplayer_id
    LEFT JOIN player_position_weight AS career
        ON career.season IS NULL AND career.yamplayer_id = ts.yamplayer_id
    LEFT JOIN births AS b
        ON b.yamplayer_id = ts.yamplayer_id
)
, player_grp AS (
    SELECT yamplayer_id, mode(grp) AS grp
    FROM seasons
    GROUP BY yamplayer_id
)
, position_level AS (
    SELECT grp, avg(value) AS level
    FROM seasons
    GROUP BY grp
)
, yearly AS (
    SELECT yamplayer_id, season, sum(value) AS value, min(grp) AS grp, min(age) AS age
    FROM seasons
    GROUP BY yamplayer_id, season
)
, changes AS (
    -- Typical change from one season to the next, by position and age (players in the league both years)
    SELECT y.grp, y.age, sum(nxt.value - y.value) AS total, count(*) AS n
    FROM yearly AS y
    JOIN yearly AS nxt
        ON nxt.yamplayer_id = y.yamplayer_id AND nxt.season = y.season + 1
    WHERE y.age IS NOT NULL
    GROUP BY y.grp, y.age
)
, aging AS (
    -- Smoothed over neighboring ages; 0 where fewer than 30 player-seasons back it up
    SELECT c.grp, c.age, CASE WHEN sum(nb.n) >= 30 THEN sum(nb.total) / sum(nb.n) ELSE 0 END AS change
    FROM changes AS c
    JOIN changes AS nb
        ON nb.grp = c.grp AND nb.age BETWEEN c.age - 1 AND c.age + 1
    GROUP BY c.grp, c.age
)
, actual AS (
    SELECT st.trade_id, st.yamplayer_id, sum(s.value) AS actual, count(*) AS seasons_with_new
    FROM trade_player_stints AS st
    JOIN team_seasons AS s
        ON s.yamplayer_id = st.yamplayer_id
        AND s.franchise = st.received
        AND s.season BETWEEN st.start_season AND st.end_season
    GROUP BY st.trade_id, st.yamplayer_id
)
, history AS (
    -- His seasons before the trade with the team that traded him, else with any team
    SELECT
          st.trade_id
        , st.yamplayer_id
        , st.start_season
        , s.season
        , s.value
        , s.age
        , row_number() OVER (PARTITION BY st.trade_id, st.yamplayer_id ORDER BY s.season DESC, s.franchise) AS recency
    FROM (SELECT DISTINCT trade_id, gave, yamplayer_id, start_season FROM trade_player_stints) AS st
    JOIN seasons AS s
        ON s.yamplayer_id = st.yamplayer_id
        AND s.season < st.start_season
        AND (s.franchise = st.gave OR NOT EXISTS (
            SELECT 1 FROM seasons AS own
            WHERE own.yamplayer_id = st.yamplayer_id AND own.franchise = st.gave AND own.season < st.start_season
        ))
)
, contract_left AS (
    -- Seasons left on a deal signed before the trade season (not one his new team signed him to)
    SELECT st.trade_id, st.yamplayer_id, max(cd.end_season) - any_value(st.start_season) + 1 AS left_seasons
    FROM (SELECT DISTINCT trade_id, yamplayer_id, start_season FROM trade_player_stints) AS st
    JOIN contract_deals AS cd
        ON cd.yamplayer_id = st.yamplayer_id
        AND cd.year_signed < st.start_season
        AND st.start_season BETWEEN cd.start_season AND cd.end_season
    GROUP BY st.trade_id, st.yamplayer_id
)
, drafts AS (
    SELECT yamplayer_id, min(season) AS draft_year, min(round) AS round
    FROM nflverse.draft_picks
    WHERE yamplayer_id IS NOT NULL
    GROUP BY yamplayer_id
)
, age_buckets AS (
    -- Lookup age groups: up to 23, 24-25, ..., 32-33, 34+ (unknown age: a typical 27)
    SELECT DISTINCT age
        , CASE
            WHEN age IS NULL THEN 27
            WHEN age <= 23 THEN 23
            WHEN age >= 34 THEN 34
            ELSE age + (age % 2 = 0)::INTEGER
          END AS bucket
    FROM (SELECT age FROM seasons UNION ALL SELECT age + 1 FROM seasons UNION ALL SELECT NULL)
)
, control_lookup AS (
    -- Typical contract seasons left by position and age, where contracts are complete
    SELECT grp, bucket, avg(left_seasons) AS left_seasons
    FROM (
        SELECT s.yamplayer_id, s.season, any_value(s.grp) AS grp, any_value(ab.bucket) AS bucket
            , max(cd.end_season) - s.season + 1 AS left_seasons
        FROM seasons AS s
        JOIN contract_deals AS cd
            ON cd.yamplayer_id = s.yamplayer_id
            AND cd.year_signed < s.season
            AND s.season BETWEEN cd.start_season AND cd.end_season
        JOIN age_buckets AS ab
            ON ab.age IS NOT DISTINCT FROM s.age
        WHERE s.season BETWEEN getvariable('market_first_season') AND getvariable('market_last_season')
        GROUP BY s.yamplayer_id, s.season
    )
    GROUP BY grp, bucket
)
, bases AS (
    SELECT
          h.trade_id
        , h.yamplayer_id
        , pg.grp
        , max(h.age) FILTER (WHERE h.recency = 1) AS age
        , (sum(h.value * (6 - h.recency)) + getvariable('charge_regress') * any_value(pl.level))
            / (sum(6 - h.recency) + getvariable('charge_regress')) AS base  -- Weights 5/4/3
        , greatest(any_value(a.seasons_with_new), 1) AS span_stay
        , any_value(h.start_season) AS start_season
    FROM history AS h
    JOIN player_grp AS pg
        ON pg.yamplayer_id = h.yamplayer_id
    LEFT JOIN position_level AS pl
        ON pl.grp = pg.grp
    LEFT JOIN actual AS a
        ON a.trade_id = h.trade_id AND a.yamplayer_id = h.yamplayer_id
    WHERE h.recency <= 3
    GROUP BY h.trade_id, h.yamplayer_id, pg.grp
)
, spans AS (
    SELECT
          b.*
        , CASE
            WHEN cl.left_seasons IS NOT NULL THEN 'contract'
            WHEN d.draft_year + CASE WHEN d.round = 1 THEN 5 ELSE 4 END > b.start_season THEN 'rookie'
            ELSE 'lookup'
          END AS control_source
        , greatest(least(
              coalesce(
                  cl.left_seasons
                , CASE WHEN d.draft_year + CASE WHEN d.round = 1 THEN 5 ELSE 4 END > b.start_season
                    THEN d.draft_year + CASE WHEN d.round = 1 THEN 5 ELSE 4 END - b.start_season END
                , greatest(round(coalesce(lk.left_seasons, 2)), 1)
              )
            , getvariable('last_season') - b.start_season + 1
          ), 1) AS span_control
    FROM bases AS b
    LEFT JOIN contract_left AS cl
        ON cl.trade_id = b.trade_id AND cl.yamplayer_id = b.yamplayer_id
    LEFT JOIN drafts AS d
        ON d.yamplayer_id = b.yamplayer_id
    LEFT JOIN age_buckets AS ab
        ON ab.age IS NOT DISTINCT FROM b.age + 1
    LEFT JOIN control_lookup AS lk
        ON lk.grp = b.grp AND lk.bucket = coalesce(ab.bucket, 27)
)
, spanned AS (
    SELECT *, CASE WHEN getvariable('charge_span') = 'control' THEN span_control ELSE span_stay END AS span
    FROM spans
)
, projected_seasons AS (
    SELECT
          b.trade_id
        , b.yamplayer_id
        , b.base + sum(coalesce(ag.change, 0)) OVER (
            PARTITION BY b.trade_id, b.yamplayer_id ORDER BY s.step
          ) AS season_value
    FROM spanned AS b
    JOIN range(0, 40) AS s(step)
        ON s.step < b.span
    LEFT JOIN aging AS ag
        ON ag.grp = b.grp AND ag.age = b.age + s.step
)
, projected AS (
    SELECT trade_id, yamplayer_id, sum(greatest(season_value, 0)) AS projected
    FROM projected_seasons
    GROUP BY trade_id, yamplayer_id
)
SELECT
      st.trade_id
    , st.yamplayer_id
    , any_value(st.gave) AS gave
    , any_value(st.received) AS received
    , any_value(b.age) AS age
    , any_value(b.span) AS span
    , any_value(b.control_source) AS control_source
    , coalesce(any_value(a.actual), 0) AS actual
    , coalesce(any_value(p.projected), 0) AS projected
    , CASE getvariable('trade_charge')
        WHEN 'blend' THEN (coalesce(any_value(a.actual), 0) + coalesce(any_value(p.projected), 0)) / 2
        ELSE coalesce(any_value(a.actual), 0)
      END AS charge
FROM trade_player_stints AS st
LEFT JOIN actual AS a
    ON a.trade_id = st.trade_id AND a.yamplayer_id = st.yamplayer_id
LEFT JOIN spanned AS b
    ON b.trade_id = st.trade_id AND b.yamplayer_id = st.yamplayer_id
LEFT JOIN projected AS p
    ON p.trade_id = st.trade_id AND p.yamplayer_id = st.yamplayer_id
GROUP BY st.trade_id, st.yamplayer_id;

-- traded_picks = 'credit' (12/14, needs credit = 'tenure'): a drafted player traded away by the team
-- that drafted him is graded over the pick's whole span so far, like every other pick, and credited
-- with what the trade charged for him (the trading team pays the same amount in 05, so when the same
-- GM drafted and traded him it nets out, and a successor's trade moves the value between them). The
-- charge stands in for his seasons from the trade on: it goes in as one more pick season at the trade
-- season's offset, and any seasons he later spent back with the drafting team are dropped, so
-- comparable picks that were traded count the same way. 'truncate': the pick stops at the trade
-- (04), which graded Josh Rosen's #10 on one season.
CREATE OR REPLACE TEMP TABLE traded_pick_credit AS
SELECT dto.pick_id, dto.trade_id, dto.trade_season - pk.draft_year AS season_offset, coalesce(tc.charge, 0) AS credit
FROM drafted_trade_out AS dto
JOIN picks AS pk
    ON pk.pick_id = dto.pick_id
LEFT JOIN trade_charges AS tc
    ON tc.trade_id = dto.trade_id AND tc.yamplayer_id = pk.yamplayer_id
WHERE getvariable('traded_picks') = 'credit' AND getvariable('credit') = 'tenure';

DELETE FROM pick_seasons AS ps
USING drafted_trade_out AS dto
WHERE ps.pick_id = dto.pick_id
    AND ps.season_offset >= dto.grade_seasons
    AND getvariable('traded_picks') = 'credit' AND getvariable('credit') = 'tenure';

INSERT INTO pick_seasons
SELECT pick_id, season_offset, credit
FROM traded_pick_credit;
