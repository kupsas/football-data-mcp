"""Football stats collection package (scrapers + unified build).

Run the CLI with::

    python -m collect_data

or the compatibility script ``collect_data.py`` in the repository root.
"""

from __future__ import annotations

from collect_data.build.unified import build_unified
from collect_data.build.unified_matches import build_unified_matches
from collect_data.collectors.sofascore_matches import _sofascore_match_pack_fully_done
from collect_data.collectors.understat import _understat_match_pack_fully_done
from collect_data.config import SEASONS
from collect_data.pipeline import main

__all__ = [
    "SEASONS",
    "_sofascore_match_pack_fully_done",
    "_understat_match_pack_fully_done",
    "build_unified",
    "build_unified_matches",
    "main",
]
