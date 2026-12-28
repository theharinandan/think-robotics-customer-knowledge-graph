"""NetworkX knowledge graph + deterministic, non-overlapping layouts for React Flow."""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import networkx as nx

from .pipeline import State
from .workflows import account_signals, inr

TYPE_ORDER = ["GSTIN_BRANCH", "CONTACT", "HARDWARE_CATEGORY", "SUPPORT_TICKET", "PUBLIC_SIGNAL", "WEB_VISIT", "NEXT_NEED"]
REGIONS = ["Bengaluru", "Pune", "Hyderabad", "Chennai", "NCR", "Other"]


def build_graph(state: State) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for acc in state.accounts.values():
        if acc["kind"] == "unresolved":
            continue
        aid = f"acct:{acc['account_id']}"
        g.add_node(aid, type="ACCOUNT", label=acc["name"], account_id=acc["account_id"], kind=acc["kind"],
                   region=acc["region"], vertical=acc["vertical"], revenue=acc["lifetime_revenue"], health=acc["health"],
                   sub=f"{acc['vertical']} · {acc.get('area') or acc.get('city')}", evidence=acc["record_ids"][:1])
        hub = f"hub:{acc['region']}"
        g.add_node(hub, type="HUB", label=acc["region"])
        g.add_edge(aid, hub, rel="LOCATED_IN")
        for b in acc["gstin_branches"]:
            nid = f"gstin:{b['gstin']}"
            g.add_node(nid, type="GSTIN_BRANCH", label=b["gstin"], sub=f"{b['state_name']} ({b['state_code']}) · {b.get('pin') or ''}",
                       evidence=[f"EV-{state.records[b['record_ids'][0]]['seq']:04d}"], verified=True)
            g.add_edge(aid, nid, rel="HAS_BRANCH")
        for c in acc["contacts"][:4]:
            nid = f"contact:{c['email']}"
            g.add_node(nid, type="CONTACT", label=c["name"], sub=c.get("title") or "", evidence=[c["ev"]])
            g.add_edge(aid, nid, rel="HAS_CONTACT")
        for cat in acc["categories"][:5]:
            nid = f"cat:{cat['category']}"
            evs = [e for s in acc["skus"] if s.get("evidence") for e in s["evidence"][:1]]
            g.add_node(nid, type="HARDWARE_CATEGORY", label=cat["category"])
            g.add_edge(aid, nid, rel="PURCHASED", amount=cat["amount"], label=inr(cat["amount"]), evidence=evs[:2])
        for t in acc["tickets"][:3]:
            nid = f"ticket:{t['ticket_no']}"
            g.add_node(nid, type="SUPPORT_TICKET", label=t["ticket_no"], sub=f"{t['severity']} · {t['status']}",
                       severity=t["severity"], status=t["status"], evidence=[t["ev"]])
            g.add_edge(aid, nid, rel="RAISED_TICKET")
        for p in acc["public_signals"][:3]:
            nid = f"signal:{p['record_id']}"
            g.add_node(nid, type="PUBLIC_SIGNAL", label=p["kind"], sub=p["title"], evidence=[p["ev"]])
            g.add_edge(aid, nid, rel="HAS_TRIGGER")
        for v in state.visits(acc["account_id"])[:2]:
            nid = f"visit:{v['session_id']}"
            g.add_node(nid, type="WEB_VISIT", label="Website visit", sub=f"{v['started_at'][:10]} · {', '.join(i['sku'] for i in v['items'][:2])}", evidence=[])
            g.add_edge(aid, nid, rel="BROWSED", label=f"Browsed ({v['confidence']:.0%} sure)")
        for s in account_signals(acc):
            nid = f"need:{s['id']}"
            g.add_node(nid, type="NEXT_NEED", label=s["title"], sub=f"{inr(s['est_value'])} · {s['urgency']}",
                       evidence=s["trigger_evidence"][:3], gated=bool(s["gate"]))
            g.add_edge(aid, nid, rel="NEXT_NEED")
    return g


def _node(nid: str, data: dict[str, Any], x: float, y: float) -> dict[str, Any]:
    return {"id": nid, "type": "kg", "position": {"x": round(x, 1), "y": round(y, 1)},
            "data": {"nodeType": data.get("type"), **{k: v for k, v in data.items() if k != "type"}}}


def _edges(g: nx.MultiDiGraph, keep: set[str]) -> list[dict[str, Any]]:
    out = []
    for i, (u, v, d) in enumerate(g.edges(data=True)):
        if u in keep and v in keep:
            out.append({"id": f"e{i}-{u}-{v}", "source": u, "target": v, "label": d.get("label") or d["rel"].replace("_", " ").title(),
                        "data": {"rel": d["rel"], "evidence": d.get("evidence", [])}})
    return out


