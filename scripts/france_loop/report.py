"""Write data/france_loop/REPORT.md from state.json (safe to run at any time, mid-loop too)."""

from __future__ import annotations

import json
from datetime import datetime

import pandas as pd

from common import LOOP, PROBS, load_state

# France OSM installations >= 1,000 m2 (pose survey 2025-26): 919 of 6,337 pass the strict rule
STRICT_RATE_REAL_PV = 919 / 6337


def main() -> None:
    st = load_state()
    L = [f"# France loop report ({datetime.now():%F %H:%M})", ""]
    v28 = json.loads((PROBS / "v28" / "eval_sel.json").read_text())
    L += ["Selection half of France's holdout (Centre-Val de Loire west of the cut; the test half "
          "east of it stays sealed until `final.py`). Recall = installations >= 400 m2 found at "
          "the pixel precision v28 reaches at 0.3 (%.4f)." % v28["standard"]["precision"], ""]
    L += ["## Runs", "", "| run | recall all | rooftop 400-5k | ground | thr | roof-ignore recall "
          "| train min |", "|---|---|---|---|---|---|---|"]
    e = v28["standard"]
    L.append(f"| v28 (no training) | {e['recall']['all']:.4f} | {e['recall']['rooftop_400_5000']:.4f}"
             f" | {e['recall']['ground_ge400']:.4f} | {e['thr']} | "
             f"{v28['roof_ignore']['recall']['all']:.4f} | |")
    for n, r in st.get("runs", {}).items():
        if r.get("status") != "scored":
            L.append(f"| {n} | {r.get('status')} | | | | | |")
            continue
        e, f = r["eval"]["standard"], r["eval"]["roof_ignore"]
        L.append(f"| {n} | {e['recall']['all']:.4f} | {e['recall']['rooftop_400_5000']:.4f} | "
                 f"{e['recall']['ground_ge400']:.4f} | {e['thr']} | {f['recall']['all']:.4f} | "
                 f"{r.get('train_min', '')} |")
    L += ["", f"Seed noise (control s1 vs s2, recall all): {st.get('noise')}", ""]
    L += ["## Arms (seed-paired, arm minus current best)", "",
          "| arm | decision | recall all per seed | mean | rooftop mean | ground mean | "
          "roof-ignore mean | McNemar (pooled) |", "|---|---|---|---|---|---|---|---|"]
    for a in st.get("arms", []):
        if "skipped" in a or a.get("failed"):
            L.append(f"| {a['arm']} | {a.get('skipped', 'failed')} | | | | | | |")
            continue
        s, f = a["standard"], a["roof_ignore"]
        dec = f"ACCEPTED ({a['via']})" if a["accept"] else "rejected"
        L.append(f"| {a['arm']} | {dec} | {s['all']['per_seed']} | {s['all']['mean']:+.4f} | "
                 f"{s['rooftop_400_5000']['mean']:+.4f} | {s['ground_ge400']['mean']:+.4f} | "
                 f"{f['all']['mean']:+.4f} | {a['mcnemar']} |")
    L += ["", f"Best spec: `{json.dumps(st.get('best_spec'))}`", "",
          f"Best runs: {st.get('best_runs')}", ""]
    g = st.get("glint", {})
    if g:
        L += ["## Glint (stopped 2026-11-26, owner: no glint arm)", "", f"Targets read: {g.get('read')}, strict-confirmed: "
              f"{g.get('confirmed')}. Real France PV >= 1,000 m2 passes the strict rule at "
              f"{STRICT_RATE_REAL_PV:.3f}, so strict rate / {STRICT_RATE_REAL_PV:.3f} is a rough "
              "share of real PV in a group (sensitivity differs with size and pose).", "",
              "| kind | read | validated (>= 2) | strict | rough PV share |", "|---|---|---|---|---|"]
        for k, v in g.items():
            if isinstance(v, dict) and v.get("read"):
                share = v["strict"] / v["read"] / STRICT_RATE_REAL_PV
                L.append(f"| {k} | {v['read']} | {v['validated']} | {v['strict']} | "
                         f"{min(share, 1):.2f} |")
        L.append("")
    fin = st.get("final")
    if fin:
        L += ["## Final (candidate fixed before the test half was read)", "",
              f"Candidate: `{fin['candidate']}`", ""]
        for which in ("sel", "test"):
            p = LOOP / f"final_{which}.csv"
            if p.exists():
                t = pd.read_csv(p).fillna("")
                L += [f"### {which}", "", "| " + " | ".join(t.columns) + " |",
                      "|" + "---|" * len(t.columns)]
                L += ["| " + " | ".join(str(v) for v in r) + " |" for r in t.itertuples(index=False)]
                L.append("")
        wc = fin.get("whole_cells", {})
        L += ["### Whole cells (test region)", "", f"`{json.dumps(wc)}`", ""]
        log = LOOP / "cells" / "curve.log"
        if log.exists():
            L += ["```", log.read_text()[-6000:], "```", ""]
    (LOOP / "REPORT.md").write_text("\n".join(L))
    print(LOOP / "REPORT.md")


if __name__ == "__main__":
    main()
