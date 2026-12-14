# PINKY_WIP Alpha 0.2: live R1 session. No GUI code here (the screen only calls these methods and draws tick()'s dict).
"""Per finger the output follows from three things only (instructions 0.2 section 1):

    active = checked  and  a usable base (personal adjustment if chosen and compatible, else the standard)
             and  valid current input of that hand (fresh frame of the current generation, finger bones finite)
             and  that hand is not being measured  and  settings can be saved

No calibration, pass or separate enable switch is needed. Global OFF / Esc sends OFF and unchecks every finger before
anything is saved. Loss of the driver link, of a hand's input or a new input generation unchecks the affected
fingers: an old ON is never resent, checking again resumes. The driver keeps its own safety (400 ms expiry,
generation, +-10 deg per joint, R1 only, Aux kept, product master OFF / unsupported device / wrong hand pass through).
"""
import ctypes
import os
import sys
import threading
from pathlib import Path

import alpha_calib as AC
import alpha_settings as AS
import assist_calib as C
import assist_core as K

PAIRS = AS.KEYS
FRESH_MS, LINK_MS, SAVE_DELAY = 350, 2000, 300
SHOWN_MIN = .05                       # deg; below this the response is shown as no change (float noise)
NAMES = {("right", "pinky"): "右小指", ("right", "ring"): "右薬指", ("left", "pinky"): "左小指",
         ("left", "ring"): "左薬指"}
MEASURE_TEXT = "開いた状態から、普段の力で握って少し止め、開いて少し止めます。10 秒で約 3 往復し、最後は開きます。"


def default_settings_path():
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "RoyPinkyAlpha"
    else:
        base = Path(__file__).resolve().parent / "out" / "alpha_state"
    return base / AS.FILE_NAME


