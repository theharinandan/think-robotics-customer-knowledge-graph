"""Deterministic multi-stage entity resolution.

Stages: normalization -> blocking -> explainable pairwise scoring with a hard PAN
negative guardrail -> human decisions -> transitive closure with bridge-edge pruning
-> PAN-conflict safety split -> ground-truth evaluation.
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import combinations
from typing import Any, Iterable

import networkx as nx

from . import match_model
from .gstin_utils import validate_gstin
from .seed_data import FREEMAIL, RESELLER_DOMAINS

try:  # optional accelerator, never required
    from rapidfuzz import fuzz as _rf_fuzz  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    _rf_fuzz = None

AUTO_MERGE = 0.72
SAME_NAME = 0.93
NAME_PLACE_REVIEW = 0.58
ONLY_CANDIDATE = 0.74  # just above the merge line, so such a link never makes an account look 'Confirmed'
REVIEW_MIN = 0.55
BRIDGE_PRUNE_BELOW = 0.85

W_GSTIN = 0.98
W_PAN = 0.92
W_DOMAIN = 0.48
W_NAME = 0.38
W_EMAIL = 0.42
W_PHONE = 0.36
W_SHARED_DOMAIN = 0.18
W_OTHER_BUSINESS = 0.18
SHARED_NAMES = 3  # an e-mail, phone or domain seen under this many unrelated names belongs to an agent, not a company
W_GEO = 0.08

# Initial configuration. Treat as a starting point: calibrate against labelled data
# (synthetic ground truth + reviewer decisions) with /api/admin/er-config/evaluate.
DEFAULT_CONFIG: dict[str, float] = {
    "w_gstin": W_GSTIN, "w_pan": W_PAN, "w_domain": W_DOMAIN, "w_name": W_NAME, "w_email": W_EMAIL, "w_phone": W_PHONE, "w_geo": W_GEO,
    "w_shared_domain": W_SHARED_DOMAIN, "w_other_business": W_OTHER_BUSINESS,
    "auto_merge": AUTO_MERGE, "review_min": REVIEW_MIN, "bridge_prune_below": BRIDGE_PRUNE_BELOW, "name_min_similarity": 0.5,
}
CONFIG_BOUNDS: dict[str, tuple[float, float]] = {k: (0.0, 1.0) for k in DEFAULT_CONFIG}


def effective_config(overrides: dict[str, float] | None = None) -> dict[str, float]:
    cfg = dict(DEFAULT_CONFIG)
    for k, v in (overrides or {}).items():
        if k in cfg:
            lo, hi = CONFIG_BOUNDS[k]
            cfg[k] = max(lo, min(hi, float(v)))
    if cfg["review_min"] > cfg["auto_merge"]:
        cfg["review_min"] = cfg["auto_merge"]
    return cfg

LEGAL_STOP = {"pvt", "private", "ltd", "limited", "llp", "inc", "india", "technologies", "systems",
              "the", "co", "company", "and", "of"}
BLOCKED_DOMAINS = FREEMAIL | RESELLER_DOMAINS


# ----------------------------------------------------------------------------- normalization
_INITIALS = re.compile(r"^\s*((?:[a-z][. ]+){2,})(?=[a-z0-9]{2})")


def normalize_name(name: str | None) -> list[str]:
    s = (name or "").lower().replace("&", " and ")
    m = _INITIALS.match(s)
    if m:  # 'A.B.C. Robotics' and 'A B C Robotics' are 'ABC Robotics'. 'M.S. Rao' is 'Messrs Rao', as in 'M/s Rao'
        letters = re.sub(r"[^a-z]", "", m[1])
        s = ("" if letters == "ms" else letters + " ") + s[m.end():]
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return [t for t in s.split() if t and t not in LEGAL_STOP]


# Common short forms on Indian invoices and enquiry forms.
ABBREVIATIONS = {
    "engg": "engineering", "engr": "engineering", "engrs": "engineers", "mfg": "manufacturing", "mfrs": "manufacturers",
    "ind": "industries", "inds": "industries", "indl": "industrial", "intl": "international", "univ": "university",
    "inst": "institute", "instt": "institute", "clg": "college", "coll": "college", "soln": "solutions", "solns": "solutions",
    "svcs": "services", "srvs": "services", "elec": "electronics", "elecs": "electronics", "elex": "electronics",
    "autom": "automation", "automtn": "automation", "robo": "robotics", "robtcs": "robotics", "govt": "government",
    "bros": "brothers", "dept": "department", "natl": "national", "res": "research", "tech": "", "techs": "",
    "ent": "enterprises", "entp": "enterprises", "enterprise": "enterprises", "corpn": "corporation", "assoc": "associates", "mech": "mechanical",
    "elect": "electricals", "electrical": "electricals", "eng": "engineering", "fab": "fabricators", "robotix": "robotics", "trdg": "trading", "agri": "agri",
    "equip": "equipments", "equipment": "equipments", "instrument": "instruments", "drone": "drones", "labs": "labs", "lab": "labs", "solution": "solutions",
    "technology": "", "sys": "", "system": "", "p": "", "l": "", "pvtltd": "", "m": "", "s": "",
}
# Spellings that differ only because an Indian-language name was written in English by ear.
_SOUNDS = [("chh", "c"), ("ch", "c"), ("sh", "s"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("gh", "g"), ("kh", "k"), ("jh", "j"),
           ("ph", "f"), ("ck", "k"), ("x", "ks"), ("q", "k"), ("w", "v"), ("z", "j"), ("ee", "i"), ("oo", "u"), ("ou", "u"), ("y", "i")]
CAMPUS = {"institute", "college", "university", "school", "academy", "polytechnic"}
FOLD_DISCOUNT = 0.96  # sounding the same is slightly weaker evidence than being spelled the same


@lru_cache(maxsize=65536)
def _fold_token(t: str) -> str:
    for a, b in _SOUNDS:
        t = t.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", t)


def fold_name(name: str | None) -> list[str]:
    """Name tokens with abbreviations expanded and transliteration variants folded together:
    'Shree Laxmi Engg.' and 'Sri Lakshmi Engineering' give the same tokens."""
    words = normalize_name(name)
    full = [ABBREVIATIONS.get(t, t) for t in words]
    if CAMPUS & set(full):  # for a firm "Technology" says nothing; for a college it tells it apart from the "Institute of Management" next door
        full = ["technology" if t in ("tech", "technology") else x for t, x in zip(words, full)]
    return [_fold_token(x) for x in full if x]


def normalize_phone(phone: str | None) -> str | None:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        return None
    return "+91" + digits[-10:]


def extract_domain(email: str | None, website: str | None = None) -> str | None:
    if email and "@" in email:
        return email.split("@", 1)[1].strip().lower()
    if website:
        w = re.sub(r"^https?://", "", website.strip().lower())
        w = w.split("/", 1)[0]
        return w[4:] if w.startswith("www.") else w
    return None


def corp_domain(rec: dict[str, Any]) -> str | None:
    d = extract_domain(rec.get("email"), rec.get("website"))
    if not d or d in BLOCKED_DOMAINS:
        return None
    return d


def _ratio(a: str, b: str) -> float:
    if _rf_fuzz is not None:
        return _rf_fuzz.ratio(a, b) / 100.0
    return SequenceMatcher(None, a, b).ratio()


def _token_similarity(ta: list[str], tb: list[str]) -> float:
    if not ta or not tb:
        return 0.0
    seq = _ratio(" ".join(ta), " ".join(tb))
    sa, sb = set(ta), set(tb)
    inter = " ".join(sorted(sa & sb))
    da = " ".join(sorted(sa - sb))
    db = " ".join(sorted(sb - sa))
    t1 = (inter + " " + da).strip()
    t2 = (inter + " " + db).strip()
    tset = max(_ratio(inter, t1) if inter else 0.0, _ratio(inter, t2) if inter else 0.0, _ratio(t1, t2))
    return max(seq, tset)


@lru_cache(maxsize=200_000)
def name_similarity(a: str | None, b: str | None) -> float:
    """Best of the literal comparison and the (slightly discounted) folded comparison."""
    plain = _token_similarity(normalize_name(a), normalize_name(b))
    if plain >= FOLD_DISCOUNT:
        return round(plain, 4)
    return round(max(plain, FOLD_DISCOUNT * _token_similarity(fold_name(a), fold_name(b))), 4)


# ----------------------------------------------------------------------------- features
CITY_ALIASES = {"bangalore": "bengaluru", "gurgaon": "gurugram", "bombay": "mumbai", "madras": "chennai", "calcutta": "kolkata",
                "delhi": "new delhi", "poona": "pune", "secunderabad": "hyderabad", "mysore": "mysuru", "baroda": "vadodara",
                "cochin": "kochi", "vizag": "visakhapatnam", "trivandrum": "thiruvananthapuram", "mangalore": "mangaluru", "hubli": "hubballi", "belgaum": "belagavi",
                "pondicherry": "puducherry", "allahabad": "prayagraj", "trichy": "tiruchirappalli", "calicut": "kozhikode", "bengalooru": "bengaluru", "gauhati": "guwahati", "ahmadabad": "ahmedabad"}


def _place(r: dict[str, Any]) -> tuple[str | None, str]:
    """PIN and city used for comparison only. An impossible PIN is replaced by its one clear repair."""
    from . import pins
    city = (r.get("city") or "").strip().lower()
    city = CITY_ALIASES.get(city, city)
    pin = pins.clean(r.get("pin")) or None
    if pin and not pins.lookup(pin):
        fix = pins.repair(pin, r.get("state_code"), city)
        pin = fix[0]["pin"] if fix and fix[0]["confidence"] >= 0.8 else None
    return pin, city


def _features_of(r: dict[str, Any]) -> dict[str, Any]:
    from . import pins
    rep = validate_gstin(r.get("gstin")) if r.get("gstin") else None
    valid = bool(rep and rep["valid"])
    pin, city = _place(r)
    return {
        "gstin": rep["gstin"] if valid else None,
        "pan": rep["pan"] if valid else None,
        "gstin_report": rep,
        "domain": corp_domain(r),
        "email": (r.get("email") or "").strip().lower() or None,
        "raw_domain": extract_domain(r.get("email"), r.get("website")),
        "phone": normalize_phone(r.get("phone")),
        "tokens": normalize_name(r.get("name")),
        "folded": fold_name(r.get("name")),
        "state": r.get("state_code") or pins.state_of(pin, city),
        "pin": pin,
        "city": city,
    }


def _unrelated_names(names: Iterable[str | None], stop_at: int) -> int:
    """How many clearly different company names are in the list (counts up to ``stop_at``)."""
    kinds: list[str] = []
    for n in sorted({n for n in names if n}):
        if all(name_similarity(n, k) < 0.75 for k in kinds):
            kinds.append(n)
            if len(kinds) >= stop_at:
                break
    return len(kinds)


def build_features(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Features of a standalone list of records, including which contact details are shared between companies."""
    r = Resolver()
    r.update(records)
    return r.feats


