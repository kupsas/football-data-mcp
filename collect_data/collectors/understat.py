"""Understat season stats, league tables, and match-level data (HTTP only)."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pandas as pd
import requests

from collect_data.config import (
    SEASONS,
    UNDERSTAT_AJAX_BASE,
    UNDERSTAT_AJAX_HEADERS,
    UNDERSTAT_API,
    UNDERSTAT_HEADERS,
    UNDERSTAT_LEAGUES,
)
from collect_data.helpers import _norm_name, season_to_understat_year
from collect_data.storage import RAW_DIR, save_raw, understat_match_checkpoint_flush

log = logging.getLogger(__name__)

FLUSH_EVERY = 25


def collect_understat(leagues=None, seasons=None):
    """Fetch per-player xG/xA from Understat's POST API (no browser needed)."""
    leagues = leagues or list(UNDERSTAT_LEAGUES.keys())
    seasons = seasons or SEASONS
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for league in leagues:
        code = UNDERSTAT_LEAGUES.get(league)
        if not code:
            log.info(f"  Understat: skipping {league} (not Big 5)")
            continue
        for season in seasons:
            us_year = season_to_understat_year(season)
            fname = f"understat__{league.replace(' ', '_')}__{season.replace('-', '_')}"
            raw_path = RAW_DIR / f"{fname}.parquet"
            if raw_path.exists():
                log.info(f"⏭️  {raw_path.name}")
                continue
            log.info(f"📡 Understat: {league} {season} (year={us_year})")
            try:
                resp = requests.post(
                    UNDERSTAT_API,
                    data={"league": code, "season": us_year},
                    headers=UNDERSTAT_HEADERS,
                    timeout=30,
                )
                resp.raise_for_status()
                payload = resp.json()
                if not payload.get("success"):
                    log.warning(f"  Understat error: {payload}")
                    continue
                df = pd.DataFrame(payload["players"]).rename(
                    columns={
                        "player_name": "player",
                        "time": "us_minutes",
                        "games": "us_games",
                        "goals": "us_goals",
                        "xG": "xg",
                        "assists": "us_assists",
                        "xA": "xag",
                        "shots": "us_shots",
                        "key_passes": "us_key_passes",
                        "yellow_cards": "us_yellow_cards",
                        "red_cards": "us_red_cards",
                        "position": "us_pos",
                        "team_title": "us_team",
                        "npg": "us_npg",
                        "npxG": "npxg",
                        "xGChain": "xg_chain",
                        "xGBuildup": "xg_buildup",
                    }
                )
                num = [
                    "us_minutes",
                    "us_games",
                    "us_goals",
                    "xg",
                    "us_assists",
                    "xag",
                    "us_shots",
                    "us_key_passes",
                    "us_yellow_cards",
                    "us_red_cards",
                    "us_npg",
                    "npxg",
                    "xg_chain",
                    "xg_buildup",
                ]
                for col in num:
                    if col in df.columns:
                        df[col] = pd.to_numeric(df[col], errors="coerce")
                df["league"] = league
                df["season"] = season
                df["_name_norm"] = df["player"].apply(_norm_name)
                save_raw(df, fname)
                log.info(f"  ✅ {len(df)} players")
            except Exception as e:
                log.error(f"  ❌ Understat {league} {season}: {e}")
            time.sleep(2)


def _us_ajax_get(path: str, referer: str | None = None) -> dict:
    """GET request to a Understat AJAX endpoint with retries."""
    headers = {**UNDERSTAT_AJAX_HEADERS, "Referer": referer or UNDERSTAT_AJAX_BASE}
    for attempt in range(3):
        try:
            r = requests.get(UNDERSTAT_AJAX_BASE + path, headers=headers, timeout=20)
            if r.status_code == 200 and len(r.content) > 10:
                return r.json()
        except Exception:
            pass
        time.sleep(attempt + 2)
    return {}


