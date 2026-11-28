"""NetworkX relationship graph for onboarding fraud rings."""
from datetime import datetime, timedelta, timezone
from typing import Iterable

import networkx as nx


def analyze_graph(cases: Iterable[dict]) -> dict:
    """Detect cross-account ID/device reuse and display related graph indicators."""
    cases = list(cases)
    G = nx.Graph()
    risk_indicators: dict[tuple[str, str], set[str]] = {}
    account_keys: dict[str, str] = {}
    for case in cases:
        ref = str(case["external_ref"])
        candidate_id = case.get("candidate_id")
        email = str(case.get("email", "")).strip().lower()
        account_key = (
            f"user:{candidate_id}"
            if candidate_id is not None
            else f"email:{email}" if email else f"case:{ref}"
        )
        account_keys[ref] = account_key
        G.add_node(ref, name=case["candidate_name"], status=case["status"], risk=case["risk_score"])
        for kind in ("device_hash", "ip_address", "doc_id", "face_hash"):
            value = case.get(kind)
            if value:
                shared = f"{kind}:{value}"
                G.add_node(shared, name=shared, type="indicator")
                G.add_edge(ref, shared, type=kind, weight=1.0)
                if kind in {"device_hash", "doc_id"}:
                    risk_indicators.setdefault((kind, str(value)), set()).add(account_key)
    clusters = 0
    shared_scores = 0.0
    for account_set in risk_indicators.values():
        if len(account_set) > 1:
            clusters += 1
            shared_scores += 0.16 * (len(account_set) - 1)
    parsed_cases = []
    for case in cases:
        raw_time = case.get("created_at")
        if raw_time:
            try:
                timestamp = datetime.fromisoformat(str(raw_time).replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
                ref = str(case["external_ref"])
                parsed_cases.append((timestamp, ref, account_keys[ref]))
            except ValueError:
                continue
    now = datetime.now(timezone.utc)
    recent = [item for item in parsed_cases if now - item[0] <= timedelta(hours=1)]
    recent_accounts = {account_key for _, _, account_key in recent}
    if len(recent_accounts) >= 3:
        for index, (_, source, source_account) in enumerate(recent):
            for _, target, target_account in recent[index + 1:]:
                if source_account != target_account:
                    G.add_edge(source, target, type="velocity_burst", weight=0.5)
        clusters += 1
    risk = min(1.0, shared_scores)
    edges = [
        {"source": source, "target": target, "type": data.get("type", "link"), "weight": data.get("weight", 1.0)}
        for source, target, data in G.edges(data=True)
    ]
    nodes = [{"id": n, "name": G.nodes[n].get("name", n), "type": G.nodes[n].get("type", "candidate"), "risk": G.nodes[n].get("risk", risk)} for n in G.nodes]
    return {
        "risk_score": round(risk, 4),
        "linked_cluster_score": round(risk, 4),
        "cluster_count": clusters,
        "nodes": nodes,
        "edges": edges,
    }
