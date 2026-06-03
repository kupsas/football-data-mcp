"""Build unified match-level parquets (player-match, team-match, team-season, shots)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from collect_data.config import SEASON_TOTAL_LEAGUE
from collect_data.storage import get_backend, load_parquets

log = logging.getLogger(__name__)

SENTINEL = -1

# Understat-only season stats — must not appear in public match outputs (§1.11).
UNDERSTAT_ONLY_COLS = frozenset({"npxg", "xg_chain", "xg_buildup", "npxgd", "xpts"})

# SofaScore API keys → curated team-match stat columns (ALL-period headline stats).
TEAM_STAT_KEY_MAP: dict[str, str] = {
    "ballPossession": "ball_possession",
    "expectedGoals": "expected_goals",
    "bigChanceCreated": "big_chances",
    "totalShotsOnGoal": "total_shots",
    "goalkeeperSaves": "goalkeeper_saves",
}

# CamelCase player fields → snake_case (subset used in match player parquets).
PLAYER_COLUMN_RENAMES: dict[str, str] = {
    "goalAssist": "assists",
    "expectedGoals": "xg",
    "expectedGoalsOnTarget": "xgot",
    "expectedAssists": "xa",
    "minutesPlayed": "minutes_played",
    "totalPass": "total_passes",
    "accuratePass": "accurate_passes",
    "totalShots": "total_shots",
    "onTargetScoringAttempt": "shots_on_target",
    "possessionLostCtrl": "possession_lost",
    "duelWon": "duels_won",
    "duelLost": "duels_lost",
    "wasFouled": "was_fouled",
    "teamName": "team",
}

PLAYER_CRUFT_COLS = frozenset({
    "firstName", "lastName", "slug", "shortName", "userCount", "gender",
    "country", "height", "marketValueCurrency", "dateOfBirthTimestamp",
    "proposedMarketValueRaw", "fieldTranslations", "sofascoreId", "shirtNumber",
    "jerseyNumber", "compareCode", "statisticsType", "valueType", "renderType",
    "homeTotal", "awayTotal", "home", "away", "name", "0",
})

# Goalkeeper-only stats (dropped for outfielders; position != G).
GK_STAT_COLS = frozenset({
    "saves", "punches", "runs_out", "runs_out_successful", "high_claims",
    "crosses_not_claimed", "goal_kicks", "goals_conceded", "goals_conceded_inside_box",
    "goals_conceded_outside_box", "goals_prevented", "clean_sheets", "pens_saved",
    "pens_faced", "saved_shots_inside_box", "saved_shots_outside_box",
    "saves_parried", "save_percentage",
})

PLAYER_KEEP_COLS = frozenset({
    "match_id", "player_id", "player_name", "team", "team_id", "is_home", "position",
    "substitute", "minutes_played", "rating", "xg", "xgot", "xa", "goals", "assists",
    "total_shots", "shots_on_target", "total_passes", "accurate_passes", "touches",
    "possession_lost", "duels_won", "duels_lost", "fouls", "was_fouled",
    "league", "season", "match_date", "round", "home_team", "away_team",
    "home_score", "away_score",
})

RATE_COLS = frozenset({"rating"})

SHOTS_NO_ROUND_COLS = frozenset({
    "xg", "xgot", "player_x", "player_y", "goal_mouth_x", "goal_mouth_y",
})


def _load_match_info() -> pd.DataFrame:
    return load_parquets("sofascore_match_info__*.parquet")


def _join_match_info(df: pd.DataFrame, info: pd.DataFrame) -> pd.DataFrame:
    if df.empty or info.empty:
        return df
    meta_cols = [
        "match_id", "match_date", "round", "home_team", "away_team",
        "home_score", "away_score",
    ]
    meta = info[meta_cols + ["league", "season"]].drop_duplicates(subset=["match_id"])
    join_keys = ["match_id", "league", "season"]
    # Drop fixture columns already on df (e.g. team-match pivot) so merge does not
    # create home_team_x / home_team_y duplicates.
    overlap = [c for c in meta_cols if c in df.columns and c != "match_id"]
    base = df.drop(columns=overlap, errors="ignore")
    if all(k in base.columns for k in join_keys):
        return base.merge(meta, on=join_keys, how="left")
    return base.merge(
        meta.drop(columns=["league", "season"], errors="ignore"),
        on="match_id",
        how="left",
    )


def _drop_understat_only(df: pd.DataFrame) -> pd.DataFrame:
    drop = [c for c in df.columns if c in UNDERSTAT_ONLY_COLS]
    return df.drop(columns=drop, errors="ignore")


def _round_dataframe(df: pd.DataFrame, *, exclude: frozenset[str] = frozenset()) -> pd.DataFrame:
    out = df.copy()
    for col in out.select_dtypes(include="number").columns:
        if col in exclude:
            continue
        out[col] = pd.to_numeric(out[col], errors="coerce").round(1)
    return out


def _finalize_numeric_policy(df: pd.DataFrame, *, skip_fill: frozenset[str] = frozenset()) -> pd.DataFrame:
    """Counts → 0; rate cols keep null; then 1-dp rounding (§1.15 / §1.4)."""
    out = _drop_understat_only(df)
    numeric = out.select_dtypes(include="number").columns
    for col in numeric:
        if col in skip_fill or col in RATE_COLS:
            continue
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0)
    return _round_dataframe(out, exclude=skip_fill | RATE_COLS)


def _coalesce_duplicate_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Merge ``rating`` / ``rating_1``-style duplicates by first non-null across suffix variants."""
    out = df.copy()
    bases: dict[str, list[str]] = {}
    for col in list(out.columns):
        if col.endswith("_1") or col.endswith("_2"):
            base = col.rsplit("_", 1)[0]
            bases.setdefault(base, []).append(col)
        else:
            bases.setdefault(col, []).append(col)

    for base, cols in bases.items():
        if len(cols) <= 1:
            continue
        if base in out.columns and base not in cols:
            cols = [base] + cols
        series = out[cols[0]].copy()
        for c in cols[1:]:
            series = series.combine_first(out[c])
        out[base] = series
        drop_extra = [c for c in cols if c != base]
        out = out.drop(columns=drop_extra, errors="ignore")
    return out


