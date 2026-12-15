-- Pick grades (12/14): how good was this pick, all told? A circle around the pick, separate from the
-- GM ledger (06): pick grades don't add up to a GM's score, and neither do trade grades.
--   A pick never traded away: its graded seasons against the slot's expected value (04).
--   A drafted player traded away by the team that drafted him (first such trade, see 03): the seasons
--   he gave before the trade, plus his share of what the trade brought back, against the slot's
--   expected value over its whole span. What the trade brought back = everything the drafting team
--   received (picks at slot value, players at what they actually did for it) minus the picks it also
--   gave up. That return is shared among the players it sent away, weighted by their projections
--   (03b); a player with no seasons yet is weighted at his slot's expected value. The return can be
--   negative and is shared the same way. The chain stops there: received picks count at slot value,
--   whoever they became (Josh Rosen's #62 became Andy Isabella; the label notes it, the value
--   doesn't use it).
-- On the GM ledger the drafting GM is instead credited with the projection (the trade charge), so a
-- successor's trade can't make or break his pick; here the pick gets what it actually brought back
-- (Khalil Mack's #5 gets the two firsts).
-- team_only_grade: the other view (12/14), what many people mean by a pick: only the seasons he gave
-- the team that drafted him, against the same full expectation; a trade return counts for nothing.
-- Never-traded picks grade the same either way.
CREATE OR REPLACE TEMP TABLE pick_grades AS
WITH traded_out AS (
    SELECT
          dto.pick_id
        , dto.trade_id
        , po.yamplayer_id
        , po.franchise
        , po.seasons_with_team - coalesce(po.trade_credit, 0) AS before_trade
        , po.seasons_expected_slot_full * po.position_factor AS expected_full
    FROM drafted_trade_out AS dto
    JOIN pick_outcomes AS po
        ON po.pick_id = dto.pick_id
)
, returns AS (
    -- What each team got back in each trade, net of the picks it also gave up
    SELECT trade_id, franchise
        , sum(value) FILTER (WHERE direction = 'in') AS received
        , coalesce(sum(-value) FILTER (WHERE direction = 'out' AND asset_type = 'pick'), 0) AS picks_given
    FROM trade_ledger
    GROUP BY trade_id, franchise
)
, sent AS (
    -- Every player each team sent away in a trade, weighted by projection (no seasons: slot value)
    SELECT
          tc.trade_id
        , tc.gave AS franchise
        , tc.yamplayer_id
        , CASE
            WHEN tc.span IS NOT NULL THEN greatest(tc.projected, 0)
            ELSE coalesce(any_value(po.seasons_expected_slot_full * po.position_factor), 0)
          END AS weight
    FROM trade_charges AS tc
    LEFT JOIN pick_outcomes AS po
        ON po.yamplayer_id = tc.yamplayer_id
    GROUP BY tc.trade_id, tc.gave, tc.yamplayer_id, tc.span, tc.projected
)
, shares AS (
    SELECT
          s.*
        , coalesce(r.received, 0) - coalesce(r.picks_given, 0) AS trade_return
        , CASE
            WHEN sum(s.weight) OVER trade > 0 THEN s.weight / sum(s.weight) OVER trade
            ELSE 1.0 / count(*) OVER trade  -- Nobody projected to do anything: split evenly
          END AS share
    FROM sent AS s
    LEFT JOIN returns AS r
        ON r.trade_id = s.trade_id AND r.franchise = s.franchise
    WINDOW trade AS (PARTITION BY s.trade_id, s.franchise)
)
SELECT
      t.pick_id
    , t.trade_id
    , t.before_trade
    , sh.trade_return
    , sh.share
    , sh.trade_return * sh.share AS return_share
    , t.before_trade + sh.trade_return * sh.share AS pick_got
    , t.expected_full AS pick_expected
    , t.before_trade + sh.trade_return * sh.share - t.expected_full AS pick_grade
    , t.before_trade - t.expected_full AS team_only_grade
FROM traded_out AS t
JOIN shares AS sh
    ON sh.trade_id = t.trade_id AND sh.franchise = t.franchise AND sh.yamplayer_id = t.yamplayer_id;
