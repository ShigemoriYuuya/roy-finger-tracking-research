"""PINKY_WIP Alpha 0.2: the test version's own settings file (never the product's config.json or shared memory).

One JSON file holds, per hand / finger: the checkbox, D, L, the open-side override and the base in use (standard or
personal), plus the personal adjustments kept apart from the standard reference. The selection is restored only after
a normal exit (cleanExit); after a crash or on the first migration from Alpha 0.1 every finger starts unchecked.
A save writes a temporary file in the same folder, reads it back and replaces the old file atomically.
"""
import copy
import json
import os
from pathlib import Path

import alpha_calib as AC
import assist_core as K

SCHEMA = "roy-pinky-alpha-0.2"
FILE_NAME = "alpha_settings.json"
LEGACY = "ring_pinky_assist.prototype.json"       # Alpha 0.1 (D / L / open side migrate, the checks never do)
KEYS = [(h, f) for h in K.HANDS for f in K.FINGERS]
MAX_BYTES = 64 * 1024


def name(hand, finger):
    return f"{hand}|{finger}"


def default_finger():
    return {"selected": False, "deadZone": 25, "level": 50, "openOverride": None, "base": "standard"}


def default_state():
    return {"schema": SCHEMA, "_comment": "PINKY_WIP Alpha 0.2 test version settings", "cleanExit": True,
            "fingers": {name(*k): default_finger() for k in KEYS}, "personal": {}}


def _int(v):
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 100:
        raise ValueError("0-100 integer expected")
    return v


def check_finger(v):
    if not isinstance(v, dict) or not isinstance(v.get("selected"), bool) or v.get("base") not in ("standard", "personal"):
        raise ValueError("finger")
    out = {"selected": v["selected"], "deadZone": _int(v.get("deadZone")), "level": _int(v.get("level")),
           "openOverride": None if v.get("openOverride") is None else _int(v["openOverride"]), "base": v["base"]}
    return out


def personal_ok(key, p, standard_version):
    """A personal adjustment is used only for the same model, hand, finger, R1, method and standard version."""
    hand, finger = key
    return (isinstance(p, dict) and p.get("method") == AC.METHOD and p.get("standard") == standard_version and
            p.get("model") == AC.MODEL[hand] and p.get("type") == "frame_controller" and p.get("hand") == hand and
            p.get("finger") == finger and p.get("range") == "1" and AC.check_profile(p))


def refuse_product_path(path):
    parts = [x.lower() for x in Path(path).resolve().parts]
    if "roycontrollerfix" in parts or "roy-controller-finger-smoother" in parts or "roy" + "fingersmoother" in parts:
        raise ValueError("refusing a product folder")


class Settings:
    def __init__(self, path):
        self.path = Path(path)
        refuse_product_path(self.path)
        self.state, self.notice = default_state(), ""
        self.load()

    def load(self):
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            self._migrate()
            return
        except OSError as e:
            self.notice = f"設定を読めません（{e.__class__.__name__}）。初期値で起動しました。"
            return
        try:
            if len(raw) > MAX_BYTES:
                raise ValueError("too large")
            s = json.loads(raw.decode("utf8"))
            if s.get("schema") != SCHEMA:
                raise ValueError("schema")
            fingers = {k: check_finger(s["fingers"][name(*k)]) for k in KEYS}
            personal = {k: v for k, v in (s.get("personal") or {}).items()
                        if isinstance(k, str) and k.count("|") == 1 and tuple(k.split("|")) in KEYS}
            clean = s.get("cleanExit") is True
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
            self.notice = "設定ファイルが壊れていたため初期値で起動しました（元のファイルは .bad に残しています）。"
            try:
                os.replace(self.path, self.path.with_suffix(".bad"))
            except OSError:
                pass
            return
        for k in KEYS:
            if not clean:
                fingers[k]["selected"] = False
            self.state["fingers"][name(*k)] = fingers[k]
        self.state["personal"] = personal
        if not clean:
            self.notice = "前回は正常に終了しなかったため、すべての指をオフで起動しました。"

    def _migrate(self):
        """Alpha 0.1 kept D / L / open side in its prototype file next to this one: take those, never the checks."""
        old = self.path.parent / LEGACY
        try:
            s = json.loads(old.read_text(encoding="utf8"))
            for h, f in KEYS:
                c = s["controls"][h][f]
                v = self.state["fingers"][name(h, f)]
                v.update(deadZone=_int(c["deadZone"]), level=_int(c["level"]),
                         openOverride=None if c.get("openOverride") is None else _int(c["openOverride"]))
            self.notice = "Alpha 0.1 の D・L・開き側を引き継ぎました。指のチェックは引き継いでいません。"
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def finger(self, hand, finger):
        return dict(self.state["fingers"][name(hand, finger)])

    def update(self, hand, finger, **values):
        v = dict(self.state["fingers"][name(hand, finger)], **values)
        self.state["fingers"][name(hand, finger)] = check_finger(v)

    def personal(self, hand, finger, standard_version):
        p = self.state["personal"].get(name(hand, finger))
        return copy.deepcopy(p) if personal_ok((hand, finger), p, standard_version) else None

    def set_personal(self, hand, finger, profile):
        self.state["personal"][name(hand, finger)] = copy.deepcopy(profile)

    def save(self, clean):
        """Write the file (cleanExit = clean). Returns (ok, error text)."""
        s = copy.deepcopy(self.state)
        s["cleanExit"] = bool(clean)
        data = (json.dumps(s, ensure_ascii=False, indent=1) + "\n").encode("utf8")
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            if tmp.read_bytes() != data:
                raise OSError("read-back mismatch")
            os.replace(tmp, self.path)
            return True, ""
        except OSError as e:
            try:
                tmp.unlink()
            except OSError:
                pass
            return False, f"{e.__class__.__name__}: {e}"
