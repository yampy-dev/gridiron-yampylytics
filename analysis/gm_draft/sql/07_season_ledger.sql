-- The season ledger (PLAN.md step 3): one row per player-season with a team, saying what he was worth,
-- what it was made of, and who gets the credit. Draft grades (04) and trades (05) already read these
-- same values from player_season_value; this table lays them out so any one can be checked.
--   how:  draft = a season the pick is graded on (with the drafting team, up to any trade under
--               credit = 'tenure')
--         trade = a season of a stint that began with a trade (05)
--         other = everything else: free agents, undrafted players, a drafted player after he left
--   credited_to: the final-say executive for that draft year (draft) or trade's calendar year (trade)
-- Ingredients (pt, q_*, quality) exist for the value measure only; other measures leave them empty.
CREATE OR REPLACE TEMP TABLE season_ledger AS
WITH seasons AS (
    SELECT season, franchise, yamplayer_id, max(value) AS value
    FROM player_season_value
    WHERE yamplayer_id IS NOT NULL
    GROUP BY season, franchise, yamplayer_id
)
, drafted AS (
    SELECT s.season, s.franchise, s.yamplayer_id, any_value(po.pick_id) AS pick_id, any_value(po.final_say) AS credited_to
    FROM seasons AS s
    JOIN pick_outcomes AS po
        ON po.yamplayer_id = s.yamplayer_id
        AND po.franchise = s.franchise
        AND s.season - po.draft_year BETWEEN 0 AND po.grade_seasons - 1
    GROUP BY s.season, s.franchise, s.yamplayer_id
)
, traded AS (
    SELECT s.season, s.franchise, s.yamplayer_id
        , arg_max(st.trade_id, st.start_season) AS trade_id
        , arg_max(dg.final_say, st.start_season) AS credited_to
    FROM seasons AS s
    JOIN trade_player_stints AS st
        ON st.yamplayer_id = s.yamplayer_id
        AND st.received = s.franchise
        AND s.season BETWEEN st.start_season AND st.end_season
    JOIN (SELECT DISTINCT trade_id, credit_year FROM trade_rows) AS tr
        ON tr.trade_id = st.trade_id
    LEFT JOIN reference.draft_gms AS dg
        ON dg.team = s.franchise
        AND dg.draft_year = tr.credit_year
    GROUP BY s.season, s.franchise, s.yamplayer_id
)
SELECT
      s.season
    , s.franchise
    , s.yamplayer_id
    , vs.grp
    , round(vs.weight, 3) AS weight
    , CASE WHEN d.pick_id IS NOT NULL THEN 'draft' WHEN t.trade_id IS NOT NULL THEN 'trade' ELSE 'other' END AS how
    , d.pick_id
    , t.trade_id
    , coalesce(d.credited_to, t.credited_to) AS credited_to
    , round(vs.pt, 3) AS pt
    , round(vs.q_madden, 3) AS q_madden
    , round(vs.q_av, 3) AS q_av
    , round(vs.q_epa, 3) AS q_epa
    , vs.second_source
    , round(vs.quality, 3) AS quality
    , round(s.value, 3) AS value
FROM seasons AS s
LEFT JOIN value_seasons AS vs
    ON vs.season = s.season AND vs.franchise = s.franchise AND vs.yamplayer_id = s.yamplayer_id
LEFT JOIN drafted AS d
    ON d.season = s.season AND d.franchise = s.franchise AND d.yamplayer_id = s.yamplayer_id
LEFT JOIN traded AS t
    ON t.season = s.season AND t.franchise = s.franchise AND t.yamplayer_id = s.yamplayer_id;
