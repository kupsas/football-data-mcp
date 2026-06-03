"""SofaScore match metadata only (kickoff, round, final score) — lightweight fixture-list fetch."""

from __future__ import annotations

import logging
import sys

import pandas as pd

from collect_data.config import SEASONS, SOFASCORE_SEASONS, SOFASCORE_TARGET_LEAGUES
from collect_data.collectors.sofascore_matches import _sofascore_match_started_iso
from collect_data.helpers import _silence_bota_noise, _ss_retry
from collect_data.storage import RAW_DIR, repo_root, save_raw

log = logging.getLogger(__name__)


def _score_current(score_obj: object) -> int | None:
    """Extract the live/final score from a SofaScore ``homeScore`` / ``awayScore`` dict."""
    if not isinstance(score_obj, dict):
        return None
    cur = score_obj.get("current")
    if cur is None:
        return None
    try:
        return int(cur)
    except (TypeError, ValueError):
        return None


def _round_label(m: dict) -> str | None:
    """Best-effort round label from list/event JSON (league rounds, cup phases, etc.)."""
    round_info = m.get("roundInfo")
    if isinstance(round_info, dict):
        for key in ("round", "name", "slug"):
            val = round_info.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
    rnd = m.get("round")
    if rnd is not None and str(rnd).strip():
        return str(rnd).strip()
    return None


def _team_name(team_obj: object) -> str | None:
    if not isinstance(team_obj, dict):
        return None
    for key in ("name", "shortName", "slug"):
        val = team_obj.get(key)
        if val:
            return str(val)
    return None


def _sofascore_match_info_row(m: dict, league: str, season: str) -> dict:
    return {
        "match_id": int(m["id"]),
        "home_team": _team_name(m.get("homeTeam")),
        "away_team": _team_name(m.get("awayTeam")),
        "match_date": _sofascore_match_started_iso(m),
        "round": _round_label(m),
        "home_score": _score_current(m.get("homeScore")),
        "away_score": _score_current(m.get("awayScore")),
        "league": league,
        "season": season,
    }


def _sofascore_match_info_fully_done(force: bool, p_info, season: str | None = None) -> bool:
    """Skip when metadata parquet exists, unless ``force`` or current season (weekly top-up)."""
    if force:
        return False
    if not p_info.exists():
        return False
    if season is not None and season == SEASONS[0]:
        return False
    return True


def collect_sofascore_match_info(
    leagues: list[str] | None = None,
    seasons: list[str] | None = None,
    *,
    force: bool = False,
) -> None:
    """
    Fetch finished-fixture metadata for target leagues (date, round, final score).

    Uses the season fixture list (``events/last``) only — no per-match shotmap/lineups calls.
    Writes ``sofascore_match_info__{league_slug}__{season_slug}.parquet`` per league-season.
    """
    leagues = leagues or list(SOFASCORE_TARGET_LEAGUES)
    seasons = seasons or list(SEASONS)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(repo_root() / "src"))
    from ScraperFC import Sofascore
    from ScraperFC.utils import get_module_comps

    all_ss_leagues = set(get_module_comps("SOFASCORE").keys())
    ss = Sofascore()

    for league in leagues:
        if league not in all_ss_leagues:
            log.info(f"  SofaScore metadata: {league} not supported, skipping")
            continue

        try:
            with _silence_bota_noise():
                valid = _ss_retry(
                    ss.get_valid_seasons,
                    league,
                    label=f"get_valid_seasons({league})",
                )
        except Exception as exc:
            log.warning(f"  {league}: get_valid_seasons failed: {exc}")
            continue

        for season in seasons:
            ss_year = SOFASCORE_SEASONS.get(season)
            if not ss_year or ss_year not in valid:
                log.info(f"  {league} {season}: season not on SofaScore ({ss_year!r}), skipping")
                continue

            slug = f"{league.replace(' ', '_')}__{season.replace('-', '_')}"
            p_info = RAW_DIR / f"sofascore_match_info__{slug}.parquet"
            if _sofascore_match_info_fully_done(force, p_info, season=season):
                log.info(f"⏭️  sofascore_match_info__{slug}.parquet")
                continue

            pfx = f"[{league} | {season}]"
            log.info(f"{pfx}  📡 fetching fixture list ({ss_year}) …")
            try:
                with _silence_bota_noise():
                    match_dicts = _ss_retry(
                        ss.get_match_dicts,
                        ss_year,
                        league,
                        label=f"get_match_dicts({league} {ss_year})",
                    )
            except Exception as exc:
                log.error(f"{pfx}  ❌ get_match_dicts: {exc}")
                continue

            finished = [
                m
                for m in match_dicts
                if isinstance(m.get("status"), dict) and m["status"].get("type") == "finished"
            ]
            rows = [_sofascore_match_info_row(m, league, season) for m in finished]
            info_df = pd.DataFrame(rows) if rows else pd.DataFrame()
            save_raw(info_df, f"sofascore_match_info__{slug}")
            log.info(f"{pfx}  ✅ saved {len(info_df)} finished matches → sofascore_match_info__{slug}")