SHAREABLE = ("phone", "email", "domain")


def _is_shared(key: str, rids: list[str], feats: dict[str, dict[str, Any]], recs: dict[str, dict[str, Any]]) -> bool:
    """Contact details used by several companies (an agent, a campus, an incubator, a parent group) identify none
    of them. Two signs: different valid PANs, or three or more unrelated company names."""
    return (len({feats[x]["pan"] for x in rids if feats[x]["pan"]}) > 1
            or (key == "phone" and any(feats[x]["raw_domain"] in RESELLER_DOMAINS for x in rids))
            or (key == "domain" and _group_domain([feats[x]["folded"] for x in rids]))
            or (len(rids) >= SHARED_NAMES and _unrelated_names((recs[x].get("name") for x in rids), SHARED_NAMES) >= SHARED_NAMES))


def _group_domain(names: list[list[str]]) -> bool:
    """One web domain, but 'Rudra Industries' and 'Rudra Mechatronics' both use it: sister companies of one group."""
    kinds = [list(k) for k in sorted({tuple(n) for n in names if len(n) > 1})[:40]]
    return any(different_business(a, b) for a, b in combinations(kinds, 2))


def different_business(a: list[str], b: list[str]) -> bool:
    """'Rudra Industries' and 'Rudra Mechatronics': the same family name, but the word that tells sister companies apart differs."""
    if len(a) < 2 or len(b) < 2 or a[0] != b[0]:
        return False
    ra, rb = [t for t in a if t not in b], [t for t in b if t not in a]
    return bool(ra and rb) and not any(_cut_short(x, y) for x in ra for y in rb) and max(_ratio(x, y) for x in ra for y in rb) < 0.6


