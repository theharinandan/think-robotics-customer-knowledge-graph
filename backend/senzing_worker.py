"""Runs Senzing in its own process, so that a fault inside its library cannot take the web app down.

Started by ``senzing_engine.py``. Reads one JSON request per line and writes one JSON answer per line. It holds nothing
permanent: its small database is a working copy, thrown away when the process ends.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import shutil
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

SOURCE = b"CUSTOMERS"
THREADS = 4


class Text(C.Structure):
    _fields_ = [("text", C.c_void_p), ("code", C.c_int64)]


class Handle(C.Structure):
    _fields_ = [("handle", C.c_size_t), ("code", C.c_int64)]


class Number(C.Structure):
    _fields_ = [("number", C.c_int64), ("code", C.c_int64)]


class Senzing:
    def __init__(self, home: Path, work: Path):
        os.add_dll_directory(str(home / "lib"))
        os.environ["PATH"] = f"{home / 'lib'}{os.pathsep}{os.environ.get('PATH', '')}"
        self.lib = C.CDLL(str(home / "lib" / "Sz.dll"))
        self.flags = {f["symbol"]: f["value"] for f in json.loads((home / "sdk" / "szflags.json").read_text(encoding="utf-8"))}
        base = work / "senzing.db"
        con = sqlite3.connect(base)
        con.executescript((home / "resources" / "schema" / "szcore-schema-sqlite-create.sql").read_text(encoding="utf-8"))
        con.close()
        self.settings = json.dumps({"PIPELINE": {"CONFIGPATH": str(home / "etc"), "RESOURCEPATH": str(home / "resources"), "SUPPORTPATH": str(home.parent / "data")},
                                    "SQL": {"CONNECTION": f"sqlite3://na:na@{base}"}}).encode()
        for name, back in {"SzHelper_free": None, "Sz_getLastException": C.c_int64, "SzConfig_create_helper": Handle, "SzConfig_registerDataSource_helper": Text, "SzConfig_export_helper": Text,
                           "SzConfig_close_helper": C.c_int64, "SzConfigMgr_registerConfig_helper": Number, "Sz_exportJSONEntityReport_helper": Handle, "Sz_fetchNext_helper": Text,
                           "Sz_closeExportReport_helper": C.c_int64, "Sz_whyRecords_V2_helper": Text, "Sz_getRedoRecord_helper": Text}.items():
            getattr(self.lib, name).restype = back
        for name in ("Sz_init", "SzConfig_init", "SzConfigMgr_init"):
            f = getattr(self.lib, name)
            f.argtypes, f.restype = [C.c_char_p, C.c_char_p, C.c_int64], C.c_int64
        for name, args in {"Sz_addRecord": [C.c_char_p] * 3, "Sz_deleteRecord": [C.c_char_p] * 2, "Sz_processRedoRecord": [C.c_char_p], "SzConfigMgr_setDefaultConfigID": [C.c_int64], "Sz_primeEngine": []}.items():
            getattr(self.lib, name).argtypes, getattr(self.lib, name).restype = args, C.c_int64
        self.lib.SzHelper_free.argtypes = [C.c_void_p]
        self.lib.SzConfig_registerDataSource_helper.argtypes = [C.c_size_t, C.c_char_p]
        self.lib.SzConfig_export_helper.argtypes = self.lib.SzConfig_close_helper.argtypes = [C.c_size_t]
        self.lib.SzConfigMgr_registerConfig_helper.argtypes = [C.c_char_p] * 2
        self.lib.Sz_exportJSONEntityReport_helper.argtypes = [C.c_int64]
        self.lib.Sz_fetchNext_helper.argtypes = self.lib.Sz_closeExportReport_helper.argtypes = [C.c_size_t]
        self.lib.Sz_whyRecords_V2_helper.argtypes = [C.c_char_p] * 4 + [C.c_int64]
        self.loaded: dict[str, str] = {}
        self._start()

    # ------------------------------------------------------------------ calls
    def check(self, code: int, part: str = "Sz") -> None:
        if code:
            buf = C.create_string_buffer(4096)
            getattr(self.lib, f"{part}_getLastException")(buf, C.c_size_t(4096))
            raise RuntimeError(buf.value.decode("utf-8", "replace") or f"Senzing error {code}")

    def text(self, r: Text, part: str = "Sz") -> str:
        self.check(r.code, part)
        if not r.text:
            return ""
        out = C.string_at(r.text).decode("utf-8")
        self.lib.SzHelper_free(r.text)
        return out

    def _start(self) -> None:
        for part in ("SzConfig", "SzConfigMgr"):
            self.check(getattr(self.lib, f"{part}_init")(b"sutra", self.settings, 0), part)
        cfg = self.lib.SzConfig_create_helper()
        self.check(cfg.code, "SzConfig")
        self.text(self.lib.SzConfig_registerDataSource_helper(cfg.handle, json.dumps({"DSRC_CODE": SOURCE.decode()}).encode()), "SzConfig")
        body = self.text(self.lib.SzConfig_export_helper(cfg.handle), "SzConfig")
        self.lib.SzConfig_close_helper(cfg.handle)
        new = self.lib.SzConfigMgr_registerConfig_helper(body.encode(), b"SUTRA")
        self.check(new.code, "SzConfigMgr")
        self.check(self.lib.SzConfigMgr_setDefaultConfigID(new.number), "SzConfigMgr")
        self.check(self.lib.Sz_init(b"sutra", self.settings, 0))
        self.check(self.lib.Sz_primeEngine())

    # ------------------------------------------------------------------ requests
    def sync(self, records: dict[str, str]) -> dict[str, Any]:
        """Make Senzing hold exactly these records, touching only what differs, and return the companies it sees."""
        gone = [k for k, v in self.loaded.items() if records.get(k) != v]
        new = [(k, v) for k, v in records.items() if self.loaded.get(k) != v]

        def drop(k: str) -> None:
            self.check(self.lib.Sz_deleteRecord(SOURCE, k.encode()))
            del self.loaded[k]

        def add(kv: tuple[str, str]) -> None:
            self.check(self.lib.Sz_addRecord(SOURCE, kv[0].encode(), kv[1].encode("utf-8")))
            self.loaded[kv[0]] = kv[1]
        with ThreadPoolExecutor(THREADS) as pool:
            list(pool.map(drop, gone))
            list(pool.map(add, new))
        while redo := self.text(self.lib.Sz_getRedoRecord_helper()):
            self.check(self.lib.Sz_processRedoRecord(redo.encode("utf-8")))
        want = ("SZ_EXPORT_INCLUDE_ALL_ENTITIES", "SZ_ENTITY_INCLUDE_RECORD_DATA", "SZ_ENTITY_INCLUDE_RECORD_MATCHING_INFO", "SZ_ENTITY_INCLUDE_POSSIBLY_SAME_RELATIONS", "SZ_ENTITY_INCLUDE_POSSIBLY_RELATED_RELATIONS", "SZ_ENTITY_INCLUDE_RELATED_MATCHING_INFO")
        flags = 0
        for f in want:
            flags |= self.flags[f]
        h = self.lib.Sz_exportJSONEntityReport_helper(flags)
        self.check(h.code)
        found = []
        while line := self.text(self.lib.Sz_fetchNext_helper(h.handle)):
            e = json.loads(line)
            found.append({"id": e["RESOLVED_ENTITY"]["ENTITY_ID"], "records": {r["RECORD_ID"]: r.get("MATCH_KEY") or "" for r in e["RESOLVED_ENTITY"]["RECORDS"]},
                          "maybe": {str(r["ENTITY_ID"]): [r["MATCH_LEVEL_CODE"], r["MATCH_KEY"]] for r in e.get("RELATED_ENTITIES", [])}})
        self.lib.Sz_closeExportReport_helper(h.handle)
        return {"entities": found, "added": len(new), "removed": len(gone)}

    def why(self, pairs: list[list[str]]) -> list[dict[str, Any]]:
        def one(p: list[str]) -> dict[str, Any]:
            t = self.text(self.lib.Sz_whyRecords_V2_helper(SOURCE, p[0].encode(), SOURCE, p[1].encode(), self.flags["SZ_INCLUDE_FEATURE_SCORES"]))
            m = json.loads(t)["WHY_RESULTS"][0]["MATCH_INFO"]
            return {"key": m.get("WHY_KEY") or "", "rule": m.get("WHY_ERRULE_CODE") or "", "level": m.get("MATCH_LEVEL_CODE") or "", "scores": m.get("FEATURE_SCORES") or {}}
        with ThreadPoolExecutor(THREADS) as pool:
            return list(pool.map(one, pairs))


def main() -> None:
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)  # anything the library prints must not mix with the answers
    sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    def say(x: Any) -> None:
        out.write(json.dumps(x, ensure_ascii=False) + "\n")
        out.flush()
    try:
        sz = Senzing(Path(sys.argv[1]), Path(sys.argv[2]))
        say({"ready": True})
    except Exception as e:  # noqa: BLE001 - the app shows this text and carries on
        say({"error": str(e)})
        return
    for line in sys.stdin:
        q = json.loads(line)
        try:
            say({"ok": sz.sync(q["sync"]) if "sync" in q else sz.why(q["why"])})
        except Exception as e:  # noqa: BLE001
            try:
                say({"error": str(e)})
            except OSError:
                break
    # The app has closed the line or is gone: remove the working copy, also when the app was force-stopped.
    for part in ("Sz", "SzConfigMgr", "SzConfig"):
        getattr(sz.lib, f"{part}_destroy")()
    shutil.rmtree(sys.argv[2], ignore_errors=True)


if __name__ == "__main__":
    main()
