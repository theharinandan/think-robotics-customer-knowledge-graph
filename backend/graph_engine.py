"""NetworkX knowledge graph + deterministic, non-overlapping layouts for React Flow."""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import networkx as nx

from .knowledge import ITEMS, acct
from .pipeline import State
from .workflows import account_signals, inr

TYPE_ORDER = ["GSTIN_BRANCH", "CONTACT", "HARDWARE_CATEGORY", "PRODUCT", "ORDER", "ENQUIRY", "SUPPORT_TICKET", "PUBLIC_SIGNAL", "WEB_VISIT",
              "LOCATION", "DISTRICT", "INDUSTRY", "NEXT_NEED"]
REGIONS = ["Bengaluru", "Pune", "Hyderabad", "Chennai", "NCR", "Other"]


def build_graph(state: State, only: set[int] | None = None) -> nx.MultiDiGraph:
    """What the screen draws: the newest links around each customer in the shared graph, with words to show on each card."""
    kg = state.graph
    g = nx.MultiDiGraph()
    for acc in state.accounts.values():
        if acc["kind"] == "unresolved" or (only is not None and acc["account_id"] not in only):
            continue
        acc = kg.account(acc["account_id"])
        aid = acct(acc["account_id"])

        def link(field: str, x: dict[str, Any], label: str, sub: str = "", rel: str | None = None, text: str | None = None, edge_ev: list[str] | None = None, **more: Any) -> None:
            r, kind, node_id = ITEMS[field]
            nid = node_id(x)
            assert kg.g.has_edge(aid, nid, r)  # never draw a link the graph does not hold
            g.add_node(nid, type=kind, label=label, sub=sub, **more)
            g.add_edge(aid, nid, rel=rel or r, **({"label": text} if text else {}), evidence=edge_ev or more.get("evidence", []))

        g.add_node(aid, type="ACCOUNT", label=acc["name"], account_id=acc["account_id"], kind=acc["kind"],
                   region=acc["region"], vertical=acc["vertical"], revenue=acc["lifetime_revenue"], health=acc["health"],
                   sub=f"{acc['vertical']} · {acc.get('area') or acc.get('city')}", evidence=acc["record_ids"][:1])
        hub = f"hub:{acc['region']}"
        g.add_node(hub, type="HUB", label=acc["region"])
        g.add_edge(aid, hub, rel="LOCATED_IN")
        ind = f"industry:{acc['vertical']}"
        g.add_node(ind, type="INDUSTRY", label=acc["vertical"], sub=f"{len(kg.industry(acc['vertical']) & kg.ids())} customers")
        g.add_edge(aid, ind, rel="IN_INDUSTRY")
        for pin in [v for _, v, k in kg.g.out_edges(aid, keys=True) if k == "AT_PIN"]:
            district = next((kg.g.nodes[d]["label"] for d in kg.g.successors(pin)), "")
            g.add_node(pin, type="LOCATION", label=f"PIN {kg.g.nodes[pin]['pin']}", sub=f"{district + ' · ' if district else ''}{len(kg.into(pin, 'AT_PIN') & kg.ids())} customers here")
            g.add_edge(aid, pin, rel="AT_PIN")
        for b in acc["gstin_branches"]:
            link("gstin_branches", b, b["gstin"], f"{b['state_name']} ({b['state_code']}) · {b.get('pin') or ''}", verified=True,
                 evidence=[f"EV-{state.records[b['record_ids'][0]]['seq']:04d}"])
        for c in acc["contacts"][:4]:
            link("contacts", c, c["name"], c.get("title") or "", evidence=[c["ev"]])
        for cat in acc["categories"][:5]:
            evs = [e for s in acc["skus"] if s.get("evidence") for e in s["evidence"][:1]]
            link("categories", cat, cat["category"], text=inr(cat["amount"]), edge_ev=evs[:2])
        for s in acc["skus"][:3]:
            link("skus", s, s["name"], f"{s['qty']} bought in {s['orders']} order{'s' if s['orders'] != 1 else ''}", evidence=s["evidence"][:3])
        for i in acc["invoices"][-2:]:
            link("invoices", i, i["invoice_no"] or i["record_id"], f"{i['date']} · {inr(i['amount'])}", evidence=[i["ev"]])
            for l in i["lines"]:
                if f"sku:{l['sku']}" in g:
                    g.add_edge(ITEMS["invoices"][2](i), f"sku:{l['sku']}", rel="CONTAINS", evidence=[i["ev"]])
        for r in [r for r in acc["rfqs"] if r["status"] in ("Open", "Abandoned BOM", "Quoted")][:2]:
            link("rfqs", r, r["rfq_no"] or r["record_id"], f"{r['status']} · {r['date']}", evidence=[r["ev"]])
        for t in acc["tickets"][:3]:
            link("tickets", t, t["ticket_no"], f"{t['severity']} · {t['status']}", severity=t["severity"], status=t["status"], evidence=[t["ev"]])
        for p in acc["public_signals"][:3]:
            link("public_signals", p, p["kind"], p["title"], evidence=[p["ev"]])
        for v in acc["visits"][:2]:
            link("visits", v, "Website visit", f"{v['started_at'][:10]} · {', '.join(i['sku'] for i in v['items'][:2])}", text=f"Browsed ({v['confidence']:.0%} sure)", evidence=[])
        for s in account_signals(acc, kg):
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
    if account_id not in state.accounts:
        return None
    acc = state.accounts[account_id]
    peers = [a for a in state.active_accounts() if a["account_id"] != account_id and a["region"] == acc["region"]
             and a["vertical"] == acc["vertical"]][:4]
    g = build_graph(state, {account_id, *(p["account_id"] for p in peers)})
    center = acct(account_id)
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
    kg = state.graph
    counts, rels = kg.counts()
    t = territory_graph(state)
    return {"node_counts": counts, "edge_counts": rels, "total_nodes": kg.g.number_of_nodes(),
            "total_edges": kg.g.number_of_edges(), "territory": t,
            "accounts": [{"account_id": a["account_id"], "name": a["name"], "kind": a["kind"], "region": a["region"]}
                         for a in state.accounts.values() if a["kind"] != "unresolved"]}