def _curate_player_match(raw: pd.DataFrame, info: pd.DataFrame) -> pd.DataFrame:
    if raw.empty:
        return raw

    df = raw.rename(columns={k: v for k, v in PLAYER_COLUMN_RENAMES.items() if k in raw.columns})
    if "teamId" in df.columns and "team_id" not in df.columns:
        df = df.rename(columns={"teamId": "team_id"})
    df = _coalesce_duplicate_columns(df)

    drop_cols = [c for c in df.columns if c in PLAYER_CRUFT_COLS]
    df = df.drop(columns=drop_cols, errors="ignore")

    # Position-aware: strip GK-only columns for non-goalkeepers.
    if "position" in df.columns:
        pos = df["position"].astype(str).str.upper()
        is_gk = pos.str.startswith("G")
        gk_present = [c for c in GK_STAT_COLS if c in df.columns]
        if gk_present:
            df.loc[~is_gk, gk_present] = np.nan

    optional_stats = {
        "key_passes", "tackles", "interceptions", "clearances", "blocked_shots",
        "dribbles", "big_chances_missed", "aerial_won", "aerial_lost",
    }
    cols = list(
        dict.fromkeys(
            [c for c in df.columns if c in PLAYER_KEEP_COLS]
            + [c for c in df.columns if c in optional_stats]
        )
    )
    if not cols:
        cols = [c for c in df.columns if c not in PLAYER_CRUFT_COLS and not str(c).endswith("_1")]
    df = df[cols]

    df = _join_match_info(df, info)
    df = _finalize_numeric_policy(df)
    if "player_id" in df.columns and "match_id" in df.columns:
        df = df.drop_duplicates(subset=["player_id", "match_id"], keep="first")
    return df.sort_values(
        [c for c in ["league", "season", "match_date", "match_id", "player_name"] if c in df.columns]
    ).reset_index(drop=True)


