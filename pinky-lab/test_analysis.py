"""PINKY_WIP: synthetic recordings only. No generated samples are runtime presets."""
import contextlib
import io
import json
import math
import tempfile
import unittest
from pathlib import Path
from analyze import (analyze, aux_jumps, compose, compare, dist, fits, inspect_raw, isolate_check,
                     pinky_check, review_notes, unit, verdict)

SAMPLE = Path(__file__).resolve().parent / "out" / "format_sample.jsonl"


def pose(angle=0, joints=None):
    """Hand pose whose ring and pinky joints are all bent by angle; joints limits which bones bend."""
    a = math.radians(angle / 2)
    p = {str(i): [0., 0., 0., 1., 0., 0., 0.] for i in range(31)}
    p["1"] = [.05,0,0,math.sqrt(.5),0,0,math.sqrt(.5)]
    for start, aux in ((16,29), (21,30)):
        t = p["1"]
        for i in range(start, start + 5):
            bent = joints is None or i in joints
            p[str(i)] = [.01,0,0,math.cos(a),0,0,math.sin(a)] if bent else [.01,0,0,1,0,0,0]
            t = compose(t, p[str(i)])
        p[str(aux)] = list(t)
    return p


def capture_rows(holds_by_stage, wrist_shift=None, serial=True):
    """Seven 4 s holds sampled every 50 ms, raw in both ranges; wrist_shift moves bone 1 per hold (m)."""
    rows = []
    for t in range(0, 30000, 50):
        k = min(t // 4000, 6)
        raw = holds_by_stage[k]
        if wrist_shift and wrist_shift[k]:
            raw = dict(raw)
            raw["1"] = [raw["1"][0] + wrist_shift[k], *raw["1"][1:]]
        d = dict(ms=t, serial=t//50 + 1 if serial else 1, applied=0, saved=0, refused=0, lapses=0, why=0,
                 refusedMs=None, raw=raw, sent=raw)
        rows.append(dict(t=t, stage=k-7, age=t-4000*k, mode=1, animation={"curl": [.2, .3, .4, .5, .6]},
                         device={"curl": None}, driver0=d, driver1=d, app0=raw, app1=raw))
    return rows


def driver(applied, raw, sent, ms, **extra):
    return dict(ms=ms, serial=1, applied=applied, saved=3, refused=0, lapses=0, why=0, refusedMs=None,
                raw=raw, sent=sent, **extra)


def trial():
    """Twenty ABBA windows with a perfect replay that SteamVR reads back unchanged."""
    frames = []
    raw = pose()
    for stage in range(20):
        b = stage % 4 in (1, 2)
        mode = 5 if b else 4
        end = pose(40 if b else 0)
        for j in range(32):
            t = 14000 + 2000*stage + 600 + 30*j
            frames.append(dict(t=t, stage=stage, mode=mode, age=600+30*j,
                               animation={"curl":[0]*4 + [.9 if b else .1]}, device={"curl":None},
                               driver0=driver(mode, raw, end, t), driver1=driver(mode, raw, end, t),
                               app0=end, app1=end))
    return frames


def release(rows, ranges=(0, 1)):
    """Append the final unmodified stage that confirms the replay was lifted."""
    raw = pose()
    for j in range(30):
        t = 54100 + 90*j
        row = dict(t=t, stage=-1, mode=1, age=t-54000, animation={"curl":[0]*5}, device={"curl":None},
                   app0=raw, app1=raw)
        for r in ranges:
            row[f"driver{r}"] = driver(0, raw, raw, t)
        rows.append(row)
    return rows


def end_record(take, mask, **override):
    ranges = {str(r): dict(frames=len(take), released=True, refused=0, lapses=0, why=0, serial=len(take),
                           firstRefusedMs=None) for r in (0, 1) if mask & (1 << r)}
    record = dict(end="complete", t=57001, rows=len(take), ranges=ranges)
    record.update(override)
    return record


def write(directory, name, rows, mask=3, end=None, tail="", op="trial", hand="left"):
    header = dict(op=op, hand=hand, mask=mask, parent=[0]*31)
    lines = [json.dumps(header), *map(json.dumps, rows)]
    if end is not None:
        lines.append(json.dumps(end))
    file = Path(directory) / name
    file.write_text("\n".join(lines) + "\n" + tail, encoding="utf8")
    return file


def capture(fn, *args):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        fn(*args)
    return output.getvalue()


class Analysis(unittest.TestCase):
    def test_fk_and_antipodes(self):
        f = pose()
        self.assertAlmostEqual(f["30"][0], .05)
        self.assertAlmostEqual(f["30"][1], .05)
        for a in (0, 5, 15, 30):
            f = pose(a)
            for start, aux in ((16,29), (21,30)):
                f[str(aux)][3:] = [-x for x in f[str(aux)][3:]]
                candidates = fits([f], start, aux)
                self.assertEqual([k for k,(mm,deg) in candidates.items() if mm<1 and deg<2],
                                 [f"W*{start}..{start+4}"])
        self.assertAlmostEqual(dist([1,0,0,0],[-1,0,0,0]), 0)

    def test_invalid_rotation(self):
        for n in (0, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                unit([n,0,0,0])

    def test_raw(self):
        holds = [pose(a) for a in (0,30,0,30,0,-10,15,20)]
        rows = [dict(t=t, driver0={"raw": holds[t//4000]}) for t in range(0,30000,50)]
        output = capture(inspect_raw, rows, 0) + capture(inspect_raw, rows, 1)
        self.assertIn("test=30.00 deg", output)
        self.assertIn("negative-p95=0.00", output)
        self.assertIn("No usable driver", output)

    def test_balanced_and_missing_device(self):
        pairs, error = compare(trial(), 3)
        self.assertIsNone(error)
        self.assertTrue(all(p["device"] is None and abs(p["animation"]-.8)<1e-6 for p in pairs))
        self.assertTrue(all(abs(p["order"]-1) < 1e-6 for p in pairs))
        self.assertIn("candidate only", verdict(pairs))

    def test_interference(self):
        rows = trial()
        for x in rows:
            if x["mode"] == 5:
                x["animation"]["curl"][3] = .3
        self.assertIn("RETEST", verdict(compare(rows,1)[0]))

    def test_no_response(self):
        rows = trial()
        for x in rows:
            x["animation"]["curl"][4] = .2
        self.assertIn("No animation", verdict(compare(rows,2)[0]))

    def test_missing_and_unapplied(self):
        rows = trial()
        self.assertEqual(compare(rows[:-20],1)[0], [])
        for row in rows[:32]:
            row["driver1"] = dict(row["driver1"], applied=0)
        self.assertEqual(compare(rows,3)[0], [])
        self.assertIsNone(compare(rows,1)[1])

    # PINKY_WIP: regressions found during the Opus 5.5 hand-off review.
    def test_refused_replay_voids_take(self):
        rows = trial()
        rows[-1] = dict(rows[-1], driver0=dict(rows[-1]["driver0"], refused=2))
        self.assertEqual(compare(rows, 1), ([], "replay refused on 2 driver frame(s)"))
        self.assertIsNone(compare(rows, 2)[1])
        rows[0] = dict(rows[0], driver1={k: v for k, v in rows[0]["driver1"].items() if k != "refused"})
        self.assertEqual(compare(rows, 2), ([], "driver frames without refusal or lapse counters"))

    def test_lapsed_session_voids_take(self):
        # PINKY_WIP R1: a resumed session is never classified as a pass or a non-response.
        for animation in (.9, .1):
            rows = trial()
            for x in rows:
                x["animation"]["curl"][4] = animation if x["mode"] == 5 else .1
            rows[400] = dict(rows[400], driver1=dict(rows[400]["driver1"], lapses=1))
            self.assertEqual(compare(rows, 3), ([], "lease lapsed 1 time(s)"))
            self.assertEqual(compare(rows, 2), ([], "lease lapsed 1 time(s)"))
            self.assertIsNone(compare(rows, 1)[1])

    def test_partial_files_are_incomplete(self):
        header = json.dumps(dict(op="trial", hand="left", mask=3, parent=[0]*31))
        row = json.dumps(dict(t=0, stage=-4, age=0, mode=2))
        with tempfile.TemporaryDirectory() as d:
            for name, text in (("cut", f'{header}\n{row}\n{{"t":10,"sta'),
                               ("middle", f"{header}\n{{bad\n{row}\n"),
                               ("empty", "")):
                file = Path(d) / f"{name}.jsonl"
                file.write_text(text, encoding="utf8")
                self.assertIn("INCOMPLETE", capture(analyze, file))

    def test_missing_slow_segment_is_unevaluated(self):
        holds = [pose(a) for a in (0,30,0,30,0,-10)]
        rows = [dict(t=t, driver0={"raw": holds[t//4000]}) for t in range(0,24000,50)]
        output = capture(inspect_raw, rows, 0)
        self.assertIn("off-axis-p95=unavailable", output)
        self.assertIn("test=30.00 deg", output)

    def test_wrist_motion_is_flagged(self):
        moved = pose()
        moved["1"] = [.052] + moved["1"][1:]
        rows = [dict(t=t, driver0={"raw": moved if t >= 4000 else pose()}) for t in range(0, 30000, 50)]
        self.assertIn("WRIST MOVES", capture(inspect_raw, rows, 0))
        still = [dict(t=t, driver0={"raw": pose()}) for t in range(0, 30000, 50)]
        self.assertNotIn("WRIST MOVES", capture(inspect_raw, still, 0))

    # PINKY_WIP R5: exactly 1% invalid passes; frame shortage and invalid rate are reported apart.
    def aux_line(self, invalid, total):
        bad = dict(pose())
        bad["30"] = None
        rows = [dict(t=t*50, driver0={"raw": bad if t < invalid else pose()}) for t in range(total)]
        output = capture(inspect_raw, rows, 0)
        return output, [line.strip() for line in output.splitlines() if "W*21..25" in line][0]

    def test_invalid_rate_boundary(self):
        for invalid, expected in ((5, "candidate"), (6, "candidate"),
                                  (7, "within tolerance, invalid rate above 1%")):
            output, line = self.aux_line(invalid, 600)
            self.assertTrue(line.endswith(expected), line)
            self.assertIn(f"invalid {invalid}/600", output)
        self.assertIn("invalid 6/600 (1.00%)", self.aux_line(6, 600)[0])
        self.assertTrue(self.aux_line(0, 299)[1].endswith("within tolerance, insufficient frames (<300 valid)"))
        self.assertTrue(self.aux_line(0, 300)[1].endswith("candidate"))
        both = self.aux_line(4, 299)[1]
        self.assertTrue(both.endswith("insufficient frames (<300 valid), invalid rate above 1%"), both)

    # PINKY_WIP R3: the application side must follow the sent A/B order of the same range.
    def test_order_survives_sign_flip(self):
        rows = trial()
        for x in rows:
            app = {k: (v[:3] + [-c for c in v[3:]] if v else v) for k, v in x["app0"].items()}
            x["app0"] = app
        pairs, error = compare(rows, 1)
        self.assertIsNone(error)
        self.assertIn("candidate only", verdict(pairs))

    def test_reversed_application_order(self):
        for animation_b in (.9, .5):
            rows = trial()
            for x in rows:
                x["app0"] = pose(0) if x["mode"] == 5 else pose(40)
                x["animation"]["curl"][4] = animation_b if x["mode"] == 5 else (.1 if animation_b == .9 else .5)
            pairs, error = compare(rows, 1)
            self.assertIsNone(error)
            self.assertTrue(all(abs(p["order"]+1) < 1e-6 and p["app"] >= 10 for p in pairs))
            self.assertIn("do not follow the sent A/B order", verdict(pairs))

    def test_unrelated_joints_only(self):
        rows = trial()
        for x in rows:
            x["app0"] = pose(40 if x["mode"] == 5 else 0, joints=(17, 18, 19, 21, 25))
        pairs, error = compare(rows, 1)
        self.assertIsNone(error)
        self.assertTrue(all(p["app"] < 10 and abs(p["order"]) < 1e-6 for p in pairs))
        self.assertIn("RETEST", verdict(pairs))
        self.assertNotIn("candidate", verdict(pairs))

    def test_one_range_reversed(self):
        rows = trial()
        for x in rows:
            x["app1"] = pose(0) if x["mode"] == 5 else pose(40)
        self.assertIn("candidate only", verdict(compare(rows, 1)[0]))
        self.assertIn("do not follow", verdict(compare(rows, 2)[0]))
        self.assertIn("do not follow", verdict(compare(rows, 3)[0]))

    # PINKY_WIP R4: only a final end record with release confirmation makes a take usable.
    def test_end_record_cases(self):
        with tempfile.TemporaryDirectory() as d:
            good = release(trial())
            ok = capture(analyze, write(d, "ok.jsonl", good, end=end_record(good, 3)))
            self.assertIn("candidate only", ok)

            boundary = trial() + [dict(trial()[-1], t=56510, stage=-1, age=2510, mode=1)]
            for row in boundary[-1:]:
                row.pop("driver0"), row.pop("driver1")
            self.assertIn("INCOMPLETE: no completion record",
                          capture(analyze, write(d, "boundary.jsonl", boundary)))

            self.assertIn("INCOMPLETE: truncated last line",
                          capture(analyze, write(d, "tail.jsonl", good, tail='{"end":"compl')))

            refused = trial()
            for row in refused[-5:]:
                row["driver0"] = dict(row["driver0"], applied=0, refused=3, why=4, refusedMs=53800)
            reason = "Replay refused on range 0: 3 frame(s), wrist-moved, first at 53800 ms."
            ranges = end_record(refused, 3)["ranges"]
            ranges["0"].update(refused=3, why=4, firstRefusedMs=53800, released=False)
            out = capture(analyze, write(d, "refused.jsonl", refused,
                                         end=end_record(refused, 3, end="aborted", reason=reason, ranges=ranges)))
            self.assertIn("ABORTED: " + reason, out)
            self.assertIn("range 0: frames=640 refused=3 (wrist-moved) first refused at 53800 ms", out)
            self.assertNotIn("candidate", out)

            ranges = end_record(good, 3)["ranges"]
            ranges["1"]["released"] = False
            self.assertIn("range 1 has no release confirmation",
                          capture(analyze, write(d, "unreleased.jsonl", good, end=end_record(good, 3, ranges=ranges))))
            unconfirmed = release(trial(), ranges=(0,))
            self.assertIn("range 1 has no release confirmation",
                          capture(analyze, write(d, "norows.jsonl", unconfirmed, end=end_record(unconfirmed, 3))))
            self.assertIn("candidate only",
                          capture(analyze, write(d, "mask1.jsonl", unconfirmed, mask=1, end=end_record(unconfirmed, 1))))

            self.assertIn("end record counts 5 rows",
                          capture(analyze, write(d, "count.jsonl", good, end=end_record(good, 3, rows=5))))
            after = write(d, "after.jsonl", good, end=end_record(good, 3), tail=json.dumps(good[0]) + "\n")
            self.assertIn("after the end record", capture(analyze, after))

    # PINKY_WIP R4: the C++ writers and this analysis agree on the record format.
    @unittest.skipUnless(SAMPLE.is_file(), "run build.py first")
    def test_probe_writer_format(self):
        out = capture(analyze, SAMPLE)
        self.assertIn("ABORTED: Replay refused on range 0: 3 frame(s), invalid-bone|wrist-moved, first at 53800 ms.", out)
        self.assertIn("range 0: frames=1 refused=3 (invalid-bone|wrist-moved) first refused at 53800 ms, "
                      "lapses=0, released=False", out)
        rows = [json.loads(line) for line in SAMPLE.read_text(encoding="utf8").splitlines()]
        d = rows[1]["driver0"]
        self.assertEqual((d["ms"], d["serial"], d["refused"], d["lapses"], d["why"], d["refusedMs"]),
                         (53900, 900, 3, 0, 5, 53800))
        self.assertIsNone(d["sent"]["22"])
        self.assertAlmostEqual(d["raw"]["22"][2], 1e-7)
        self.assertEqual(rows[1]["app0"]["22"], None)




class OfflineAdditions(unittest.TestCase):
    """PINKY_WIP 02A: REVIEW_OPUS_5_5_02 additions. Reporting only; thresholds and verdicts unchanged."""

    def test_split_leak(self):
        holds = [pose(a) for a in (0, 30, 0, 30, 15, -10, 15, 20)]
        rows = [dict(t=t, driver0={"raw": holds[t//4000]}) for t in range(0, 30000, 50)]
        output = capture(inspect_raw, rows, 0)
        self.assertIn("(splay 0.500, extension 0.000)", output)

    def test_aux_jumps(self):
        rows = capture_rows([pose()] * 7)
        flipped = pose()
        q = flipped["30"][3:]
        turn = [math.cos(math.radians(60)), 0, 0, math.sin(math.radians(60))]  # 120 deg about z
        w, x, y, z = turn
        a, b, c, d = q
        flipped["30"][3:] = [w*a-x*b-y*c-z*d, w*b+x*a+y*d-z*c, w*c-x*d+y*a+z*b, w*d+x*c-y*b+z*a]
        rows[100] = dict(rows[100], driver0=dict(rows[100]["driver0"], raw=flipped))
        output = capture(aux_jumps, rows, "driver0")
        self.assertIn("Aux 29: 0 step(s)", output)
        self.assertIn("Aux 30: 2 step(s) > 90 deg, max 120.0", output)  # into and out of the flip
        self.assertIn("not evaluated", capture(aux_jumps, capture_rows([pose()] * 7, serial=False), "driver0"))

    def boundary(self, app_a, app_b):
        rows = trial()
        for x in rows:
            app = pose(app_b if x["mode"] == 5 else app_a)
            x["app0"] = x["app1"] = app
        pairs, error = compare(rows, 3)
        self.assertIsNone(error)
        return pairs

    def test_order_boundaries(self):
        # REVIEW_OPUS_5_5_01A 2: sent 0/40 deg; read-back A/B as in the review table.
        p = self.boundary(9, 31)
        self.assertAlmostEqual(p[0]["order"], .55, places=6)
        self.assertIn("candidate only", verdict(p))
        self.assertEqual(review_notes(p), [])
        p = self.boundary(10, 30)
        self.assertAlmostEqual(p[0]["order"], .5, places=9)
        self.assertTrue(all(n.startswith("REVIEW pair") and "boundary" in n for n in review_notes(p)))
        self.assertEqual(len(review_notes(p)), 10)
        p = self.boundary(11, 29)
        self.assertAlmostEqual(p[0]["order"], .45, places=6)
        self.assertIn("RETEST: application poses do not follow", verdict(p))
        p = self.boundary(0, 20)
        self.assertAlmostEqual(p[0]["order"], .5, places=9)
        self.assertAlmostEqual(p[0]["sideB"], 0, places=6)
        notes = review_notes(p)
        self.assertEqual(len(notes), 10)
        self.assertTrue(all("not nearer its own sent side" in n for n in notes))

    def test_isolate_capture(self):
        rows = capture_rows([pose(0), pose(30), pose(0), pose(-10), pose(0), pose(-10), pose(0)])
        output = capture(isolate_check, rows, 0, "extend")
        self.assertIn("23: span=30.00 deg, extend moved 10.00 deg from neutral, positive leak p95 0.000", output)
        rows = capture_rows([pose(0), pose(30), pose(0), pose(6), pose(0), pose(6), pose(0)])
        output = capture(isolate_check, rows, 1, "splay")
        self.assertIn("positive leak p95 0.200 of span", output)


def hand(pinky=0., ring=0.):
    """PINKY_WIP 02A1: pose with ring 16-20 and pinky 21-25 each bent by the given angle (deg)."""
    p = pose()
    for first, angle in ((16, ring), (21, pinky)):
        h = math.radians(angle / 2)
        for i in range(first, first + 5):
            p[str(i)] = [.01, 0, 0, math.cos(h), 0, 0, math.sin(h)]
    return p


def pinky_take(a=None, b=None, edit=None, curl_a=.2, curl_b=.9):
    """Seven 4 s holds A,B,A,B,A,B,A every 50 ms in both ranges; edit(row, hold, age) may change or drop a row.

    PINKY_WIP 02C: the hand's Animation pinky curl is curl_a in the A holds and curl_b in the B holds."""
    a, b = a or hand(0), b or hand(40)
    rows = []
    for t in range(0, 30000, 50):
        k = min(t // 4000, 6)
        raw = b if k % 2 else a
        row = dict(t=t, stage=k-7, age=t-4000*k, mode=1,
                   animation={"curl": [.2, .3, .4, .5, curl_b if k % 2 else curl_a]},
                   device={"curl": None}, app0=raw, app1=raw)
        for r in (0, 1):
            row[f"driver{r}"] = dict(ms=t, serial=t//50 + 1, applied=0, saved=0, refused=0, lapses=0, why=0,
                                     refusedMs=None, raw=raw, sent=raw)
        if edit:
            edit(row, k, t - 4000*k)
        rows.append(row)
    return rows


def moved(p, mm):
    p = {k: list(v) for k, v in p.items()}
    p["1"][0] += mm / 1000
    return p


class PinkyPrecheck(unittest.TestCase):
    """PINKY_WIP 02A1: REVIEW_OPUS_5_5_02A 2. Each case changes one thing from a passing take."""

    def met(self, rows, r=0):
        output = capture(pinky_check, rows, r)
        return int(output.split(f"Range {r}: ")[-1][0]), output

    def test_normal(self):
        n, output = self.met(pinky_take())
        self.assertEqual(n, 3)
        self.assertIn("centre pinky 40.00 / ring A-B 0.0000 / A-C 0.0000 / B-C 0.0000 deg", output)
        self.assertIn("direction (Animation pinky curl) B-A 0.7000 / B-C 0.7000", output)
        self.assertIn("end A ms 3950 serial 80 row t 3950 (50 ms before stage end)", output)
        self.assertIn("end vs own centre A 0.0000 / B 0.0000 deg", output)
        self.assertIn("A+B 90/90, return 45/45", output)

    def test_end_pose_is_A(self):
        # Review case 1: the raw at age 3950 ms is A in every stage; centre still differs by 40 deg.
        def edit(row, k, age):
            if age == 3950:
                for r in (0, 1):
                    row[f"driver{r}"].update(raw=hand(0), sent=hand(0))
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 0)
        self.assertIn("centre pinky 40.00", output)
        self.assertIn("end pinky 0.00", output)
        self.assertIn("end pinky below 10 deg", output)

    def test_ring_follows(self):
        # Review case 2: B moves 16-25 by 40 deg; Summary curls stay constant.
        n, output = self.met(pinky_take(b=hand(40, ring=40)))
        self.assertEqual(n, 0)
        self.assertIn("ring moves with the pinky (centre A-B, B-C)", output)
        self.assertIn("ring moves with the pinky (end)", output)

    def test_end_missing(self):
        # Review case 3: no driver0 frame from age 3000 ms; the 1.5-3.0 s part of each hold still has 30 frames.
        def edit(row, k, age):
            if age >= 3000:
                del row["driver0"]
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 0)
        self.assertIn("(1050 ms before stage end)", output)
        self.assertIn("end not confirmed", output)
        self.assertEqual(self.met(pinky_take(edit=edit), 1)[0], 3)  # the other range is unaffected

    def test_return_moves(self):
        # Review case 4: only the seventh hold moves the wrist by 15 mm.
        def edit(row, k, age):
            if k == 6:
                for r in (0, 1):
                    d = row[f"driver{r}"]
                    d.update(raw=moved(d["raw"], 15), sent=moved(d["sent"], 15))
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 2)
        self.assertIn("return 0/45", output)
        self.assertIn("return does not match (wrist)", output)

    def test_return_stays_closed(self):
        def edit(row, k, age):
            if k == 6:
                for r in (0, 1):
                    row[f"driver{r}"].update(raw=hand(40), sent=hand(40))
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 2)
        self.assertIn("return does not match (pinky stays near B)", output)

    def test_sent_wrist_differs_from_raw(self):
        # The driver compares the saved raw wrist with the sent wrist; raw alone is not enough.
        # Hold 4 (index 3) is B of pair 2 only.
        def edit(row, k, age):
            if k == 3:
                d = row["driver0"]
                d["sent"] = moved(d["raw"], 1.5)
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 2)
        self.assertIn("A+B 45/90", output)
        self.assertIn("sent wrist leaves the saved wrists", output)
        self.assertEqual(self.met(pinky_take(edit=edit), 1)[0], 3)

    def test_r0_wrist_shift(self):
        # Range 0 grip moves the wrist 6.419 mm (second report): no pair can be replayed.
        def edit(row, k, age):
            if k % 2:
                for r in (0, 1):
                    d = row[f"driver{r}"]
                    d.update(raw=moved(d["raw"], 6.419), sent=moved(d["sent"], 6.419))
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 0)
        self.assertIn("end wrist A-B 6.419 mm", output)

    def test_boundaries(self):
        self.assertEqual(self.met(pinky_take(b=hand(10.01)))[0], 3)
        self.assertEqual(self.met(pinky_take(b=hand(9.99)))[0], 0)
        self.assertEqual(self.met(pinky_take(b=hand(40, ring=4.99)))[0], 3)
        self.assertEqual(self.met(pinky_take(b=hand(40, ring=5.01)))[0], 0)
        for shift, expect in ((1, 3), (0, 0)):  # last frame 149 ms before the end passes, 150 ms does not
            def edit(row, k, age, shift=shift):
                if age > 3850:
                    del row["driver0"]
                elif age == 3850:
                    row["driver0"]["ms"] += shift
            n, output = self.met(pinky_take(edit=edit))
            self.assertEqual(n, expect, output)
            self.assertIn(f"({150 - shift} ms before stage end)", output)
        for mm, expect in ((.999, 3), (1.001, 2)):  # only pair 1 holds the moved sent wrist
            def edit(row, k, age, mm=mm):
                if k == 1 and 1500 <= age < 3750:
                    row["driver0"]["sent"] = moved(row["driver0"]["raw"], mm)
            self.assertEqual(self.met(pinky_take(edit=edit))[0], expect)

    def test_other_fingers_and_short(self):
        def edit(row, k, age):
            if k % 2:
                row["animation"] = {"curl": [.2, .3, .4, .56, .6]}
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 0)
        self.assertIn("other fingers not stable", output)
        self.assertIn("not measurable", capture(pinky_check, pinky_take()[:200], 0))


    def test_isolate_actions_separately(self):
        # One of the two extension actions was not made: it must show as not moved, not as a clean action.
        rows = capture_rows([pose(0), pose(30), pose(0), pose(-10), pose(0), pose(0), pose(0)])
        output = capture(isolate_check, rows, 0, "extend")
        self.assertIn("action 1 (hold 4) moved 10.00 / leak 0.000, action 2 (hold 6) moved 0.00 / leak 0.000", output)
        self.assertIn("an action not made is not 'no leak'", output)


class ReturnAndEnds(unittest.TestCase):
    """PINKY_WIP 02B: REVIEW_OPUS_5_5_02A1 1. One change at a time from the passing take."""

    def met(self, rows, r=0):
        output = capture(pinky_check, rows, r)
        return int(output.split(f"Range {r}: ")[-1][0]), output

    def seventh(self, change):
        def edit(row, k, age):
            if k == 6:
                change(row)
        return pinky_take(edit=edit)

    def raw(self, pose_):
        def change(row):
            for r in (0, 1):
                row[f"driver{r}"].update(raw=pose_, sent=pose_)
        return change

    def pair3(self, output):
        return output.split("pair 3: ")[1].split("Range")[0]

    def test_return_bends_further(self):
        n, output = self.met(self.seventh(self.raw(hand(60))))
        self.assertEqual(n, 2)
        self.assertIn("return pinky vs B 20.00 / vs A 60.0000 deg", output)
        self.assertIn("pinky more than 5 deg from A", self.pair3(output))

    def test_return_half_way(self):
        n, output = self.met(self.seventh(self.raw(hand(25))))
        self.assertEqual(n, 2)
        self.assertIn("pinky more than 5 deg from A", self.pair3(output))

    def test_return_ring_moves(self):
        n, output = self.met(self.seventh(self.raw(hand(0, ring=40))))
        self.assertEqual(n, 2)
        self.assertIn("ring moves with the pinky (centre A-C, B-C)", self.pair3(output))

    def test_return_index_curl(self):
        def change(row):
            row["animation"] = {"curl": [.2, .9, .4, .5, .6]}
        n, output = self.met(self.seventh(change))
        self.assertEqual(n, 2)
        self.assertIn("other fingers not stable", self.pair3(output))

    def test_return_curls_missing(self):
        def change(row):
            row["animation"] = {"curl": None}
        n, output = self.met(self.seventh(change))
        self.assertEqual(n, 2)
        self.assertIn("not measurable: fewer than 30 Animation samples", self.pair3(output))
        self.assertNotIn("not measurable", output.split("pair 3: ")[0])

    def test_return_boundary(self):
        self.assertEqual(self.met(self.seventh(self.raw(hand(4.99))))[0], 3)
        self.assertEqual(self.met(self.seventh(self.raw(hand(5.01))))[0], 2)

    def test_swapped_ends(self):
        # From age 3900 ms every stage holds the opposite side: A=40, B=0. Centre and end both differ by 40.
        def edit(row, k, age):
            if age >= 3900:
                swapped = hand(0) if k % 2 else hand(40)
                for r in (0, 1):
                    row[f"driver{r}"].update(raw=swapped, sent=swapped)
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 0)
        self.assertIn("end pinky 40.00", output)
        self.assertIn("end vs own centre A 40.0000 / B 40.0000 deg", output)
        self.assertIn("end leaves its own hold", output)
        self.assertEqual(self.met(pinky_take())[0], 3)

    def test_end_centre_boundary(self):
        for angle, expect in ((4.99, 3), (5.01, 0)):
            def edit(row, k, age, angle=angle):
                if age == 3950 and k % 2 == 0:
                    for r in (0, 1):
                        row[f"driver{r}"].update(raw=hand(angle), sent=hand(angle))
            self.assertEqual(self.met(pinky_take(edit=edit))[0], expect)

    def test_same_ms_logged_in_next_stage(self):
        # As right 50359859 R0: serials 1139 and 1140 share driver ms 11984, the second row is t 12000.
        # The frame belongs to its own stage by driver ms, and the larger serial wins.
        def edit(row, k, age):
            if row["t"] == 4000:
                row["driver0"].update(ms=3950, raw=hand(1), sent=hand(1))
        n, output = self.met(pinky_take(edit=edit))
        self.assertIn("end A ms 3950 serial 81 row t 4000 (50 ms before stage end)", output)
        self.assertIn("end B ms 7950 serial 160 row t 7950", output)
        self.assertEqual(n, 3)

    def test_same_ms_row_order(self):
        # Two serials with the same ms in the same stage: the larger serial wins whatever the row order.
        def edit(row, k, age):
            if row["t"] == 3900:
                row["driver0"].update(ms=3950, serial=200, raw=hand(2), sent=hand(2))
        n, output = self.met(pinky_take(edit=edit))
        self.assertIn("end A ms 3950 serial 200 row t 3900", output)


class Direction(unittest.TestCase):
    """PINKY_WIP 02C: REVIEW_OPUS_5_5_02B 2.2 and 3. The bone checks are symmetric; direction is separate."""

    def met(self, rows, r=0):
        output = capture(pinky_check, rows, r)
        return int(output.split(f"Range {r}: ")[-1][0]), output

    def test_whole_take_reversed(self):
        # Review example: pinky_take(a=hand(40), b=hand(0)) passed 3/3. If the author really made B open and
        # A closed, the hand's Animation pinky curl is high in A and low in B.
        n, output = self.met(pinky_take(a=hand(40), b=hand(0), curl_a=.9, curl_b=.2))
        self.assertEqual(n, 0)
        self.assertIn("direction (Animation pinky curl) B-A -0.7000 / B-C -0.7000", output)
        self.assertIn("direction not confirmed", output)

    def test_bones_alone_cannot_tell(self):
        # The bone checks are symmetric: with the curl still pointing the expected way the reversed bones pass.
        # The direction check rests on the independent curl, which is why it is printed for review.
        self.assertEqual(self.met(pinky_take(a=hand(40), b=hand(0)))[0], 3)

    def test_direction_boundary(self):
        self.assertEqual(self.met(pinky_take(curl_a=.2, curl_b=.401))[0], 3)
        self.assertEqual(self.met(pinky_take(curl_a=.2, curl_b=.399))[0], 0)

    def test_return_hold_closed_by_curl(self):
        def edit(row, k, age):
            if k == 6:
                row["animation"] = {"curl": [.2, .3, .4, .5, .9]}
        n, output = self.met(pinky_take(edit=edit))
        self.assertEqual(n, 2)
        self.assertIn("direction not confirmed", output.split("pair 3: ")[1])

    def test_unrounded_ring_boundary(self):
        # Right 57511125 R1 pair 2 printed 5.00 although it was above 5 before rounding.
        n, output = self.met(pinky_take(b=hand(40, ring=5.003348)))
        self.assertEqual(n, 0)
        self.assertIn("ring A-B 5.0033", output)
        self.assertIn("ring moves with the pinky (centre A-B, B-C)", output)
        self.assertEqual(self.met(pinky_take(b=hand(40, ring=4.980364)))[0], 3)


class TrialR0(unittest.TestCase):
    """PINKY_WIP 02C: REVIEW_OPUS_5_5_02B 2.3 and 2.4. The right-hand Range 0 trial file."""

    def take(self):
        rows = release(trial(), ranges=(0,))
        for x in rows:
            x.pop("driver1", None)
            x["app1"] = pose()  # Range 1 is not replaced: the control stays still
        return rows

    def test_accepted_and_control(self):
        with tempfile.TemporaryDirectory() as d:
            rows = self.take()
            out = capture(analyze, write(d, "r0.jsonl", rows, mask=1, end=end_record(rows, 1), op="trialr0", hand="right"))
            self.assertIn("candidate only", out)
            self.assertIn("Summary curls are per hand", out)
            self.assertIn("pair 1: app1 control (Range 1, not replaced) A-B 22-24 max 0.0000 deg", out)
            self.assertEqual(out.count("app1 control (Range 1"), 10)

    def test_control_shows_range1_change(self):
        with tempfile.TemporaryDirectory() as d:
            rows = self.take()
            for x in rows:
                if x["stage"] >= 0 and x["mode"] == 5:
                    x["app1"] = pose(40)
            out = capture(analyze, write(d, "r0b.jsonl", rows, mask=1, end=end_record(rows, 1), op="trialr0", hand="right"))
            self.assertIn("app1 control (Range 1, not replaced) A-B 22-24 max 40.0000 deg", out)

    def test_wrong_hand_or_range(self):
        with tempfile.TemporaryDirectory() as d:
            rows = self.take()
            for name, hand, mask in (("left.jsonl", "left", 1), ("both.jsonl", "right", 3), ("r1.jsonl", "right", 2)):
                out = capture(analyze, write(d, name, rows, mask=mask, end=end_record(rows, mask), op="trialr0", hand=hand))
                self.assertIn("INVALID: trialr0 must be the right hand with Range 0 only", out)
                self.assertNotIn("candidate", out)

    def test_refused_and_unreleased_void(self):
        with tempfile.TemporaryDirectory() as d:
            rows = self.take()
            ranges = end_record(rows, 1)["ranges"]
            ranges["0"]["released"] = False
            out = capture(analyze, write(d, "unrel.jsonl", rows, mask=1, end=end_record(rows, 1, ranges=ranges),
                                         op="trialr0", hand="right"))
            self.assertIn("range 0 has no release confirmation", out)
            refused = trial()
            for x in refused:
                x.pop("driver1", None)
            for x in refused[-5:]:
                x["driver0"] = dict(x["driver0"], applied=0, refused=2, why=4, refusedMs=53800)
            reason = "Replay refused on range 0: 2 frame(s), wrist-moved, first at 53800 ms."
            ranges = end_record(refused, 1)["ranges"]
            ranges["0"].update(refused=2, why=4, firstRefusedMs=53800, released=False)
            out = capture(analyze, write(d, "ref.jsonl", refused, mask=1, op="trialr0", hand="right",
                                         end=end_record(refused, 1, end="aborted", reason=reason, ranges=ranges)))
            self.assertIn("ABORTED: " + reason, out)
            self.assertNotIn("candidate", out)

    def test_truncated_before_57_s(self):
        with tempfile.TemporaryDirectory() as d:
            rows = [x for x in self.take() if x["t"] < 56000]
            out = capture(analyze, write(d, "short.jsonl", rows, mask=1, end=end_record(rows, 1), op="trialr0", hand="right"))
            self.assertIn("truncated", out)


class SyntheticSplayExtension(unittest.TestCase):
    """PINKY_WIP 02C: REVIEW_OPUS_5_5_02B 3. Splay/extension stay unevaluated on hardware; this only checks that
    known angles are not misconverted and that the sign is read correctly. Curl is about z, splay about y."""

    @staticmethod
    def bent(curl=0., splay=0., flip=False):
        p = pose()
        c, s = math.radians(curl / 2), math.radians(splay / 2)
        q = (math.cos(s)*math.cos(c), -math.sin(s)*math.sin(c), math.sin(s)*math.cos(c), math.cos(s)*math.sin(c))
        if flip:
            q = tuple(-v for v in q)  # the same rotation with the opposite quaternion sign
        for start in (16, 21):
            for i in range(start, start + 5):
                p[str(i)] = [.01, 0, 0, *q]
        return p

    def run_kind(self, target, kind="splay", second=None):
        b = self.bent
        rows = capture_rows([b(), b(curl=30), b(), target, b(), second or target, b()])
        return capture(isolate_check, rows, 0, kind)

    def test_pure_splay_known_angle(self):
        output = self.run_kind(self.bent(splay=12))
        self.assertIn("23: span=30.00 deg, splay moved 12.00 deg from neutral, positive leak p95 0.000", output)

    def test_extension_sign(self):
        # Extension is negative curl: it moves the joint but never counts as positive (flexion) leak.
        output = self.run_kind(self.bent(curl=-8), "extend")
        self.assertIn("23: span=30.00 deg, extend moved 8.00 deg from neutral, positive leak p95 0.000", output)
        # The same angle with the wrong sign is flexion and is read as leak 8/30.
        output = self.run_kind(self.bent(curl=8), "extend")
        self.assertIn("extend moved 8.00 deg from neutral, positive leak p95 0.267 of span", output)

    def test_splay_with_flexion_component(self):
        # 12 deg splay with 3 deg flexion: the leak is the flexion component only (3/30), not the whole 12 deg.
        output = self.run_kind(self.bent(curl=3, splay=12))
        self.assertIn("positive leak p95 0.100 of span", output)

    def test_quaternion_sign_does_not_matter(self):
        same = self.run_kind(self.bent(curl=3, splay=12))
        self.assertEqual(self.run_kind(self.bent(curl=3, splay=12, flip=True)), same)


if __name__ == "__main__":
    unittest.main()
