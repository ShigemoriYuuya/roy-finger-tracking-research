"""PINKY_WIP 02L (REVIEW_OPUS_5_5_02K1 3.4): the stand-alone version's installation policy, checked on MOCK
registration lists only. Nothing here runs vrpathreg, SteamVR or any other command, and nothing reads or writes
the real registration: every function takes and returns plain data.

Policy (AGENTS.md section 4; the 02K section 5.4 idea of installing side by side and detecting after start is NOT
adopted):
  * before anything starts, the list must hold exactly one entry named roy_finger_smoother; none, two or more,
    the same path twice, or an entry of that name at an unknown path stops everything (no double registration,
    no double hooks);
  * an author test swaps one driver for the other (removedriver the product, adddriver the lab build) and
    restores it afterwards; nothing else in the list is touched;
  * a failure midway undoes the steps already done, in reverse, and the result is checked against the list from
    before the swap (the entries outside this registration must be exactly as they were).
"""
NAME = "roy_finger_smoother"


def norm(path):
    return str(path).replace("/", "\\").rstrip("\\").lower()


def parse_show(text):
    """Entries [(name, path)] of a mock 'vrpathreg show' text: the lines 'name : path' under 'External Drivers'.
    Anything else in that section is refused (an unknown line must not be guessed)."""
    out, inside = [], False
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.strip().lower().startswith("external drivers"):
            inside = True
            continue
        if not line.startswith((" ", "\t")):
            inside = False
            continue
        if inside:
            if " : " not in line:
                raise ValueError(f"unknown line in External Drivers: {line.strip()!r}")
            name, path = line.strip().split(" : ", 1)
            out.append((name.strip(), path.strip()))
    return out


def check_before_start(entries, name=NAME, known=()):
    """(ok, problems) before SteamVR may start: exactly one entry of `name`, at a known path, no path twice."""
    problems = []
    mine = [e for e in entries if e[0] == name]
    paths = [norm(p) for _, p in entries]
    dup = sorted({p for p in paths if paths.count(p) > 1})
    if not mine:
        problems.append(f"{name} が登録されていない")
    if len(mine) > 1:
        problems.append(f"{name} が {len(mine)} 件（二重登録。起動しない）")
    if dup:
        problems.append("同じパスが二重に登録されている: " + ", ".join(dup))
    if known and any(norm(p) not in {norm(k) for k in known} for _, p in mine):
        problems.append(f"{name} が不明なパスに登録されている")
    return not problems, problems


def plan_swap(entries, product, lab, name=NAME):
    """Steps that swap the single product entry for the lab build, or (None, problems)."""
    ok, problems = check_before_start(entries, name, known=(product, lab))
    if not ok:
        return None, problems
    cur = [p for n, p in entries if n == name][0]
    if norm(cur) == norm(lab):
        return None, ["すでに試験版が登録されている（戻す手順を使う）"]
    return [("removedriver", product), ("adddriver", lab)], []


def plan_restore(entries, product, lab, name=NAME):
    ok, problems = check_before_start(entries, name, known=(product, lab))
    if not ok:
        return None, problems
    cur = [p for n, p in entries if n == name][0]
    if norm(cur) == norm(product):
        return None, ["すでに本体が登録されている（戻す必要なし）"]
    return [("removedriver", lab), ("adddriver", product)], []


def apply(entries, step, name=NAME):
    """One mock step on a copy of the list (vrpathreg adds at the end, removes by path)."""
    op, path = step
    if op == "removedriver":
        if not any(norm(p) == norm(path) for _, p in entries):
            raise RuntimeError(f"removedriver: not registered {path}")
        return [e for e in entries if norm(e[1]) != norm(path)]
    if op == "adddriver":
        if any(norm(p) == norm(path) for _, p in entries):
            raise RuntimeError(f"adddriver: already registered {path}")
        return entries + [(name, path)]
    raise ValueError(f"unknown step {op}")


def undo(step):
    op, path = step
    return ("adddriver" if op == "removedriver" else "removedriver", path)


def run(entries, steps, fail_at=None, name=NAME):
    """Execute mock steps; if step `fail_at` fails, undo the steps done so far in reverse.
    Returns (final list, log, completed)."""
    cur, done, log = list(entries), [], []
    for i, st in enumerate(steps):
        try:
            if i == fail_at:
                raise RuntimeError(f"{st[0]} failed (mock)")
            cur = apply(cur, st, name)
            done.append(st)
            log.append(f"ok {st[0]} {st[1]}")
        except RuntimeError as e:
            log.append(f"FAILED {e}; undo {len(done)} step(s)")
            for d in reversed(done):
                cur = apply(cur, undo(d), name)
                log.append(f"undo {undo(d)[0]} {d[1]}")
            return cur, log, False
    return cur, log, True


def others_kept(before, after, name=NAME):
    """The entries outside this registration, in the same order, unchanged."""
    return [e for e in before if e[0] != name] == [e for e in after if e[0] != name]


def verify_restored(before, after, name=NAME):
    """(ok, problems): the list after a restore (or a rolled back swap) equals the list from before the swap
    (same entries; the order may only differ if the product entry was not last, which is reported)."""
    problems = []
    if sorted(map(tuple, before)) != sorted(map(tuple, after)):
        problems.append("登録の内容が交換前と違う")
    if not others_kept(before, after, name):
        problems.append("ほかのドライバーの登録が変わった")
    ok, p = check_before_start(after, name)
    problems += p
    if not problems and list(before) != list(after):
        problems.append("順序だけが交換前と違う（内容は同じ）")
        return True, problems
    return not problems, problems
