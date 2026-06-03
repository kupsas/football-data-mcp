"""Column blocklists and curated serializers for MCP tool outputs."""

from __future__ import annotations

import pandas as pd

from soccer_server.data_loading import _row_to_dict, _safe

# EAFC attributes live in a dedicated tool, not season stat rows.
EAFC_PREFIX = "eafc_"

# Understat-only metrics (misleading as 0 outside Big 5) — drop from public stat tools.
UNDERSTAT_ONLY: frozenset[str] = frozenset(
    {
        "npxg",
        "xg_chain",
        "xg_buildup",
        "npxg_per90",
        "xg_chain_per90",
        "xg_buildup_per90",
        "npxg_overperformance",
    }
)

# Source / pipeline fields the LLM should not see on player stat rows.
SOURCE_INTERNAL: frozenset[str] = frozenset(
    {
        "understat_id",
        "sofascore_id",
        "sofascore_team_id",
        "tm_id",
        "xg_source",
        "xag_source",
        "eafc_id",
        "eafc_match_player",
        "is_season_total",
        "_ss_merge_failed",
        "_name_norm",
        "_club_norm",
    }
)

# ClubElo keys attached at runtime (legacy) — never on player rows.
CLUBELO_KEYS: frozenset[str] = frozenset(
    {
        "clubelo_club",
        "clubelo_rank",
        "clubelo_elo",
        "clubelo_country",
        "clubelo_match_score",
    }
)

STAT_DROP_KEYS: frozenset[str] = UNDERSTAT_ONLY | SOURCE_INTERNAL | CLUBELO_KEYS


def _drop_key(key: str) -> bool:
    if key.startswith("_"):
        return True
    if key.startswith(EAFC_PREFIX):
        return True
    if key in STAT_DROP_KEYS:
        return True
    return False


def serialize_player_row(row: pd.Series, *, extra_drop: frozenset[str] | None = None) -> dict:
    """Curated player-season stat row (no EAFC, Understat-only, or source internals)."""
    drop = STAT_DROP_KEYS | (extra_drop or frozenset())
    out: dict = {}
    for k, v in row.items():
        if k.startswith("_") or k.startswith(EAFC_PREFIX) or k in drop:
            continue
        out[k] = _safe(v)
    return out


def serialize_eafc_row(row: pd.Series) -> dict:
    """EAFC attribute columns only, ratings as whole numbers."""
    out: dict = {}
    for k, v in row.items():
        if not str(k).startswith(EAFC_PREFIX):
            continue
        if v is None or (isinstance(v, float) and pd.isna(v)):
            continue
        if k in (
            "eafc_overall_rating",
            "eafc_potential",
            "eafc_pace",
            "eafc_sprint_speed",
            "eafc_acceleration",
            "eafc_stamina",
            "eafc_strength",
            "eafc_agility",
            "eafc_balance",
            "eafc_jumping",
            "eafc_shooting",
            "eafc_finishing",
            "eafc_long_shots",
            "eafc_volleys",
            "eafc_passing",
            "eafc_short_passing",
            "eafc_long_passing",
            "eafc_crossing",
            "eafc_curve",
            "eafc_dribbling",
            "eafc_ball_control",
            "eafc_heading_accuracy",
            "eafc_defending",
            "eafc_standing_tackle",
            "eafc_sliding_tackle",
            "eafc_interceptions",
            "eafc_marking",
            "eafc_reactions",
            "eafc_composure",
            "eafc_vision",
            "eafc_positioning",
            "eafc_aggression",
            "eafc_gk_diving",
            "eafc_gk_handling",
            "eafc_gk_kicking",
            "eafc_gk_positioning",
            "eafc_gk_reflexes",
            "eafc_gk_speed",
            "eafc_weak_foot",
            "eafc_skill_moves",
            "eafc_height_cm",
            "eafc_weight_kg",
            "eafc_age",
        ):
            try:
                out[k] = int(round(float(v)))
            except (TypeError, ValueError):
                out[k] = _safe(v)
        else:
            out[k] = _safe(v)
    return out


def eafc_grouped(attributes: dict) -> dict:
    """Nest flat eafc_* keys into readable blocks for the LLM."""
    groups = {
        "identity": {},
        "pace": {},
        "shooting": {},
        "passing": {},
        "dribbling": {},
        "defending": {},
        "physical": {},
        "goalkeeping": {},
        "traits": {},
    }
    pace_keys = ("eafc_pace", "eafc_sprint_speed", "eafc_acceleration")
    shooting_keys = ("eafc_shooting", "eafc_finishing", "eafc_long_shots", "eafc_volleys", "eafc_positioning")
    passing_keys = (
        "eafc_passing",
        "eafc_short_passing",
        "eafc_long_passing",
        "eafc_crossing",
        "eafc_curve",
        "eafc_vision",
    )
    dribbling_keys = ("eafc_dribbling", "eafc_ball_control", "eafc_agility", "eafc_balance")
    defending_keys = (
        "eafc_defending",
        "eafc_standing_tackle",
        "eafc_sliding_tackle",
        "eafc_interceptions",
        "eafc_marking",
        "eafc_heading_accuracy",
    )
    physical_keys = ("eafc_stamina", "eafc_strength", "eafc_jumping", "eafc_aggression", "eafc_reactions", "eafc_composure")
    gk_keys = (
        "eafc_gk_diving",
        "eafc_gk_handling",
        "eafc_gk_kicking",
        "eafc_gk_positioning",
        "eafc_gk_reflexes",
        "eafc_gk_speed",
    )
    trait_keys = (
        "eafc_preferred_foot",
        "eafc_weak_foot",
        "eafc_skill_moves",
        "eafc_work_rate_attacking",
        "eafc_work_rate_defending",
        "eafc_player_traits",
        "eafc_body_type",
        "eafc_positions",
        "eafc_nationality",
    )
    identity_keys = (
        "eafc_overall_rating",
        "eafc_potential",
        "eafc_height_cm",
        "eafc_weight_kg",
        "eafc_age",
        "eafc_club_name",
        "eafc_club_league_name",
    )

    def _assign(keys: tuple[str, ...], bucket: dict) -> None:
        for k in keys:
            if k in attributes:
                bucket[k.removeprefix("eafc_")] = attributes[k]

    _assign(identity_keys, groups["identity"])
    _assign(pace_keys, groups["pace"])
    _assign(shooting_keys, groups["shooting"])
    _assign(passing_keys, groups["passing"])
    _assign(dribbling_keys, groups["dribbling"])
    _assign(defending_keys, groups["defending"])
    _assign(physical_keys, groups["physical"])
    _assign(gk_keys, groups["goalkeeping"])
    _assign(trait_keys, groups["traits"])
    return {k: v for k, v in groups.items() if v}