def _team_long_to_wide(team_raw: pd.DataFrame) -> pd.DataFrame:
    """Pivot long SofaScore team stats → one row per (match, team, period)."""
    if team_raw.empty:
        return team_raw

    need = {"match_id", "period", "key", "homeValue", "awayValue", "home_team", "away_team"}
    if not need.issubset(team_raw.columns):
        log.warning("Team match raw missing columns for pivot: %s", need - set(team_raw.columns))
        return pd.DataFrame()

    keys = team_raw["key"].astype(str)
    team_raw = team_raw[keys.isin(TEAM_STAT_KEY_MAP)].copy()
    if team_raw.empty:
        return pd.DataFrame()

    home = team_raw.assign(
        team=team_raw["home_team"],
        is_home=True,
        stat_value=pd.to_numeric(team_raw["homeValue"], errors="coerce"),
    )
    away = team_raw.assign(
        team=team_raw["away_team"],
        is_home=False,
        stat_value=pd.to_numeric(team_raw["awayValue"], errors="coerce"),
    )
    long = pd.concat([home, away], ignore_index=True)
    long["stat_name"] = long["key"].map(TEAM_STAT_KEY_MAP)

    idx = ["match_id", "team", "is_home", "period", "league", "season", "home_team", "away_team"]
    idx = [c for c in idx if c in long.columns]
    wide = (
        long.pivot_table(index=idx, columns="stat_name", values="stat_value", aggfunc="first")
        .reset_index()
    )
    wide.columns.name = None
    return wide


def _curate_team_match(raw: pd.DataFrame, info: pd.DataFrame) -> pd.DataFrame:
    wide = _team_long_to_wide(raw)
    if wide.empty:
        return wide
    wide = _join_match_info(wide, info)
    return _finalize_numeric_policy(wide)


def _standings_from_info(info: pd.DataFrame) -> pd.DataFrame:
    if info.empty:
        return pd.DataFrame()

    home = info.assign(
        team=info["home_team"],
        goals_for=info["home_score"],
        goals_against=info["away_score"],
    )
    away = info.assign(
        team=info["away_team"],
        goals_for=info["away_score"],
        goals_against=info["home_score"],
    )
    per = pd.concat([home, away], ignore_index=True)
    per["goals_for"] = pd.to_numeric(per["goals_for"], errors="coerce")
    per["goals_against"] = pd.to_numeric(per["goals_against"], errors="coerce")
    per["goal_difference"] = per["goals_for"] - per["goals_against"]
    per["win"] = (per["goal_difference"] > 0).astype(int)
    per["draw"] = (per["goal_difference"] == 0).astype(int)
    per["loss"] = (per["goal_difference"] < 0).astype(int)
    per["points"] = per["win"] * 3 + per["draw"]

    agg = per.groupby(["team", "league", "season"], as_index=False).agg(
        matches=("match_id", "count"),
        wins=("win", "sum"),
        draws=("draw", "sum"),
        losses=("loss", "sum"),
        goals_for=("goals_for", "sum"),
        goals_against=("goals_against", "sum"),
        goal_difference=("goal_difference", "sum"),
        points=("points", "sum"),
    )
    for col in ("wins", "draws", "losses", "goals_for", "goals_against", "goal_difference", "points"):
        agg[col] = agg[col].astype(int)
    return agg