def collect_understat_league_tables(leagues=None, seasons=None):
    """Scrape overall/home/away league tables from Understat.  Big 5 only."""
    leagues = leagues or list(UNDERSTAT_LEAGUES.keys())
    seasons = seasons or SEASONS
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for league in leagues:
        code = UNDERSTAT_LEAGUES.get(league)
        if not code:
            continue
        for season in seasons:
            us_year = season_to_understat_year(season)
            slug = f"{league.replace(' ', '_')}__{season.replace('-', '_')}"
            overall_path = RAW_DIR / f"understat_league_table__{slug}__overall.parquet"
            if overall_path.exists():
                log.info(f"⏭️  understat_league_table__{slug}__overall.parquet")
                continue

            log.info(f"📡 Understat league table: {league} {season}")
            data = _us_ajax_get(
                f"getLeagueData/{code}/{us_year}",
                referer=f"https://understat.com/league/{code}/{us_year}",
            )
            if not data:
                log.warning(f"  ⚠️  No data for {league} {season}")
                continue

            teams = data.get("teams", {})
            rows = []
            for t in teams.values():
                for match in t.get("history", []):
                    rows.append(
                        {
                            "team_id": t["id"],
                            "team": t["title"],
                            "h_a": match.get("h_a"),
                            "xG": float(match.get("xG", 0)),
                            "xGA": float(match.get("xGA", 0)),
                            "npxG": float(match.get("npxG", 0)),
                            "npxGA": float(match.get("npxGA", 0)),
                            "ppda_att": match.get("ppda", {}).get("att", 0),
                            "ppda_def": match.get("ppda", {}).get("def", 1),
                            "ppda_allowed_att": match.get("ppda_allowed", {}).get("att", 0),
                            "ppda_allowed_def": match.get("ppda_allowed", {}).get("def", 1),
                            "deep": int(match.get("deep", 0)),
                            "deep_allowed": int(match.get("deep_allowed", 0)),
                            "goals": int(match.get("scored", 0)),
                            "goals_against": int(match.get("missed", 0)),
                            "xpts": float(match.get("xpts", 0)),
                            "wins": int(match.get("wins", 0)),
                            "draws": int(match.get("draws", 0)),
                            "losses": int(match.get("loses", 0)),
                            "pts": int(match.get("pts", 0)),
                            "npxGD": float(match.get("npxGD", 0)),
                            "date": match.get("date"),
                        }
                    )
            if not rows:
                continue

            df = pd.DataFrame(rows)
            agg = {
                "wins": "sum",
                "draws": "sum",
                "losses": "sum",
                "pts": "sum",
                "goals": "sum",
                "goals_against": "sum",
                "xG": "sum",
                "xGA": "sum",
                "npxG": "sum",
                "npxGA": "sum",
                "npxGD": "sum",
                "xpts": "sum",
                "deep": "sum",
                "deep_allowed": "sum",
                "ppda_att": "sum",
                "ppda_def": "sum",
                "ppda_allowed_att": "sum",
                "ppda_allowed_def": "sum",
            }

            def _build_table(sub):
                t = sub.groupby(["team_id", "team"], as_index=False).agg(agg)
                t["M"] = t["wins"] + t["draws"] + t["losses"]
                t["PPDA"] = (t["ppda_att"] / t["ppda_def"].replace(0, 1)).round(2)
                t["OPPDA"] = (t["ppda_allowed_att"] / t["ppda_allowed_def"].replace(0, 1)).round(2)
                t = t.drop(columns=["ppda_att", "ppda_def", "ppda_allowed_att", "ppda_allowed_def"])
                t["league"] = league
                t["season"] = season
                return t.sort_values("pts", ascending=False).reset_index(drop=True)

            save_raw(_build_table(df), f"understat_league_table__{slug}__overall")
            save_raw(_build_table(df[df["h_a"] == "h"]), f"understat_league_table__{slug}__home")
            save_raw(_build_table(df[df["h_a"] == "a"]), f"understat_league_table__{slug}__away")
            log.info(f"  ✅ {len(teams)} teams")
            time.sleep(1)


