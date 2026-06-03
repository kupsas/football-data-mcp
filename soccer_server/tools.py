"""MCP tool implementations (pure functions: ``args`` dict in, result dict out)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from collect_data.storage import freshness_summary, get_backend, manifest_summary
from soccer_server import db
from soccer_server.cache import get_unified
from soccer_server.data_loading import (
    _clubelo_team_context,
    _filter,
    _resolve_sofascore_match_id,
    _row_to_dict,
    _safe,
    collapse_player_results,
    filter_by_position_code,
    is_valid_sort_value,
    suggest_similar_players,
)
from soccer_server.output_schema import (
    eafc_grouped,
    serialize_eafc_row,
    serialize_player_row,
)
from soccer_server.position_config import (
    default_sort,
    headline_stats,
    position_code_from_row,
    resolve_position,
)
from soccer_server.errors import (
    generic_error,
    invalid_param_value_error,
    missing_param_error,
    missing_source_error,
    no_data_error,
    not_found_error,
    not_found_with_suggestions,
)


def _player_not_found(entity: str, name: str, df: pd.DataFrame | None = None) -> dict:
    """NOT_FOUND for a player query, with ``did_you_mean`` from the unified table."""
    frame = df if df is not None else get_unified()
    suggestions = suggest_similar_players(frame, name, n=6) if not frame.empty else []
    return not_found_with_suggestions(entity, name, suggestions)

def tool_get_player(args: dict) -> dict:
    df = get_unified()
    if df.empty:
        return no_data_error()

    name = args.get("name", "")
    season = args.get("season")
    league = args.get("league")
    team = args.get("team")
    breakdown = bool(args.get("breakdown", False))

    results = _filter(df, player=name, season=season, league=league, team=team)
    if results.empty:
        return _player_not_found("player", name, df)

    results = results.sort_values("season", ascending=False)
    collapsed = collapse_player_results(results, breakdown=breakdown)
    players = [serialize_player_row(row) for _, row in collapsed.iterrows()]

    note = None
    if breakdown and len(results) > len(collapsed):
        note = "Per-competition breakdown. Omit breakdown for a single All Competitions row."
    elif not breakdown and len(results) > 1:
        note = "Collapsed to latest season All Competitions (or single row). Set breakdown=true for per-competition rows."

    return {
        "count": len(players),
        "players": players,
        "note": note,
    }


def tool_scout_position(args: dict) -> dict:
    df = get_unified()
    if df.empty:
        return no_data_error()

    position_raw = args.get("position", "F")
    pos_code = resolve_position(str(position_raw))
    if pos_code is None:
        return invalid_param_value_error(
            f"Unknown position {position_raw!r}. Use F, M, D, GK or aliases like forward, midfielder."
        )

    league = args.get("league")
    season = args.get("season")
    sort_by = args.get("sort_by")
    min_minutes = int(args.get("min_minutes", 270))
    max_age = args.get("max_age")
    max_value_eur = args.get("max_market_value_eur")
    limit = int(args.get("limit", 15))

    results = _filter(df, league=league, season=season, min_minutes=min_minutes)
    results = filter_by_position_code(results, pos_code)

    if max_age and "age_num" in results.columns:
        results = results[results["age_num"].fillna(99) <= float(max_age)]
    if max_value_eur and "market_value_eur" in results.columns:
        mv = results["market_value_eur"]
        valid_mv = mv.apply(is_valid_sort_value)
        results = results[~valid_mv | (mv <= float(max_value_eur))]

    if results.empty:
        return generic_error("No players found for the given position and filters.")

    if not sort_by:
        sort_by = default_sort(pos_code)
    if sort_by not in results.columns:
        sort_by = next((c for c in headline_stats([pos_code]) if c in results.columns), None)

    if sort_by and sort_by in results.columns:
        sortable = results[results[sort_by].apply(is_valid_sort_value)]
        if sortable.empty:
            results = results.head(limit)
        else:
            results = sortable.nlargest(limit, sort_by)
    else:
        results = results.head(limit)

    identity = ["player", "team", "league", "season", "pos"]
    stat_cols = [c for c in headline_stats([pos_code]) if c in results.columns]
    extra = ["market_value_eur", "contract_expiration"]
    show_cols: list[str] = []
    seen: set[str] = set()
    for c in identity + stat_cols + extra:
        if c in results.columns and c not in seen:
            show_cols.append(c)
            seen.add(c)

    return {
        "position": pos_code,
        "position_query": position_raw,
        "sort_by": sort_by or "default",
        "league": league or "All",
        "season": season or "All",
        "count": len(results),
        "players": [serialize_player_row(r) for _, r in results[show_cols].iterrows()],
    }


def _compare_subjects_from_args(args: dict) -> list[dict]:
    """Normalize legacy ``names`` + global season vs per-subject ``subjects``."""
    subjects = args.get("subjects")
    if subjects:
        return list(subjects)
    names = args.get("names") or []
    season = args.get("season")
    return [{"name": n, "season": season} for n in names]


def tool_compare_players(args: dict) -> dict:
    df = get_unified()
    if df.empty:
        return no_data_error()

    subjects = _compare_subjects_from_args(args)
    if not subjects:
        return missing_param_error("subjects")

    position_codes: list = []
    comparisons = []

    for sub in subjects:
        name = sub.get("name") or sub.get("player")
        if not name:
            comparisons.append({"error_code": "INVALID_PARAM", "error": "Each subject needs a name."})
            continue
        results = _filter(
            df,
            player=name,
            season=sub.get("season"),
            league=sub.get("league"),
            team=sub.get("team"),
        )
        if results.empty:
            comparisons.append({"player": name, **_player_not_found("player", name, df)})
            continue
        row = collapse_player_results(results.sort_values("season", ascending=False), breakdown=False).iloc[0]
        code = position_code_from_row(row.get("pos"))
        if code:
            position_codes.append(code)
        d = {
            "player": row.get("player", name),
            "team": row.get("team"),
            "league": row.get("league"),
            "season": row.get("season"),
            "pos": row.get("pos"),
        }
        comparisons.append(d)

    stat_cols = [c for c in headline_stats(position_codes) if c in df.columns]
    stat_cols += [c for c in ("market_value_eur", "contract_expiration") if c in df.columns]

    for i, sub in enumerate(subjects):
        if i >= len(comparisons) or comparisons[i].get("error_code"):
            continue
        results = _filter(
            df,
            player=sub.get("name") or sub.get("player"),
            season=sub.get("season"),
            league=sub.get("league"),
            team=sub.get("team"),
        )
        if results.empty:
            continue
        row = collapse_player_results(results.sort_values("season", ascending=False), breakdown=False).iloc[0]
        for stat in stat_cols:
            if stat in row.index:
                comparisons[i][stat] = _safe(row[stat])

    return {"comparisons": comparisons}


def tool_get_eafc_player_attributes(args: dict) -> dict:
    """EA FC (SoFIFA) attributes for one player — not season performance stats."""
    df = get_unified()
    if df.empty:
        return no_data_error()

    name = args.get("name", "")
    team = args.get("team")
    results = _filter(df, player=name, team=team)
    if results.empty:
        return _player_not_found("player", name, df)

    row = results.sort_values("season", ascending=False).iloc[0]
    if pd.isna(row.get("eafc_overall_rating")) and pd.isna(row.get("eafc_id")):
        return generic_error(
            f"No EA FC attributes matched for {row.get('player', name)!r}.",
            hint="Attributes are merged at build time from SoFIFA; not every player has a match.",
        )

    flat = serialize_eafc_row(row)
    return {
        "player": row.get("player", name),
        "team": row.get("team"),
        "season": row.get("season"),
        "attributes": eafc_grouped(flat),
        "attributes_flat": flat,
    }


def tool_get_match(args: dict) -> dict:
    match_id = args.get("match_id")
    include = args.get("include", "both")

    if not match_id:
        return missing_param_error("match_id")

    mid = int(match_id)
    result: dict = {"match_id": mid}

    if not db.table_empty("understat_match_info"):
        info_df = db.query(
            "SELECT * FROM understat_match_info WHERE match_id = ?",
            [mid],
        )
        if not info_df.empty:
            result["match_info"] = _row_to_dict(info_df.iloc[0])

    if include in ("shots", "both"):
        if db.table_empty("understat_match_shots"):
            result["shots"] = []
        else:
            shots_df = db.query(
                "SELECT * FROM understat_match_shots WHERE match_id = ?",
                [mid],
            )
            result["shots"] = [_row_to_dict(r) for _, r in shots_df.iterrows()]
            result["shots_count"] = len(shots_df)

    if include in ("rosters", "both"):
        if db.table_empty("understat_rosters"):
            result["rosters"] = []
        else:
            rosters_df = db.query(
                "SELECT * FROM understat_rosters WHERE match_id = ?",
                [mid],
            )
            result["rosters"] = [_row_to_dict(r) for _, r in rosters_df.iterrows()]
            result["roster_count"] = len(rosters_df)

    if not result.get("match_info") and not result.get("shots") and not result.get("rosters"):
        return missing_source_error(
            f"Understat match data for match_id {mid}",
            "python -m collect_data --understat-matches-only",
        )

    return result


def tool_get_sofascore_match(args: dict) -> dict:
    """SofaScore match-level data (collect_data --sofascore-matches-only or full run)."""
    user_mid = args.get("match_id")
    home_q = args.get("home_team")
    away_q = args.get("away_team")
    league_f = args.get("league")
    season_f = args.get("season")
    include = (args.get("include") or "all").lower()
    period = (args.get("period") or "ALL").upper()
    limit = int(args.get("limit", 500))

    if user_mid is not None:
        mid = int(user_mid)
        lookup_method = "match_id"
    else:
        if not home_q or not away_q:
            return missing_param_error("match_id or home_team+away_team")
        resolved = _resolve_sofascore_match_id(str(home_q), str(away_q), league_f, season_f)
        if resolved is None:
            return missing_source_error(
                f"SofaScore match for {home_q!r} vs {away_q!r}",
                "python -m collect_data --sofascore-matches-only",
            )
        mid = resolved
        lookup_method = "team_names"

    out: dict = {"match_id": mid, "lookup_method": lookup_method}

    if not db.table_empty("sofascore_match_team_stats"):
        trows = db.query(
            "SELECT * FROM sofascore_match_team_stats WHERE match_id = ?",
            [mid],
        )
        if not trows.empty:
            prow = trows[trows["period"].astype(str).str.upper() == period]
            if prow.empty:
                prow = trows[trows["period"].astype(str).str.upper() == "ALL"]
            if not prow.empty:
                r0 = prow.iloc[0]
                out["home_team"] = r0.get("home_team")
                out["away_team"] = r0.get("away_team")
                out["league"] = r0.get("league")
                out["season"] = r0.get("season")

    want_all = include in ("all", "everything")
    any_rows = False

    if want_all or include == "shots":
        if db.table_empty("sofascore_match_shots"):
            out["shots"] = []
            out["shots_count"] = 0
        else:
            sh = db.query(
                "SELECT * FROM sofascore_match_shots WHERE match_id = ? LIMIT ?",
                [mid, limit],
            )
            total = db.query_scalar(
                "SELECT count(*) FROM sofascore_match_shots WHERE match_id = ?",
                [mid],
            )
            out["shots_count"] = int(total or 0)
            out["shots"] = [_row_to_dict(r) for _, r in sh.iterrows()]
            if out["shots"]:
                any_rows = True

    if want_all or include == "team_stats":
        if db.table_empty("sofascore_match_team_stats"):
            out["team_stats"] = []
        else:
            if period != "ALL":
                tsub = db.query(
                    """
                    SELECT * FROM sofascore_match_team_stats
                    WHERE match_id = ? AND upper(CAST(period AS VARCHAR)) = ?
                    """,
                    [mid, period],
                )
            else:
                tsub = db.query(
                    "SELECT * FROM sofascore_match_team_stats WHERE match_id = ?",
                    [mid],
                )
            out["team_stats"] = [_row_to_dict(r) for _, r in tsub.iterrows()]
            if out["team_stats"]:
                any_rows = True

    if want_all or include == "player_stats":
        if db.table_empty("sofascore_match_player_stats"):
            out["player_stats"] = []
            out["player_stats_count"] = 0
        else:
            ps = db.query(
                "SELECT * FROM sofascore_match_player_stats WHERE match_id = ? LIMIT ?",
                [mid, limit],
            )
            total = db.query_scalar(
                "SELECT count(*) FROM sofascore_match_player_stats WHERE match_id = ?",
                [mid],
            )
            out["player_stats_count"] = int(total or 0)
            out["player_stats"] = [_row_to_dict(r) for _, r in ps.iterrows()]
            if out["player_stats"]:
                any_rows = True

    if want_all or include == "momentum":
        if db.table_empty("sofascore_match_momentum"):
            out["momentum"] = []
        else:
            mm = db.query(
                "SELECT * FROM sofascore_match_momentum WHERE match_id = ?",
                [mid],
            )
            out["momentum"] = [_row_to_dict(r) for _, r in mm.iterrows()]
            if out["momentum"]:
                any_rows = True

    if not any_rows:
        return missing_source_error(
            f"SofaScore match data for id {mid}",
            "python -m collect_data --sofascore-matches-only",
        )

    return out


def tool_get_club_elo(args: dict) -> dict:
    """Latest ClubElo global ratings + upcoming fixtures (from collect_clubelo)."""
    team = args.get("team", "")
    if not team:
        return missing_param_error("team")

    ctx = _clubelo_team_context(str(team))
    if not ctx:
        return missing_source_error(
            f"ClubElo entry for {team!r}",
            "python -m collect_data (include ClubElo step) or check spelling.",
        )

    out: dict = {"team_query": team, **ctx}
    be = get_backend()
    if not db.table_empty("clubelo_fixtures"):
        try:
            tlow = f"%{team.lower()}%"
            hits = db.query(
                """
                SELECT * FROM clubelo_fixtures
                WHERE lower(CAST(home_team AS VARCHAR)) LIKE ?
                   OR lower(CAST(away_team AS VARCHAR)) LIKE ?
                LIMIT 15
                """,
                [tlow, tlow],
            )
            out["upcoming_fixtures_sample"] = [_row_to_dict(r) for _, r in hits.iterrows()]
        except Exception as e:
            out["fixtures_error"] = str(e)

    return out


def tool_get_player_history(args: dict) -> dict:
    name = args.get("name", "")
    history_type = args.get("type", "form")
    season = args.get("season")
    league = args.get("league")
    limit = int(args.get("limit", 50))

    if history_type != "form":
        return invalid_param_value_error(
            "type must be 'form' (Understat per-match history). "
            "Current Transfermarkt value and contract: use get_player."
        )

    if db.table_empty("understat_rosters"):
        return missing_source_error(
            "Understat roster (match-level) data",
            "python -m collect_data --understat-matches-only",
        )

    base_clauses = ["lower(CAST(player AS VARCHAR)) LIKE ?"]
    params: list = [f"%{name.lower()}%"]
    if season:
        base_clauses.append("season = ?")
        params.append(season)
    if league:
        base_clauses.append("lower(league) LIKE ?")
        params.append(f"%{league.lower()}%")
    where_base = " AND ".join(base_clauses)
    if db.table_empty("understat_match_info"):
        player_rows = db.query(
            f"SELECT * FROM understat_rosters WHERE {where_base}",
            params,
        )
    else:
        alias_clauses = [
            c.replace("player", "r.player")
            .replace("season", "r.season")
            .replace("league", "r.league")
            for c in base_clauses
        ]
        where_alias = " AND ".join(alias_clauses)
        player_rows = db.query(
            f"""
            SELECT r.*, i.home_team, i.away_team, i.datetime, i.home_goals, i.away_goals
            FROM understat_rosters r
            LEFT JOIN understat_match_info i ON r.match_id = i.match_id
            WHERE {where_alias}
            """,
            params,
        )
    if player_rows.empty:
        return _player_not_found("match-level rows for player", name)

    return {
        "player": name,
        "type": "form",
        "records": len(player_rows),
        "matches": [_row_to_dict(r) for _, r in player_rows.head(limit).iterrows()],
    }


def _coverage_pct(series: pd.Series) -> int:
    """Return 0–100 coverage for one key_stat column within a season slice."""
    n = len(series)
    if n == 0:
        return 0
    if (
        series.dtype == object
        or pd.api.types.is_string_dtype(series.dtype)
        or not pd.api.types.is_numeric_dtype(series.dtype)
    ):
        return int(100 * series.notna().sum() / n)
    numeric = pd.to_numeric(series, errors="coerce")
    return int(100 * (numeric.fillna(0) > 0).sum() / n)


def tool_data_status(args: dict) -> dict:
    del args  # unused; schema allows empty object
    df = get_unified()
    be = get_backend()

    raw_counts = {
        "understat_league_tables": len(be.list_raw_glob("understat_league_table__*.parquet")),
        "understat_match_info": len(be.list_raw_glob("understat_match_info__*.parquet")),
        "understat_match_shots": len(be.list_raw_glob("understat_match_shots__*.parquet")),
        "understat_rosters": len(be.list_raw_glob("understat_rosters__*.parquet")),
        "sofascore_match_shots": len(be.list_raw_glob("sofascore_match_shots__*.parquet")),
        "sofascore_match_team_stats": len(be.list_raw_glob("sofascore_match_team_stats__*.parquet")),
        "sofascore_match_player_stats": len(
            be.list_raw_glob("sofascore_match_player_stats__*.parquet")
        ),
        "sofascore_match_momentum": len(be.list_raw_glob("sofascore_match_momentum__*.parquet")),
        "sofascore_match_info": len(be.list_raw_glob("sofascore_match_info__*.parquet")),
        "clubelo_global": len(be.list_raw_glob("clubelo__global__*.parquet")),
        "clubelo_fixtures": len(be.list_raw_glob("clubelo__fixtures__*.parquet")),
        "transfermarkt_profiles": len(be.list_raw_glob("transfermarkt__*.parquet")),
    }

    fresh = freshness_summary(be)
    manifest_meta = manifest_summary(be)

    if df.empty:
        out = {
            "status": "NO DATA",
            "message": "No unified player table is loaded.",
            "hint": "Run: python -m collect_data",
            "raw_files": raw_counts,
        }
        out.update(fresh)
        out.update(manifest_meta)
        return out

    status: dict = {
        "status": "OK",
        "rows": len(df),
        "columns": len(df.columns),
        "leagues": sorted(df["league"].unique().tolist()) if "league" in df.columns else [],
        "seasons": sorted(df["season"].unique().tolist()) if "season" in df.columns else [],
        "raw_files": raw_counts,
    }
    status.update(fresh)
    status.update(manifest_meta)

    key_stats = [
        "goals",
        "xg",
        "npxg",
        "xag",
        "tackles_won",
        "interceptions",
        "aerials_won_pct",
        "pass_completion_pct",
        "sofascore_rating",
        "market_value_eur",
        "contract_expiration",
    ]
    coverage: dict = {}
    if "season" in df.columns:
        for season in sorted(df["season"].unique()):
            s = df[df["season"] == season]
            cov: dict = {"players": len(s)}
            for stat in key_stats:
                if stat in s.columns:
                    cov[stat] = f"{_coverage_pct(s[stat])}%"
            coverage[season] = cov
    status["coverage"] = coverage
    status["query_engine"] = "duckdb"
    status["analytics_views"] = {
        name: int(db.query_scalar(f"SELECT count(*) FROM {name}") or 0)
        for name in (
            "player_match_log",
            "player_form_profile",
            "team_season_stats",
            "player_shot_profile",
            "match_index",
        )
    }

    return status


def tool_get_player_match_log(args: dict) -> dict:
    """Per-match SofaScore stats for one player (from player_match_log view)."""
    name = args.get("name", "")
    if not name:
        return missing_param_error("name")
    season = args.get("season")
    league = args.get("league")
    team = args.get("team")
    limit = int(args.get("limit", 20))
    home_only = args.get("home_only")
    away_only = args.get("away_only")

    if db.table_empty("player_match_log"):
        return missing_source_error(
            "SofaScore match-level player data",
            "python -m collect_data --sofascore-matches-only",
        )

    clauses = ["lower(player_name) LIKE ?"]
    params: list[Any] = [f"%{name.lower()}%"]
    if season:
        clauses.append("season = ?")
        params.append(season)
    if league:
        clauses.append("lower(league) LIKE ?")
        params.append(f"%{league.lower()}%")
    if team:
        clauses.append("lower(team) LIKE ?")
        params.append(f"%{team.lower()}%")
    if home_only:
        clauses.append("is_home = true")
    if away_only:
        clauses.append("COALESCE(is_home, false) = false")

    rows = db.query(
        f"""
        SELECT * FROM player_match_log
        WHERE {' AND '.join(clauses)}
        ORDER BY match_id DESC
        LIMIT ?
        """,
        [*params, limit],
    )
    if rows.empty:
        return _player_not_found("match log for player", name)

    return {
        "player": name,
        "matches_returned": len(rows),
        "match_log": [_row_to_dict(r) for _, r in rows.iterrows()],
    }


def tool_get_player_form(args: dict) -> dict:
    """Aggregated form metrics from match-level SofaScore ratings."""
    name = args.get("name", "")
    if not name:
        return missing_param_error("name")
    season = args.get("season")
    league = args.get("league")
    team = args.get("team")
    limit = int(args.get("limit", 10))

    if db.table_empty("player_form_profile"):
        return missing_source_error(
            "Player form aggregates (requires SofaScore match player stats)",
            "python -m collect_data --sofascore-matches-only",
        )

    clauses = ["lower(player_name) LIKE ?"]
    params: list[Any] = [f"%{name.lower()}%"]
    if season:
        clauses.append("season = ?")
        params.append(season)
    if league:
        clauses.append("lower(league) LIKE ?")
        params.append(f"%{league.lower()}%")
    if team:
        clauses.append("lower(team) LIKE ?")
        params.append(f"%{team.lower()}%")

    rows = db.query(
        f"""
        SELECT * FROM player_form_profile
        WHERE {' AND '.join(clauses)}
        ORDER BY season DESC, matches_played DESC
        LIMIT ?
        """,
        [*params, limit],
    )
    if rows.empty:
        return _player_not_found("form profile for player", name)

    # Last N match ratings for trend
    last_matches = pd.DataFrame()
    if not db.table_empty("player_match_log"):
        last_matches = db.query(
            f"""
            SELECT match_id, rating, goals, assists, xg, opponent, is_home, team
            FROM player_match_log
            WHERE {' AND '.join(clauses)}
              AND rating IS NOT NULL AND rating > 0
            ORDER BY match_id DESC
            LIMIT 5
            """,
            params,
        )

    out: dict = {
        "player": name,
        "profiles": [_row_to_dict(r) for _, r in rows.iterrows()],
    }
    if not last_matches.empty:
        out["last_5_matches"] = [_row_to_dict(r) for _, r in last_matches.iterrows()]
        out["last_5_avg_rating"] = round(float(last_matches["rating"].mean()), 3)
    return out


def tool_get_team_stats(args: dict) -> dict:
    """Aggregated team season stats from SofaScore match team data."""
    team = args.get("team", "")
    if not team:
        return missing_param_error("team")
    season = args.get("season")
    league = args.get("league")
    limit = int(args.get("limit", 5))

    if db.table_empty("team_season_stats"):
        return missing_source_error(
            "Team season aggregates (SofaScore match team stats)",
            "python -m collect_data --sofascore-matches-only",
        )

    clauses = ["lower(team) LIKE ?"]
    params: list[Any] = [f"%{team.lower()}%"]
    if season:
        clauses.append("season = ?")
        params.append(season)
    if league:
        clauses.append("lower(league) LIKE ?")
        params.append(f"%{league.lower()}%")

    rows = db.query(
        f"""
        SELECT * FROM team_season_stats
        WHERE {' AND '.join(clauses)}
        ORDER BY season DESC, matches DESC
        LIMIT ?
        """,
        [*params, limit],
    )
    if rows.empty:
        return not_found_error("team stats for", team)

    # Attach ClubElo context when available
    result: dict = {
        "team_query": team,
        "stats": [_row_to_dict(r) for _, r in rows.iterrows()],
    }
    ce = _clubelo_team_context(team)
    if ce:
        result["clubelo"] = ce
    return result


def tool_compare_teams(args: dict) -> dict:
    """Side-by-side team season aggregates for two or more clubs."""
    names = args.get("names", [])
    if not names or len(names) < 2:
        return missing_param_error("names (list of at least 2 team names)")
    season = args.get("season")
    league = args.get("league")

    if db.table_empty("team_season_stats"):
        return missing_source_error(
            "Team season aggregates",
            "python -m collect_data --sofascore-matches-only",
        )

    comparisons = []
    for team_name in names:
        clauses = ["lower(team) LIKE ?"]
        params: list[Any] = [f"%{str(team_name).lower()}%"]
        if season:
            clauses.append("season = ?")
            params.append(season)
        if league:
            clauses.append("lower(league) LIKE ?")
            params.append(f"%{league.lower()}%")
        hit = db.query(
            f"""
            SELECT * FROM team_season_stats
            WHERE {' AND '.join(clauses)}
            ORDER BY season DESC
            LIMIT 1
            """,
            params,
        )
        if hit.empty:
            comparisons.append({"team": team_name, **not_found_error("team", team_name)})
        else:
            row = hit.iloc[0]
            d = _row_to_dict(row)
            d["team_query"] = team_name
            comparisons.append(d)

    return {"comparisons": comparisons}


def tool_get_player_shot_map(args: dict) -> dict:
    """Shot locations and metadata for a player (SofaScore match shots)."""
    name = args.get("name", "")
    if not name:
        return missing_param_error("name")
    season = args.get("season")
    league = args.get("league")
    limit = int(args.get("limit", 100))

    if db.table_empty("sofascore_match_shots"):
        return missing_source_error(
            "SofaScore shot map data",
            "python -m collect_data --sofascore-matches-only",
        )

    clauses = ["lower(player_name) LIKE ?"]
    params: list[Any] = [f"%{name.lower()}%"]
    if season:
        clauses.append("season = ?")
        params.append(season)
    if league:
        clauses.append("lower(league) LIKE ?")
        params.append(f"%{league.lower()}%")

    shots = db.query(
        f"""
        SELECT match_id, player_name, minute, shot_type, situation, body_part,
               xg, xgot, player_x, player_y, goal_mouth_x, goal_mouth_y, league, season
        FROM sofascore_match_shots
        WHERE {' AND '.join(clauses)}
        ORDER BY match_id DESC, minute DESC
        LIMIT ?
        """,
        [*params, limit],
    )
    if shots.empty:
        return _player_not_found("shots for player", name)

    profile = pd.DataFrame()
    if not db.table_empty("player_shot_profile"):
        profile = db.query(
            f"""
            SELECT * FROM player_shot_profile
            WHERE {' AND '.join(clauses)}
            ORDER BY season DESC
            LIMIT 3
            """,
            params,
        )

    return {
        "player": name,
        "shots_returned": len(shots),
        "shots": [_row_to_dict(r) for _, r in shots.iterrows()],
        "season_profile": [_row_to_dict(r) for _, r in profile.iterrows()] if not profile.empty else [],
    }