def _team_season_from_match_stats(team_match: pd.DataFrame) -> pd.DataFrame:
    """Season averages from ALL-period team-match rows."""
    if team_match.empty:
        return pd.DataFrame()
    tm = team_match[team_match["period"].astype(str).str.upper() == "ALL"].copy()
    if tm.empty:
        return pd.DataFrame()

    if "expected_goals" in tm.columns:
        home = (
            tm.loc[tm["is_home"], ["match_id", "league", "season", "expected_goals"]]
            .rename(columns={"expected_goals": "home_xg"})
        )
        away = (
            tm.loc[~tm["is_home"], ["match_id", "league", "season", "expected_goals"]]
            .rename(columns={"expected_goals": "away_xg"})
        )
        mx = home.merge(away, on=["match_id", "league", "season"], how="outer")
        tm = tm.merge(mx, on=["match_id", "league", "season"], how="left")
        tm["xg_against"] = np.where(tm["is_home"], tm["away_xg"], tm["home_xg"])

    agg_spec: dict[str, tuple[str, str]] = {"matches": ("match_id", "nunique")}
    if "expected_goals" in tm.columns:
        agg_spec["avg_xg_for"] = ("expected_goals", "mean")
        agg_spec["avg_xg_against"] = ("xg_against", "mean")
    if "ball_possession" in tm.columns:
        agg_spec["avg_possession"] = ("ball_possession", "mean")
    if "total_shots" in tm.columns:
        agg_spec["avg_shots"] = ("total_shots", "mean")
    if "big_chances" in tm.columns:
        agg_spec["avg_big_chances_for"] = ("big_chances", "mean")

    grouped = tm.groupby(["team", "league", "season"], as_index=False).agg(
        **{name: (col, fn) for name, (col, fn) in agg_spec.items()}
    )

    if "expected_goals" in tm.columns:
        home_avg = (
            tm.loc[tm["is_home"]]
            .groupby(["team", "league", "season"], as_index=False)["expected_goals"]
            .mean()
            .rename(columns={"expected_goals": "home_avg_xg_for"})
        )
        away_avg = (
            tm.loc[~tm["is_home"]]
            .groupby(["team", "league", "season"], as_index=False)["expected_goals"]
            .mean()
            .rename(columns={"expected_goals": "away_avg_xg_for"})
        )
        grouped = grouped.merge(home_avg, on=["team", "league", "season"], how="left")
        grouped = grouped.merge(away_avg, on=["team", "league", "season"], how="left")

    for col in grouped.select_dtypes(include="number").columns:
        if col != "matches":
            grouped[col] = grouped[col].round(1)
    return grouped


def _append_team_season_totals(df: pd.DataFrame) -> pd.DataFrame:
    """One All Competitions row per (team, season) when multiple competition rows exist."""
    if df.empty or "league" not in df.columns:
        return df

    sum_cols = [
        "matches", "wins", "draws", "losses", "goals_for", "goals_against",
        "goal_difference",
    ]
    mean_cols = [
        c for c in df.columns
        if c.startswith("avg_") or c.startswith("home_avg_") or c.startswith("away_avg_")
    ]

    totals: list[pd.DataFrame] = []
    for (_team, _season), grp in df.groupby(["team", "season"]):
        comps = grp[grp["league"] != SEASON_TOTAL_LEAGUE]
        if len(comps) < 2:
            continue
        row: dict = {"team": _team, "season": _season, "league": SEASON_TOTAL_LEAGUE}
        matches = comps["matches"].sum() if "matches" in comps.columns else 0
        for col in sum_cols:
            if col in comps.columns:
                row[col] = int(comps[col].sum())
        for col in mean_cols:
            if col not in comps.columns or matches <= 0:
                continue
            weights = comps["matches"] if "matches" in comps.columns else pd.Series(1, index=comps.index)
            row[col] = float(
                np.average(comps[col].astype(float), weights=weights.astype(float))
            )
        row["points"] = None  # competition-specific; omit on all-comps row
        totals.append(pd.DataFrame([row]))

    if not totals:
        return df
    extra = pd.concat(totals, ignore_index=True)
    return pd.concat([df, extra], ignore_index=True)