def _understat_match_info_row(match: dict, league: str, season: str) -> dict:
    return {
        "match_id": int(match["id"]),
        "home_team": match["h"]["title"],
        "away_team": match["a"]["title"],
        "home_team_id": match["h"]["id"],
        "away_team_id": match["a"]["id"],
        "home_goals": int(match["goals"]["h"]),
        "away_goals": int(match["goals"]["a"]),
        "home_xg": float(match["xG"]["h"]),
        "away_xg": float(match["xG"]["a"]),
        "datetime": match.get("datetime"),
        "league": league,
        "season": season,
    }


def _understat_match_info_df(completed: list[dict], league: str, season: str) -> pd.DataFrame:
    if not completed:
        return pd.DataFrame()
    return pd.DataFrame(
        [_understat_match_info_row(m, league, season) for m in completed]
    )


def _understat_parse_match_data(
    mdata: dict, mid: int, league: str, season: str
) -> tuple[list[dict], list[dict]]:
    """Extract shot and roster rows from a getMatchData payload."""
    shots: list[dict] = []
    rosters: list[dict] = []

    shots_raw = mdata.get("shots", {})
    for h_a, shot_list in shots_raw.items():
        for s in shot_list if isinstance(shot_list, list) else []:
            shots.append(
                {
                    "match_id": int(mid),
                    "player_id": s.get("player_id"),
                    "player": s.get("player"),
                    "h_a": h_a,
                    "minute": s.get("minute"),
                    "result": s.get("result"),
                    "X": float(s.get("X", 0)),
                    "Y": float(s.get("Y", 0)),
                    "xG": float(s.get("xG", 0)),
                    "situation": s.get("situation"),
                    "shot_type": s.get("shotType"),
                    "player_assisted": s.get("player_assisted"),
                    "last_action": s.get("lastAction"),
                    "league": league,
                    "season": season,
                }
            )

    for h_a, players in mdata.get("rosters", {}).items():
        for entry in players.values() if isinstance(players, dict) else []:
            rosters.append(
                {
                    "match_id": int(mid),
                    "roster_entry_id": entry.get("id"),
                    "player_id": entry.get("player_id"),
                    "player": entry.get("player"),
                    "team_id": entry.get("team_id"),
                    "position": entry.get("position"),
                    "h_a": h_a,
                    "minutes": int(entry.get("time", 0)),
                    "goals": int(entry.get("goals", 0)),
                    "own_goals": int(entry.get("own_goals", 0)),
                    "shots": int(entry.get("shots", 0)),
                    "xG": float(entry.get("xG", 0)),
                    "assists": int(entry.get("assists", 0)),
                    "xA": float(entry.get("xA", 0)),
                    "xGChain": float(entry.get("xGChain", 0)),
                    "xGBuildup": float(entry.get("xGBuildup", 0)),
                    "yellow_card": int(entry.get("yellow_card", 0)),
                    "red_card": int(entry.get("red_card", 0)),
                    "key_passes": int(entry.get("key_passes", 0)),
                    "roster_in": entry.get("roster_in"),
                    "roster_out": entry.get("roster_out"),
                    "position_order": entry.get("positionOrder"),
                    "league": league,
                    "season": season,
                }
            )

    return shots, rosters


def _understat_match_pack_fully_done(
    force: bool,
    p_shots: Path,
    p_rosters: Path,
    p_ckpt: Path,
    season: str | None = None,
) -> bool:
    """
    Return True when a league-season Understat match job can be skipped.

    Checkpoint flushes write shots/rosters parquets periodically; an in-progress
    run always has ``understat_match_checkpoint__*.json`` until the worker removes
    it after the final save. The current season (``SEASONS[0]``) is never skipped
    so weekly runs can pick up new fixtures.
    """
    if force:
        return False
    if not (p_shots.exists() and p_rosters.exists()):
        return False
    if p_ckpt.exists():
        return False
    if season is not None and season == SEASONS[0]:
        return False
    return True


