-- GM scores: one row per credit type (gm_title / final_say) x value chart x executive.
-- Everything is in "seasons with the team" over/under expectation:
--   draft_soe: picks used, actual seasons minus what those slots usually give (from 04)
--   trade_net: seasons received minus seasons given up across all trades (from 05)
--   total_soe = draft_soe + trade_net. "What did they do with their draft capital?"
--   total_per_draft: total_soe divided by drafts run, so short and long tenures compare.
--   ci90: rough 90% range on total_soe from draft pick variance only (trade values are taken as-is).
--   seasons_per_1000_capital: raw "capital in, seasons out" for picks used (no slot adjustment).
-- Draft-only measures (AV: career totals with no per-team split; skill_epa: a pick's value depends on
-- the position it's spent on) leave trades out entirely (trade_net = 0) rather than half-counting.
CREATE OR REPLACE TEMP TABLE gm_scores AS
WITH credited_picks AS (
    UNPIVOT pick_outcomes
    ON gm_title, final_say
    INTO NAME credit_type VALUE executive
)
, credited_trades AS (
    UNPIVOT trade_ledger
    ON gm_title, final_say
    INTO NAME credit_type VALUE executive
)
, draft_part AS (
    SELECT
          cp.credit_type
        , pc.chart
        , cp.executive
        , string_agg(DISTINCT cp.franchise, '/' ORDER BY cp.franchise) AS teams
        , min(cp.draft_year) AS first_draft
        , max(cp.draft_year) AS last_draft
        , count(DISTINCT cp.franchise || cp.draft_year) AS drafts
        , count(*) AS picks
        , sum(pc.capital) AS capital
        , sum(cp.seasons_with_team) AS seasons_actual
        , sum(cp.seasons_expected) AS seasons_expected
        , sum(cp.seasons_over_expected) AS draft_soe
        , sum(cp.seasons_variance) AS draft_variance
    FROM credited_picks AS cp
    JOIN pick_capital AS pc
        ON pc.pick_id = cp.pick_id
    GROUP BY cp.credit_type, pc.chart, cp.executive
)
, trade_part AS (
    SELECT
          credit_type
        , executive
        , count(DISTINCT trade_id) AS trades
        , sum(value) AS trade_net
        , sum(value) FILTER (WHERE asset_type = 'player' AND direction = 'in') AS seasons_from_players_received
        , count(*) FILTER (WHERE future_pick) AS future_picks_moved
    FROM credited_trades
    WHERE NOT getvariable('draft_only')
    GROUP BY credit_type, executive
)
SELECT
      dp.credit_type
    , dp.chart
    , dp.executive
    , dp.teams
    , dp.first_draft
    , dp.last_draft
    , dp.drafts
    , dp.picks
    , coalesce(tp.trades, 0) AS trades
    , round(dp.capital, 1) AS capital
    , dp.seasons_actual
    , round(dp.seasons_expected, 1) AS seasons_expected
    , round(dp.draft_soe, 1) AS draft_soe
    , round(coalesce(tp.trade_net, 0), 1) AS trade_net
    , round(dp.draft_soe + coalesce(tp.trade_net, 0), 1) AS total_soe
    , round((dp.draft_soe + coalesce(tp.trade_net, 0)) / dp.drafts, 2) AS total_per_draft
    , round(dp.draft_soe / dp.picks, 3) AS draft_soe_per_pick
    , round(dp.draft_soe + coalesce(tp.trade_net, 0) - 1.645 * sqrt(dp.draft_variance), 1) AS total_ci90_low
    , round(dp.draft_soe + coalesce(tp.trade_net, 0) + 1.645 * sqrt(dp.draft_variance), 1) AS total_ci90_high
    , coalesce(tp.seasons_from_players_received, 0) AS seasons_from_players_received
    , coalesce(tp.future_picks_moved, 0) AS future_picks_moved
    , round(1000 * dp.seasons_actual / dp.capital, 2) AS seasons_per_1000_capital
FROM draft_part AS dp
LEFT JOIN trade_part AS tp
    ON tp.credit_type = dp.credit_type
    AND tp.executive = dp.executive;
