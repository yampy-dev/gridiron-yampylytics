-- Actual vs expected seasons with the drafting team, per pick.
-- Expected = the league average for comparable picks over the same window:
--   comparable = within pick_window slots of this pick, from a draft within draft_year_window
--   years that is at least as old, counting only their first N seasons, where N = this pick's
--   seasons_elapsed.
-- Default draft_year_window = 0: compare only within the same draft class. Every pick in a class
-- has the same seasons elapsed and the same roster-data era, so data breaks (IR is undercounted
-- before 2016) and recency both cancel out. Mean seasons_over_expected is ~0 for every class.
--
-- Seasons include time with a team the drafting franchise traded the player to (see 03).
-- seasons_expected_slot (slot only) is the pick's value when the pick itself is traded (see 05).
--
-- expected_by = 'slot_position' (default with salary weights): the slot expectation is scaled by
-- how that position usually does at that point in the draft, so a pick is judged against its own
-- position. Without it, salary weights reward drafting a QB more than drafting a good one: picks
-- are compared with neighbors who are mostly cheaper positions, and bad starting QBs still play a
-- lot. position_factor = actual / slot-expected for every other pick of that position group and
-- round band, pooled across all classes (the pick itself is left out). Groups with fewer than
-- 30 picks in a round band use the position's all-rounds factor.
CREATE OR REPLACE TEMP TABLE pick_outcomes AS
WITH picks_eval AS (
    SELECT
          pk.*
        , dto.traded_to
        , dto.trade_season AS traded_in_season
    FROM picks AS pk
    LEFT JOIN drafted_trade_out AS dto
        ON dto.pick_id = pk.pick_id
)
, comparable_pairs AS (
    SELECT
          target.pick_id AS target_pick_id
        , comp.pick_id AS comp_pick_id
        , target.seasons_elapsed
    FROM picks_eval AS target
    JOIN picks AS comp
        ON abs(comp.pick - target.pick) <= getvariable('pick_window')
        AND abs(comp.draft_year - target.draft_year) <= getvariable('draft_year_window')
        AND comp.seasons_elapsed >= target.seasons_elapsed
        AND comp.pick_id <> target.pick_id
)
, comparable_values AS (
    SELECT
          cp.target_pick_id
        , cp.comp_pick_id
        , coalesce(sum(ps.value), 0) AS comp_seasons
    FROM comparable_pairs AS cp
    LEFT JOIN pick_seasons AS ps
        ON ps.pick_id = cp.comp_pick_id
        AND ps.season_offset < cp.seasons_elapsed
    GROUP BY cp.target_pick_id, cp.comp_pick_id
)
, expected AS (
    SELECT
          target_pick_id AS pick_id
        , avg(comp_seasons) AS seasons_expected
        , coalesce(var_samp(comp_seasons), 0) AS seasons_variance
        , count(*) AS comparable_picks
    FROM comparable_values
    GROUP BY target_pick_id
)
, actual AS (
    SELECT pick_id, sum(value) AS seasons_with_team
    FROM pick_seasons
    GROUP BY pick_id
)
, slot_results AS (
    SELECT
          pe.pick_id
        , coalesce(position_group(pe.position), 'OTHER') AS grp
        , CASE WHEN pe.round <= 3 THEN pe.round::VARCHAR WHEN pe.round <= 5 THEN '4-5' ELSE '6+' END AS round_band
        , coalesce(a.seasons_with_team, 0) AS actual
        , e.seasons_expected AS expected
    FROM picks_eval AS pe
    LEFT JOIN actual AS a
        ON a.pick_id = pe.pick_id
    JOIN expected AS e
        ON e.pick_id = pe.pick_id
)
, position_factor AS (
    SELECT
          pick_id
        , CASE
            WHEN getvariable('expected_by') = 'slot' THEN 1.0
            WHEN count(*) OVER band >= 30 THEN (sum(actual) OVER band - actual) / nullif(sum(expected) OVER band - expected, 0)
            ELSE (sum(actual) OVER pos - actual) / nullif(sum(expected) OVER pos - expected, 0)
          END AS factor
    FROM slot_results
    WINDOW band AS (PARTITION BY grp, round_band), pos AS (PARTITION BY grp)
)
SELECT
      pe.*
    , coalesce(a.seasons_with_team, 0) AS seasons_with_team
    , e.seasons_expected AS seasons_expected_slot
    , round(coalesce(pf.factor, 1.0), 3) AS position_factor
    , e.seasons_expected * coalesce(pf.factor, 1.0) AS seasons_expected
    , coalesce(a.seasons_with_team, 0) - e.seasons_expected * coalesce(pf.factor, 1.0) AS seasons_over_expected
    , e.seasons_variance * coalesce(pf.factor, 1.0) ^ 2 AS seasons_variance
    , e.comparable_picks
FROM picks_eval AS pe
LEFT JOIN actual AS a
    ON a.pick_id = pe.pick_id
LEFT JOIN expected AS e
    ON e.pick_id = pe.pick_id
LEFT JOIN position_factor AS pf
    ON pf.pick_id = pe.pick_id;

-- Draft capital per pick under every value chart (long format, so charts are swappable).
-- Picks past the end of a chart get that chart's last listed value.
CREATE OR REPLACE TEMP TABLE pick_capital AS
WITH charts AS (
    SELECT 'fitzgerald_spielberger' AS chart, pick, value FROM reference.draft_values_fitzgerald_spielberger
    UNION ALL
    SELECT 'harvard', pick, value FROM reference.draft_values_harvard
    UNION ALL
    SELECT 'jimmy_johnson', pick, value FROM reference.draft_values_jimmy_johnson
    UNION ALL
    SELECT 'rich_hill', pick, value FROM reference.draft_values_rich_hill
)
, chart_floor AS (
    SELECT chart, arg_max(value, pick) AS last_value
    FROM charts
    GROUP BY chart
)
SELECT
      po.pick_id
    , cf.chart
    , coalesce(c.value, cf.last_value) AS capital
FROM pick_outcomes AS po
CROSS JOIN chart_floor AS cf
LEFT JOIN charts AS c
    ON c.chart = cf.chart
    AND c.pick = po.pick;