def _cut_short(x: str, y: str) -> bool:
    """'Rob' for 'Robotics': one word is the start of the other, so it is a short form, not another line of business."""
    short, long = sorted((x, y), key=len)
    return len(short) >= 3 and long.startswith(short)


@lru_cache(maxsize=1)
def _place_words() -> frozenset[str]:
    from . import pins
    return frozenset(_fold_token(w) for w in [*CITY_ALIASES, *CITY_ALIASES.values(), *pins.CITY_DISTRICTS, *((p["district"] or "").lower() for p in pins.directory().values())] if w.isalpha())


def different_town(a: list[str], b: list[str]) -> bool:
    """'Delhi Public School Kolhapur' and 'Delhi Public School Solapur': the names differ only in the town, so they are two places."""
    ra, rb = [t for t in a if t not in b], [t for t in b if t not in a]
    return len(ra) == len(rb) == 1 and {ra[0], rb[0]} <= _place_words()


DIVIDED = {"new", "nav", "nava", "navya", "naya"}
ROLES = ("purchase", "account", "sales", "office", "info", "store", "order", "procure", "admin", "billing", "contact", "enquir", "inquir")


def divided_name(a: str | None, b: str | None) -> bool:
    """'New Sharma Robotics' and 'Sharma Robotics': the usual pattern when a family divides a company. A town ('New Delhi ...') does not count."""
    x, y = normalize_name(a), normalize_name(b)
    if len(x) < len(y):
        x, y = y, x
    return len(x) > 2 and len(y) > 1 and x[0] in DIVIDED and y[0] not in DIVIDED and x[1] not in ("delhi", "mumbai") and _fold_token(x[1]) == _fold_token(y[0])


def named_mailbox(email: str | None, name: str | None) -> bool:
    """A free e-mail address that carries the company's name: 'krishidrones.accounts@gmail.com' for Krishi Drone Works. The first
    word alone is not enough, since it is often a person's name: another word of the name or a desk ('purchase') must follow."""
    if not email or email.split("@")[-1] not in FREEMAIL:
        return False
    raw, words = re.sub(r"[^a-z]", "", email.split("@")[0]), fold_name(name)
    local = _fold_token(raw)  # compared by sound, like names
    if len(words) < 2 or len(words[0]) < 4 or not local.startswith(words[0]):
        return False
    rest = local[len(words[0]):]
    return any(rest.startswith(w[:3]) for w in words[1:] if len(w) >= 3) or any(k in raw for k in ROLES)


def blocking_keys(f: dict[str, Any]) -> list[str]:
    keys = []
    if f["pan"]:
        keys.append("pan:" + f["pan"])
    if f["domain"]:
        keys.append("dom:" + f["domain"])
    if f["email"] and not f["email_shared"]:
        keys.append("em:" + f["email"])
    if f["state"] and f["tokens"]:
        keys.append(f"sp:{f['state']}:{f['tokens'][0][:4]}")
    if f["state"] and f["folded"]:
        keys.append(f"sf:{f['state']}:{f['folded'][0][:4]}")
    if f["phone"] and not f["phone_shared"]:
        keys.append("ph:" + f["phone"])
    return keys


def score_pair(fa: dict[str, Any], fb: dict[str, Any], ra: dict[str, Any], rb: dict[str, Any],
               cfg: dict[str, float] | None = None) -> tuple[float, list[dict[str, Any]]]:
    c = cfg or DEFAULT_CONFIG
    reasons: list[dict[str, Any]] = []
    if fa["pan"] and fb["pan"] and fa["pan"] != fb["pan"]:
        other, _ = score_pair({**fa, "pan": None, "gstin": None}, {**fb, "pan": None, "gstin": None}, ra, rb, c)
        return 0.0, [{"signal": "CONFLICTING_VALID_PAN", "weight": 0.0,
                      "detail": f"Both GSTINs valid but PANs differ ({fa['pan']} vs {fb['pan']}) — hard negative guardrail",
                      "other_evidence": other}]
    total = 0.0
    if fa["gstin"] and fa["gstin"] == fb["gstin"]:
        total += c["w_gstin"]
        reasons.append({"signal": "EXACT_VALID_GSTIN", "weight": c["w_gstin"], "detail": fa["gstin"]})
    elif fa["pan"] and fa["pan"] == fb["pan"]:
        total += c["w_pan"]
        reasons.append({"signal": "SAME_PAN_MULTI_STATE", "weight": c["w_pan"],
                        "detail": f"PAN {fa['pan']} across GSTIN states {fa['gstin'][:2]} / {fb['gstin'][:2]}"})
    if fa["domain"] and fa["domain"] == fb["domain"]:
        w = c["w_shared_domain"] if fa["domain_shared"] else c["w_domain"]
        total += w
        reasons.append({"signal": "SHARED_DOMAIN" if fa["domain_shared"] else "CORPORATE_DOMAIN", "weight": w, "detail": fa["domain"]})
    if fa["email"] and fa["email"] == fb["email"] and not fa["email_shared"] and not fa["domain"]:
        total += c["w_email"]
        reasons.append({"signal": "SAME_PERSONAL_EMAIL", "weight": c["w_email"], "detail": f"{fa['email']} (free address, but only ever used by one company)"})
    sim = name_similarity(ra.get("name"), rb.get("name"))
    if sim >= c["name_min_similarity"]:
        w = round(c["w_name"] * sim, 4)
        total += w
        reasons.append({"signal": "NAME_SIMILARITY", "weight": w, "detail": f"{sim:.2f} token-set/sequence similarity"})
    if fa["phone"] and fa["phone"] == fb["phone"] and not fa["phone_shared"]:
        total += c["w_phone"]
        reasons.append({"signal": "DIRECT_PHONE", "weight": c["w_phone"], "detail": fa["phone"]})
    if total > 0 and not (fa["pan"] and fa["pan"] == fb["pan"]) and different_business(fa["folded"], fb["folded"]):
        total -= c["w_other_business"]
        reasons.append({"signal": "DIFFERENT_BUSINESS_WORD", "weight": -c["w_other_business"], "detail": "Same family name but a different business word: could be sister companies"})
    if total > 0 and fa["pin"] and fa["pin"] == fb["pin"] and fa["city"] == fb["city"]:
        total += c["w_geo"]
        reasons.append({"signal": "CITY_PIN_PROXIMITY", "weight": c["w_geo"], "detail": f"{ra.get('city')} {fa['pin']} (corroborating only)"})
    notes = []
    for f, r in ((fa, ra), (fb, rb)):
        rep = f["gstin_report"]
        if rep and not rep["valid"]:
            notes.append(f"{r['record_id']} GSTIN quarantined: {'; '.join(rep['errors'])}")
        if f["raw_domain"] in BLOCKED_DOMAINS:
            notes.append(f"{r['record_id']} domain {f['raw_domain']} blacklisted (freemail/reseller)")
        if f["domain_shared"]:
            notes.append(f"{r['record_id']} domain {f['domain']} is used by several companies: counted as weak evidence only")
        if f["email_shared"]:
            notes.append(f"{r['record_id']} e-mail is used by several companies — ignored")
        if f["phone_shared"]:
            notes.append(f"{r['record_id']} phone is shared across companies — ignored")
    for n in notes:
        reasons.append({"signal": "GUARD_NOTE", "weight": 0.0, "detail": n})
    return round(max(0.0, min(1.0, total)), 4), reasons


