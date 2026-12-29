"""Senzing decides which records are the same company. This file connects it to SUTRA.

What Senzing does: compares the records and groups them.
What SUTRA still does: checks GSTINs, never lets two different valid PANs into one company, joins records with the same PAN, applies what people approved,
rejected or split, and decides the pairs Senzing calls "possibly the same" (``Resolver._settle``).

Senzing gives a match key ("+NAME+TAX_ID"), not a probability. ``strength`` turns the key into the number SUTRA shows. Those
numbers are set by us, and the Hard test shows how often companies at each level are right.

Senzing is not part of this project and is never copied into it. It is found through SENZING_DIR. If it is missing, stops
working, or there are more records than its licence allows, SUTRA uses its own backup rules (``Resolver``) and says so.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from itertools import combinations
from pathlib import Path
from typing import Any, Iterable

from .entity_resolution import Pair, Resolver, _pair, name_similarity
from .seed_data import FREEMAIL, RESELLER_DOMAINS

log = logging.getLogger("sutra.senzing")
WAIT = 90  # seconds before a silent helper is given up on
SAME_PAN = 0.95
POSSIBLE = 0.60  # shown for "possibly the same": below every join
CLUES = {"NAME": "name", "TAX_ID": "PAN", "OTHER_ID": "GSTIN", "EMAIL": "e-mail address", "PHONE": "phone", "WEBSITE": "company domain", "ADDRESS": "city and PIN", "RECORD_TYPE": "record type"}
# Strongest clue first. The first line whose clues all agree sets the number.
STRENGTH: list[tuple[str, set[str], float]] = [
    ("Same GSTIN", {"OTHER_ID"}, 0.98), ("Same PAN", {"TAX_ID"}, 0.95), ("Same details in every field", {"EXACTLY_SAME"}, 0.95),
    ("Same name, e-mail and phone", {"NAME", "EMAIL", "PHONE"}, 0.92), ("Same name, phone and company domain", {"NAME", "PHONE", "WEBSITE"}, 0.92), ("Same name, e-mail and company domain", {"NAME", "EMAIL", "WEBSITE"}, 0.88),
    ("Same name and phone", {"NAME", "PHONE"}, 0.84), ("Same name and e-mail", {"NAME", "EMAIL"}, 0.84), ("Same name and company domain", {"NAME", "WEBSITE"}, 0.80), ("Same name and address", {"NAME", "ADDRESS"}, 0.74),
]
OTHERWISE, DISAGREES = 0.70, 0.08


class EngineDown(RuntimeError):
    """Senzing cannot be used. The message says why, in words for the screen."""


def home() -> Path | None:
    """Where Senzing is installed, or None. On Windows a new user variable is not visible to programs already running, so look it up."""
    found = os.environ.get("SENZING_DIR")
    if not found and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                found = winreg.QueryValueEx(k, "SENZING_DIR")[0]
        except OSError:
            pass
    return Path(found) if found and (Path(found) / "lib" / "Sz.dll").exists() else None


def limit() -> int:
    """Records the licence allows. 500 without a paid or evaluation licence."""
    try:
        return int(os.environ.get("SUTRA_SENZING_LIMIT", 500))
    except ValueError:
        return 500


def why_not(count: int) -> str | None:
    """None when Senzing can take this many records, else the reason it is not used."""
    if os.environ.get("SUTRA_ENGINE", "senzing").strip().lower() == "rules":
        return "Senzing is switched off in the settings"
    if home() is None:
        return "Senzing is not installed on this computer"
    if count > limit():
        return f"the Senzing licence allows {limit()} records and there are {count:,}"
    return _Helper.broken


class _Helper:
    """One Senzing process with its own working copy of the records."""
    broken: str | None = None

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.proc: subprocess.Popen[str] | None = None
        self.dir: str | None = None

    def _read(self) -> Any:
        assert self.proc and self.proc.stdout
        timer = threading.Timer(WAIT, self.proc.kill)
        timer.start()
        try:
            line = self.proc.stdout.readline()
        finally:
            timer.cancel()
        if not line:
            raise EngineDown("Senzing stopped unexpectedly")
        answer = json.loads(line)
        if "error" in answer:
            raise EngineDown(f"Senzing reported a problem: {answer['error'][:200]}")
        return answer

    def ask(self, question: dict[str, Any]) -> Any:
        with self.lock:
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self.stop()
                    where = home()
                    if where is None:
                        raise EngineDown("Senzing is not installed on this computer")
                    self.dir = tempfile.mkdtemp(prefix="sutra_senzing_")
                    self.proc = subprocess.Popen([sys.executable, str(Path(__file__).with_name("senzing_worker.py")), str(where), self.dir], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                 stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    self._read()
                assert self.proc.stdin
                self.proc.stdin.write(json.dumps(question, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
                return self._read()["ok"]
            except (EngineDown, OSError, ValueError) as e:
                self.stop()
                raise e if isinstance(e, EngineDown) else EngineDown(f"Senzing stopped unexpectedly ({e})") from e

    def stop(self) -> None:
        with self.lock:
            if self.proc:
                try:
                    if self.proc.stdin:
                        self.proc.stdin.close()
                    self.proc.wait(5)
                except (OSError, subprocess.TimeoutExpired):
                    self.proc.kill()
                    self.proc.wait(5)
                self.proc = None
            if self.dir:
                shutil.rmtree(self.dir, ignore_errors=True)
                self.dir = None


_HELPERS = {"live": _Helper(), "what-if": _Helper()}  # so that a what-if question never disturbs the stored customers


@atexit.register
def stop() -> None:
    for h in _HELPERS.values():
        h.stop()


def as_senzing(r: dict[str, Any], f: dict[str, Any]) -> str:
    """One SUTRA record in Senzing's format. An invalid GSTIN is left out, as SUTRA quarantines it."""
    out: list[dict[str, Any]] = [{"RECORD_TYPE": "ORGANIZATION"}]
    if r.get("name"):
        out.append({"NAME_ORG": r["name"]})
    if f["gstin"]:
        out.append({"OTHER_ID_TYPE": "GSTIN", "OTHER_ID_NUMBER": f["gstin"], "OTHER_ID_COUNTRY": "IN"})
    if f["pan"]:
        out.append({"TAX_ID_TYPE": "PAN", "TAX_ID_NUMBER": f["pan"], "TAX_ID_COUNTRY": "IN"})
    if f["email"] and f["raw_domain"] not in RESELLER_DOMAINS:
        out.append({"EMAIL_ADDRESS": f["email"]})
    if f["phone"]:
        out.append({"PHONE_NUMBER": f["phone"]})
    if f["domain"]:
        out.append({"WEBSITE_ADDRESS": f["domain"]})
    place = {k: v for k, v in {"ADDR_CITY": r.get("city"), "ADDR_POSTAL_CODE": r.get("pin")}.items() if v}
    if place:
        out.append({"ADDR_TYPE": "BUSINESS", **place, "ADDR_COUNTRY": "IN"})
    return json.dumps({"DATA_SOURCE": "CUSTOMERS", "RECORD_ID": r["record_id"], "FEATURES": out}, ensure_ascii=False)


