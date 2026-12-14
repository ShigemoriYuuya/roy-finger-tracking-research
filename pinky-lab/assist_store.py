"""PINKY_WIP 02G/02H/02I/02L: automatic saving of the prototype settings (CALIBRATION.md section 5, schemaVersion 3).

The prototype file lives only in an isolated work folder (default pinky-lab/out/assist_02g/). It is never the
product's file: paths under %APPDATA%/RoyFingerSmoother or $XDG_CONFIG_HOME/RoyFingerSmoother are refused, and
the existing config.json and shared memory are never touched. 02H: only a file named FILE_NAME is accepted, so
no other file is ever moved aside or replaced, and every profile is checked in full before it is used. One writer (this object) serializes every change;
a save writes a temporary file in the same folder, reads it back and checks it, then replaces atomically. If a
save fails, the last saved state stays in effect and the caller gets the error to show.
"""
import copy
import json
import os
import threading
import time
from pathlib import Path

import math

import assist_calib as CAL
import assist_core as K

SCHEMA = 3
MAX_BYTES = 64 * 1024
FILE_NAME = "ring_pinky_assist.prototype.json"
DEFAULT_DIR = Path(__file__).resolve().parent / "out" / "assist_02g"


def default_state():
    return {"schemaVersion": SCHEMA, "prototype": "PINKY_WIP 02G offline prototype; not read by any driver",
            "revision": 0, "enabled": True, "autoCalibration": False,
            "controls": {h: {f: dict(K.DEFAULT_CONTROL) for f in K.FINGERS} for h in K.HANDS},
            "profiles": {}}


def profile_key(device, hand, finger, rng):
    return f"{device}|{hand}|{finger}|{rng}"


TOP_KEYS = {"schemaVersion", "prototype", "revision", "enabled", "autoCalibration", "controls", "profiles"}


def check_state(s):
    """Raise ValueError unless s is a well-formed schema 3 prototype state."""
    if not isinstance(s, dict) or s.get("schemaVersion") != SCHEMA:
        raise ValueError("unknown schemaVersion")
    if set(s) != TOP_KEYS:                                     # 02I: no unknown or missing top-level key
        raise ValueError(f"top-level keys: missing {sorted(TOP_KEYS - set(s))} unknown {sorted(set(s) - TOP_KEYS)}")
    if not isinstance(s["prototype"], str):
        raise ValueError("prototype")
    rev = s.get("revision")
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 0 or not isinstance(s.get("enabled"), bool):
        raise ValueError("revision/enabled")
    if s.get("autoCalibration") is not False:
        raise ValueError("autoCalibration must stay false in 02G")
    c = s.get("controls")
    if not isinstance(c, dict) or set(c) != set(K.HANDS):
        raise ValueError("controls must hold left and right")
    for h in K.HANDS:
        if not isinstance(c[h], dict) or set(c[h]) != set(K.FINGERS):
            raise ValueError(f"controls.{h} must hold ring and pinky")
        for f in K.FINGERS:
            if K.check_control(c[h][f]) != c[h][f]:
                raise ValueError(f"controls.{h}.{f}")
    p = s.get("profiles")
    if not isinstance(p, dict):
        raise ValueError("profiles")
    for k, v in p.items():
        parts = k.split("|")
        if len(parts) != 4 or parts[1] not in K.HANDS or parts[2] not in K.FINGERS or not isinstance(v, dict):
            raise ValueError(f"profile key {k}")
        check_profile(k, v)


PROFILE_KEYS = {"method", "dataVersion", "axisStatus", "device", "hand", "finger", "range", "generation", "o", "u",
                "C", "sigma", "quality"}
OPTIONAL_KEYS = {"createdAt", "previous"}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _unit(v, n):
    return (isinstance(v, list) and len(v) == n and all(_num(x) for x in v)
            and abs(math.sqrt(sum(x * x for x in v)) - 1) < 1e-4)