def ego_graph(state: State, account_id: int) -> dict[str, Any] | None:
    g = build_graph(state)
    center = f"acct:{account_id}"
    if center not in g:
        return None
    nbrs = [v for _, v, d in g.out_edges(center, data=True) if d["rel"] != "LOCATED_IN"]
    nbrs = list(dict.fromkeys(nbrs))
    nbrs.sort(key=lambda n: (TYPE_ORDER.index(g.nodes[n]["type"]) if g.nodes[n]["type"] in TYPE_ORDER else 99, n))
    nodes = [_node(center, g.nodes[center], 0, 0)]
    n = max(1, len(nbrs))
    # concentric rings: radius grows with count so 220px cards never overlap
    inner = nbrs[: min(len(nbrs), 10)]
    outer = nbrs[len(inner):]
    for ring, members, base in ((0, inner, 330.0), (1, outer, 560.0)):
        m = len(members)
        if not m:
            continue
        r = max(base, (m * 250) / (2 * math.pi))
        for i, nid in enumerate(members):
            ang = -math.pi / 2 + 2 * math.pi * i / m + (math.pi / m if ring else 0)
            nodes.append(_node(nid, g.nodes[nid], r * math.cos(ang) * 1.25, r * math.sin(ang)))
    # lookalike peers: same region + vertical, placed on the far right column
    acc = state.accounts[account_id]
    peers = [a for a in state.active_accounts() if a["account_id"] != account_id and a["region"] == acc["region"]
             and a["vertical"] == acc["vertical"]][:4]
    edges = _edges(g, {nd["id"] for nd in nodes})
    max_x = max(nd["position"]["x"] for nd in nodes)
    for i, p in enumerate(peers):
        pid = f"acct:{p['account_id']}"
        nodes.append(_node(pid, {**g.nodes[pid], "peer": True}, max_x + 340, -240 + i * 160))
        edges.append({"id": f"peer-{account_id}-{p['account_id']}", "source": center, "target": pid, "label": "Corridor Lookalike",
                      "data": {"rel": "LOOKALIKE", "evidence": []}, "animated": True})
    counts: dict[str, int] = defaultdict(int)
    for nd in nodes:
        counts[nd["data"]["nodeType"]] += 1
    return {"view": "ego", "center": center, "nodes": nodes, "edges": edges, "counts": dict(counts), "ring_size": n}


def territory_graph(state: State, region: str | None = None) -> dict[str, Any]:
    g = build_graph(state)
    regions = [r for r in REGIONS if any(a["region"] == r for a in state.active_accounts())]
    if region and region in regions:
        regions = [region]
    col_w = 560.0
    nodes: list[dict[str, Any]] = []
    keep: set[str] = set()
    cats: dict[str, None] = {}
    max_accs = 0
    for ci, reg in enumerate(regions):
        hx = ci * col_w
        hid = f"hub:{reg}"
        accs = sorted([a for a in state.accounts.values() if a["region"] == reg and a["kind"] in ("account", "prospect")],
                      key=lambda a: (a["kind"] != "account", -a["lifetime_revenue"]))
        rev = sum(a["lifetime_revenue"] for a in accs)
        max_accs = max(max_accs, len(accs))
        nodes.append(_node(hid, {"type": "HUB", "label": reg, "sub": f"{sum(1 for a in accs if a['kind'] == 'account')} accounts · {inr(rev)}"}, hx + 120, 0))
        keep.add(hid)
        for i, a in enumerate(accs):
            nid = f"acct:{a['account_id']}"
            col, row = i % 2, i // 2
            nodes.append(_node(nid, g.nodes[nid], hx + col * 250, 170 + row * 120))
            keep.add(nid)
            for _, v, d in g.out_edges(nid, data=True):
                if d["rel"] == "PURCHASED":
                    cats[v] = None
    cy = 170 + ((max_accs + 1) // 2) * 120 + 140
    cat_list = sorted(cats)
    span = max(1, len(regions)) * col_w
    step = span / max(1, len(cat_list))
    for i, c in enumerate(cat_list):
        nodes.append(_node(c, g.nodes[c], i * step, cy))
        keep.add(c)
    edges = _edges(g, keep)
    edges = [e for e in edges if e["data"]["rel"] in ("LOCATED_IN", "PURCHASED")]
    for e in edges:
        if e["data"]["rel"] == "LOCATED_IN":
            e["source"], e["target"] = e["target"], e["source"]
            e["label"] = ""
    counts: dict[str, int] = defaultdict(int)
    for nd in nodes:
        counts[nd["data"]["nodeType"]] += 1
    return {"view": "territory", "regions": regions, "nodes": nodes, "edges": edges, "counts": dict(counts)}


def overview(state: State) -> dict[str, Any]:
    g = build_graph(state)
    counts: dict[str, int] = defaultdict(int)
    for _, d in g.nodes(data=True):
        counts[d["type"]] += 1
    rels: dict[str, int] = defaultdict(int)
    for _, _, d in g.edges(data=True):
        rels[d["rel"]] += 1
    t = territory_graph(state)
    return {"node_counts": dict(counts), "edge_counts": dict(rels), "total_nodes": g.number_of_nodes(),
            "total_edges": g.number_of_edges(), "territory": t,
            "accounts": [{"account_id": a["account_id"], "name": a["name"], "kind": a["kind"], "region": a["region"]}
                         for a in state.accounts.values() if a["kind"] != "unresolved"]}
