-- Every draft pick since first_draft_year, credited to the executives who ran that draft.
-- seasons_elapsed: how many seasons (draft year through last_season) the pick has had to stick.
CREATE OR REPLACE TEMP TABLE picks AS
SELECT
      p.season * 1000 + p.pick AS pick_id
    , p.season AS draft_year
    , p.round
    , p.pick
    , fm.franchise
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
LEFT JOIN reference.draft_gms AS dg
    ON dg.team = fm.franchise
    AND dg.draft_year = p.season
WHERE p.season >= getvariable('first_draft_year')
    AND p.season <= getvariable('last_season');
