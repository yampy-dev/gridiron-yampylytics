-- Traded players: the stint each receiving team got, and what the trading team gave up (PLAN.md Q1b).
--
-- trade_player_stints: each time a team receives a player, his stint runs from the trade season
-- until that team trades him away again (or last_season).
--
-- trade_charges: the trading team's charge is a guess about a future that never happened, so
--   actual     what he did for the new team over that stint (what the receiving team is credited)
--   projected  what he'd likely have kept doing for the team that traded him, over the same number
--              of seasons: his last three seasons with that team (weights 5/4/3, most recent first;
--              any team if he never played for it), pulled toward his position's average by
--              charge_regress phantom seasons, then aged forward each season by the typical change
--              for his position and age. Each projected season is floored at 0.
--   charge     trade_charge = 'blend': half of each (we can't tell whether a player changed after a
--              trade, as Watson did, or his situation did, as for Garoppolo). 'actual': the actual.
-- With 'blend' trades no longer net to zero: value can be created (Goff and Stafford both gave their
-- new teams more than projected) or destroyed (Watson). Prototype and checks: trade_charge.py.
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
, bases AS (
    SELECT
          h.trade_id
        , h.yamplayer_id
        , pg.grp
        , max(h.age) FILTER (WHERE h.recency = 1) AS age
        , (sum(h.value * (6 - h.recency)) + getvariable('charge_regress') * any_value(pl.level))
            / (sum(6 - h.recency) + getvariable('charge_regress')) AS base  -- Weights 5/4/3
        , greatest(any_value(a.seasons_with_new), 1) AS span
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
, projected_seasons AS (
    SELECT
          b.trade_id
        , b.yamplayer_id
        , b.base + sum(coalesce(ag.change, 0)) OVER (
            PARTITION BY b.trade_id, b.yamplayer_id ORDER BY s.step
          ) AS season_value
    FROM bases AS b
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
    , coalesce(any_value(a.actual), 0) AS actual
    , coalesce(any_value(p.projected), 0) AS projected
    , CASE getvariable('trade_charge')
        WHEN 'blend' THEN (coalesce(any_value(a.actual), 0) + coalesce(any_value(p.projected), 0)) / 2
        ELSE coalesce(any_value(a.actual), 0)
      END AS charge
FROM trade_player_stints AS st
LEFT JOIN actual AS a
    ON a.trade_id = st.trade_id AND a.yamplayer_id = st.yamplayer_id
LEFT JOIN bases AS b
    ON b.trade_id = st.trade_id AND b.yamplayer_id = st.yamplayer_id
LEFT JOIN projected AS p
    ON p.trade_id = st.trade_id AND p.yamplayer_id = st.yamplayer_id
GROUP BY st.trade_id, st.yamplayer_id;
