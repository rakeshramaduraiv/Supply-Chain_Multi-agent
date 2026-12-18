"""
AMASCI Knowledge Graph Health Monitoring Service
=================================================
Computes graph health indicators from the live Neo4j graph and model registry.
If a metric cannot be computed (Neo4j offline, registry missing), it is
returned as null — never as a hardcoded literal.

No hardcoded dates, coverage percentages, confidence scores, or timing values.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.graph.connection import Neo4jConnectionManager, get_connection_manager

logger = logging.getLogger(__name__)


@dataclass
class GraphHealthReportPayload:
    """Standardized Graph Health Report schema. All float fields may be None."""
    graph_version: int | None
    node_count: int | None
    relationship_count: int | None
    tpke_version: str | None
    prediction_version: str | None
    evolving_relationships: int | None
    graph_confidence: float | None
    graph_freshness: float | None
    graph_completeness: float | None
    prediction_coverage: float | None
    retrieval_success_rate: float | None
    average_grounding_confidence: float | None
    average_decision_confidence: float | None
    graph_reasoning_success: float | None
    health_status: str
    overall_health_score: float | None
    evolution_history: list[dict[str, Any]] = field(default_factory=list)
    ai_health_trends: list[dict[str, Any]] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        def _r(v):
            return round(v, 4) if isinstance(v, float) else v
        return {
            "graph_version": self.graph_version,
            "node_count": self.node_count,
            "relationship_count": self.relationship_count,
            "tpke_version": self.tpke_version,
            "prediction_version": self.prediction_version,
            "evolving_relationships": self.evolving_relationships,
            "graph_confidence": _r(self.graph_confidence),
            "graph_freshness": _r(self.graph_freshness),
            "graph_completeness": _r(self.graph_completeness),
            "prediction_coverage": _r(self.prediction_coverage),
            "retrieval_success_rate": _r(self.retrieval_success_rate),
            "average_grounding_confidence": _r(self.average_grounding_confidence),
            "average_decision_confidence": _r(self.average_decision_confidence),
            "graph_reasoning_success": _r(self.graph_reasoning_success),
            "health_status": self.health_status,
            "overall_health_score": _r(self.overall_health_score),
            "evolution_history": self.evolution_history,
            "ai_health_trends": self.ai_health_trends,
            "timestamp": self.timestamp,
        }


class GraphHealthService:
    """
    Knowledge Graph Health Monitoring Engine.
    All metrics are computed from the live graph and registry.
    Metrics that cannot be computed are returned as null.
    """

    def __init__(self, connection: Neo4jConnectionManager | None = None):
        self._conn = connection or get_connection_manager()

    async def get_graph_health(self) -> GraphHealthReportPayload:
        """Compute all health indicators from live sources."""
        now = datetime.now(timezone.utc).isoformat()

        # ── Neo4j queries ─────────────────────────────────────────────────────
        graph_ver: int | None = None
        tpke_muts: int | None = None
        node_count: int | None = None
        rel_count: int | None = None
        tpke_edge_count: int | None = None
        neo4j_ok = False

        try:
            q_meta = (
                "MATCH (meta:_GraphMeta {key: 'active_version'}) "
                "RETURN meta.version AS version, meta.tpke_mutations AS tpke_mutations"
            )
            recs_meta = await self._conn.execute_query(q_meta)
            if recs_meta:
                graph_ver = int(recs_meta[0].get("version", 1))
                tpke_muts = int(recs_meta[0].get("tpke_mutations", 0))

            q_counts = (
                "MATCH (n) OPTIONAL MATCH (n)-[r]->() "
                "RETURN count(DISTINCT n) AS node_count, count(r) AS rel_count"
            )
            recs_counts = await self._conn.execute_query(q_counts)
            if recs_counts:
                node_count = int(recs_counts[0]["node_count"])
                rel_count = int(recs_counts[0]["rel_count"])

            q_tpke = "MATCH ()-[r:TPKE_INFERRED]->() RETURN count(r) AS cnt"
            recs_tpke = await self._conn.execute_query(q_tpke)
            if recs_tpke:
                tpke_edge_count = int(recs_tpke[0]["cnt"])

            neo4j_ok = True
        except Exception as e:
            logger.warning(f"[GraphHealth] Neo4j query failed: {e}")

        # ── Model registry ────────────────────────────────────────────────────
        active_model_version: str | None = None
        try:
            import json
            from pathlib import Path
            from app.core.config import get_settings
            _s = get_settings()
            reg_path = Path(_s.model_dir) / "registry.json"
            if reg_path.exists():
                reg = json.loads(reg_path.read_text())
                for agent in ("demand", "supplier", "logistics"):
                    versions = reg.get(agent, [])
                    active = [v for v in versions if v.get("is_active")]
                    if active:
                        active_model_version = active[-1].get("version_id")
                        break
        except Exception as e:
            logger.warning(f"[GraphHealth] Registry read failed: {e}")

        # ── Compute derived metrics — null if inputs unavailable ──────────────
        # graph_confidence: avg TPKE edge confidence from Neo4j
        graph_confidence: float | None = None
        if neo4j_ok:
            try:
                q_conf = "MATCH ()-[r:TPKE_INFERRED]->() RETURN avg(r.confidence) AS avg_conf"
                recs_conf = await self._conn.execute_query(q_conf)
                if recs_conf and recs_conf[0]["avg_conf"] is not None:
                    graph_confidence = float(recs_conf[0]["avg_conf"])
            except Exception:
                pass

        # graph_completeness: fraction of nodes with entity_id property
        graph_completeness: float | None = None
        if neo4j_ok and node_count:
            try:
                q_comp = (
                    "MATCH (n) WHERE n.entity_id IS NOT NULL "
                    "RETURN count(n) AS cnt"
                )
                recs_comp = await self._conn.execute_query(q_comp)
                if recs_comp:
                    graph_completeness = round(int(recs_comp[0]["cnt"]) / node_count, 4)
            except Exception:
                pass

        # overall_health_score: simple ratio of non-null indicators
        indicators = [graph_ver, node_count, rel_count, tpke_edge_count]
        non_null = sum(1 for v in indicators if v is not None)
        overall_health_score = round(non_null / len(indicators), 4) if indicators else None

        health_status = (
            "ONLINE" if neo4j_ok and node_count and node_count > 0
            else "DEGRADED" if neo4j_ok
            else "OFFLINE"
        )

        # evolution_history: real version entries from Neo4j, empty if unavailable
        evolution_history: list[dict[str, Any]] = []
        if neo4j_ok:
            try:
                q_hist = (
                    "MATCH (meta:_GraphMeta) "
                    "RETURN meta.version AS version, meta.node_count AS nodes, "
                    "meta.rel_count AS relationships, meta.updated_at AS timestamp, "
                    "meta.trigger AS trigger "
                    "ORDER BY meta.version"
                )
                recs_hist = await self._conn.execute_query(q_hist)
                for r in (recs_hist or []):
                    evolution_history.append({
                        "version": r.get("version"),
                        "nodes": r.get("nodes"),
                        "relationships": r.get("relationships"),
                        "timestamp": r.get("timestamp"),
                        "trigger": r.get("trigger"),
                    })
            except Exception:
                pass

        # ai_health_trends: empty — no historical trend data available without
        # a time-series store. Returning [] is honest; the UI renders em-dashes.
        ai_health_trends: list[dict[str, Any]] = []

        return GraphHealthReportPayload(
            graph_version=graph_ver,
            node_count=node_count,
            relationship_count=rel_count,
            tpke_version=f"v2.1.0-t{tpke_muts}" if tpke_muts is not None else None,
            prediction_version=active_model_version,
            evolving_relationships=tpke_edge_count,
            graph_confidence=graph_confidence,
            graph_freshness=None,           # no time-series store — cannot compute
            graph_completeness=graph_completeness,
            prediction_coverage=None,       # no time-series store — cannot compute
            retrieval_success_rate=None,    # no time-series store — cannot compute
            average_grounding_confidence=None,
            average_decision_confidence=None,
            graph_reasoning_success=None,
            health_status=health_status,
            overall_health_score=overall_health_score,
            evolution_history=evolution_history,
            ai_health_trends=ai_health_trends,
        )