def check_profile(key, v, nested=False):
    """Raise ValueError unless v is a complete, consistent profile for key (device|hand|finger|range).
    Nothing that fails here is drawn, used for a correction or restored (REVIEW_OPUS_5_5_02G 3, priority 3)."""
    parts = key.split("|")
    if len(parts) != 4 or not parts[0] or parts[1] not in K.HANDS or parts[2] not in K.FINGERS \
            or parts[3] not in ("0", "1") or not isinstance(v, dict):
        raise ValueError(f"profile key {key}")
    dev, hand, finger, rng = parts
    missing = PROFILE_KEYS - set(v)
    extra = set(v) - PROFILE_KEYS - OPTIONAL_KEYS
    if missing or extra:
        raise ValueError(f"profile {key}: missing {sorted(missing)} unknown {sorted(extra)}")
    if (v["device"], v["hand"], v["finger"], v["range"]) != (dev, hand, finger, rng):
        raise ValueError(f"profile {key}: device/hand/finger/range differ from its key")
    if v["method"] not in CAL.METHODS or not isinstance(v["dataVersion"], str) or not v["dataVersion"]:
        raise ValueError(f"profile {key}: method/dataVersion")
    if v["axisStatus"] not in ("verified", "exploration"):
        raise ValueError(f"profile {key}: axisStatus")
    if v["generation"] is not None and not isinstance(v["generation"], (int, str)) or isinstance(v["generation"], bool):
        raise ValueError(f"profile {key}: generation")
    joints = set(K.FINGER[finger]["joints"])
    for name in ("o", "u", "C", "sigma"):
        if not isinstance(v[name], dict) or set(v[name]) != joints:
            raise ValueError(f"profile {key}: {name} must hold joints {sorted(joints)}")
    for j in joints:
        if not _unit(v["o"][j], 4):
            raise ValueError(f"profile {key}: o.{j} is not a unit quaternion")
        if not _unit(v["u"][j], 3):
            raise ValueError(f"profile {key}: u.{j} is not a unit axis")
        if not (_num(v["C"][j]) and 0 < v["C"][j] < 180):
            raise ValueError(f"profile {key}: C.{j}")
        if not (_num(v["sigma"][j]) and v["sigma"][j] > 0):
            raise ValueError(f"profile {key}: sigma.{j}")
    check_quality(key, v["quality"], joints)
    if "createdAt" in v and not isinstance(v["createdAt"], str):
        raise ValueError(f"profile {key}: createdAt")
    if "previous" in v:
        if nested:
            raise ValueError(f"profile {key}: only one previous calibration is kept")
        check_profile(key, v["previous"], nested=True)


QUALITY_INT = {"cycles", "partial", "samples_open", "samples_closed"}
QUALITY_NUM = {"repro", "release"}
QUALITY_JOINT = {"C", "sigma", "sigma_open", "sigma_closed", "snr", "repro", "sent_gap"}


def check_quality(key, q, joints):
    """02I (REVIEW_OPUS_5_5_02H 3.2): the quality record down to its last value: known keys only, counts are
    non-negative integers, measures finite numbers, per-joint records only for this finger's joints."""
    if not isinstance(q, dict) or "cycles" not in q:
        raise ValueError(f"profile {key}: quality")
    extra = set(q) - QUALITY_INT - QUALITY_NUM - {"joints"}
    if extra:
        raise ValueError(f"profile {key}: quality has unknown {sorted(extra)}")
    for k in QUALITY_INT & set(q):
        if not isinstance(q[k], int) or isinstance(q[k], bool) or q[k] < 0:
            raise ValueError(f"profile {key}: quality.{k}")
    for k in QUALITY_NUM & set(q):
        if not _num(q[k]):
            raise ValueError(f"profile {key}: quality.{k}")
    if "joints" in q:
        if not isinstance(q["joints"], dict) or not set(q["joints"]) <= joints:
            raise ValueError(f"profile {key}: quality.joints")
        for j, d in q["joints"].items():
            if not isinstance(d, dict) or not set(d) <= QUALITY_JOINT or not all(_num(x) for x in d.values()):
                raise ValueError(f"profile {key}: quality.joints.{j}")


