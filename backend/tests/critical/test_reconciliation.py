"""
test_reconciliation.py
======================
CI tests for the reconciliation fixes (Defects 1-6).

These tests fail CI rather than letting drift reach a reviewer.
"""

import pytest


# ── Defect 1: TPKE parameter values match paper constants ────────────────────

def test_tpke_config_matches_constants():
    """config.py TPKE values must equal the named constants in constants.py."""
    from app.core.config import get_settings
    from app.core.constants import TPKE_THETA, TPKE_K, TPKE_DELTA, TPKE_THETA_REM

    s = get_settings()
    assert abs(s.tpke_confidence_threshold - TPKE_THETA) < 1e-9, (
        f"config.tpke_confidence_threshold={s.tpke_confidence_threshold} "
        f"!= TPKE_THETA={TPKE_THETA}"
    )
    assert s.tpke_frequency_threshold == TPKE_K, (
        f"config.tpke_frequency_threshold={s.tpke_frequency_threshold} != TPKE_K={TPKE_K}"
    )
    assert abs(s.tpke_decay_rate - TPKE_DELTA) < 1e-9, (
        f"config.tpke_decay_rate={s.tpke_decay_rate} != TPKE_DELTA={TPKE_DELTA}"
    )
    assert abs(s.tpke_removal_threshold - TPKE_THETA_REM) < 1e-9, (
        f"config.tpke_removal_threshold={s.tpke_removal_threshold} "
        f"!= TPKE_THETA_REM={TPKE_THETA_REM}"
    )


def test_tpke_paper_values():
    """Constants must equal the values stated in the paper: θ=0.70, K=3, δ=0.05, θ_rem=0.10."""
    from app.core.constants import TPKE_THETA, TPKE_K, TPKE_DELTA, TPKE_THETA_REM

    assert abs(TPKE_THETA - 0.70) < 1e-9,    f"TPKE_THETA={TPKE_THETA}, paper says 0.70"
    assert TPKE_K == 3,                        f"TPKE_K={TPKE_K}, paper says 3"
    assert abs(TPKE_DELTA - 0.05) < 1e-9,     f"TPKE_DELTA={TPKE_DELTA}, paper says 0.05"
    assert abs(TPKE_THETA_REM - 0.10) < 1e-9, f"TPKE_THETA_REM={TPKE_THETA_REM}, paper says 0.10"


# ── Defect 2: No agent feature list intersects BANNED_FROM_MODELS ────────────

def test_no_agent_uses_banned_features():
    """
    Read features_used from the active model registry entry for each agent.
    Assert none intersect BANNED_FROM_MODELS.
    """
    import json
    from pathlib import Path
    from app.core.config import get_settings
    from app.core.constants import BANNED_FROM_MODELS

    s = get_settings()
    reg_path = Path(s.model_dir) / "registry.json"
    if not reg_path.exists():
        pytest.skip("registry.json not found — run initialization first")

    reg = json.loads(reg_path.read_text())
    banned = set(BANNED_FROM_MODELS)

    for agent in ("demand", "supplier", "logistics"):
        versions = reg.get(agent, [])
        active = [v for v in versions if v.get("is_active")]
        if not active:
            continue
        features = set(active[-1].get("features_used", []))
        overlap = features & banned
        assert not overlap, (
            f"Agent '{agent}' features_used intersects BANNED_FROM_MODELS: {sorted(overlap)}"
        )


# ── Defect 4: graph_health returns null for uncomputable metrics ──────────────

def test_graph_health_null_for_uncomputable():
    """
    GraphHealthReportPayload.to_dict() must return None (not a literal float)
    for metrics that cannot be computed without a time-series store.
    """
    from app.graph.services.graph_health import GraphHealthReportPayload

    # Construct a payload as it would be built when Neo4j is offline
    payload = GraphHealthReportPayload(
        graph_version=None,
        node_count=None,
        relationship_count=None,
        tpke_version=None,
        prediction_version=None,
        evolving_relationships=None,
        graph_confidence=None,
        graph_freshness=None,
        graph_completeness=None,
        prediction_coverage=None,
        retrieval_success_rate=None,
        average_grounding_confidence=None,
        average_decision_confidence=None,
        graph_reasoning_success=None,
        health_status="OFFLINE",
        overall_health_score=None,
        evolution_history=[],
        ai_health_trends=[],
    )
    d = payload.to_dict()

    # These metrics have no time-series store — must be null, never a literal
    for key in ("graph_freshness", "prediction_coverage", "retrieval_success_rate",
                "average_grounding_confidence", "average_decision_confidence",
                "graph_reasoning_success"):
        assert d[key] is None, (
            f"graph_health.{key}={d[key]!r} — expected None when uncomputable"
        )


# ── Defect 3: FALLBACK_INCIDENTS is empty ────────────────────────────────────

def test_fallback_incidents_is_empty():
    """
    RiskPage must not ship a seed-based incident generator.
    FALLBACK_INCIDENTS must be an empty list.
    """
    import re
    from pathlib import Path

    src = Path("frontend/src/pages/RiskPage.jsx")
    if not src.exists():
        src = Path("../frontend/src/pages/RiskPage.jsx")
    if not src.exists():
        pytest.skip("RiskPage.jsx not found from test working directory")

    text = src.read_text(encoding="utf-8")

    # Must not contain the seed formula
    assert "idx * 7 + 3" not in text, (
        "RiskPage.jsx still contains seed-based incident generator (idx * 7 + 3)"
    )
    # FALLBACK_INCIDENTS must be assigned an empty array
    assert re.search(r"FALLBACK_INCIDENTS\s*=\s*\[\s*\]", text), (
        "FALLBACK_INCIDENTS must be [] — synthetic generator must be removed"
    )