def read_key(key: str) -> tuple[set[str], set[str]]:
    """'+NAME+TAX_ID-ADDRESS' -> ({NAME, TAX_ID}, {ADDRESS})"""
    marks = re.findall(r"([+-])([A-Z_]+)", key)
    return {k for s, k in marks if s == "+"}, {k for s, k in marks if s == "-"}


def strength(key: str) -> float:
    agree, differ = read_key(key)
    base = next((v for _, need, v in STRENGTH if need <= agree), OTHERWISE)
    return round(max(0.5, base - DISAGREES * len(differ - {"RECORD_TYPE"})), 2)


def _words(key: str) -> str:
    agree, differ = read_key(key)
    if "EXACTLY_SAME" in agree:
        return "Every detail is the same"
    text = "Agrees on " + ", ".join(CLUES.get(k, k.replace("_", " ").lower()) for k in sorted(agree, key=lambda k: list(CLUES).index(k) if k in CLUES else 99)) if agree else "Joined through other records of the company"
    return text + (". Differs on " + ", ".join(CLUES.get(k, k.replace("_", " ").lower()) for k in sorted(differ)) if differ else "")


def _reason(key: str, rule: str, score: float, compared: list[dict[str, Any]], signal: str = "SENZING_MATCH") -> dict[str, Any]:
    return {"signal": signal, "weight": score, "detail": _words(key), "key": key, "rule": rule, "compared": compared}