class Session:
    def __init__(self, *, clock=None, settings=None, standard=None, factory=None, settings_path=None):
        """settings_path: another settings file for the real link (the screen's --test-root, on the test channel)."""
        if factory is None:
            if any(x is not None for x in (clock, settings, standard)):
                raise ValueError("Test inputs require an isolated client")
            from alpha_ipc import Client
            ticks = ctypes.windll.kernel32.GetTickCount64
            ticks.restype = ctypes.c_ulonglong
            clock, factory = C.SourceClock(ticks), Client
            settings = AS.Settings(settings_path or default_settings_path())
            standard = AC.load_standard()
        self.lock = threading.RLock()
        self.clock, self.settings, self.factory = clock, settings, factory
        self.standard = dict(standard)
        self.std_version = next(iter(self.standard.values()))["version"] if self.standard else None
        self.axes = AC.axes_from(self.standard)
        self.client = self.cal = None
        self.frames, self.results = {}, {}
        self.message = settings.notice or "使う指の「補正する」をチェックしてください。校正は任意です。"
        self.save_error = ""
        self.closed = False
        self.retry = self.last_rx = 0
        self.save_at = None
        self.last_publish = None
        self.revision = 1
        self._save(clean=False)              # a crash from here on restarts with every finger unchecked

    # ------------------------------------------------------------ settings
    def control(self, hand, finger):
        return self.settings.finger(hand, finger)

    def base_of(self, hand, finger):
        """('personal' | 'standard', profile) actually used, or (None, None) without any base."""
        c = self.settings.finger(hand, finger)
        p = self.settings.personal(hand, finger, self.std_version)
        if c["base"] == "personal" and p:
            return "personal", p
        s = self.standard.get((hand, finger))
        return ("standard", s) if s else (None, None)

    def _changed(self):
        self.revision += 1
        self.save_at = self.clock.now() + SAVE_DELAY
        self._publish()

    def set_selected(self, hand, finger, value):
        with self.lock:
            if self.closed or self.save_error:
                return
            self.settings.update(hand, finger, selected=bool(value))
            if value and not self.standard.get((hand, finger)):
                self.message = "この指の標準基準がないため補正できません。"
            self._changed()

    def set_control(self, hand, finger, **values):
        with self.lock:
            if self.closed or self.save_error:
                return
            values = {k: v for k, v in values.items() if k in ("deadZone", "level", "openOverride")}
            self.settings.update(hand, finger, **values)
            self._changed()

    def set_base(self, hand, finger, base):
        """'standard' (標準に戻す) or 'personal' (only if a compatible personal adjustment exists)."""
        with self.lock:
            if self.closed or self.save_error:
                return
            if base == "personal" and not self.settings.personal(hand, finger, self.std_version):
                return
            self.settings.update(hand, finger, base=base)
            self._changed()

    def all_off(self, message="全体 OFF。すべての指のチェックを外しました。使う指をチェックすると再開します。"):
        """Send OFF first, then uncheck and save (Esc on the screen does the same)."""
        with self.lock:
            self.revision += 1
            if self.client:
                try:
                    self.client.publish(False, 0, {})
                    self.last_publish = self.clock.now()
                except (OSError, ValueError):
                    self._disconnect(uncheck=False)
            for key in PAIRS:
                self.settings.update(*key, selected=False)
            self.message = message
            if not self.closed:
                self._save(clean=False)

    def _uncheck(self, hands, message):
        hit = False
        for h, f in PAIRS:
            if h in hands and self.settings.finger(h, f)["selected"]:
                self.settings.update(h, f, selected=False)
                hit = True
        if hit:
            self.message = message
            self.revision += 1
            self.save_at = self.clock.now()
        return hit

    def _save(self, clean):
        if self.save_error:
            return False
        ok, error = self.settings.save(clean)
        self.save_at = None
        if not ok:
            self.save_error = error or "書き込み不可"
            for key in PAIRS:
                self.settings.update(*key, selected=False)
            self.revision += 1
            self.message = "設定を保存できないため、すべての補正を止めました。保存先を確認して再起動してください。"
            self._publish()
        return ok

    # ------------------------------------------------------------ output
    def _valid(self, hand, finger, now):
        frame = self.frames.get(hand)
        return bool(frame and 0 <= now - frame["t"] < FRESH_MS and frame["gen"] and
                    K.common_ok(frame["sent"]) and K.finger_ok(frame["sent"], finger))

    def _active(self, hand, finger, now):
        c = self.settings.finger(hand, finger)
        return (c["selected"] and self.base_of(hand, finger)[1] is not None and self._valid(hand, finger, now)
                and not (self.cal and hand in self.cal.hands) and not self.save_error and not self.closed)

    def command(self, now=None):
        """{(hand, finger): item} to send: exactly the active fingers."""
        now = self.clock.now() if now is None else now
        out = {}
        for h, f in PAIRS:
            if self._active(h, f, now):
                c = self.settings.finger(h, f)
                profile = self.base_of(h, f)[1]
                out[h, f] = dict(gen=self.frames[h]["gen"], profile=profile, target=AC.target(profile),
                                 control={"enabled": True, "deadZone": c["deadZone"], "level": c["level"],
                                          "openOverride": c["openOverride"]})
        return out

    def _publish(self):
        if not self.client:
            return
        now = self.clock.now()
        self._expire(now)
        if not self.client:
            return
        fingers = self.command(now)
        try:
            self.client.publish(bool(fingers), self.revision, fingers)
            self.last_publish = now
        except (OSError, ValueError):
            self._disconnect()

    def _disconnect(self, uncheck=True):
        if uncheck:
            self._uncheck(K.HANDS, "ドライバーとの接続が切れたため、すべての指のチェックを外しました。"
                                   "再接続後、使う指をもう一度チェックしてください。")
        self.frames.clear()
        if self.cal:
            self.cal.cancel()
            self.cal = None
        client, self.client = self.client, None
        self.retry = self.clock.now() + 500
        if client:
            try:
                client.close()
            except OSError:
                pass

    def _expire(self, now):
        if self.last_publish is not None and now - self.last_publish >= 400:
            # the driver has already dropped the command: treat as a loss, never resend the old ON
            self.last_publish = None
            self._uncheck(K.HANDS, "画面の応答が 0.4 秒以上止まったため、すべての指のチェックを外しました。"
                                   "使う指をもう一度チェックしてください。")
        for h, frame in list(self.frames.items()):
            if not 0 <= now - frame["t"] < FRESH_MS:
                self._lost(h)

    def _lost(self, hand):
        self.frames.pop(hand, None)
        side = "右手" if hand == "right" else "左手"
        self._uncheck([hand], f"{side}の入力が途切れたため、{side}のチェックを外しました。もう一度チェックすると再開します。")
        if self.cal and hand in self.cal.hands:
            self.cal.disconnect(hand)

    # ------------------------------------------------------------ optional personal adjustment
    def start(self, hands):
        with self.lock:
            if self.closed or self.cal or self.save_error or not self.client:
                return
            hands = [h for h in hands if any((h, f) in self.standard for f in K.FINGERS)]
            if not any(h in self.frames for h in hands):
                self.message = "測る手の入力を確認してください。"
                return
            for key in PAIRS:
                if key[0] in hands:
                    self.results.pop(key, None)
            self.cal = AC.SentCalibrator(hands, self.axes, self.clock).start()
            self.message = "計測中はその手の補正を一時停止します。" + MEASURE_TEXT
            self.revision += 1
            self._publish()

    def cancel(self):
        with self.lock:
            if self.cal:
                self.cal.cancel()
                self.cal = None
                self.message = "計測を中止しました。設定は変えていません。"
                self.revision += 1
                self._publish()

    def _finish(self):
        results, self.cal = self.cal.results, None
        ok = 0
        for (h, f, _), r in results.items():
            if (h, f) not in self.standard:
                continue
            if r["ok"] and self.frames.get(h, {}).get("gen") not in (None, r["gen"]):
                r = dict(r, ok=False, why=["device"])
            entry = {"ok": r["ok"], "cycles": r.get("cycles", 0), "used": r.get("used", 0)}
            if r["ok"]:
                ok += 1
                c = self.settings.finger(h, f)
                current = self.base_of(h, f)[1]
                entry.update(profile=r["profile"], text=AC.change_text(f, current, r["profile"], c["deadZone"]))
            else:
                entry["text"] = ("見送り: " + C.FAIL_TEXT.get(r["why"][0], "計測不良") +
                                 "。今の設定（" + ("自分の設定" if self.base_of(h, f)[0] == "personal" else "標準") +
                                 "）で補正を続けます。")
            self.results[h, f] = entry
        self.message = (f"計測が終わりました（{ok} 指で結果あり）。指ごとに「自分の設定に更新」「前回の設定を維持」"
                        "「標準を使用」を選べます。選ばなくても今の設定で使えます。")
        self.revision += 1

    def choose(self, hand, finger, choice):
        """'update' | 'keep' | 'standard' for a finished measurement of one finger."""
        with self.lock:
            entry = self.results.pop((hand, finger), None)
            if not entry or self.save_error or self.closed:
                return
            if choice == "update" and entry["ok"]:
                self.settings.set_personal(hand, finger, entry["profile"])
                self.settings.update(hand, finger, base="personal")
                self._changed()
                if self._save(clean=False):          # saved at once, not after the usual short delay
                    self.message = NAMES[hand, finger] + "の自分の設定を保存しました。"
                return
            elif choice == "standard":
                self.settings.update(hand, finger, base="standard")
            self._changed()

    # ------------------------------------------------------------ input
    def _receive(self, batch, now):
        frames = []
        for item in batch:
            h = item["hand"]
            if h not in K.HANDS or not 0 <= now - item["t"] < FRESH_MS or not item["gen"]:
                continue
            prev = self.frames.get(h)
            if prev and prev["gen"] != item["gen"]:
                self._lost(h)
            elif prev and (item["serial"] <= prev["serial"] or item["t"] < prev["t"]):
                continue
            self.frames[h] = item
            self.last_rx = now
            frames.append(C.Frame(item["t"], h, "1", item["raw"], item["sent"], AC.DEVICE, item["gen"], item["serial"]))
        if self.cal:
            self.cal.feed(frames)
            if self.cal.tick():
                self._finish()

    def _row(self, h, f, now, sent_items):
        c = self.settings.finger(h, f)
        base, profile = self.base_of(h, f)
        frame = self.frames.get(h)
        valid = self._valid(h, f, now)
        gauge = 0.
        if valid and profile:
            xs = [K.split(profile["o"][j], profile["u"][j], frame["sent"][j][3:]) for j in K.FINGER[f]["consensus"]]
            xs = [x[0] / profile["C"][j] for x, j in zip(xs, K.FINGER[f]["consensus"]) if x]
            if xs:
                gauge = max(0., min(1., sum(xs) / len(xs)))
        delta = None
        if (h, f) in sent_items and frame and frame["revision"] == self.revision and frame["gen"] == sent_items[h, f]:
            delta = frame["delta"][f]
        if not profile:
            status, text = "nobase", "標準基準なし・対象外"
        elif not c["selected"]:
            status, text = "off", "オフ"
        elif self.cal and h in self.cal.hands:
            status, text = "paused", "計測中・一時停止"
        elif not valid:
            status, text = "waiting", "入力待ち"
        elif delta is None:
            status, text = "pending", "応答待ち"
        elif delta >= SHOWN_MIN:
            status, text = "active", f"補正中 {delta:.1f}°"
        else:
            status, text = "nochange", "補正オン・変化なし" + ("（D・L・開き側が 0）" if K.no_effect(dict(c, enabled=True)) else "")
        return dict(selected=c["selected"], deadZone=c["deadZone"], level=c["level"], openOverride=c["openOverride"],
                    base=base, chosen=c["base"],
                    has_personal=bool(self.settings.personal(h, f, self.std_version)),
                    seen=valid, gauge=gauge, status=status, text=text, delta=delta,
                    result=dict(self.results[h, f], profile=None) if (h, f) in self.results else None)

    def tick(self):
        with self.lock:
            now = self.clock.now()
            if not self.client and not self.closed and now >= self.retry:
                try:
                    self.client = self.factory()
                    self.last_rx = now
                    self.last_publish = None
                except OSError:
                    self.retry = now + 500
                    if not self.save_error:
                        self.message = "Alpha ドライバー待ち（SteamVR とコントローラーを確認）。別の Alpha 画面が開いていないか確認してください。"
            if self.client:
                try:
                    batch = self.client.read()
                    now = self.clock.now()
                    self._expire(now)
                    self._receive(batch, now)
                    if now - self.last_rx > LINK_MS:
                        self._disconnect()
                except OSError:
                    self._disconnect()
            self._publish()
            sent = {k: v["gen"] for k, v in self.command(now).items()} if self.client else {}
            if self.save_at is not None and now >= self.save_at:
                self._save(clean=False)
            phase, remaining = "idle", 0.
            if self.cal:
                phase = self.cal.state
                end = self.cal.t_measure if phase == "prep" else self.cal.t_end
                remaining = max(0., (end - now) / 1000.)
            return dict(connected=bool(self.client and self.frames), linked=bool(self.client),
                        hands=sorted(self.frames), message=self.message, phase=phase, remaining=remaining,
                        measuring=list(self.cal.hands) if self.cal else [], save_error=self.save_error,
                        standard=self.std_version, revision=self.revision,
                        rows={k: self._row(*k, now, sent) for k in PAIRS})

    def close(self):
        """Normal exit: output OFF, then save the selection for the next start (cleanExit).

        Returns (saved, error text). OFF has been sent before saving, so a failed save never leaves output on."""
        with self.lock:
            if self.closed:
                return not self.save_error, self.save_error
            self.closed = True
            if self.cal:
                self.cal.cancel()
                self.cal = None
            if self.client:
                try:
                    self.client.publish(False, 0, {})
                except (OSError, ValueError):
                    pass
            self._disconnect(uncheck=False)
            if not self.save_error:
                ok, error = self.settings.save(clean=True)
                if not ok:
                    self.save_error = error or "書き込み不可"
            return not self.save_error, self.save_error
