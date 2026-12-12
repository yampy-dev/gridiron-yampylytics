-- Trade ledger: every asset that moved, valued in seasons, signed from each team's side.
-- Currency is the chosen measure (roster seasons or starter seasons), the same unit as the draft score.
--
--   Picks (both sides): the slot's expected seasons over its whole span so far
--       (seasons_expected_slot_full from 04), whoever used it.
--       Picks never matched to a number get their round's average for that class.
--       Picks for drafts after last_season are worth 0 so far (they haven't produced anything yet).
--   Players (both sides): the seasons he actually spent with the new team, from the trade season
--       until that team traded him away again (or last_season). The giving team loses exactly
--       what the receiving team gains, so player trades are zero-sum like picks. Trading away a
--       player who thrives elsewhere costs you; dumping one who flops costs little.
--       (credit = 'career': those same seasons also count for the pick that drafted him, so the
--       drafting GM keeps credit when a successor trades him. credit = 'tenure': the pick stops at
--       the trade; see 03.)
-- Each time a team receives a player, his stint runs until that team trades him away again
CREATE OR REPLACE TEMP TABLE trade_player_stints AS
SELECT
      tr.trade_id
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

CREATE OR REPLACE TEMP TABLE trade_ledger AS
WITH round_par AS (
    SELECT draft_year, round, avg(seasons_expected_slot_full) AS round_expected
    FROM pick_outcomes
    GROUP BY draft_year, round
)
, pick_assets AS (
    SELECT
          tr.trade_id
        , tr.gave
        , tr.received
        , 'pick' AS asset_type
        , tr.pick_season || ' R' || coalesce(tr.pick_round::VARCHAR, '?')
            || coalesce(' #' || tr.pick_number, '') || coalesce(' (' || tr.pfr_name || ')', '') AS asset
        , CASE
            WHEN tr.pick_season > getvariable('last_season') THEN 0
            ELSE coalesce(po.seasons_expected_slot_full, rp.round_expected, 0)
          END AS value_in
        , CASE
            WHEN tr.pick_season > getvariable('last_season') THEN 0
            ELSE coalesce(po.seasons_expected_slot_full, rp.round_expected, 0)
          END AS value_out
        , tr.pick_season > getvariable('last_season') AS future_pick
    FROM trade_rows AS tr
    LEFT JOIN pick_outcomes AS po
        ON po.pick_id = tr.pick_season * 1000 + tr.pick_number
    LEFT JOIN round_par AS rp
        ON rp.draft_year = tr.pick_season
        AND rp.round = tr.pick_round
    WHERE NOT tr.is_player
)
, stint_seasons AS (
    SELECT st.trade_id, st.yamplayer_id, sum(sv.value) AS seasons
    FROM trade_player_stints AS st
    JOIN (
        SELECT season, franchise, yamplayer_id, max(value) AS value
        FROM player_season_value
        GROUP BY season, franchise, yamplayer_id
    ) AS sv
        ON sv.yamplayer_id = st.yamplayer_id
        AND sv.franchise = st.received
        AND sv.season BETWEEN st.start_season AND st.end_season
    GROUP BY st.trade_id, st.yamplayer_id
)
, player_assets AS (
    SELECT
          tr.trade_id
        , tr.gave
        , tr.received
        , 'player' AS asset_type
        , coalesce(tr.pfr_name, tr.pfr_id, 'unknown player') AS asset
        , coalesce(ss.seasons, 0) AS value_in
        , coalesce(ss.seasons, 0) AS value_out
        , FALSE AS future_pick
    FROM trade_rows AS tr
    LEFT JOIN stint_seasons AS ss
        ON ss.trade_id = tr.trade_id
        AND ss.yamplayer_id = tr.yamplayer_id
    WHERE tr.is_player
)
, assets AS (
    SELECT * FROM pick_assets
    UNION ALL
    SELECT * FROM player_assets
)
, sides AS (
    SELECT trade_id, received AS franchise, 'in' AS direction, asset_type, asset, value_in AS value, future_pick
    FROM assets
    UNION ALL
    SELECT trade_id, gave AS franchise, 'out' AS direction, asset_type, asset, -value_out AS value, future_pick
    FROM assets
)
SELECT
      s.trade_id
    , t.trade_date
    , s.franchise
    , s.direction
    , s.asset_type
    , s.asset
    , s.value
    , s.future_pick
    , dg.gm_title
    , dg.final_say
FROM sides AS s
JOIN (SELECT DISTINCT trade_id, trade_date, credit_year FROM trade_rows) AS t
    ON t.trade_id = s.trade_id
LEFT JOIN reference.draft_gms AS dg
    ON dg.team = s.franchise
    AND dg.draft_year = t.credit_year;