# 02I (REVIEW_OPUS_5_5_02H 3.2): which stored profiles are used for a correction. A profile that is well formed
# but of an unknown or superseded method / axis version is kept in the file (never discarded) and shown, but never
# passed to the correction.
METHOD_USE = {"02H-10s-v2": None,
              "02G-10s-v1": "02G の方式で校正（端点・時刻の扱いが古いため使いません。再校正してください）"}


def compatibility(profile, axis_data):
    """None if the profile may be used with the current axis data, else the reason (Japanese) it is not used."""
    why = METHOD_USE.get(profile.get("method"), "方式が不明")
    if why:
        return why
    ax = axis_data.get((profile["device"], profile["hand"], profile["finger"], profile["range"])) if axis_data \
        is not None else None
    if axis_data is not None and ax is None:
        return "この装置・Range の軸データがない（未対応）"
    if ax is not None and (ax.get("version") != profile["dataVersion"] or ax.get("status") != profile["axisStatus"]):
        return f"軸データの版が違う（保存 {profile['dataVersion']}、現在 {ax.get('version')}）"
    return None


def refuse_product_path(path):
    if Path(path).name != FILE_NAME:
        raise ValueError(f"the prototype file must be named {FILE_NAME} (no other file is moved or replaced)")
    if Path(path).is_symlink() or Path(path).is_dir():
        raise ValueError("the prototype file must be a plain file")
    p = str(Path(path).resolve()).replace("\\", "/").lower()
    for env in ("APPDATA", "XDG_CONFIG_HOME"):
        base = os.environ.get(env)
        if base and p.startswith((str(Path(base).resolve()).replace("\\", "/").lower() + "/roy")):
            raise ValueError("the prototype must not write where the product reads its settings")
    if "/.config/royfingersmoother" in p or p.endswith("config.json"):
        raise ValueError("the prototype must not write where the product reads its settings")


KINDS = (None, "synthetic", "measured")
KIND_LABEL = {None: "種類の指定なし", "synthetic": "合成用", "measured": "実測用"}


def kind_of(device):
    """02L: 'synthetic' for the synthetic test device, 'measured' for anything recorded."""
    return "synthetic" if device == CAL.SYN_DEVICE else "measured"