def _understat_bootstrap_done_ids_from_disk(p_shots: Path, p_rosters: Path) -> set[int]:
    """Rebuild ``done_ids`` from existing match parquets (incremental, no JSON)."""
    ids: set[int] = set()
    for p in (p_shots, p_rosters):
        if not p.exists():
            continue
        try:
            df = pd.read_parquet(p, columns=["match_id"])
            ids.update(df["match_id"].dropna().astype(int).tolist())
        except Exception:
            continue
    return ids


def _understat_ckpt_flush(
    slug: str,
    done_ids: set[int],
    all_shots: list[pd.DataFrame],
    all_rosters: list[pd.DataFrame],
    info_df: pd.DataFrame,
    p_shots: Path,
    p_rosters: Path,
    p_info: Path,
    p_ckpt: Path,
    *,
    last_match_date: str | None = None,
    total_finished: int | None = None,
) -> None:
    understat_match_checkpoint_flush(
        slug,
        done_ids,
        all_shots,
        all_rosters,
        info_df,
        p_shots,
        p_rosters,
        p_info,
        p_ckpt,
        last_match_date=last_match_date,
        total_finished=total_finished,
    )


def _understat_ckpt_flush_meta(
    done_ids: set[int],
    completed_by_id: dict[int, dict],
    total_completed: int,
) -> tuple[str | None, int]:
    dates: list[str] = []
    for mid in done_ids:
        m = completed_by_id.get(mid)
        if not m:
            continue
        dt = m.get("datetime")
        if dt:
            dates.append(str(dt))
    last = max(dates) if dates else None
    return last, int(total_completed)


def _load_partial_frames(path: Path, done_ids: set[int]) -> list[pd.DataFrame]:
    if not path.exists() or not done_ids:
        return []
    try:
        df = pd.read_parquet(path)
        if df.empty:
            return []
        return [df]
    except Exception:
        return []


