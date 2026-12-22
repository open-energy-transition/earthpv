#!/usr/bin/env python
"""Carry a re-priced atlas's figures onto its published page, leaving everything else as is.

A pricing change (a review verdict, a measured ratio) changes a country's figures, but the
published page also carries template work and patches made after it was built
(`retemplate_atlas.py`, the `patch_atlas_*.py` scripts), which a rebuild from the working tree
would undo. So the country is built twice from the same tree and flags: CONTROL with the
pricing as published, NEW with the change. This then:

1. checks that the published page's `pv` data block equals CONTROL's (only
   `totals.generated_at` may differ): the control reproduces what was published, so the
   difference CONTROL -> NEW is exactly the change;
2. replaces the published `pv` block with NEW's, byte for byte;
3. replaces each line of builder prose that differs between CONTROL and NEW (a figure written
   into the HTML, such as the quality checklist or the uncertainty paragraph) where the
   published page holds CONTROL's line exactly once. A passage the published page no longer
   has at all (no line with its wording once the digits are set aside) is skipped and
   reported; one it has in other words is an error, since it cannot be patched safely;
4. refuses any change to the other data blocks (`pv-layers`, `pv-smallroof`), which come
   from configuration, not from pricing.

`--accept-drift totals.KEY` (repeatable) lets the published page differ from CONTROL in that
one totals key, or with a bare KEY in that top-level data key, for a builder fix made after the
page was built that the rebuild cannot help carrying (2026-12-17: 77b1c05's size-chart totals
on the United Kingdom's and Australia's pages, which now sum to Best, and Australia's size bins,
whose ground MWp summed to 370 MWp more than Best's ground share). Each such difference is printed, and NEW's value goes onto the
page with the rest of NEW's block; name the fix in the commit.

The `_capacity_by_cell.parquet` beside a page is replaced with NEW's when the published one
equals CONTROL's in every column.

    python scripts/patch_atlas_figures.py --published docs/assets/interactive/X.html \\
        --control staging/control/X.html --new staging/new/X.html
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

BLOCK = re.compile(r'(<script id="([a-z-]+)" type="application/json">)(.*?)(</script>)', re.S)


def _blocks(s: str) -> dict[str, tuple[str, int, int]]:
    return {m.group(2): (m.group(3), m.start(3), m.end(3)) for m in BLOCK.finditer(s)}


def _outside(s: str) -> list[str]:
    return BLOCK.sub(lambda m: m.group(1) + m.group(4), s).splitlines()


def _skeleton(line: str) -> str:
    return re.sub(r"[0-9][0-9,.]*", "#", line.strip())


def patch_page(published: str, control: str, new: str,
               accept: tuple[str, ...] = ()) -> tuple[str, list[str]]:
    notes = []
    P, C, N = _blocks(published), _blocks(control), _blocks(new)
    for k in ("pv-layers", "pv-smallroof"):
        if k in C and k in N and json.loads(C[k][0]) != json.loads(N[k][0]):
            raise SystemExit(f"the {k} block changed between control and new: not a pricing change")
    pd_, cd = json.loads(P["pv"][0]), json.loads(C["pv"][0])
    for d in (pd_, cd):
        d.get("totals", {}).pop("generated_at", None)
    for key in accept:
        if key.startswith("totals."):
            k = key.removeprefix("totals.")
            a, b = pd_.get("totals", {}).pop(k, None), cd.get("totals", {}).pop(k, None)
        else:
            a, b = pd_.pop(key, None), cd.pop(key, None)
        if a != b:
            notes.append(f"accepted drift {key}: published {json.dumps(a)[:100]} -> "
                         f"control {json.dumps(b)[:100]}")
    if pd_ != cd:
        bad = [k for k in set(pd_) | set(cd) if pd_.get(k) != cd.get(k)]
        raise SystemExit(f"the published data block differs from the control in {sorted(bad)}: "
                         "the control does not reproduce the published page")
    out = published[:P["pv"][1]] + N["pv"][0] + published[P["pv"][2]:]

    c_lines, n_lines = _outside(control), _outside(new)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, c_lines, n_lines,
                                                       autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if i2 - i1 != j2 - j1:
            raise SystemExit(f"control and new differ in line count at {i1}: patch by hand")
        for old, rep in zip(c_lines[i1:i2], n_lines[j1:j2]):
            o, r = old.strip(), rep.strip()
            n_hit = out.count(o)
            if n_hit == 1:
                out = out.replace(o, r)
                notes.append(f"replaced: {o[:110]}")
            elif n_hit == 0 and not any(_skeleton(x) == _skeleton(o)
                                        for x in published.splitlines()):
                notes.append(f"not on the published page, skipped: {o[:110]}")
            else:
                raise SystemExit(f"the published page holds this passage {n_hit} times or in "
                                 f"other words, patch by hand: {o[:200]}")
    if json.loads(_blocks(out)["pv"][0]) != json.loads(N["pv"][0]):
        raise SystemExit("internal: the patched data block is not the new one")
    return out, notes


def patch_cells(published: Path, control: Path, new: Path, out: Path) -> str:
    import pandas as pd

    if not published.exists():
        return f"no {published.name}: nothing to replace"
    p, c = pd.read_parquet(published), pd.read_parquet(control)
    if list(p.columns) != list(c.columns) or not p.reset_index(drop=True).equals(
            c.reset_index(drop=True)):
        raise SystemExit(f"{published} differs from the control's: replace it by hand")
    shutil.copyfile(new, out)
    return f"replaced {out.name} with the new build's"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--published", type=Path, required=True)
    ap.add_argument("--control", type=Path, required=True)
    ap.add_argument("--new", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=None, help="default: overwrite --published")
    ap.add_argument("--accept-drift", action="append", default=[], metavar="[totals.]KEY",
                    help="a totals (or top-level data) key the published page may differ from "
                         "the control in "
                         "(a builder fix since it was built); repeatable")
    a = ap.parse_args()
    out_path = a.out or a.published
    text, notes = patch_page(a.published.read_text(), a.control.read_text(), a.new.read_text(),
                             tuple(a.accept_drift))
    out_path.write_text(text)
    for n in notes:
        print(" ", n)
    stem = "_capacity_by_cell.parquet"
    cells = [p.with_name(p.name.replace(".html", stem)) for p in (a.published, a.control, a.new)]
    print(" ", patch_cells(*cells, out_path.with_name(out_path.name.replace(".html", stem))))
    t = json.loads(_blocks(text)["pv"][0])["totals"]
    print(f"{out_path}: Best {t['mwp_best']:,} MWp, Verified {t['mwp_verified']:,} MWp "
          f"(generated {t.get('generated_at')}, patched {date.today().isoformat()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