class Store:
    """02L (REVIEW_OPUS_5_5_02K1 3.1): kind 'synthetic' or 'measured' keeps the two kinds in separate files: a
    calibration of the other kind is refused as a whole (nothing written, previous values kept). kind None (the
    02G-02K behaviour) accepts both."""
    def __init__(self, path=None, clock=time.time, kind=None):
        if kind not in KINDS:
            raise ValueError(f"kind {kind}")
        self.kind = kind
        self.path = Path(path) if path else DEFAULT_DIR / FILE_NAME
        refuse_product_path(self.path)
        self.clock = clock
        self.lock = threading.Lock()
        self.notice = ""
        self.saved = default_state()          # last state known to be on disk (or the defaults)
        self.state = copy.deepcopy(self.saved)
        self.pending = False
        self.corrupt = False
        # 02L1 (REVIEW_OPUS_5_5_02L 2 priority 1): an explicit OFF is held apart from the rollback of a failed
        # save. Only an explicit ON (set_enabled(True)) releases it.
        self.off_hold = False
        self.load()

    # ---------------- reading
    def load(self):
        with self.lock:
            self.corrupt = False
            if not self.path.exists():
                self.notice = "設定ファイルなし: 既定値で開始（変更するまで作成しない）"
                self.saved, self.state = default_state(), default_state()
                return
            try:
                if self.path.stat().st_size > MAX_BYTES:
                    raise ValueError("over 64 KiB")
                s = json.loads(self.path.read_text(encoding="utf8"), object_pairs_hook=_no_duplicates)
                check_state(s)
            except (OSError, ValueError) as e:
                self.corrupt = True
                self.notice = f"設定ファイルが壊れています（{e}）: 既定値で開始。元のファイルは次の保存前に退避"
                self.saved, self.state = default_state(), default_state()
                return
            self.saved, self.state = s, copy.deepcopy(s)
            self.notice = f"読み込み: revision {s['revision']}"

    # ---------------- changing (preview, then commit)
    def preview_control(self, hand, finger, **values):
        """Slider moving: change the in-memory value only (shown immediately, saved on commit)."""
        with self.lock:
            c = dict(self.state["controls"][hand][finger], **values)
            self.state["controls"][hand][finger] = K.check_control(c)
            self.pending = True

    def set_control(self, hand, finger, **values):
        self.preview_control(hand, finger, **values)
        return self.commit()

    def hold_off(self):
        """02L1: stop applying at once, in memory only (the screen is updated before anything is written). The OFF
        then survives every failed save; it is released only by an explicit set_enabled(True)."""
        with self.lock:
            self.off_hold = True
            self.state["enabled"] = False
            self.pending = True

    def set_enabled(self, value):
        if not value:
            self.hold_off()
            return self.commit()
        with self.lock:
            self.off_hold = False                # the explicit ON is the only way to release an OFF
            self.state["enabled"] = True
            self.pending = True
        return self.commit()

    def off_unsaved(self):
        """02L1: OFF is in effect here but the file still says ON (a restart would not keep the OFF)."""
        return self.off_hold and bool(self.saved.get("enabled"))

    def apply_calibration(self, results):
        """Save every successful hand / finger / Range at once; failures keep their previous profile. The latest
        D / L in memory are kept as they are (calibration never resets them). If nothing succeeded, nothing is
        written and the revision stays (02H)."""
        wrong = sorted("|".join(k) for k, r in results.items() if r.get("ok") and self.kind
                       and kind_of(r["profile"]["device"]) != self.kind)
        if wrong:
            with self.lock:
                self.notice = (f"保存に失敗しました（{KIND_LABEL[self.kind]}のファイルに別の種類のデータは保存しません:"
                               f" {', '.join(wrong)}）。直前の設定を維持しています")
            return False, "合成と実測は別のファイルに保存します"
        if not any(r.get("ok") for r in results.values()):
            with self.lock:
                self.notice = f"校正結果の書き込みなし（保存できた指がありません。revision {self.saved.get('revision', 0)} のまま）"
            return True, None
        with self.lock:
            for (hand, finger, rng), r in results.items():
                if not r.get("ok"):
                    continue
                prof = dict(r["profile"], createdAt=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.clock())))
                k = profile_key(prof["device"], hand, finger, rng)
                old = self.state["profiles"].get(k)
                if old is not None:
                    prof["previous"] = {kk: vv for kk, vv in old.items() if kk != "previous"}
                self.state["profiles"][k] = prof
            self.pending = True
        return self.commit()          # on failure commit() restores the last saved state (profiles not updated)

    def revert_profile(self, key):
        """Go back to the previous good calibration of one key (the current one becomes its previous)."""
        with self.lock:
            cur = self.state["profiles"].get(key)
            if not cur or "previous" not in cur:
                return False, "戻せる前回の校正がありません"
            prev = dict(cur["previous"])
            prev["previous"] = {k: v for k, v in cur.items() if k != "previous"}
            self.state["profiles"][key] = prev
            self.pending = True
        return self.commit()

    def commit(self):
        """Save the in-memory state now (slider released, key confirmed, calibration finished, closing)."""
        with self.lock:
            if not self.pending:
                return True, None
            new = copy.deepcopy(self.state)
            new["revision"] = self.saved.get("revision", 0) + 1
            try:
                check_state(new)
                self._write(new)
            except (OSError, ValueError) as e:
                self.state = copy.deepcopy(self.saved)          # the previous valid state stays in effect
                self.pending = False
                if self.off_hold:                               # 02L1: ... except an explicit OFF, never undone
                    self.state["enabled"] = False
                    self.pending = bool(self.saved.get("enabled"))   # the OFF itself is still to be written
                self.notice = f"保存に失敗しました（{e}）。直前の設定を維持しています" + (
                    "（全体 OFF は維持）" if self.off_hold else "")
                return False, str(e)
            self.saved, self.state, self.pending = new, copy.deepcopy(new), False
            if self.off_hold and not new["enabled"]:
                self.off_hold = False                           # the OFF is on disk now: a rollback keeps it
            self.notice = f"自動保存しました（revision {new['revision']}）"
            return True, None

    def flush(self):
        return self.commit()

    # ---------------- writing
    def _write(self, s):
        data = json.dumps(s, ensure_ascii=False, indent=1, sort_keys=True)
        if len(data.encode("utf8")) > MAX_BYTES:
            raise ValueError("over 64 KiB")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.corrupt and self.path.exists():
            os.replace(self.path, self.path.with_name(self.path.name + f".corrupt-{int(self.clock())}"))
            self.corrupt = False
        tmp = self.path.with_name(self.path.name + f".tmp-{os.getpid()}")
        try:
            with open(tmp, "w", encoding="utf8", newline="\n") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            check_state(json.loads(tmp.read_text(encoding="utf8")))
            os.replace(tmp, self.path)
        finally:
            if tmp.exists():
                tmp.unlink()

    # ---------------- reading helpers for the screen and the corrector
    def control(self, hand, finger):
        return self.state["controls"][hand][finger]

    def had_profile(self, device):
        """(hand, finger, rng) keys with a saved calibration for this device (before a new calibration)."""
        return {tuple(k.split("|")[1:]) for k in self.state["profiles"] if k.split("|")[0] == device}

    def unusable_for(self, device, axis_data):
        """{(hand, finger, rng): reason} for this device's stored profiles that are kept but not used (02I)."""
        out = {}
        for k, v in self.state["profiles"].items():
            dev, hand, finger, rng = k.split("|")
            if dev == device:
                why = compatibility(v, axis_data)
                if why:
                    out[(hand, finger, rng)] = why
        return out

    def mark_idle(self):
        """The notice no longer belongs to the current input (02I: a new input or a refused start)."""
        self.notice = f"保存済みの設定 revision {self.saved.get('revision', 0)}（この入力ではまだ保存していません）"

    def profiles_for(self, device, axis_data):
        """{(hand, finger, rng): profile} usable by assist_core.correct_hand for one device. 02J (REVIEW_OPUS_5_5_02I
        4): the axis data are required, so the compatibility check cannot be skipped; profiles of another method
        or axis version are left out (kept in the file). To look at what is saved, use stored_profiles."""
        if not isinstance(axis_data, dict):
            raise ValueError("profiles_for needs the input's axis data (computation never skips the version check)")
        out = {}
        for k, v in self.state["profiles"].items():
            dev, hand, finger, rng = k.split("|")
            if dev == device and compatibility(v, axis_data) is None:
                out[(hand, finger, rng)] = {"o": {j: tuple(q) for j, q in v["o"].items()},
                                            "u": {j: tuple(q) for j, q in v["u"].items()},
                                            "C": v["C"], "sigma": v["sigma"]}
        return out

    def stored_profiles(self, device):
        """02J: read-only view of every saved profile of one device, as saved (with method and versions), whatever
        its compatibility. For display and checks only; never passed to the corrector."""
        import copy
        return {tuple(k.split("|")[1:]): copy.deepcopy(v) for k, v in self.state["profiles"].items()
                if k.split("|")[0] == device}


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate key {k}")
        out[k] = v
    return out