def collect_understat_matches(
    leagues=None, seasons=None, sleep: float = 0.5, force: bool = False
):
    """
    Collect shot-level data and player-per-match rosters from Understat (Big 5 only).

    Writes ``understat_match_shots__``, ``understat_rosters__``, and
    ``understat_match_info__`` per league-season. Skips when both shots and rosters
    exist and there is no checkpoint file, except for the current season (always
    eligible for incremental top-up). Use ``force=True`` to rebuild from scratch.
    """
    leagues = leagues or list(UNDERSTAT_LEAGUES.keys())
    seasons = seasons or SEASONS
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for league in leagues:
        code = UNDERSTAT_LEAGUES.get(league)
        if not code:
            continue
        for season in seasons:
            us_year = season_to_understat_year(season)
            slug = f"{league.replace(' ', '_')}__{season.replace('-', '_')}"
            pfx = f"[{league} | {season}]"

            p_shots = RAW_DIR / f"understat_match_shots__{slug}.parquet"
            p_rosters = RAW_DIR / f"understat_rosters__{slug}.parquet"
            p_info = RAW_DIR / f"understat_match_info__{slug}.parquet"
            p_ckpt = RAW_DIR / f"understat_match_checkpoint__{slug}.json"

            if _understat_match_pack_fully_done(force, p_shots, p_rosters, p_ckpt, season):
                log.info(f"{pfx}  ⏭️  match pack already complete")
                continue

            log.info(f"{pfx}  📡 Understat matches — fetching match list")
            league_data = _us_ajax_get(
                f"getLeagueData/{code}/{us_year}",
                referer=f"https://understat.com/league/{code}/{us_year}",
            )
            if not league_data:
                log.warning(f"{pfx}  ⚠️  No league data")
                continue

            completed = [m for m in league_data.get("dates", []) if m.get("isResult")]
            completed_by_id: dict[int, dict] = {int(m["id"]): m for m in completed}
            info_df = _understat_match_info_df(completed, league, season)

            done_ids: set[int] = set()
            if force:
                _understat_ckpt_flush(
                    slug,
                    set(),
                    [],
                    [],
                    info_df,
                    p_shots,
                    p_rosters,
                    p_info,
                    p_ckpt,
                    total_finished=0,
                )
                log.info(f"{pfx}  🔁 force-matches: checkpoint reset")
            elif p_ckpt.exists():
                try:
                    raw_ck = json.loads(p_ckpt.read_text(encoding="utf-8"))
                    done_ids = set(int(x) for x in raw_ck.get("done_ids", []))
                except Exception:
                    pass
            elif p_shots.exists() and p_rosters.exists():
                done_ids = _understat_bootstrap_done_ids_from_disk(p_shots, p_rosters)
                if done_ids:
                    log.info(
                        f"{pfx}  📂 incremental: {len(done_ids)} match ids from existing parquets"
                    )

            all_shots: list[pd.DataFrame] = _load_partial_frames(p_shots, done_ids)
            all_rosters: list[pd.DataFrame] = _load_partial_frames(p_rosters, done_ids)

            if done_ids:
                log.info(f"{pfx}  📂 resuming: {len(done_ids)} matches already done")

            remaining = [m for m in completed if int(m["id"]) not in done_ids]
            log.info(
                f"{pfx}  ✅ {len(completed)} completed on Understat, "
                f"{len(remaining)} remaining to fetch"
            )

            if remaining:
                for idx, match in enumerate(remaining, 1):
                    mid = int(match["id"])
                    home = match["h"]["title"]
                    away = match["a"]["title"]
                    log.info(
                        f"{pfx}  [{idx}/{len(remaining)}] {home} vs {away} (id={mid})"
                    )

                    mdata = _us_ajax_get(
                        f"getMatchData/{mid}",
                        referer=f"https://understat.com/match/{mid}",
                    )
                    if not mdata:
                        log.warning(f"{pfx}    no data for match {mid}")
                        time.sleep(sleep)
                        continue

                    shot_rows, roster_rows = _understat_parse_match_data(
                        mdata, mid, league, season
                    )
                    if shot_rows:
                        all_shots.append(pd.DataFrame(shot_rows))
                    if roster_rows:
                        all_rosters.append(pd.DataFrame(roster_rows))

                    done_ids.add(mid)
                    time.sleep(sleep)

                    if idx == 1 or idx % FLUSH_EVERY == 0:
                        log.info(
                            f"{pfx}  💾 checkpoint flush "
                            f"({len(done_ids)}/{len(completed)} matches) …"
                        )
                        lm, tf = _understat_ckpt_flush_meta(
                            done_ids, completed_by_id, len(completed)
                        )
                        _understat_ckpt_flush(
                            slug,
                            done_ids,
                            all_shots,
                            all_rosters,
                            info_df,
                            p_shots,
                            p_rosters,
                            p_info,
                            p_ckpt,
                            last_match_date=lm,
                            total_finished=tf,
                        )
            else:
                log.info(f"{pfx}  all matches already done — writing final parquets")

            shots_df = (
                pd.concat(all_shots, ignore_index=True) if all_shots else pd.DataFrame()
            )
            rosters_df = (
                pd.concat(all_rosters, ignore_index=True)
                if all_rosters
                else pd.DataFrame()
            )

            save_raw(shots_df, f"understat_match_shots__{slug}")
            save_raw(rosters_df, f"understat_rosters__{slug}")
            save_raw(info_df, f"understat_match_info__{slug}")

            if p_ckpt.exists():
                p_ckpt.unlink()

            log.info(
                f"{pfx}  ✅ saved: shots={len(shots_df)} roster_rows={len(rosters_df)} "
                f"info_matches={len(info_df)}"
            )
