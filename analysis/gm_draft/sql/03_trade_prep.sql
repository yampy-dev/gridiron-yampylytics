-- Trades since first_draft_year, one row per asset moved (a pick or a player).
-- Trade data starts in 2002, so the 2000-2001 drafts are graded on picks only.
--   in_season = 1 for trades from September on: that season counts for both teams.
--   credit_year: the trade is credited to whoever ran that calendar year's draft.
--   Draft-day trades of just-drafted players (see 01) are recorded as the picks they were, since
--   the receiving team is graded on the pick itself.
CREATE OR REPLACE TEMP TABLE trade_rows AS
SELECT
      t.trade_id
    , t.season AS trade_season
    , t.trade_date
    , year(t.trade_date) AS credit_year
    , CASE WHEN month(t.trade_date) >= 9 THEN 1 ELSE 0 END AS in_season
    , gave.franchise AS gave
    , recv.franchise AS received
    , t.pick_season IS NULL AND ddt.pick_id IS NULL AS is_player
    , coalesce(t.pick_season, ddt.pick_season) AS pick_season
    , coalesce(t.pick_round, ddt.pick_round) AS pick_round
    , coalesce(t.pick_number, ddt.pick_number) AS pick_number
    , t.pfr_id
    , t.pfr_name
    , t.yamplayer_id
FROM nflverse.trades AS t
JOIN franchise_map AS gave
    ON gave.code = t.gave
JOIN franchise_map AS recv
    ON recv.code = t.received
LEFT JOIN draft_day_trades AS ddt
    ON ddt.trade_id = t.trade_id
    AND t.pick_season IS NULL
    AND (ddt.pfr_id = t.pfr_id OR ddt.yamplayer_id = t.yamplayer_id)
WHERE t.season BETWEEN getvariable('first_draft_year') AND getvariable('last_season');

-- Drafted players later traded away by the franchise that drafted them (first such trade).
-- Either way, whoever made the trade is charged the player's seasons with his new team in the
-- trade ledger (see 05), and the receiving team gets them. What happens to the drafting pick:
--   credit = 'tenure' (the redesign, see PLAN.md): the pick is graded only on seasons before the
--       trade, against what comparable picks gave over the same span (see 04). The drafter is
--       neither blamed nor credited for what happens after someone trades the player away.
--   credit = 'career' (the original): the pick also gets his seasons with the team that traded
--       for him, so a successor's trade can't hurt the drafter, but the new team's results (good or
--       bad) count for the drafter too.
-- grade_seasons: seasons of the pick that count before the trade (the trade season counts for both
-- teams when the trade happened in-season, as in the ledger).
CREATE OR REPLACE TEMP TABLE drafted_trade_out AS
SELECT
      pk.pick_id
    , arg_min(tr.trade_id, tr.trade_date) AS trade_id
    , arg_min(tr.received, tr.trade_date) AS traded_to
    , min(tr.trade_season) AS trade_season
    , arg_min(tr.trade_season + tr.in_season, tr.trade_date) - pk.draft_year AS grade_seasons
FROM picks AS pk
JOIN trade_rows AS tr
    ON tr.is_player
    AND tr.gave = pk.franchise
    AND (tr.yamplayer_id = pk.yamplayer_id OR tr.pfr_id = pk.pfr_id)
    AND tr.trade_season >= pk.draft_year
GROUP BY pk.pick_id, pk.draft_year;

-- credit = 'career' only: add the traded player's seasons with his new team to the pick's seasons,
-- so every pick (and every comparable pick) is measured the same way: seasons with the drafting
-- team, plus seasons with the team it traded him to.
INSERT INTO pick_seasons
SELECT dto.pick_id, sv.season - pk.draft_year AS season_offset, max(sv.value) AS value
FROM drafted_trade_out AS dto
JOIN picks AS pk
    ON pk.pick_id = dto.pick_id
JOIN player_season_value AS sv
    ON sv.franchise = dto.traded_to
    AND sv.yamplayer_id = pk.yamplayer_id
    AND sv.season >= dto.trade_season
WHERE NOT getvariable('draft_only')  -- Draft-only measures stop at the drafting team, like AV
    AND getvariable('credit') = 'career'
    AND NOT EXISTS (
    SELECT 1 FROM pick_seasons AS ps
    WHERE ps.pick_id = dto.pick_id AND ps.season_offset = sv.season - pk.draft_year
)
GROUP BY dto.pick_id, sv.season - pk.draft_year;
