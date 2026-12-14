# PINKY_WIP: old (tested 5b94d74) vs new analyze.py on every first-session run; only added items may differ.
import re, subprocess, sys
from pathlib import Path
old, new = sys.argv[1], sys.argv[2]
for f in sorted(Path("runs").glob("*.jsonl")):
    run = lambda s: subprocess.run([sys.executable, s, str(f)], capture_output=True, text=True).stdout.splitlines()
    a, b = run(old), run(new)
    added = [l for l in b if l.startswith("REVIEW pair") or "Aux steps over" in l]
    b = [re.sub(r" sideA=[-\d.]+ sideB=[-\d.]+$", "", re.sub(r" \(splay [\d.]+, extension [\d.]+\)", "", l))
         for l in b if l not in added]
    print(f"{f.name}: {'identical' if a == b else 'DIFFERENT'} once the added items are removed "
          f"({len(a)} old lines; added lines: {len(added)})")
