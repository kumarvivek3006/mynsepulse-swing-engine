"""
surge_v3.py — THE PHASE 1 MASTER SWITCH (owner's order of 12 Dec 2026, 03:06 IST).

SURGE_V3_PHASE1 = off | shadow | on, default off. off = 79e24f4 byte-identical (the report JSON, the rendered text, every published signal; the synthetic-market hash fa3684fb...ab703).
Sub-switches, one per component, each off | shadow | on; a sub-switch that is NOT set follows the master, a sub-switch that IS set overrides it (isolated component testing):
    hardzero    SURGE_P0_HARDZERO   D1 hard-zero list and conversions (built; logs only)
    sizingv2    SURGE_P0_SIZINGV2   D2 sizing v2 (built; logs only; deferred)
    l12         SURGE_V3_L12        Layer 12 completion: validity windows, enforced trigger volume, no fire without levels, structure-valid, Event gap check
    l11         SURGE_V3_L11        Layer 11 entry refinement: candles, volume point of control, pivot room
    l10         SURGE_V3_L10        Layer 10 price action: weekly trend, beta, multi-timeframe agreement, a differentiated OBV diagnostic
    taxonomy    SURGE_V3_TAXONOMY   setup tags with their own stop and target variants, beside Layer 13's
    confluence  SURGE_V3_CONFLUENCE the named confluence score
    coiling     SURGE_V3_COILING    the COILING / accumulation state and the richer Layer 6 / 7 ingredients (15 Dec). NOT follows-the-master: unset = shadow when the master is shadow or on; `on` only by its own variable
    weighting   SURGE_V3_WEIGHTING  non-discriminating layers (cross-sectional std < 5 on the surfaced rows; regime by its 250-day time-series std) at weight 0 in a SHADOW conviction (built; logs only, like D1/D2)
Master shadow  -> every sub-switch shadow: computed and LOGGED (`SURGE|V3|...` lines), nothing the live report, the monitor or the publisher reads changes.
Master on      -> every sub-switch on: the live effect each component defines (see the component's module). Components with no live effect defined yet (D1, D2) stay shadow under `on`.
An invalid value is logged at ERROR and treated as off: a typo never turns something on.
"""
from __future__ import annotations

import json
import logging
import os

log = logging.getLogger("surge.v3")
LOG_PREFIX = "SURGE|V3|"
VALUES = ("off", "shadow", "on")
MASTER_ENV = "SURGE_V3_PHASE1"
OWN_ONLY = ("patterns", "volfeat", "fundpit")                                            # R-119 (22 Dec): components that NEVER follow the master: off unless their own variable is set (shadow | on)
COMPONENTS = {"hardzero": "SURGE_P0_HARDZERO", "sizingv2": "SURGE_P0_SIZINGV2", "l12": "SURGE_V3_L12", "l11": "SURGE_V3_L11", "l10": "SURGE_V3_L10",
              "taxonomy": "SURGE_V3_TAXONOMY", "confluence": "SURGE_V3_CONFLUENCE", "weighting": "SURGE_V3_WEIGHTING", "late": "SURGE_V3_LATE", "coiling": "SURGE_V3_COILING",
              "patterns": "SURGE_V3_PATTERNS", "volfeat": "SURGE_V3_VOLFEAT", "fundpit": "SURGE_V3_FUNDPIT"}


def _clean(name: str, raw) -> str:
    v = (raw or "").strip().lower()
    if v not in VALUES:
        log.error("%s=%r is not off|shadow|on; using off", name, raw)
        return "off"
    return v


def master(env=None) -> str:
    env = os.environ if env is None else env
    raw = env.get(MASTER_ENV)
    return "off" if raw is None or raw.strip() == "" else _clean(MASTER_ENV, raw)


def resolve(component: str, env=None) -> str:
    """The effective mode of one component: its own switch when set, else the master."""
    env = os.environ if env is None else env
    name = COMPONENTS[component]
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return "off" if component in OWN_ONLY else master(env)
    return _clean(name, raw)


def resolve_shadow_default(component: str, env=None) -> str:
    """Like resolve(), but a component that is not set follows the master only as far as `shadow`: master off -> off, master shadow or on -> shadow. Used by components the owner wants to
    verify in shadow before they go `on` (COILING, 15 Dec 2026): `on` only ever comes from the component's own variable."""
    env = os.environ if env is None else env
    raw = env.get(COMPONENTS[component])
    if raw is None or raw.strip() == "":
        return log_only(master(env))
    return _clean(COMPONENTS[component], raw)


SHADOW_DEFAULT = ("coiling",)                                                  # components that never go `on` by following the master (see resolve_shadow_default)


def effective(component: str, env=None) -> str:
    """The mode a component really runs in: resolve_shadow_default for the shadow-default components, resolve for the rest. Use this for any log or report of switch states."""
    return resolve_shadow_default(component, env) if component in SHADOW_DEFAULT else resolve(component, env)


def log_only(mode: str) -> str:
    """A component with no live effect (D1, D2): `on` runs as shadow."""
    return "shadow" if mode in ("shadow", "on") else "off"


def emit(kind: str, payload: dict) -> None:
    log.info("%s%s|%s", LOG_PREFIX, kind, json.dumps(payload, default=str, separators=(",", ":"), sort_keys=True))
