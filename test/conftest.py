"""Pytest hooks shared across the test suite."""

from __future__ import annotations

import sys
import types
from collections.abc import Callable
from typing import Any


def _stub_decorator(*dargs: Any, **dkwargs: Any) -> Callable[..., Any]:
    """Passthrough stand-in for botasaurus ``@request`` / ``@browser`` decorators."""

    def _decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        return fn

    if len(dargs) == 1 and callable(dargs[0]):
        return dargs[0]
    return _decorate


def _install_botasaurus_stubs() -> None:
    """
    Avoid botasaurus_requests downloading native binaries from GitHub during test collection.

    CI runners share unauthenticated GitHub API quota; importing ``ScraperFC`` otherwise
    triggers a release fetch before any test mocks are applied.
    """
    existing = sys.modules.get("botasaurus.request")
    if existing is not None and not getattr(existing, "_football_stub", False):
        return

    request_mod = types.ModuleType("botasaurus.request")
    request_mod.request = _stub_decorator  # type: ignore[attr-defined]
    request_mod._football_stub = True  # type: ignore[attr-defined]

    browser_mod = types.ModuleType("botasaurus.browser")
    browser_mod.browser = _stub_decorator  # type: ignore[attr-defined]
    browser_mod._football_stub = True  # type: ignore[attr-defined]
    browser_mod.ElementWithSelectorNotFoundException = type(  # type: ignore[attr-defined]
        "ElementWithSelectorNotFoundException",
        (Exception,),
        {},
    )

    botasaurus_mod = types.ModuleType("botasaurus")
    botasaurus_mod.request = request_mod  # type: ignore[attr-defined]
    botasaurus_mod.browser = browser_mod  # type: ignore[attr-defined]
    botasaurus_mod._football_stub = True  # type: ignore[attr-defined]

    sys.modules["botasaurus"] = botasaurus_mod
    sys.modules["botasaurus.request"] = request_mod
    sys.modules["botasaurus.browser"] = browser_mod


_install_botasaurus_stubs()