def _build_team_season(team_match: pd.DataFrame, info: pd.DataFrame) -> pd.DataFrame:
    standings = _standings_from_info(info)
    avgs = _team_season_from_match_stats(team_match)
    if standings.empty and avgs.empty:
        return pd.DataFrame()
    if standings.empty:
        out = avgs
    elif avgs.empty:
        out = standings
    else:
        out = standings.merge(avgs, on=["team", "league", "season"], how="outer", suffixes=("", "_y"))
        dup = [c for c in out.columns if c.endswith("_y")]
        out = out.drop(columns=dup, errors="ignore")
        if "matches_y" in out.columns:
            out["matches"] = out["matches"].fillna(out["matches_y"])
            out = out.drop(columns=["matches_y"], errors="ignore")

    out = _finalize_numeric_policy(out)
    if "points" in out.columns:
        out.loc[out["league"] == SEASON_TOTAL_LEAGUE, "points"] = np.nan
    for col in (
        "matches", "wins", "draws", "losses", "goals_for", "goals_against",
        "goal_difference", "points",
    ):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").round(0).astype("Int64")
    return _append_team_season_totals(out)


def _curate_shots(raw: pd.DataFrame, info: pd.DataFrame) -> pd.DataFrame:
    if raw.empty:
        return raw
    df = raw.copy()
    df = df.sort_values(["match_id", "minute"], na_position="last")
    df["shot_id"] = (
        df.groupby("match_id", sort=False).cumcount() + 1
    ).astype(int)
    df["shot_id"] = df["match_id"].astype(np.int64) * 100_000 + df["shot_id"]

    rename = {
        "is_home": "is_home",
        "isHome": "is_home",
        "time": "minute",
    }
    df = df.rename(columns={k: v for k, v in rename.items() if k in df.columns and v not in df.columns})

    df = _join_match_info(df, info)
    df = _drop_understat_only(df)
    # Shots: keep native precision on xG / coordinates; fill other numerics with 0.
    for col in df.select_dtypes(include="number").columns:
        if col in SHOTS_NO_ROUND_COLS or col == "shot_id":
            continue
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).round(1)
    return df.sort_values(
        [c for c in ["league", "season", "match_id", "minute"] if c in df.columns]
    ).reset_index(drop=True)


def build_unified_matches() -> dict[str, int]:
    """
    Build four match-level unified parquets under ``data/``.

    Returns row counts per artifact name.
    """
    log.info("── Building unified match parquets ──")
    info = _load_match_info()
    if info.empty:
        log.warning("No sofascore_match_info files — metadata columns will be null")

    player_raw = load_parquets("sofascore_match_player_stats__*.parquet")
    team_raw = load_parquets("sofascore_match_team_stats__*.parquet")
    shots_raw = load_parquets("sofascore_match_shots__*.parquet")

    player = _curate_player_match(player_raw, info)
    team_match = _curate_team_match(team_raw, info)
    team_season = _build_team_season(team_match, info)
    shots = _curate_shots(shots_raw, info)

    be = get_backend()
    artifacts = {
        "unified_player_match_stats.parquet": player,
        "unified_team_match_stats.parquet": team_match,
        "unified_team_season_stats.parquet": team_season,
        "unified_match_shots.parquet": shots,
    }
    counts: dict[str, int] = {}
    for name, frame in artifacts.items():
        be.write_parquet_rel(name, frame)
        counts[name] = len(frame)
        log.info("  ✅ %s: %s rows × %s cols", name, len(frame), len(frame.columns))

    manifest = {
        "match_unified_built_at": datetime.now(timezone.utc).isoformat(),
        "match_artifacts": {k: {"rows": v, "cols": len(artifacts[k].columns)} for k, v in counts.items()},
    }
    if be.exists_rel("manifest.json"):
        try:
            base = be.read_json_rel("manifest.json")
            base["match_unified"] = manifest
            be.write_json_rel("manifest.json", base)
        except Exception as exc:
            log.warning("Could not update manifest.json: %s", exc)

    try:
        import soccer_server.db as db

        db.refresh()
    except Exception as exc:
        log.warning("DuckDB refresh after match unified build failed: %s", exc)

    return counts