def band_of(score: float, cfg: dict[str, float] | None = None) -> str:
    c = cfg or DEFAULT_CONFIG
    if score >= c["auto_merge"]:
        return "auto"
    if score >= c["review_min"]:
        return "review"
    return "none"


# ----------------------------------------------------------------------------- resolution
Pair = tuple[str, str]


def _pair(a: str, b: str) -> Pair:
    return (a, b) if a < b else (b, a)


def _read_decisions(decisions: Iterable[dict[str, Any]], recs: dict[str, dict[str, Any]]) -> dict[Pair, str]:
    """Latest human decision per pair: approved | rejected | split."""
    approved: set[Pair] = set()
    rejected: set[Pair] = set()
    split: set[Pair] = set()
    for d in decisions:
        a, b = d.get("rec_a"), d.get("rec_b")
        if d["action"] in ("approve", "reject") and a and b:
            key = _pair(a, b)
            if key[0] not in recs or key[1] not in recs:
                continue
            (approved if d["action"] == "approve" else rejected).add(key)
            (rejected if d["action"] == "approve" else approved).discard(key)
        elif d["action"] == "split" and a in recs:
            for m in (d.get("mates") or []):
                if m in recs:
                    split.add(_pair(a, m))
                    approved.discard(_pair(a, m))
    return {**{k: "split" for k in split}, **{k: "rejected" for k in rejected}, **{k: "approved" for k in approved}}


