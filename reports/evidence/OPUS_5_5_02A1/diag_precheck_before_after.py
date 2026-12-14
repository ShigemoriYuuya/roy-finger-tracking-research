# PINKY_WIP 02A1: review cases against the 02A analyzer (old) and the fixed one (new). Synthetic data only.
import importlib.util, sys, io, contextlib
from pathlib import Path
lab, old_dir = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(lab))
import test_analysis as T
def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
old, new = module(old_dir / "analyze.py", "old_analyze"), module(lab / "analyze.py", "new_analyze")
def run(m, rows, r=0):
    out = io.StringIO()
    with contextlib.redirect_stdout(out): m.pinky_check(rows, r)
    return out.getvalue().split(f"Range {r}: ")[-1].split(" pairs")[0], [l.strip()[10:] for l in out.getvalue().splitlines() if l.strip().startswith("excluded:")]
def e1(row, k, age):
    if age == 3950:
        for r in (0, 1): row[f"driver{r}"].update(raw=T.hand(0), sent=T.hand(0))
def e3(row, k, age):
    if age >= 3000: del row["driver0"]
def e4(row, k, age):
    if k == 6:
        for r in (0, 1):
            d = row[f"driver{r}"]; d.update(raw=T.moved(d["raw"], 15), sent=T.moved(d["sent"], 15))
def e5(row, k, age):
    if k == 3: row["driver0"]["sent"] = T.moved(row["driver0"]["raw"], 1.5)
cases = [("normal pass", T.pinky_take()),
         ("1 end raw (age 3950) is A in every stage", T.pinky_take(edit=e1)),
         ("2 B moves 16-25 by 40 deg", T.pinky_take(b=T.hand(40, ring=40))),
         ("3 no driver0 from age 3000 ms", T.pinky_take(edit=e3)),
         ("4 seventh hold wrist +15 mm", T.pinky_take(edit=e4)),
         ("5 sent wrist +1.5 mm from raw in hold 4", T.pinky_take(edit=e5))]
print("case | 02A (5d57c5a) | 02A1 | 02A1 reasons (unique)")
for name, rows in cases:
    o, _ = run(old, rows); n, why = run(new, rows)
    print(f"{name} | {o} | {n} | {'; '.join(sorted(set(why))) or '-'}")