SOURCE_WORD = {"ERP_GST_INVOICE": "Invoice", "CRM_MASTER": "CRM", "SUPPORT_TICKET": "Support ticket", "WEB_RFQ": "Website enquiry", "PUBLIC_EVIDENCE": "Public news"}
SHOW = 12


def customer_map(state: State, account_id: int) -> dict[str, Any] | None:
    """One customer as a few branches, small enough for a phone. ``total`` is the true count; ``items`` holds the newest ones.
    Products, places and similar companies carry ``others``: the customers on the far side of the same link."""
    kg = state.graph
    acc = kg.account(account_id)
    if not acc:
        return None

    def names(ids: set[int]) -> list[dict[str, Any]]:
        rows = kg.accounts(only=ids - {account_id})
        return [{"account_id": a["account_id"], "name": a["name"]} for a in sorted(rows, key=lambda a: -a["lifetime_revenue"])]

    branches: list[dict[str, Any]] = []

    def branch(key: str, label: str, link: str, items: list[dict[str, Any]], total: int | None = None) -> None:
        if items:
            branches.append({"key": key, "label": label, "link": link, "total": len(items) if total is None else total, "items": items[:SHOW]})

    recs = [state.records[r] for r in acc["record_ids"] if r in state.records]
    branch("records", "Joined records", "was joined from", [{"label": r["name"] or r["record_id"], "sub": f"{SOURCE_WORD.get(r['source'], r['source'])} · {(r.get('event_date') or '')[:10]}".rstrip(" ·"), "evidence": f"EV-{r['seq']:04d}"} for r in recs])
    branch("orders", "Orders", "placed", [{"label": f"{i['invoice_no'] or i['record_id']} · {inr(i['amount'])}", "sub": f"{i['date']} · {i['payment_status']}", "evidence": i["ev"]} for i in reversed(acc["invoices"])])
    branch("products", "Products", "bought", [{"label": s["name"], "sub": f"{s['qty']} bought · {inr(s['amount'])}", "evidence": (s["evidence"] or [None])[0], "others": names(kg.buyers([s["sku"]]))} for s in acc["skus"]])
    branch("needs", "Next needs", "may need", [{"label": s["title"], "sub": f"{inr(s['est_value'])} · {s['urgency']}", "evidence": (s["trigger_evidence"] or [None])[0]} for s in account_signals(acc, kg)])
    branch("people", "People", "is reached through", [{"label": c["name"], "sub": (c.get("title") or "").strip("—- "), "email": c.get("email"), "evidence": c["ev"]} for c in acc["contacts"]])
    branch("problems", "Support", "raised", [{"label": t["subject"], "sub": f"{t['severity']} · {t['status']} · {t['date']}", "evidence": t["ev"], "alert": t["status"] != "Resolved"} for t in reversed(acc["tickets"])])
    branch("enquiries", "Enquiries", "asked for", [{"label": ", ".join(i["name"] for i in r["items"][:2]) or r["rfq_no"], "sub": f"{r['status']} · {r['date']}", "evidence": r["ev"]} for r in reversed(acc["rfqs"])])
    places = [{"label": b.get("city") or b["state_name"], "sub": f"GSTIN {b['gstin']}", "evidence": f"EV-{state.records[b['record_ids'][0]]['seq']:04d}", "others": names(kg.at_pin(b["pin"])) if b.get("pin") else []} for b in acc["gstin_branches"]]
    if not places and acc.get("city"):
        places = [{"label": acc["city"], "sub": f"PIN {acc['pin']}" if acc.get("pin") else "", "others": names(kg.at_pin(acc["pin"])) if acc.get("pin") else []}]
    branch("places", "Places", "works from", places)
    branch("news", "News", "was in", [{"label": p["title"], "sub": f"{p['kind']} · {p['date']}", "evidence": p["ev"]} for p in reversed(acc["public_signals"])])
    branch("visits", "Website visits", "browsed", [{"label": ", ".join(i["sku"] for i in v["items"][:3]) or "Browsed the site", "sub": f"{v['started_at'][:10]} · {v['confidence']:.0%} sure it was them"} for v in reversed(acc["visits"])])
    alike = names(kg.similar(account_id, acc["vertical"], [s["sku"] for s in acc["skus"]]))
    branch("similar", "Similar customers", "is like", [{"label": a["name"], "sub": "Same industry, and bought at least one of the same products", "account_id": a["account_id"]} for a in alike])
    return {"account_id": account_id, "name": acc["name"], "kind": acc["kind"], "vertical": acc["vertical"], "city": acc["city"], "revenue": acc["lifetime_revenue"],
            "health": acc["health"], "records": len(recs), "systems": len({r["source"] for r in recs}), "branches": branches}
