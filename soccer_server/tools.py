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
    _row_to_dict,
    _safe,
    collapse_player_results,
    collapse_team_season_results,
    filter_by_position_code,
    is_valid_sort_value,
    resolve_unified_match_id,
    suggest_similar_players,
)
from soccer_server.output_schema import (
    eafc_grouped,
    serialize_eafc_row,
    serialize_player_match_row,
    serialize_player_row,
    serialize_shot_row,
    serialize_team_match_row,
    serialize_team_season_row,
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


def _unified_match_missing() -> dict:
    return missing_source_error(
        "Unified match data",
        "python -m collect_data --rebuild-only (runs build_unified_matches)",
    )


def _resolve_match_from_args(args: dict) -> tuple[int | None, str, dict | None]:
    """Return (match_id, lookup_method, error_dict)."""
    user_mid = args.get("match_id")
    home_q = args.get("home_team")
    away_q = args.get("away_team")
    league_f = args.get("league")
    season_f = args.get("season")

    if user_mid is not None:
        return int(user_mid), "match_id", None
    if not home_q or not away_q:
        return None, "", missing_param_error("home_team and away_team (or match_id)")
    resolved = resolve_unified_match_id(
        str(home_q),
        str(away_q),
        league=league_f,
        season=season_f,
    )
    if resolved is None:
        return (
            None,
            "",
            generic_error(
                f"No match found for {home_q!r} vs {away_q!r}.",
                hint="Check spelling, season, and league. Run collect_data if data is missing.",
            ),
        )
    return resolved, "team_names", None


def _match_fixture_meta(mid: int) -> dict:
    """Fixture header from unified_team_match (one row)."""
    rows = db.query(
        """
        SELECT match_id, home_team, away_team, league, season, match_date, round,
               home_score, away_score
        FROM unified_team_match
        WHERE match_id = ? AND upper(CAST(period AS VARCHAR)) = 'ALL'
        LIMIT 1
        """,
        [mid],
    )
    if rows.empty:
        return {"match_id": mid}
    r = rows.iloc[0]
    return {
        "match_id": int(mid),
        "home_team": r.get("home_team"),
        "away_team": r.get("away_team"),
        "league": r.get("league"),
        "season": r.get("season"),
        "match_date": r.get("match_date"),
        "round": r.get("round"),
        "home_score": _safe(r.get("home_score")),
        "away_score": _safe(r.get("away_score")),
    }


def tool_get_match(args: dict) -> dict:
    """Lean match overview: two curated team stat objects (ALL period)."""
    if db.table_empty("unified_team_match"):
        return _unified_match_missing()

    mid, lookup_method, err = _resolve_match_from_args(args)
    if err:
        return err
    assert mid is not None

    trows = db.query(
        """
        SELECT * FROM unified_team_match
        WHERE match_id = ? AND upper(CAST(period AS VARCHAR)) = 'ALL'
        ORDER BY is_home DESC
        """,
        [mid],
    )
    if trows.empty:
        return not_found_error("match stats", str(mid))

    out = _match_fixture_meta(mid)
    out["lookup_method"] = lookup_method
    out["team_stats"] = [serialize_team_match_row(r) for _, r in trows.iterrows()]
    return out


def tool_get_sofascore_match(args: dict) -> dict:
    """Legacy alias — redirects to lean ``get_match`` (not registered on MCP)."""
    return tool_get_match(args)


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
    """Legacy alias — use ``get_player_match_stats`` with a date/round window."""
    history_type = args.get("type", "form")
    if history_type != "form":
        return invalid_param_value_error(
            "type must be 'form'. Current Transfermarkt value and contract: use get_player."
        )
    return tool_get_player_match_stats(args)


def _compute_player_match_summary(rows: pd.DataFrame) -> dict:
    """Server-side form aggregates over windowed match rows (§2.12)."""
    if rows.empty:
        return {}
    ratings = pd.to_numeric(rows["rating"], errors="coerce").dropna()
    ratings = ratings[ratings > 0]
    goals = pd.to_numeric(rows.get("goals", pd.Series(dtype=float)), errors="coerce").fillna(0)
    assists = pd.to_numeric(rows.get("assists", pd.Series(dtype=float)), errors="coerce").fillna(0)
    xg = pd.to_numeric(rows.get("xg", pd.Series(dtype=float)), errors="coerce").fillna(0)

    summary: dict = {
        "matches": len(rows),
        "goals": int(goals.sum()),
        "assists": int(assists.sum()),
        "xg": round(float(xg.sum()), 1),
    }
    if not ratings.empty:
        summary["avg_rating"] = round(float(ratings.mean()), 1)
        summary["rating_std"] = round(float(ratings.std()), 2) if len(ratings) > 1 else 0.0
        summary["matches_rated_7_plus"] = int((ratings >= 7).sum())
    if "is_home" in rows.columns:
        home = rows[rows["is_home"] == True]  # noqa: E712
        away = rows[rows["is_home"] == False]  # noqa: E712
        summary["home_matches"] = len(home)
        summary["away_matches"] = len(away)
    return summary


def _player_match_window_clauses(args: dict) -> tuple[list[str], list[Any], dict | None]:
    """Build SQL filters for unified_player_match window; error if window missing."""
    match_days = args.get("match_days")
    start_date = args.get("start_date")
    end_date = args.get("end_date")
    has_days = match_days is not None and len(match_days) > 0
    has_range = bool(start_date and end_date)
    if not has_days and not has_range:
        return [], [], missing_param_error(
            "match_days (array) or start_date + end_date — required to window match-level data"
        )
    clauses: list[str] = []
    params: list[Any] = []
    if has_days:
        placeholders = ", ".join("?" for _ in match_days)
        clauses.append(f"CAST(round AS VARCHAR) IN ({placeholders})")
        params.extend([str(d) for d in match_days])
    if has_range:
        clauses.append("match_date >= ? AND match_date <= ?")
        params.extend([str(start_date), str(end_date)])
    return clauses, params, None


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
    """Legacy alias — use ``get_player_match_stats``."""
    return tool_get_player_match_stats(args)


def tool_get_player_match_stats(args: dict) -> dict:
    """ONE player across a window of matches (player-centric, §2.9)."""
    name = args.get("name", "")
    if not name:
        return missing_param_error("name")
    if db.table_empty("unified_player_match"):
        return _unified_match_missing()

    season = args.get("season")
    league = args.get("league")
    team = args.get("team")
    limit = int(args.get("limit", 20))
    include_summary = bool(args.get("include_summary", False))
    summary_only = bool(args.get("summary_only", False))

    window_clauses, window_params, win_err = _player_match_window_clauses(args)
    if win_err:
        return win_err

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
    clauses.extend(window_clauses)
    params.extend(window_params)

    rows = db.query(
        f"""
        SELECT * FROM unified_player_match
        WHERE {' AND '.join(clauses)}
        ORDER BY match_date DESC NULLS LAST, match_id DESC
        LIMIT ?
        """,
        [*params, limit],
    )
    if rows.empty:
        return _player_not_found("match stats for player", name)

    resolved_name = str(rows.iloc[0].get("player_name", name))
    out: dict = {"player": resolved_name, "matches_returned": len(rows)}
    if include_summary or summary_only:
        out["summary"] = _compute_player_match_summary(rows)
    if not summary_only:
        out["matches"] = [serialize_player_match_row(r) for _, r in rows.iterrows()]
    return out


def tool_get_match_player_stats(args: dict) -> dict:
    """ALL players in ONE match (match-centric, §2.19)."""
    if db.table_empty("unified_player_match"):
        return _unified_match_missing()

    mid, lookup_method, err = _resolve_match_from_args(args)
    if err:
        return err
    assert mid is not None

    player_filter = args.get("player")
    clauses = ["match_id = ?"]
    params: list[Any] = [mid]
    if player_filter:
        clauses.append("lower(player_name) LIKE ?")
        params.append(f"%{str(player_filter).lower()}%")

    rows = db.query(
        f"""
        SELECT * FROM unified_player_match
        WHERE {' AND '.join(clauses)}
        ORDER BY minutes_played DESC NULLS LAST, rating DESC NULLS LAST
        """,
        params,
    )
    if rows.empty:
        if player_filter:
            return not_found_error("player in match", str(player_filter))
        return not_found_error("player stats for match", str(mid))

    out = _match_fixture_meta(mid)
    out["lookup_method"] = lookup_method
    out["players_returned"] = len(rows)
    out["players"] = [serialize_player_match_row(r) for _, r in rows.iterrows()]
    return out


def tool_get_match_shots(args: dict) -> dict:
    """Shot map for ONE match; optional ``player`` filter (§2.18)."""
    if db.table_empty("unified_match_shots"):
        return _unified_match_missing()

    mid, lookup_method, err = _resolve_match_from_args(args)
    if err:
        return err
    assert mid is not None

    player_filter = args.get("player")
    clauses = ["match_id = ?"]
    params: list[Any] = [mid]
    if player_filter:
        clauses.append("lower(player_name) LIKE ?")
        params.append(f"%{str(player_filter).lower()}%")

    shots = db.query(
        f"""
        SELECT * FROM unified_match_shots
        WHERE {' AND '.join(clauses)}
        ORDER BY minute ASC NULLS LAST
        """,
        params,
    )

    out = _match_fixture_meta(mid)
    out["lookup_method"] = lookup_method
    out["shots_returned"] = len(shots)
    out["shots"] = [serialize_shot_row(r) for _, r in shots.iterrows()]
    return out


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


def _compare_team_subjects_from_args(args: dict) -> list[dict]:
    subjects = args.get("subjects")
    if subjects:
        return list(subjects)
    names = args.get("names") or []
    season = args.get("season")
    league = args.get("league")
    return [{"team": n, "season": season, "league": league} for n in names]


def tool_get_team_stats(args: dict) -> dict:
    """Team season stats + standings from ``unified_team_season`` (§2.13)."""
    team = args.get("team", "")
    if not team:
        return missing_param_error("team")
    season = args.get("season")
    league = args.get("league")
    breakdown = bool(args.get("breakdown", False))

    if db.table_empty("unified_team_season"):
        return missing_source_error(
            "Unified team season stats",
            "python -m collect_data --rebuild-only",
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
        SELECT * FROM unified_team_season
        WHERE {' AND '.join(clauses)}
        ORDER BY season DESC, matches DESC
        """,
        params,
    )
    if rows.empty:
        return not_found_error("team stats for", team)

    collapsed = collapse_team_season_results(rows, breakdown=breakdown)
    result: dict = {
        "team_query": team,
        "count": len(collapsed),
        "stats": [serialize_team_season_row(r) for _, r in collapsed.iterrows()],
    }
    ce = _clubelo_team_context(team)
    if ce:
        result["clubelo"] = ce
    return result


def tool_compare_teams(args: dict) -> dict:
    """Side-by-side team season blocks; each subject may use a different season (§2.14)."""
    subjects = _compare_team_subjects_from_args(args)
    if len(subjects) < 2:
        return missing_param_error("subjects (at least 2) or names (legacy)")

    if db.table_empty("unified_team_season"):
        return missing_source_error(
            "Unified team season stats",
            "python -m collect_data --rebuild-only",
        )

    comparisons = []
    for sub in subjects:
        team_name = sub.get("team") or sub.get("name")
        if not team_name:
            comparisons.append({"error_code": "INVALID_PARAM", "error": "Each subject needs a team."})
            continue
        clauses = ["lower(team) LIKE ?"]
        params: list[Any] = [f"%{str(team_name).lower()}%"]
        if sub.get("season"):
            clauses.append("season = ?")
            params.append(sub["season"])
        if sub.get("league"):
            clauses.append("lower(league) LIKE ?")
            params.append(f"%{str(sub['league']).lower()}%")
        hit = db.query(
            f"""
            SELECT * FROM unified_team_season
            WHERE {' AND '.join(clauses)}
            ORDER BY season DESC
            """,
            params,
        )
        if hit.empty:
            comparisons.append({"team_query": team_name, **not_found_error("team", team_name)})
            continue
        row = collapse_team_season_results(hit, breakdown=False).iloc[0]
        d = serialize_team_season_row(row)
        d["team_query"] = team_name
        ce = _clubelo_team_context(str(team_name))
        if ce:
            d["clubelo"] = ce
        comparisons.append(d)

    return {"comparisons": comparisons}


def tool_get_player_shot_map(args: dict) -> dict:
    """Legacy per-match shots — use ``get_match_shots`` with home_team, away_team, season, player."""
    home = args.get("home_team")
    away = args.get("away_team")
    season = args.get("season")
    if home and away and season:
        return tool_get_match_shots(
            {
                "home_team": home,
                "away_team": away,
                "season": season,
                "league": args.get("league"),
                "player": args.get("name"),
            }
        )
    return generic_error(
        "get_player_shot_map is deprecated. Use get_match_shots with home_team, away_team, season, and player.",
        hint="Season-wide shot maps are not supported; specify one match.",
    )
