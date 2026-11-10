-- GM scores: one row per credit type (gm_title / final_say) x value chart x executive.
--   seasons_over_expected (SOE): seasons with the team beyond what those draft slots usually give.
--   ci90: rough 90% range on SOE, treating picks as independent.
--   seasons_per_1000_capital: the raw "capital in, seasons out" rate (no slot adjustment).
CREATE OR REPLACE TEMP TABLE gm_scores AS
WITH credited AS (
    UNPIVOT pick_outcomes
    ON gm_title, final_say
    INTO NAME credit_type VALUE executive
)
SELECT
      cr.credit_type
    , pc.chart
    , cr.executive
    , string_agg(DISTINCT cr.franchise, '/' ORDER BY cr.franchise) AS teams
    , min(cr.draft_year) AS first_draft
    , max(cr.draft_year) AS last_draft
    , count(DISTINCT cr.franchise || cr.draft_year) AS drafts
    , count(*) AS picks
    , round(sum(pc.capital), 1) AS capital
    , sum(cr.seasons_with_team) AS seasons_actual
    , round(sum(cr.seasons_expected), 1) AS seasons_expected
    , round(sum(cr.seasons_over_expected), 1) AS seasons_over_expected
    , round(sum(cr.seasons_over_expected) / count(*), 3) AS soe_per_pick
    , round(sum(cr.seasons_over_expected) - 1.645 * sqrt(sum(cr.seasons_variance)), 1) AS soe_ci90_low
    , round(sum(cr.seasons_over_expected) + 1.645 * sqrt(sum(cr.seasons_variance)), 1) AS soe_ci90_high
    , round(1000 * sum(cr.seasons_with_team) / sum(pc.capital), 2) AS seasons_per_1000_capital
    , round(1000 * sum(cr.seasons_expected) / sum(pc.capital), 2) AS expected_per_1000_capital
FROM credited AS cr
JOIN pick_capital AS pc
    ON pc.pick_id = cr.pick_id
GROUP BY cr.credit_type, pc.chart, cr.executive;
