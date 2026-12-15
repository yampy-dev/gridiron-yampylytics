-- Actual vs expected seasons with the drafting team, per pick.
-- Expected = the league average for comparable picks over the same window:
--   comparable = within pick_window slots of this pick, from a draft within draft_year_window
--   years that is at least as old, counting only their first N seasons, where N = this pick's
--   seasons_elapsed.
-- Default draft_year_window = 0: compare only within the same draft class. Every pick in a class
-- has the same seasons elapsed and the same roster-data era, so data breaks (IR is undercounted
-- before 2016) and recency both cancel out. Mean seasons_over_expected is ~0 for every class.
--
-- Window: pick_window_round1 slots for first-round picks, pick_window for later ones (window =
-- 'split' sets 6 and 12: round-1 value falls too steeply for a wide window). Same value for both
-- with window = 'fixed'.
--
-- Traded-away players (see 03): credit = 'tenure' grades the pick only on seasons before the trade
-- (grade_seasons), against comparable picks' first grade_seasons seasons. credit = 'career' counts
-- his seasons with the team he was traded to as well. traded_picks = 'credit' (with 'tenure'): the
-- pick is graded over its whole span (window_seasons) with the trade charge standing in for the
-- seasons after the trade (see 03b); grade_seasons still marks the seasons he played for the team.
-- Comparable cap: a comparable pick counts for at most the comparable_cap percentile (default 95th)
-- of picks from its own round and class. One superstar neighbor (Tom Brady at #199 in 2000) would
-- otherwise inflate what every pick near him was "expected" to do. The pick's own value is never
-- capped, so Brady still gets full credit; comparable_cap = 1 turns the cap off. Each class is
-- then rescaled so it still averages 0 over expected (see class_scale).
--
-- seasons_expected_slot_full (slot only, over every season so far, even when the drafted player was
-- later traded and the pick is graded only up to the trade) is the pick's value when the pick itself
-- is traded (see 05). seasons_expected_slot is the same over the seasons the pick is graded on.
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
        , CASE
            WHEN getvariable('credit') = 'tenure' AND dto.pick_id IS NOT NULL
                THEN least(pk.seasons_elapsed, greatest(dto.grade_seasons, 0))
            ELSE pk.seasons_elapsed
          END AS grade_seasons
        , CASE
            WHEN getvariable('credit') = 'tenure' AND getvariable('traded_picks') <> 'credit' AND dto.pick_id IS NOT NULL
                THEN least(pk.seasons_elapsed, greatest(dto.grade_seasons, 0))
            ELSE pk.seasons_elapsed
          END AS window_seasons
        , tpc.credit AS trade_credit
    FROM picks AS pk
    LEFT JOIN drafted_trade_out AS dto
        ON dto.pick_id = pk.pick_id
    LEFT JOIN traded_pick_credit AS tpc
        ON tpc.pick_id = pk.pick_id
)
, comparable_pairs AS (
    SELECT
          target.pick_id AS target_pick_id
        , comp.pick_id AS comp_pick_id
        , target.window_seasons AS seasons_elapsed
    FROM picks_eval AS target
    JOIN picks AS comp
        ON abs(comp.pick - target.pick) <= CASE
            WHEN target.round = 1 THEN getvariable('pick_window_round1') ELSE getvariable('pick_window')
          END
        AND abs(comp.draft_year - target.draft_year) <= getvariable('draft_year_window')
        AND comp.seasons_elapsed >= target.seasons_elapsed
        AND comp.pick_id <> target.pick_id
)
, pick_totals AS (
    SELECT pk.pick_id, pk.draft_year, pk.round, coalesce(sum(ps.value), 0) AS total
    FROM picks AS pk
    LEFT JOIN pick_seasons AS ps
        ON ps.pick_id = pk.pick_id
    GROUP BY pk.pick_id, pk.draft_year, pk.round
)
, value_caps AS (
    SELECT draft_year, round, quantile_cont(total, getvariable('comparable_cap')) AS cap
    FROM pick_totals
    GROUP BY draft_year, round
)
, comparable_values AS (
    SELECT
          cp.target_pick_id
        , cp.comp_pick_id
        , least(coalesce(sum(ps.value), 0), any_value(vc.cap)) AS comp_seasons
        , least(any_value(pt.total), any_value(vc.cap)) AS comp_seasons_full  -- Whole career with the drafting team so far
    FROM comparable_pairs AS cp
    JOIN pick_totals AS pt
        ON pt.pick_id = cp.comp_pick_id
    JOIN value_caps AS vc
        ON vc.draft_year = pt.draft_year
        AND vc.round = pt.round
    LEFT JOIN pick_seasons AS ps
        ON ps.pick_id = cp.comp_pick_id
        AND ps.season_offset < cp.seasons_elapsed
    GROUP BY cp.target_pick_id, cp.comp_pick_id
)
, expected_capped AS (
    SELECT
          target_pick_id AS pick_id
        , avg(comp_seasons) AS seasons_expected
        , avg(comp_seasons_full) AS seasons_expected_full
        , coalesce(var_samp(comp_seasons), 0) AS seasons_variance
        , count(*) AS comparable_picks
    FROM comparable_values
    GROUP BY target_pick_id
)
, actual AS (
    -- What the pick gave over the seasons it's graded on (all of them, or up to the trade), with the
    -- trade credit when traded_picks = 'credit'
    SELECT pe.pick_id, sum(ps.value) AS seasons_with_team
    FROM picks_eval AS pe
    JOIN pick_seasons AS ps
        ON ps.pick_id = pe.pick_id
        AND ps.season_offset < pe.window_seasons
    GROUP BY pe.pick_id
)
, class_scale AS (
    -- Capping lowers expectations, so rescale each class to balance again (every class averages 0).
    -- The capped surplus (Brady's) is spread over the whole class instead of his 12 neighbors.
    -- Proportional for measures that can't go negative; an even shift per pick for skill_epa.
    SELECT
          pt.draft_year
        , coalesce(sum(coalesce(a.seasons_with_team, 0)) / nullif(sum(ec.seasons_expected), 0), 1.0) AS ratio
        , (sum(coalesce(a.seasons_with_team, 0)) - sum(ec.seasons_expected)) / count(*) AS shift
    FROM expected_capped AS ec
    JOIN pick_totals AS pt
        ON pt.pick_id = ec.pick_id
    LEFT JOIN actual AS a
        ON a.pick_id = ec.pick_id
    GROUP BY pt.draft_year
)
, expected AS (
    SELECT
          ec.pick_id
        , CASE
            WHEN getvariable('comparable_cap') >= 1 THEN ec.seasons_expected
            WHEN getvariable('measure') = 'skill_epa' THEN ec.seasons_expected + cs.shift
            ELSE ec.seasons_expected * cs.ratio
          END AS seasons_expected
        , CASE
            WHEN getvariable('comparable_cap') >= 1 THEN ec.seasons_expected_full
            WHEN getvariable('measure') = 'skill_epa' THEN ec.seasons_expected_full + cs.shift
            ELSE ec.seasons_expected_full * cs.ratio
          END AS seasons_expected_full
        , CASE
            WHEN getvariable('comparable_cap') >= 1 OR getvariable('measure') = 'skill_epa' THEN ec.seasons_variance
            ELSE ec.seasons_variance * cs.ratio ^ 2
          END AS seasons_variance
        , ec.comparable_picks
    FROM expected_capped AS ec
    JOIN pick_totals AS pt
        ON pt.pick_id = ec.pick_id
    JOIN class_scale AS cs
        ON cs.draft_year = pt.draft_year
)
, slot_results AS (
    SELECT
          pe.pick_id
        , coalesce(player_group(pe.position, pe.draft_year, pe.yamplayer_id), 'OTHER') AS grp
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
    , e.seasons_expected_full AS seasons_expected_slot_full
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
