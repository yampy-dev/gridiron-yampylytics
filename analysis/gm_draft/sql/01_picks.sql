-- Players traded by the team that selected them before their rookie season (by Aug 31 of the
-- draft year). The receiving team effectively drafted them: Eli Manning (picked by SD, traded to
-- NYG on draft day) is graded as the Giants' pick, and the trade itself becomes a pick swap (see 03).
CREATE OR REPLACE TEMP TABLE draft_day_trades AS
SELECT DISTINCT
      dp.season * 1000 + dp.pick AS pick_id
    , t.trade_id
    , t.pfr_id
    , t.yamplayer_id
    , dp.season AS pick_season
    , dp.round AS pick_round
    , dp.pick AS pick_number
    , recv.franchise AS new_franchise
FROM nflverse.trades AS t
JOIN nflverse.draft_picks AS dp
    ON (dp.pfr_player_id = t.pfr_id OR dp.yamplayer_id = t.yamplayer_id)
    AND dp.season = t.season
JOIN franchise_map AS gave
    ON gave.code = t.gave
JOIN franchise_map AS selector
    ON selector.code = dp.team
JOIN franchise_map AS recv
    ON recv.code = t.received
WHERE t.pick_season IS NULL
    AND gave.franchise = selector.franchise
    AND t.trade_date <= make_date(dp.season, 8, 31);

-- Every draft pick since first_draft_year, credited to the executives who ran that draft.
-- seasons_elapsed: how many seasons (draft year through last_season) the pick has had to stick.
CREATE OR REPLACE TEMP TABLE picks AS
SELECT
      p.season * 1000 + p.pick AS pick_id
    , p.season AS draft_year
    , p.round
    , p.pick
    , coalesce(ddt.new_franchise, fm.franchise) AS franchise
    , ddt.pick_id IS NOT NULL AS draft_day_trade
    , p.pfr_player_name AS player
    , p.position
    , p.yamplayer_id
    , p.gsis_id
    , p.pfr_player_id AS pfr_id
    , dg.gm_title
    , dg.final_say
    , dg.confidence AS credit_confidence
    , getvariable('last_season') - p.season + 1 AS seasons_elapsed
FROM nflverse.draft_picks AS p
JOIN franchise_map AS fm
    ON fm.code = p.team
LEFT JOIN draft_day_trades AS ddt
    ON ddt.pick_id = p.season * 1000 + p.pick
LEFT JOIN reference.draft_gms AS dg
    ON dg.team = coalesce(ddt.new_franchise, fm.franchise)
    AND dg.draft_year = p.season
WHERE p.season >= getvariable('first_draft_year')
    AND p.season <= getvariable('last_season')
    -- skill_epa only scores skill-position picks, so they're only compared with each other
    AND (getvariable('measure') <> 'skill_epa' OR position_group(p.position) IN ('QB', 'RB', 'WR', 'TE'));