def _compared(scores: dict[str, Any]) -> list[dict[str, Any]]:
    """Senzing's own 0-100 score for each kind of detail."""
    out = []
    for k, rows in scores.items():
        if k != "RECORD_TYPE" and rows:
            best = max(rows, key=lambda x: x.get("SCORE", 0))
            out.append({"clue": CLUES.get(k, k.replace("_", " ").lower()), "a": best.get("INBOUND_FEAT_DESC"), "b": best.get("CANDIDATE_FEAT_DESC"), "score": best.get("SCORE")})
    return sorted(out, key=lambda x: (-(x["score"] or 0), x["clue"]))


class SenzingResolver(Resolver):
    """``Resolver`` with Senzing making the comparison. Decisions, GSTIN checks and the PAN rule work as before."""
    engine = "Senzing"
    prunes = False
    learns = False

    def __init__(self, config: dict[str, float] | None = None, helper: str = "what-if"):
        super().__init__(config)
        self.helper = _HELPERS[helper]
        self.found: dict[Pair, dict[str, Any]] = {}
        self.linked: dict[str, set[str]] = {}

    def _new_evidence(self) -> set[Pair]:
        """Ask Senzing about all current records. Returns the pairs whose evidence is new, changed or gone."""
        with self.helper.lock:
            groups = self.helper.ask({"sync": {rid: as_senzing(r, self.feats[rid]) for rid, r in self.recs.items()}})["entities"]
            groups = [{**g, "members": sorted(g["records"])} for g in groups]
            by_id = {str(g["id"]): g for g in groups}
            inside: list[Pair] = []
            for g in groups:
                m = g["members"]
                inside += combinations(m, 2) if len(m) <= 30 else [(m[i], m[j]) for i in range(len(m)) for j in range(i + 1, min(i + 9, len(m)))]
            maybe: dict[Pair, tuple[str, str]] = {}
            for g in groups:
                for other, (level, key) in g["maybe"].items():
                    h = by_id.get(other)
                    if h and g["members"][0] < h["members"][0]:
                        best = max((_pair(a, b) for a in g["members"] for b in h["members"]), key=lambda p: (name_similarity(self.recs[p[0]].get("name"), self.recs[p[1]].get("name")), p))
                        if level == "POSSIBLY_SAME":
                            maybe[best] = ("SENZING_POSSIBLE", key)
                        elif own := self._own_contact(g["members"], h["members"], key):
                            maybe[own] = ("SENZING_RELATED", key)
            asked = inside + sorted(maybe)
            answers = dict(zip(asked, self.helper.ask({"why": asked}))) if asked else {}
        found: dict[Pair, dict[str, Any]] = {}
        for p in inside:
            w = answers[p]
            if w["level"] == "RESOLVED":
                s = strength(w["key"])
                found[p] = {"score": s, "band": "auto", "reasons": [_reason(w["key"], w["rule"], s, _compared(w["scores"]))]}
        for g in groups:  # Senzing can join a record to the company as a whole, not to any single record
            parts = {r: {r} for r in g["members"]}
            for a, b in combinations(g["members"], 2):
                if (a, b) in found and parts[a] is not parts[b]:
                    parts[a] |= parts[b]
                    for x in parts[b]:
                        parts[x] = parts[a]
            sets = sorted({id(s): s for s in parts.values()}.values(), key=lambda s: (-len(s), min(s)))
            for s in sets[1:]:
                a, b = max(((x, y) for x in sorted(sets[0]) for y in sorted(s)), key=lambda p: name_similarity(self.recs[p[0]].get("name"), self.recs[p[1]].get("name")))
                key = next((g["records"][r] for r in sorted(s) if g["records"][r]), "")
                v = min(strength(key), 0.80) if key else OTHERWISE
                found[_pair(a, b)] = {"score": v, "band": "auto", "reasons": [{**_reason(key, "", v, []), "detail": f"{_words(key)}, compared with the company as a whole"}]}
        for p, (signal, key) in maybe.items():
            w = answers[p]
            found.setdefault(p, {"score": POSSIBLE, "band": "review", "reasons": [_reason(key, w["rule"], POSSIBLE, _compared(w["scores"]), signal)]})
        group_of = {r: g["id"] for g in groups for r in g["members"]}
        first: dict[tuple[str, Any], str] = {}
        home_of: dict[str, str] = {}
        for rid in sorted(self.recs):  # a PAN is one legal entity: join what Senzing left apart, for example after a change of name
            pan = self.feats[rid]["pan"]
            if pan and (pan, group_of[rid]) not in first:
                first[(pan, group_of[rid])] = rid
                a = home_of.setdefault(pan, rid)
                if a != rid:
                    found[_pair(a, rid)] = {"score": SAME_PAN, "band": "auto", "reasons": [{"signal": "SAME_PAN_RULE", "weight": SAME_PAN, "detail": f"Same PAN {pan}, so the same legal entity"}]}
        changed = {k for k in {*found, *self.found} if found.get(k) != self.found.get(k)}
        self.found = found
        self.linked = {}
        for a, b in found:
            self.linked.setdefault(a, set()).add(b)
            self.linked.setdefault(b, set()).add(a)
        return changed

    def _own_contact(self, xs: list[str], ys: list[str], key: str) -> Pair | None:
        """Senzing calls two companies related, not the same. Worth a question when they use the same e-mail or phone, nobody
        else does, and their PANs do not differ."""
        agree, differ = read_key(key)
        if "TAX_ID" in differ or len({self.feats[r]["pan"] for r in [*xs, *ys]} - {None, ""}) > 1:
            return None
        for clue, k in (("EMAIL", "email"), ("PHONE", "phone")):
            if clue in agree:
                for a in xs:
                    for b in ys:
                        if self.feats[a][k] and self.feats[a][k] == self.feats[b][k] and not self.feats[a][f"{k}_shared"]:
                            return _pair(a, b)
        return None

    def _group(self, recs: dict[str, dict[str, Any]], rows: dict[Pair, dict[str, Any]]) -> tuple[list[list[str]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Do not decide twice: SUTRA's name-and-place question is dropped where Senzing already asks about the same two companies."""
        # An open question must not stop a join SUTRA can make safely, so those rows are left out here.
        groups, joined, pruned = super()._group(recs, {k: p for k, p in rows.items() if p["band"] != "review" or p["status"] != "system"})
        where = {r: i for i, g in enumerate(groups) for r in g}
        asked = {frozenset((where[a], where[b])) for (a, b), p in rows.items() if (p["band"] == "review" and p["status"] == "system") or p["status"] == "rejected"}
        return groups, [p for p in joined if p["band"] == "auto" or frozenset((where[p["rec_a"]], where[p["rec_b"]])) not in asked], pruned

    def _score(self, key: Pair) -> None:
        fa, fb = self.feats[key[0]], self.feats[key[1]]
        if fa["pan"] and fb["pan"] and fa["pan"] != fb["pan"]:  # two legal entities: SUTRA's own rule, whatever Senzing says
            super()._score(key)
            return
        self.rows.pop(key, None)
        status = self.verdict.get(key, "system")
        e = self.found.get(key)
        if e or status != "system":
            e = e or {"score": 0.0, "band": "none", "reasons": [{"signal": "SENZING_NO_MATCH", "weight": 0.0, "detail": "Senzing sees two different companies here. A person decided this pair"}]}
            self.rows[key] = {"rec_a": key[0], "rec_b": key[1], **e, "status": status}
            self._doubt(key)

    def _others(self, rid: str) -> set[str]:
        return super()._others(rid) | self.linked.get(rid, set())


def engine_for(count: int) -> str:
    return (Resolver if why_not(count) else SenzingResolver).engine


def new_resolver(config: dict[str, float] | None, count: int, helper: str = "what-if") -> Resolver:
    return Resolver(config) if why_not(count) else SenzingResolver(config, helper)


def run(records: list[dict[str, Any]], decisions: Iterable[dict[str, Any]], config: dict[str, float] | None, helper: str = "what-if") -> tuple[Resolver, set[str]]:
    """A full match with Senzing, or with the backup rules when Senzing cannot be used."""
    decisions = list(decisions)
    for last in (False, True):  # a helper that died is started again once
        r = new_resolver(config, len(records), helper)
        try:
            return r, r.update(records, decisions)
        except EngineDown as e:
            if last:
                _Helper.broken = str(e)
                log.error("Using the backup rules: %s", e)
    r = Resolver(config)
    return r, r.update(records, decisions)
