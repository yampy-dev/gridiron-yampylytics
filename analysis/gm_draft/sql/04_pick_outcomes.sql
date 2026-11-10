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
-- seasons_expected doubles as the pick's value when the pick itself is traded (see 05).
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
SELECT
      pe.*
    , coalesce(a.seasons_with_team, 0) AS seasons_with_team
    , e.seasons_expected
    , coalesce(a.seasons_with_team, 0) - e.seasons_expected AS seasons_over_expected
    , e.seasons_variance
    , e.comparable_picks
FROM picks_eval AS pe
LEFT JOIN actual AS a
    ON a.pick_id = pe.pick_id
LEFT JOIN expected AS e
    ON e.pick_id = pe.pick_id;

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
