"""The knowledge graph: one connected model that all four workflows read.

    account ─PLACED→ order ─CONTAINS→ product ─IN_CATEGORY→ category     order ─SHIPS_TO / BILLED_TO→ PIN
       │ ─ASKED_FOR→ enquiry ─INCLUDES→ product          │ ─BROWSED→ visit ─VIEWED→ product
       │ ─HAS_CONTACT→ person      ─HAS_TRIGGER→ signal    ─RAISED_TICKET→ ticket
       │ ─HAS_BRANCH→ GSTIN ─AT_PIN→ PIN ─IN_DISTRICT→ district
       └ ─AT_PIN→ PIN   ─IN_CITY→ city   ─IN_STATE→ state   ─LOCATED_IN→ sales region   ─IN_INDUSTRY→ industry

Details that belong to one customer sit on the link (``data``), because a person, a PIN or a product can be shared.
A new kind of data needs one entry in ``ITEMS`` (or a few lines in ``add``); the workflows and the screens keep working.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable, Iterable

import networkx as nx

from . import pins, places
from .dataset import CATALOG

# list on the account -> (relation, node type, node id)
ITEMS: dict[str, tuple[str, str, Callable[[dict[str, Any]], str]]] = {
    "gstin_branches": ("HAS_BRANCH", "GSTIN_BRANCH", lambda x: f"gstin:{x['gstin']}"),
    "contacts": ("HAS_CONTACT", "CONTACT", lambda x: f"contact:{x['email']}"),
    "invoices": ("PLACED", "ORDER", lambda x: f"order:{x['record_id']}"),
    "rfqs": ("ASKED_FOR", "ENQUIRY", lambda x: f"enquiry:{x['record_id']}"),
    "tickets": ("RAISED_TICKET", "SUPPORT_TICKET", lambda x: f"ticket:{x['record_id']}"),
    "public_signals": ("HAS_TRIGGER", "PUBLIC_SIGNAL", lambda x: f"signal:{x['record_id']}"),
    "skus": ("BOUGHT", "PRODUCT", lambda x: f"sku:{x['sku']}"),
    "categories": ("PURCHASED", "HARDWARE_CATEGORY", lambda x: f"cat:{x['category']}"),
    "visits": ("BROWSED", "WEB_VISIT", lambda x: f"visit:{x['session_id']}"),
}


def acct(account_id: int) -> str:
    return f"acct:{account_id}"


class KnowledgeGraph:
    def __init__(self, g: nx.MultiDiGraph | None = None):
        self.g = g if g is not None else nx.MultiDiGraph()
        self._views: dict[int, dict[str, Any]] = {}
        self.memo: dict[Any, Any] = {}

    @classmethod
    def build(cls, accounts: Iterable[dict[str, Any]], sessions: Iterable[dict[str, Any]]) -> "KnowledgeGraph":
        kg = cls()
        by = visits_by_account(sessions)
        for a in accounts:
            kg.add(a, by.get(a["account_id"], []))
        return kg

    # ------------------------------------------------------------------ writing
    def _node(self, nid: str, kind: str, **attrs: Any) -> str:
        if nid not in self.g:
            self.g.add_node(nid, type=kind, **attrs)
        return nid

    def _product(self, sku: str) -> str:
        nid = f"sku:{sku}"
        if nid not in self.g:
            c = CATALOG.get(sku, {})
            self._node(nid, "PRODUCT", label=c.get("name", sku), sku=sku)
            if c:
                self.g.add_edge(nid, self._node(f"cat:{c['category']}", "HARDWARE_CATEGORY", label=c["category"]), key="IN_CATEGORY")
        return nid

    def _pin(self, pin: str) -> str:
        p = pins.clean(pin)
        nid = f"pin:{p}"
        if nid not in self.g:
            d = pins.lookup(p)
            self._node(nid, "LOCATION", label=p, pin=p)
            if d and d["district"]:
                self.g.add_edge(nid, self._node(f"district:{d['district']}", "DISTRICT", label=d["district"]), key="IN_DISTRICT")
        return nid

    def add(self, acc: dict[str, Any], visits: list[dict[str, Any]]) -> None:
        g, me = self.g, acct(acc["account_id"])
        g.add_node(me, type="ACCOUNT", account_id=acc["account_id"], kind=acc["kind"], label=acc["name"],
                   facts={k: v for k, v in acc.items() if k not in ITEMS})
        g.add_edge(me, self._node(f"hub:{acc['region']}", "HUB", label=acc["region"]), key="LOCATED_IN")
        g.add_edge(me, self._node(f"industry:{acc['vertical']}", "INDUSTRY", label=acc["vertical"]), key="IN_INDUSTRY")
        self._place(me, acc)
        for field, (rel, kind, node_id) in ITEMS.items():
            for x in visits if field == "visits" else acc.get(field, []):
                if field == "skus":
                    nid = self._product(x["sku"])
                elif field in ("categories", "contacts", "gstin_branches"):
                    nid = self._node(node_id(x), kind, label=x.get("category") or x.get("email") or x.get("gstin"))
                else:
                    nid = self._node(node_id(x), kind)
                g.add_edge(me, nid, key=rel, data=x)
                if field == "gstin_branches":
                    self._place(nid, x)
                elif field in ("invoices", "rfqs", "visits"):
                    link = {"invoices": "CONTAINS", "rfqs": "INCLUDES", "visits": "VIEWED"}[field]
                    for line in x["lines" if field == "invoices" else "items"]:
                        if line.get("sku"):
                            g.add_edge(nid, self._product(line["sku"]), key=link, qty=line.get("qty") or line.get("views"))
                    for side, rel_ in (("bill_to", "BILLED_TO"), ("ship_to", "SHIPS_TO")):
                        if pins.clean((x.get(side) or {}).get("pin")):
                            g.add_edge(nid, self._pin(x[side]["pin"]), key=rel_)

    def _place(self, nid: str, x: dict[str, Any]) -> None:
        if pins.clean(x.get("pin")):
            self.g.add_edge(nid, self._pin(x["pin"]), key="AT_PIN")
        if x.get("city"):
            self.g.add_edge(nid, self._node(f"city:{x['city']}", "CITY", label=x["city"]), key="IN_CITY")
        if x.get("state_code"):
            self.g.add_edge(nid, self._node(f"state:{x['state_code']}", "STATE", label=x.get("state_name") or x["state_code"]), key="IN_STATE")

    def remove(self, account_id: int) -> None:
        """Take one customer out, with everything that only that customer used."""
        me = acct(account_id)
        if me not in self.g:
            return
        loose = list(self.g.successors(me))
        self.g.remove_node(me)
        while loose:
            n = loose.pop()
            if n in self.g and self.g.in_degree(n) == 0:
                loose += self.g.successors(n)
                self.g.remove_node(n)

    def patched(self, gone: Iterable[int], changed: Iterable[dict[str, Any]], visits: dict[int, list[dict[str, Any]]]) -> "KnowledgeGraph":
        """A new graph with only these customers replaced. The old one stays as it is for requests still reading it."""
        kg = KnowledgeGraph(self.g.copy())
        changed = list(changed)
        for aid in {*gone, *(a["account_id"] for a in changed)}:
            kg.remove(aid)
        for a in changed:
            kg.add(a, visits.get(a["account_id"], []))
        return kg

    # ------------------------------------------------------------------ reading
    def linked(self, nid: str, rel: str) -> list[dict[str, Any]]:
        """What is on the links of one kind, in the order they were added."""
        return [d["data"] for _, _, k, d in self.g.out_edges(nid, keys=True, data=True) if k == rel]

    def account(self, account_id: int) -> dict[str, Any] | None:
        """One customer, put together from its node and links."""
        v = self._views.get(account_id)
        if v is None and acct(account_id) in self.g:
            by_rel: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for _, _, k, d in self.g.out_edges(acct(account_id), keys=True, data=True):
                if "data" in d:
                    by_rel[k].append(d["data"])
            v = self._views[account_id] = {**self.g.nodes[acct(account_id)]["facts"], **{f: by_rel.get(rel, []) for f, (rel, _, _) in ITEMS.items()}}
        return v

    def ids(self, kind: str = "account") -> set[int]:
        if ("ids", kind) not in self.memo:
            self.memo["ids", kind] = {d["account_id"] for _, d in self.g.nodes(data=True) if d["type"] == "ACCOUNT" and d["kind"] == kind}
        return self.memo["ids", kind]

    def accounts(self, kind: str = "account", only: set[int] | None = None) -> list[dict[str, Any]]:
        return [self.account(i) for i in sorted(self.ids(kind) if only is None else self.ids(kind) & only)]  # type: ignore[misc]

    def into(self, nid: str, *rels: str) -> set[int]:
        """Customers that reach a node by these links: directly, through a GST branch or through an order. Do not change the result."""
        if (nid, rels) in self.memo:
            return self.memo[nid, rels]
        out: set[int] = set()
        if nid not in self.g:
            return out
        for u, _, k in self.g.in_edges(nid, keys=True):
            if k in rels:
                if self.g.nodes[u]["type"] == "ACCOUNT":
                    out.add(self.g.nodes[u]["account_id"])
                elif self.g.nodes[u]["type"] == "GSTIN_BRANCH":
                    out |= self.into(u, "HAS_BRANCH")
                elif self.g.nodes[u]["type"] == "ORDER":
                    out |= self.into(u, "PLACED")
        self.memo[nid, rels] = out
        return out

    def buyers(self, skus: Iterable[str]) -> set[int]:
        return set().union(*(self.into(f"sku:{s}", "BOUGHT") for s in skus))

    def industry(self, vertical: str) -> set[int]:
        return self.into(f"industry:{vertical}", "IN_INDUSTRY")

    def similar(self, account_id: int, vertical: str, skus: Iterable[str]) -> set[int]:
        """Customers of the same kind that share at least one purchase with this one."""
        return (self.industry(vertical) & self.ids() & self.buyers(skus)) - {account_id}

    def region(self, region: str) -> set[int]:
        return self.into(f"hub:{region}", "LOCATED_IN")

    def at_pin(self, pin: str, head_office: bool = False) -> set[int]:
        nid = f"pin:{pins.clean(pin)}"
        if head_office:
            return {self.g.nodes[u]["account_id"] for u, _, k in self.g.in_edges(nid, keys=True) if k == "AT_PIN" and self.g.nodes[u]["type"] == "ACCOUNT"} if nid in self.g else set()
        return self.into(nid, "AT_PIN")

    def at(self, geo: dict[str, str]) -> set[int]:
        """Customers at a place. A PIN or district also finds the customers we deliver to there."""
        kind, v = geo["kind"], geo["value"]
        if kind == "region":
            return self.region(v)
        if kind == "city":
            return self.into(f"city:{v}", "IN_CITY")
        if kind == "state":
            return self.into(f"state:{v}", "IN_STATE")
        if kind == "pin":
            return self.into(f"pin:{v}", "AT_PIN", "SHIPS_TO")
        if kind == "district":
            found = [p for d in v.split("|") if f"district:{d}" in self.g for p in self.g.predecessors(f"district:{d}")]
        else:
            found = [n for n, d in self.g.nodes(data=True) if d["type"] == "LOCATION" and places.matches(geo, d["pin"])]
        return set().union(*(self.into(p, "AT_PIN", "SHIPS_TO") for p in found))

    def counts(self) -> tuple[dict[str, int], dict[str, int]]:
        n: dict[str, int] = defaultdict(int)
        e: dict[str, int] = defaultdict(int)
        for _, d in self.g.nodes(data=True):
            n[d["type"]] += 1
        for _, _, k in self.g.edges(keys=True):
            e[k] += 1
        return dict(n), dict(e)


def visits_by_account(sessions: Iterable[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for s in sessions:
        if s["account_id"]:
            out[s["account_id"]].append(s)
    return out