class Resolver:
    """Matching that remembers its work. ``update`` re-checks only what new records or decisions can change and gives
    exactly the result a full run would give.

    What can change: pairs that involve a new record; pairs that use a phone, e-mail or domain that has just turned out
    to be shared (or a pair a person has just decided); and the groups those records can reach, through matching links or
    through the same state and first letters of the name (the only way the name-and-place step joins groups)."""

    engine = "SUTRA rules"
    learns = True  # let the trained model decide the unclear groups (see match_model.py)
    prunes = True  # second-guess weak links that hold two groups together

    def __init__(self, config: dict[str, float] | None = None):
        self.cfg = effective_config(config)
        self.model = self.learns and match_model.load() is not None
        self.recs: dict[str, dict[str, Any]] = {}
        self.feats: dict[str, dict[str, Any]] = {}
        self.users: dict[Pair, list[str]] = defaultdict(list)       # (phone|email|domain, value) -> records
        self.blocks: dict[str, set[str]] = defaultdict(set)
        self.keys: dict[str, list[str]] = {}
        self.partners: dict[str, set[str]] = defaultdict(set)      # candidate pairs, both ways
        self.n_pairs = 0
        self.near: dict[Pair, set[str]] = defaultdict(set)          # (state, first letters) -> records
        self.verdict: dict[Pair, str] = {}
        self.rows: dict[Pair, dict[str, Any]] = {}                  # scored pairs worth keeping
        self.joined: dict[Pair, dict[str, Any]] = {}                # links added by the name-and-place step
        self.pruned: list[dict[str, Any]] = []
        self.clusters: list[list[str]] = []

    # ------------------------------------------------------------------ pairs
    def _score(self, key: Pair) -> None:
        a, b = key
        self.rows.pop(key, None)
        status = self.verdict.get(key, "system")
        if b not in self.partners[a] and status != "approved":
            return
        s, reasons = score_pair(self.feats[a], self.feats[b], self.recs[a], self.recs[b], self.cfg)
        band = band_of(s, self.cfg)
        if reasons and reasons[0]["signal"] == "CONFLICTING_VALID_PAN" and reasons[0].get("other_evidence", 0) >= self.cfg["review_min"]:
            band = "conflict"  # strong non-tax evidence vs different legal entities: a person must look
        if band != "none" or status != "system":
            self.rows[key] = {"rec_a": a, "rec_b": b, "score": s, "band": band, "reasons": reasons, "status": status}
            self._doubt(key)

    def _open(self, key: Pair) -> bool:
        """An unclear pair. ``_settle`` decides it."""
        p = self.rows.get(key)
        return bool(p and p["band"] == "review" and p["status"] == "system")

    def _doubt(self, key: Pair) -> None:
        """A joined pair whose names say 'divided company' is unclear, unless the tax ID is the same."""
        p, (fa, fb) = self.rows.get(key), (self.feats[k] for k in key)
        if p and p["band"] == "auto" and p["status"] == "system" and not (fa["pan"] and fa["pan"] == fb["pan"]) and divided_name(self.recs[key[0]].get("name"), self.recs[key[1]].get("name")):
            p.update(band="review", score=min(p["score"], NAME_PLACE_REVIEW))

    def _links(self, key: Pair) -> bool:
        """Does this pair join its records? A PAN conflict never merges, even if approved."""
        p = self.rows.get(key)
        if self.model and p and p["band"] == "auto" and p["status"] == "system":
            fa, fb = self.feats[key[0]], self.feats[key[1]]
            if not (fa["pan"] and fa["pan"] == fb["pan"]) and different_business(fa["folded"], fb["folded"]):
                return False  # the points agree but the business word does not: the trained model decides
        return bool(p and p["status"] not in ("rejected", "split") and p["band"] != "conflict" and (p["status"] == "approved" or p["band"] == "auto"))

    def _near(self, f: dict[str, Any]) -> list[Pair]:
        if self.model:
            return match_model.near_keys(f)
        return [(f["state"], f["folded"][0][:4])] if len(f["folded"]) >= 2 and f["state"] else []

    def _others(self, rid: str) -> set[str]:
        return self.partners[rid] | self._decided.get(rid, set())

    def _new_evidence(self) -> set[Pair]:
        """For an outside engine: pairs whose evidence changed."""
        return set()

    def _neighbours(self, rid: str) -> list[str]:
        return [o for o in self._others(rid) if self._links(_pair(rid, o)) or self._open(_pair(rid, o))]

    def update(self, new: list[dict[str, Any]], decisions: Iterable[dict[str, Any]] = ()) -> set[str]:
        """Add records and apply the current decisions. Returns the records whose groups were worked out again."""
        for r in new:
            rid = r["record_id"]
            if rid in self.recs:
                raise ValueError(f"{rid} is already known: changed records need a full run")
            self.recs[rid] = r
            self.feats[rid] = f = _features_of(r)
            for k in SHAREABLE:
                f[f"{k}_shared"] = False
                if f[k]:
                    self.users[(k, f[k])].append(rid)
            for b in self._near(f):
                self.near[b].add(rid)
        dirty = {r["record_id"] for r in new}
        for k, value in sorted({(k, self.feats[rid][k]) for rid in dirty for k in SHAREABLE if self.feats[rid][k]}):
            rids = self.users[(k, value)]
            shared = _is_shared(k, rids, self.feats, self.recs)
            for x in rids:
                if self.feats[x][f"{k}_shared"] != shared:
                    self.feats[x][f"{k}_shared"] = shared
                    dirty.add(x)
        verdict = _read_decisions(decisions, self.recs)
        decided = {k for k in {*verdict, *self.verdict} if verdict.get(k) != self.verdict.get(k)}

        decided |= self._new_evidence()

        # Groups can only change around these records: where they are now, where they were, and whom they can now reach.
        start = dirty | {x for k in decided for x in k}
        if self.clusters:
            start |= {o for rid in start if rid in self.keys for o in self._neighbours(rid)}
        self.verdict = verdict
        self._decided: dict[str, set[str]] = defaultdict(set)
        for a, b in verdict:
            self._decided[a].add(b)
            self._decided[b].add(a)

        recheck: set[Pair] = set(decided)
        for rid in dirty:
            for k in self.keys.pop(rid, []):
                self.blocks[k].discard(rid)
                if not self.blocks[k]:
                    del self.blocks[k]
            for o in self.partners.pop(rid, set()):
                self.partners[o].discard(rid)
                self.n_pairs -= 1
                recheck.add(_pair(rid, o))
        for rid in sorted(dirty):
            self.keys[rid] = list(dict.fromkeys(blocking_keys(self.feats[rid])))
            for k in self.keys[rid]:
                for o in self.blocks[k]:
                    if o not in self.partners[rid]:
                        self.partners[rid].add(o)
                        self.partners[o].add(rid)
                        self.n_pairs += 1
                self.blocks[k].add(rid)
            recheck |= {_pair(rid, o) for o in self.partners[rid] | self._decided.get(rid, set())}
        for key in recheck:
            self._score(key)

        area: set[str] = set()
        todo = list(start)
        seen_blocks: set[Pair] = set()
        while todo:
            rid = todo.pop()
            if rid in area:
                continue
            area.add(rid)
            todo += self._neighbours(rid)
            f = self.feats[rid]
            for b in self._near(f):
                if b not in seen_blocks or (b[0] == match_model.ANYWHERE and not f["state"] and (b, 0) not in seen_blocks):
                    seen_blocks.update([b] if f["state"] else [b, (b, 0)])
                    todo += [o for o in self.near[b] if not self.feats[o]["state"]] if self.model and b[0] == match_model.ANYWHERE and f["state"] else self.near[b]
        self._regroup(area)
        return area

    # ------------------------------------------------------------------ groups
    def _regroup(self, area: set[str]) -> None:
        whole = len(area) == len(self.recs)
        order = [rid for rid in self.recs if rid in area]
        rows = {k: p for k, p in sorted(self.rows.items()) if whole or (k[0] in area and k[1] in area)}
        groups, joined, pruned = self._group({rid: self.recs[rid] for rid in order}, rows)
        groups, joined = (self._learned if self.model else self._settle)(groups, joined, rows)
        self.clusters = sorted([c for c in self.clusters if c[0] not in area] + groups, key=lambda c: c[0])
        self.joined = {**{k: p for k, p in self.joined.items() if k[0] not in area}, **{(p["rec_a"], p["rec_b"]): p for p in joined}}
        self.pruned = [p for p in self.pruned if p["rec_a"] not in area] + pruned

    def _learned(self, groups: list[list[str]], joined: list[dict[str, Any]], rows: dict[Pair, dict[str, Any]]) -> tuple[list[list[str]], list[dict[str, Any]]]:
        """The trained model reads the pairs of groups until nothing more joins: a join can settle whose name it was."""
        found: dict[Pair, dict[str, Any]] = {}
        before = -1
        while len(groups) != before and len(groups) > 1 or before < 0:
            before = len(groups)
            groups, told = self._learn_once(groups, rows)
            found = {k: p for k, p in found.items() if p["band"] == "auto"} | {(p["rec_a"], p["rec_b"]): p for p in told if (p["rec_a"], p["rec_b"]) not in found or found[p["rec_a"], p["rec_b"]]["band"] != "auto"}
        where = {r: i for i, g in enumerate(groups) for r in g}
        return groups, [p for p in found.values() if p["band"] != "apart" or where[p["rec_a"]] != where[p["rec_b"]]]

    def _learn_once(self, groups: list[list[str]], rows: dict[Pair, dict[str, Any]]) -> tuple[list[list[str]], list[dict[str, Any]]]:
        """The trained model reads every pair of groups with similar names nearby. Surest first: it joins from ``JOIN`` up, unless
        two tax numbers would meet or a person has separated them. Between ``ASK`` and ``JOIN`` the pair is only suggested."""
        M = match_model
        where = {r: i for i, g in enumerate(groups) for r in g}
        members = {i: list(g) for i, g in enumerate(groups)}
        pans = {i: {self.feats[r]["pan"] for r in g if self.feats[r]["pan"]} for i, g in members.items()}
        no = [k for k, v in self.verdict.items() if v in ("rejected", "split") and k[0] in where and k[1] in where]
        asked = sorted(((M.probability(v), x, y, v, n, only) for _, _, v, x, y, n, only in M.candidates(groups, self.recs, self.feats)), key=lambda t: (not t[5], -t[0], t[1], t[2]))
        out: list[dict[str, Any]] = []
        told: set[tuple[int, int]] = set()

        def row(x: str, y: str, p: float, band: str, v: list[float], why: str, only: bool = False) -> dict[str, Any]:
            key = _pair(x, y)
            old = rows.get(key)
            reasons = [r for r in (old["reasons"] if old else score_pair(self.feats[x], self.feats[y], self.recs[x], self.recs[y], self.cfg)[1])]
            return {"rec_a": key[0], "rec_b": key[1], "score": round(p, 4), "band": band, "status": "system",
                    "reasons": [*reasons, {"signal": "ONLY_ONE", "weight": 0.0, "detail": "The same name and PIN code, and no other company has this name"} if only else {"signal": "MODEL", "weight": round(p, 4), "detail": f"Trained model: {p:.0%} likely the same company"
                                           + (f". It looked most at {', '.join(w)}" if (w := M.why(v)) else "")}, {"signal": "DECIDED", "weight": 0.0, "detail": why}]}
        for p, x, y, v, rivals, only in asked:
            a, b = sorted((where[x], where[y]))
            if a == b or p < M.ASK and not only or (a, b) in told:
                continue
            if any({where[m], where[n]} == {a, b} for m, n in no) or len(pans[a] | pans[b]) > 1:
                continue
            stop = M.veto(v)
            need = M.needed(v, rivals)
            if only and not stop:
                p = max(p, M.JOIN)
            if stop or p < need:
                told.add((a, b))
                out.append(row(x, y, min(p, 0.89), "apart", v, f"Kept apart: {stop or f'{p:.0%} is below the {need:.0%} needed to join'}. A person can confirm it"))
                continue
            out.append(row(x, y, p, "auto", v, "Joined: the same name and PIN code, and no other company has this name" if only else f"Joined: the trained model is {p:.0%} sure", only))
            members[a] += members.pop(b)
            pans[a] |= pans.pop(b)
            for r in members[a]:
                where[r] = a
        said = {(p["rec_a"], p["rec_b"]) for p in out}
        for key, p in rows.items():  # pairs the points left open, and pairs the business word stopped
            if key in said or p["status"] != "system" or p["band"] not in ("review", "auto") or (p["band"] == "auto" and self._links(key)):
                continue
            same = where[key[0]] == where[key[1]]
            out.append({**p, "band": "none" if same else "apart", "reasons": p["reasons"] if same else [*p["reasons"], {"signal": "DECIDED", "weight": 0.0, "detail": "Kept apart: " + (
                "the names have a different business word, so they may be sister companies" if different_business(self.feats[key[0]]["folded"], self.feats[key[1]]["folded"]) else "the trained model does not find enough proof that they are one company")}]})
        return [sorted(m) for m in members.values()], [p for p in out if p["band"] == "auto" or where[p["rec_a"]] != where[p["rec_b"]] or p["band"] == "none"]

    def _settle(self, groups: list[list[str]], joined: list[dict[str, Any]], rows: dict[Pair, dict[str, Any]]) -> tuple[list[list[str]], list[dict[str, Any]]]:
        """Decide every unclear pair without a person: join it when a second, independent clue supports it, else keep the two
        apart. The reason is stored with the pair. It is decided again whenever a record of either company arrives."""
        unclear = sorted([p for p in rows.values() if p["band"] == "review" and p["status"] == "system"] + [p for p in joined if p["band"] == "review"], key=lambda p: (-p["score"], p["rec_a"], p["rec_b"]))
        if not unclear:
            return groups, joined
        where = {r: i for i, g in enumerate(groups) for r in g}
        members = {i: list(g) for i, g in enumerate(groups)}
        no = [k for k, v in self.verdict.items() if v in ("rejected", "split") and k[0] in where and k[1] in where]
        out = [p for p in joined if p["band"] != "review"]
        said: dict[Pair, tuple[bool, str]] = {}
        start = dict(where)
        for p in unclear:
            a, b = where[p["rec_a"]], where[p["rec_b"]]
            if a == b:  # already one company through other records
                out.append({**p, "band": "none"})
                continue
            key = _pair(str(start[p["rec_a"]]), str(start[p["rec_b"]]))
            if key not in said:
                if any({where[x], where[y]} == {a, b} for x, y in no):
                    said[key] = (False, "a person separated these companies")
                else:
                    said[key] = self._judge(members[a], members[b], [m for i, m in members.items() if i not in (a, b)])
            yes, why = said[key]
            if yes:
                members[a] += members.pop(b)
                for r in members[a]:
                    where[r] = a
            out.append({**p, "band": "auto" if yes else "apart", "score": ONLY_CANDIDATE if yes else p["score"],
                        "reasons": [*p["reasons"], {"signal": "DECIDED", "weight": 0.0, "detail": f"{'Joined' if yes else 'Kept apart'}: {why}"}]})
        return [sorted(m) for m in members.values()], out

    def _judge(self, xs: list[str], ys: list[str], others: list[list[str]]) -> tuple[bool, str]:
        """(join?, why) for two groups of records that may be one company."""
        F, N = self.feats, {r: self.recs[r].get("name") for r in [*xs, *ys]}

        def own(rids: list[str], k: str) -> set[str]:
            return {F[r][k] for r in rids if F[r][k] and not F[r].get(f"{k}_shared")}
        if len(own(xs, "pan") | own(ys, "pan")) > 1:
            return False, "their PANs differ, so they are two legal entities"
        if any(divided_name(N[x], N[y]) for x in xs for y in ys):
            return False, "one name is the other with \"New\" in front, as when a family divides a company, and no shared tax ID says they are one"
        sim, x, y = max((name_similarity(N[x], N[y]), x, y) for x in xs for y in ys)
        if different_business(F[x]["folded"], F[y]["folded"]):
            return False, "the names have a different business word, so they may be sister companies"
        if different_town(F[x]["folded"], F[y]["folded"]):
            return False, "the names point to two towns"
        if not {F[r]["state"] for r in xs} & {F[r]["state"] for r in ys}:
            return False, "they are in different states and share no tax ID"
        same = [w for k, w in (("email", "e-mail address"), ("phone", "phone")) if own(xs, k) & own(ys, k)]
        if same and {F[r]["folded"][0] for r in xs if F[r]["folded"]} & {F[r]["folded"][0] for r in ys if F[r]["folded"]}:
            return True, f"the same {' and '.join(same)}, used by no other company, and the same first word in the name"
        if same:
            return False, f"the {' and '.join(same)} match{'' if len(same) > 1 else 'es'} but the names do not"
        if len(own(xs, "domain") | own(ys, "domain")) > 1:
            return False, "each has its own company web domain"
        if sim >= SAME_NAME and any(named_mailbox(F[r]["email"], N[r]) for r in [*xs, *ys] if not F[r].get("email_shared")):
            state = {F[r]["state"] for r in [*xs, *ys]}
            if any(F[r]["state"] in state and name_similarity(self.recs[r].get("name"), N[x]) >= SAME_NAME for g in others for r in g):
                return False, "more than one company here has this name, so it is not known which one it is"
            return True, "the same name in the same state, and the free e-mail address carries the company's name"
        return False, "only the name and the place agree, and no second clue supports it"

    def _group(self, recs: dict[str, dict[str, Any]], rows: dict[Pair, dict[str, Any]]) -> tuple[list[list[str]], list[dict[str, Any]], list[dict[str, Any]]]:
        cfg, feats = self.cfg, self.feats
        g = nx.Graph()
        g.add_nodes_from(recs)
        for key, p in rows.items():
            if self._links(key):
                g.add_edge(*key, weight=1.0 if p["status"] == "approved" else p["score"], manual=p["status"] == "approved")

        pruned: list[dict[str, Any]] = []
        # bridge-edge pruning
        for comp in [c for c in nx.connected_components(g) if len(c) >= 4 and self.prunes]:
            sub = g.subgraph(comp).copy()
            bridges = sorted((_pair(u, v) for u, v in nx.bridges(sub)), key=lambda e: (sub.edges[e]["weight"], e))
            for u, v in bridges:
                if not g.has_edge(u, v):
                    continue
                data = g.edges[u, v]
                if data["manual"] or data["weight"] >= cfg["bridge_prune_below"]:
                    continue
                g.remove_edge(u, v)
                cu, cv = nx.node_connected_component(g, u), nx.node_connected_component(g, v)
                same_name = v not in cu and max(name_similarity(recs[x].get("name"), recs[y].get("name")) for x in sorted(cu)[:12] for y in sorted(cv)[:12]) >= 0.93
                if v not in cu and not same_name and len(cu) >= 2 and len(cv) >= 2:
                    pruned.append({"rec_a": u, "rec_b": v, "score": data["weight"], "reason": "BRIDGE_PRUNED",
                                   "detail": f"Weak bridge ({data['weight']:.2f} < {cfg['bridge_prune_below']}) linking uncorroborated sub-clusters of {len(cu)} and {len(cv)} records"})
                else:
                    g.add_edge(u, v, **data)

        joined = [] if self.model else _join_by_name_and_place(g, recs, feats, dict(rows), {k for k, v in self.verdict.items() if v in ("rejected", "split")})

        # PAN conflict safety net: never allow two valid PANs inside one cluster
        changed = True
        while changed:
            changed = False
            for comp in list(nx.connected_components(g)):
                pans: dict[str, list[str]] = defaultdict(list)
                for n in sorted(comp):
                    if feats[n]["pan"]:
                        pans[feats[n]["pan"]].append(n)
                if len(pans) <= 1:
                    continue
                by_size = sorted(pans.values(), key=len)
                path = nx.shortest_path(g, by_size[0][0], by_size[-1][0])
                u, v = min((_pair(a, b) for a, b in zip(path, path[1:])), key=lambda e: (g.edges[e]["manual"], g.edges[e]["weight"], e))
                w = g.edges[u, v]["weight"]
                g.remove_edge(u, v)
                pruned.append({"rec_a": u, "rec_b": v, "score": w, "reason": "PAN_CONFLICT_SPLIT",
                               "detail": "Transitive path connected two different valid PANs — weakest link removed"})
                changed = True
                break
        return [sorted(c) for c in nx.connected_components(g)], joined, pruned

    def result(self) -> dict[str, Any]:
        invalid = []
        for rid in sorted(self.feats):
            rep = self.feats[rid]["gstin_report"]
            if rep and not rep["valid"]:
                invalid.append({"record_id": rid, "source": self.recs[rid]["source"], "name": self.recs[rid].get("name"),
                                "gstin": rep["gstin"], "errors": rep["errors"]})
        n = len(self.recs)
        # A decided pair replaces the unclear one.
        return {"engine": self.engine, "clusters": self.clusters, "pairs": [p for k, p in sorted(self.rows.items()) if k not in self.joined] + [p for _, p in sorted(self.joined.items())],
                "pruned": self.pruned, "features": self.feats, "invalid_gstins": invalid, "config": self.cfg,
                "blocking": {"blocks": len(self.blocks), "candidate_pairs": self.n_pairs, "naive_pairs": n * (n - 1) // 2}}


def resolve(records: list[dict[str, Any]], decisions: Iterable[dict[str, Any]] = (),
            config: dict[str, float] | None = None) -> dict[str, Any]:
    from . import senzing_engine
    return senzing_engine.run(records, decisions, config)[0].result()


def _join_by_name_and_place(g: nx.Graph, recs: dict[str, dict[str, Any]], feats: dict[str, dict[str, Any]],
                            pairs: dict[tuple[str, str], dict[str, Any]], blocked: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """Second pass, over whole clusters. Fragments in one state that carry the same company name are joined only when
    nothing about them disagrees: at most one PAN, one company domain, one direct phone and one personal e-mail between
    them. After any disagreement the best pair is left for ``Resolver._settle``. Joined links score ``ONLY_CANDIDATE``, so the
    account shows as 'Likely', never 'Confirmed'."""
    comps = [sorted(c) for c in nx.connected_components(g)]
    blocks: dict[tuple[str, str], set[int]] = defaultdict(set)
    names: list[list[str]] = []
    ids: list[dict[str, set[str]]] = []
    for i, comp in enumerate(comps):
        # one record per distinct spelling is enough to compare names
        rep: dict[str, str] = {}
        for rid in comp:
            f = feats[rid]
            if len(f["folded"]) >= 2:
                rep.setdefault(" ".join(f["folded"]), rid)
                if f["state"]:
                    blocks[(f["state"], f["folded"][0][:4])].add(i)
        names.append(list(rep.values()))
        ids.append({k: {feats[r][k] for r in comp if feats[r][k] and not feats[r].get(f"{k}_shared")} for k in ("pan", "domain", "phone", "email")})
        ids[-1]["email"] = {e for e in ids[-1]["email"] if e.split("@")[-1] in BLOCKED_DOMAINS}

    near = nx.Graph()
    for members in blocks.values():
        for i, j in combinations(sorted(members), 2):
            if near.has_edge(i, j):
                continue
            sim, x, y = max(((name_similarity(recs[x].get("name"), recs[y].get("name")), x, y) for x in names[i] for y in names[j]), default=(0.0, "", ""))
            if sim >= SAME_NAME and not divided_name(recs[x].get("name"), recs[y].get("name")) and not different_business(feats[x]["folded"], feats[y]["folded"]) and not different_town(feats[x]["folded"], feats[y]["folded"]):
                near.add_edge(i, j, sim=sim, a=x, b=y)

    out: list[dict[str, Any]] = []

    def link(i: int, j: int, score: float, band: str, signal: str, why: str) -> None:
        d = near.edges[i, j]
        key = (d["a"], d["b"]) if d["a"] < d["b"] else (d["b"], d["a"])
        old = pairs.get(key)
        if key in blocked or (old and old["band"] in ("review", "conflict", "auto")):
            return
        row = {"rec_a": key[0], "rec_b": key[1], "score": score, "band": band, "status": "system",
               "reasons": [{"signal": signal, "weight": score, "detail": f"Same name ({d['sim']:.2f}) in the same state. {why}"}]}
        if band == "auto":
            g.add_edge(*key, weight=score, manual=False)
        pairs[key] = row
        out.append(row)

    for group in nx.connected_components(near):
        sub = near.subgraph(group)
        clash = [k for k in ("pan", "domain", "phone", "email") if len(set().union(*(ids[i][k] for i in group))) > 1]
        hub = max(sorted(group), key=lambda i: (len(ids[i]["pan"]), len(comps[i])))
        if not clash:
            for i, j in nx.bfs_edges(sub, hub):
                link(i, j, ONLY_CANDIDATE, "auto", "ONLY_CANDIDATE", "Nothing on the records disagrees and no other company in the state has this name.")
            continue
        for i in sorted(group):  # each fragment gets one question, against its best match
            options = [j for j in sub.neighbors(i) if not (ids[i]["pan"] and ids[j]["pan"] and ids[i]["pan"] != ids[j]["pan"]) and (len(comps[j]), -j) > (len(comps[i]), -i)]
            if options:
                j = max(options, key=lambda j: (sub.edges[i, j]["sim"], len(comps[j])))
                link(i, j, NAME_PLACE_REVIEW, "review", "SAME_NAME_UNCLEAR", f"But more than one {' / '.join(clash)} is in play.")
    return out


# ----------------------------------------------------------------------------- evaluation
def evaluate(clusters: list[list[str]], labels: dict[str, str | None],
             gt_pairs: list[tuple[str, str, str, str]] | None = None) -> dict[str, Any]:
    labeled = {r: l for r, l in labels.items() if l}
    cluster_of: dict[str, int] = {}
    for i, c in enumerate(clusters):
        for r in c:
            cluster_of[r] = i
    true_groups: dict[str, list[str]] = defaultdict(list)
    for r, l in labeled.items():
        true_groups[l].append(r)
    true_pairs = sum(len(v) * (len(v) - 1) // 2 for v in true_groups.values())
    pred_pairs = 0
    tp = 0
    over_merged = 0
    purity_hits = 0
    total = 0
    for c in clusters:
        lab = [labeled[r] for r in c if r in labeled]
        if not lab:
            continue
        total += len(lab)
        n = len(lab)
        pred_pairs += n * (n - 1) // 2
        counts: dict[str, int] = defaultdict(int)
        for l in lab:
            counts[l] += 1
        tp += sum(v * (v - 1) // 2 for v in counts.values())
        purity_hits += max(counts.values())
        if len(counts) > 1:
            over_merged += 1
    precision = tp / pred_pairs if pred_pairs else 1.0
    recall = tp / true_pairs if true_pairs else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    under_merged = sum(1 for l, rs in true_groups.items() if len({cluster_of[r] for r in rs}) > 1)
    trap = {"checked": 0, "violations": 0, "by_case": {}}
    if gt_pairs:
        for a, b, label, case in gt_pairs:
            if a not in cluster_of or b not in cluster_of:
                continue
            same = cluster_of[a] == cluster_of[b]
            bucket = trap["by_case"].setdefault(case, {"pairs": 0, "satisfied": 0})
            bucket["pairs"] += 1
            ok = same if label == "match" else not same
            bucket["satisfied"] += int(ok)
            if label == "nonmatch":
                trap["checked"] += 1
                trap["violations"] += int(not ok)
    return {
        "pairwise_precision": round(precision, 4), "pairwise_recall": round(recall, 4), "pairwise_f1": round(f1, 4),
        "cluster_purity": round(purity_hits / total, 4) if total else 1.0,
        "over_merged_clusters": over_merged, "under_merged_entities": under_merged,
        "true_pairs": true_pairs, "predicted_pairs": pred_pairs, "true_positive_pairs": tp,
        "labeled_records": total, "negative_trap_checks": trap,
    }
