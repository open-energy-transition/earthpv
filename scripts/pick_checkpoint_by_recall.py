"""Pick a training run's checkpoint by installation recall at matched precision, not val/mIoU.

val/mIoU is dominated by large ground plants, and epoch-to-epoch noise in rooftop recall is as
large as a backbone change: v14's monitor picked epoch 41, while epoch 49 (its last) finds 0.598
of rooftop arrays of 400-5,000 m2 against 0.573 at the same pixel precision (2026-11-06,
results/fair_score/). Picking the epoch with the most recall at a FIXED threshold would favour
whichever epoch fires most (epoch 49 at 0.3: +7% false alarms on empty land, +16% near towns),
so every candidate is compared at the precision of the checkpoint the old rule ships.

    reference   `pick_best_checkpoint.py`'s argmax-val/mIoU checkpoint, at threshold 0.3: what
                ships without this script, so the pick never trades away its precision.
    candidates  the run's per-epoch snapshots (`snapshots: {keep_last: N}` in the training
                config, written by train.py) plus its top-k files; with --average-best-last
                the weight average of the reference and the final epoch, and with
                --average-last K that of the last K snapshots (scripts/average_checkpoints.py).
                On v14 the average of epochs 41 and 49 beat either epoch at matched precision
                (rooftop 400-5,000 m2 0.602 against 0.573, ground 0.911 against 0.908, fewer
                false alarms; 2026-11-06), at one forward pass.
    scoring     `earthpv.evaluate.evaluate` on the country's val chips (the ship rule's own
                labels and forward pass) at a threshold grid, with per-chip statistics.
    halves      the val chips split by the 0.1-degree cell of their centre into SELECT and
                CONFIRM halves (a stable hash), so choosing among noisy epochs is checked on
                chips the choice did not see. A jittered installation can sit in chips of both
                halves; that leak is small and the same for every candidate.

Decision:
  1. On SELECT, each candidate's threshold is the lowest grid value whose pooled pixel precision
     reaches the reference's at 0.3. A candidate that cannot reach it is out.
  2. Guard: its false alarms (`evaluate._false_alarm_objects`: >= 400 m2 objects touching no
     mapped or ignored PV) on chips with no mapped PV (near_negative, background,
     hard_negative) may exceed the reference's by at most FA_RATIO_TOL plus FA_ABS_TOL objects.
  3. The candidate with the highest recall over installations >= 400 m2 is picked.
  4. It ships only if, on CONFIRM at the same threshold, its recall is at least the reference's,
     its precision at most PRECISION_TOL below it, and its false alarms pass the same guard.
     Otherwise, or if either half holds fewer than MIN_INSTALLATIONS, the reference ships at 0.3.
  5. Threshold (2026-12-10): a chosen candidate whose matched threshold is above the
     reference's 0.3 ships at 0.3 whenever its false alarms at 0.3 pass the guard against the
     reference at 0.3 on BOTH halves; otherwise at the matched threshold. Matching pixel
     precision on chips matches outline width, not false objects: v14's epoch average matched
     at 0.97, where over 1,000 whole South African cells it found 0.640 of rooftop arrays of
     400-5,000 m2 against 0.729 at 0.3, and at 0.3 still drew fewer unmapped objects than v14
     (12.5 against 17.9 per 1,000 km2). `--ship-matched-threshold` restores the old rule.
     Whole cells are checked after the ship rule by scripts/wholecell_guard.py.

Writes results/<aoi>_checkpoint_pick.json and prints the chosen checkpoint and its threshold
as the LAST TWO lines of stdout (`tail -2` in a shell). Evaluations are cached per checkpoint
under data/checkpoint_pick/<aoi>/, so a rerun scores only new candidates.

    python scripts/pick_checkpoint_by_recall.py --aoi spain --run-dir data/models/v26_combined_spain
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

log = logging.getLogger("pick_checkpoint_by_recall")

REFERENCE_THRESHOLD = 0.3
# Probabilities saturate (Tversky), so matching precision often needs a threshold near 1; the
# top stays below 0.99 because the published probability rasters are uint8 (x 255).
GRID = (0.004, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95,
        0.97, 0.98)  # 0.004 ~ 1/255, the lowest a uint8 raster resolves
MIN_AREA_M2 = 400.0
MIN_INSTALLATIONS = 50  # per half, >= MIN_AREA_M2
FA_RATIO_TOL = 0.10
FA_ABS_TOL = 2
PRECISION_TOL = 0.01
NO_PV_KINDS = ("near_negative", "background", "hard_negative")
CELL_DEG = 0.1


def _key(path: Path) -> str:
    p = path.resolve()
    st = p.stat()
    return hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:12]


def _half(lon: float, lat: float) -> str:
    cell = f"{math.floor(lon / CELL_DEG)},{math.floor(lat / CELL_DEG)}"
    return "select" if int(hashlib.md5(cell.encode()).hexdigest(), 16) % 2 == 0 else "confirm"


def reference_checkpoint(run_dir: Path) -> Path:
    out = subprocess.run([sys.executable, str(REPO / "scripts" / "pick_best_checkpoint.py"),
                          str(run_dir)], capture_output=True, text=True, check=True)
    return Path(out.stdout.splitlines()[0].strip())


def _epoch_of(path: Path) -> int | None:
    for part in path.stem.split("-"):
        if part.startswith("epoch="):
            return int(part.split("=")[1])
    return None


def _epoch_of_ckpt(path: Path) -> int | None:
    """The epoch a checkpoint file records (last.ckpt's name does not say)."""
    import torch

    e = _epoch_of(path)
    return e if e is not None else int(torch.load(path, map_location="cpu",
                                                  weights_only=False)["epoch"])


def _averaged(members: list[Path], out: Path) -> Path:
    """Weight average of checkpoints of one run (scripts/average_checkpoints.py), cached."""
    if out.exists():
        return out
    import torch

    from average_checkpoints import average_state_dicts
    from earthpv.infer import _allow_custom_losses

    _allow_custom_losses()
    cks = [torch.load(p, map_location="cpu", weights_only=False) for p in members]
    avg = {k: cks[-1][k] for k in ("epoch", "global_step", "pytorch-lightning_version",
                                   "hparams_name", "hyper_parameters") if k in cks[-1]}
    avg["state_dict"] = average_state_dicts([c["state_dict"] for c in cks], [1.0] * len(cks))
    avg["averaged_from"] = [str(p) for p in members]
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save(avg, out)
    log.info("averaged %s -> %s", [p.name for p in members], out)
    return out


def candidates(run_dir: Path, reference: Path) -> dict[str, Path]:
    """name -> checkpoint; one per epoch (a top-k file wins over that epoch's snapshot)."""
    out = {"reference": reference}
    seen = {_epoch_of(reference)}
    for p in sorted(run_dir.glob("*-epoch=*.ckpt")):
        e = _epoch_of(p)
        if p.resolve() != reference.resolve() and e not in seen:
            out[f"epoch{e:02d}"] = p
            seen.add(e)
    for p in sorted((run_dir / "snapshots").glob("epoch=*.ckpt"), key=_epoch_of):
        e = _epoch_of(p)
        if e not in seen:
            out[f"epoch{e:02d}"] = p
            seen.add(e)
    return out


def score(aoi: str, ckpt: Path, cache: Path,
          cached_only: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(installations x threshold hits, chips x threshold counts) for one checkpoint, cached."""
    from earthpv.evaluate import evaluate
    from earthpv.labels import installation_grouping, row_cluster_m

    d = cache / _key(ckpt)
    # An AOI that groups rows into installations (`osm_row_cluster_m`) must not reuse scores
    # counted feature by feature; a cache without the column predates grouping ("feature").
    want = installation_grouping(row_cluster_m(aoi))
    if (d / "chips.parquet").exists():
        inst = pd.read_parquet(d / "installations.parquet")
        have = str(inst["grouping"].iloc[0]) if "grouping" in inst.columns and len(inst) else "feature"
        if all(f"hit_{float(t)}" in inst.columns for t in GRID) and have == want:  # else rescore
            return inst, pd.read_parquet(d / "chips.parquet")
    if cached_only:
        raise SystemExit(f"--cached-only: no usable cached evaluation of {ckpt} in {d}")
    t0 = time.time()
    rep = evaluate(aoi=aoi, checkpoint=ckpt, chips_dir=REPO / "data" / "chips",
                   threshold=REFERENCE_THRESHOLD, extra_thresholds=GRID, chip_stats=True)
    inst = pd.DataFrame(rep.attrs["installations"]).drop(columns="detected")
    for t, v in rep.attrs["by_threshold"].items():
        inst[f"hit_{t}"] = v["hits"]
    inst["grouping"] = rep.attrs.get("installation_grouping", "feature")
    chips = pd.DataFrame(rep.attrs["chips"])
    d.mkdir(parents=True, exist_ok=True)
    inst.to_parquet(d / "installations.parquet")
    chips.to_parquet(d / "chips.parquet")
    (d / "checkpoint.txt").write_text(str(ckpt.resolve()))
    log.info("scored %s (%.0f s)", ckpt, time.time() - t0)
    return inst, chips


def operating_point(inst: pd.DataFrame, chips: pd.DataFrame, half: str, t: float) -> dict:
    c = chips[(chips.half == half) & np.isclose(chips.thr, t)]
    tp, fp = int(c.tp.sum()), int(c.fp.sum())
    i = inst[(inst.half == half) & (inst.area_m2 >= MIN_AREA_M2)]
    hit = i[f"hit_{t}"].astype(bool)
    roof = (i.placement == "rooftop") & (i.area_m2 < 5000)
    ground = i.placement == "ground"
    return dict(
        thr=float(t), precision=tp / max(tp + fp, 1),
        n_installations=int(len(i)), recall=float(hit.mean()) if len(i) else float("nan"),
        recall_rooftop_400_5000=float(hit[roof].mean()) if roof.any() else None,
        recall_ground_ge400=float(hit[ground].mean()) if ground.any() else None,
        false_alarms_no_pv_chips=int(c[c.kind.isin(NO_PV_KINDS)].false_alarms.sum()),
        n_no_pv_chips=int(c.kind.isin(NO_PV_KINDS).sum()))


def _fa_ok(cand: dict, ref: dict) -> bool:
    return cand["false_alarms_no_pv_chips"] <= ref["false_alarms_no_pv_chips"] * (
        1 + FA_RATIO_TOL) + FA_ABS_TOL


def decide(scored: dict[str, tuple[pd.DataFrame, pd.DataFrame]],
           ship_at_reference_threshold: bool = True) -> dict:
    ref_inst, ref_chips = scored["reference"]
    ref_sel = operating_point(ref_inst, ref_chips, "select", REFERENCE_THRESHOLD)
    ref_con = operating_point(ref_inst, ref_chips, "confirm", REFERENCE_THRESHOLD)
    rows = {}
    for name, (inst, chips) in scored.items():
        if name == "reference":
            rows[name] = dict(select=ref_sel, confirm=ref_con, eligible=True, why="reference")
            continue
        t = next((t for t in sorted(GRID) if operating_point(inst, chips, "select", t)
                  ["precision"] >= ref_sel["precision"]), None)
        if t is None:
            rows[name] = dict(eligible=False, why="never reaches the reference's precision")
            continue
        sel = operating_point(inst, chips, "select", t)
        con = operating_point(inst, chips, "confirm", t)
        ok = _fa_ok(sel, ref_sel)
        rows[name] = dict(select=sel, confirm=con, eligible=ok,
                          why="" if ok else "more false alarms than the guard allows")

    small = min(ref_sel["n_installations"], ref_con["n_installations"]) < MIN_INSTALLATIONS
    elig = {k: v for k, v in rows.items() if v["eligible"]}
    best = max(elig, key=lambda k: (elig[k]["select"]["recall"], k == "reference",
                                    elig[k]["select"]["precision"]))
    if small:
        chosen, reason = "reference", (
            f"too few installations >= {MIN_AREA_M2:.0f} m2 to choose among epochs "
            f"({ref_sel['n_installations']} select / {ref_con['n_installations']} confirm, "
            f"need {MIN_INSTALLATIONS} each)")
    elif best == "reference":
        chosen, reason = "reference", "no candidate beats the reference on the select half"
    else:
        c, r = rows[best]["confirm"], ref_con
        fails = []
        if c["recall"] < r["recall"]:
            fails.append(f"recall {c['recall']:.3f} < {r['recall']:.3f}")
        if c["precision"] < r["precision"] - PRECISION_TOL:
            fails.append(f"precision {c['precision']:.3f} < {r['precision']:.3f} - {PRECISION_TOL}")
        if not _fa_ok(c, r):
            fails.append(f"false alarms {c['false_alarms_no_pv_chips']} vs "
                         f"{r['false_alarms_no_pv_chips']}")
        if fails:
            chosen, reason = "reference", f"{best} does not hold on the confirm half: " + "; ".join(fails)
        else:
            s = rows[best]["select"]
            chosen, reason = best, (
                f"{best} at threshold {s['thr']}: recall >= {MIN_AREA_M2:.0f} m2 "
                f"{s['recall']:.3f} vs {ref_sel['recall']:.3f} (select), "
                f"{c['recall']:.3f} vs {r['recall']:.3f} (confirm), at the reference's precision")
    thr = REFERENCE_THRESHOLD if chosen == "reference" else rows[chosen]["select"]["thr"]
    matched, threshold_rule = thr, ("the reference's own" if chosen == "reference"
                                     else "matched to the reference's pixel precision")
    if chosen != "reference" and thr > REFERENCE_THRESHOLD:
        inst, chips = scored[chosen]
        at_ref = {h: operating_point(inst, chips, h, REFERENCE_THRESHOLD)
                  for h in ("select", "confirm")}
        rows[chosen]["at_reference_threshold"] = at_ref
        fails = [f"{h} {at_ref[h]['false_alarms_no_pv_chips']} vs {r['false_alarms_no_pv_chips']}"
                 for h, r in (("select", ref_sel), ("confirm", ref_con))
                 if not _fa_ok(at_ref[h], r)]
        if not ship_at_reference_threshold:
            threshold_rule += " (--ship-matched-threshold)"
        elif fails:
            threshold_rule += (f"; at {REFERENCE_THRESHOLD} its false alarms on chips with no "
                               f"mapped PV fail the guard ({'; '.join(fails)})")
        else:
            thr = REFERENCE_THRESHOLD
            threshold_rule = (f"the reference's {REFERENCE_THRESHOLD}: its false alarms there pass "
                              f"the guard on both halves (matched threshold {matched})")
    return dict(chosen=chosen, threshold=thr, matched_threshold=matched,
                threshold_rule=threshold_rule, reason=reason, candidates=rows)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--reference", type=Path,
                    help="default: pick_best_checkpoint.py's argmax-val/mIoU checkpoint")
    ap.add_argument("--average-best-last", action="store_true",
                    help="also score the weight average of the reference and the run's final "
                         "epoch (the tested form: v14 e41+e49)")
    ap.add_argument("--average-last", type=int, default=0, metavar="K",
                    help="also score the weight average of the last K snapshots (0 = off)")
    ap.add_argument("--out", type=Path, help="default results/<aoi>_checkpoint_pick.json")
    ap.add_argument("--ship-matched-threshold", action="store_true",
                    help="ship a chosen candidate at its matched threshold even where 0.3 passes "
                         "the false-alarm guard (every pick before 2026-12-10)")
    ap.add_argument("--cached-only", action="store_true",
                    help="score from data/checkpoint_pick/<aoi>/ only, never evaluate (replays "
                         "a past pick under the current rule on CPU)")
    ap.add_argument("--whole-cell", action="store_true",
                    help="also choose among the chip-selected shortlist and thresholds on random "
                         "whole cells, with select/confirm cell halves")
    ap.add_argument("--whole-cell-n", type=int, default=150)
    ap.add_argument("--whole-cell-seed", type=int, default=20261210)
    ap.add_argument("--whole-cell-candidates", type=int, default=3)
    a = ap.parse_args()
    if a.cached_only and a.whole_cell:
        ap.error("--cached-only cannot be combined with --whole-cell")

    reference = a.reference or reference_checkpoint(a.run_dir)
    cands = candidates(a.run_dir, reference)
    snaps = sorted((a.run_dir / "snapshots").glob("epoch=*.ckpt"), key=_epoch_of)
    final = snaps[-1] if snaps else (a.run_dir / "last.ckpt")
    if a.average_best_last and final.exists() and _epoch_of_ckpt(final) != _epoch_of(reference):
        cands["average_best_last"] = _averaged(
            [reference, final], a.run_dir / "snapshots" /
            f"average_e{_epoch_of(reference)}_e{_epoch_of_ckpt(final)}.ckpt")
    if a.average_last > 1 and len(snaps) >= a.average_last:
        members = snaps[-a.average_last:]
        cands[f"average_last{a.average_last}"] = _averaged(
            members, a.run_dir / "snapshots" /
            f"average_last{a.average_last}_{_epoch_of(members[0])}-{_epoch_of(members[-1])}.ckpt")
    log.info("%d candidates; reference %s", len(cands), reference)

    index = pd.read_parquet(REPO / "data" / "chips" / a.aoi / "index.parquet")
    half = {r.chip_id: _half(r.lon, r.lat) for r in index.itertuples(index=False)}
    cache = REPO / "data" / "checkpoint_pick" / a.aoi
    scored = {}
    for name, path in cands.items():
        inst, chips = score(a.aoi, path, cache, a.cached_only)
        inst["half"] = inst.chip_id.map(half)
        chips["half"] = chips.chip_id.map(half)
        scored[name] = (inst, chips)

    d = decide(scored, ship_at_reference_threshold=not a.ship_matched_threshold)
    if a.whole_cell:
        from wholecell_select import select_whole_cell

        shortlist = list(dict.fromkeys(["reference", d["chosen"]]))
        ranked = sorted(
            (name for name, row in d["candidates"].items()
             if name != "reference" and row.get("eligible") and "select" in row),
            key=lambda name: d["candidates"][name]["select"]["recall"], reverse=True,
        )
        for name in ranked:
            if name not in shortlist:
                shortlist.append(name)
            if len(shortlist) >= a.whole_cell_candidates:
                break
        models = {name: cands[name] for name in shortlist}
        thresholds = {
            name: (REFERENCE_THRESHOLD if name == "reference" else
                   d["candidates"][name]["select"]["thr"])
            for name in shortlist
        }
        try:
            whole = select_whole_cell(
                a.aoi, models, thresholds, n=a.whole_cell_n, seed=a.whole_cell_seed,
                preferred=d["chosen"], reference="reference",
                work=REPO / "data" / "sheet_scan" / a.aoi / "wholecell_pick",
            )
            d["whole_cell"] = whole
            d["chosen"] = whole["chosen"]
            d["threshold"] = whole["threshold"]
            d["matched_threshold"] = whole["threshold"]
            d["reason"] = "whole-cell selection: " + whole["reason"]
            d["threshold_rule"] = "whole-cell recall at a fixed false-object budget"
            log.info("whole-cell pick: %s at %s", whole["checkpoint"], whole["threshold"])
        except Exception as e:  # noqa: BLE001 - retain the chip decision if a scan cannot run
            d["whole_cell_error"] = str(e)
            log.warning("whole-cell selection failed; retaining the chip pick: %s", e)
    out = dict(aoi=a.aoi, decided_at=time.strftime("%Y-%m-%d %H:%M:%S"),
               rule="installation recall >= 400 m2 at the reference's pixel precision, chosen on "
                    "one half of the val chips and confirmed on the other; false-alarm guard; "
                    "shipped at 0.3 where the guard passes there (2026-12-10)",
               reference=str(reference), chosen_checkpoint=str(cands[d["chosen"]]),
               candidates_paths={k: str(v) for k, v in cands.items()}, **d)
    path = a.out or REPO / "results" / f"{a.aoi}_checkpoint_pick.json"
    path.write_text(json.dumps(out, indent=2))
    for name, row in d["candidates"].items():
        if "select" in row:
            s, c = row["select"], row["confirm"]
            log.info("%-16s thr %.2f  select P %.3f R %.3f FA %d | confirm P %.3f R %.3f FA %d %s",
                     name, s["thr"], s["precision"], s["recall"], s["false_alarms_no_pv_chips"],
                     c["precision"], c["recall"], c["false_alarms_no_pv_chips"], row["why"])
        else:
            log.info("%-16s %s", name, row["why"])
    print(f"chosen {d['chosen']}: {d['reason']}; threshold {d['threshold']}: "
          f"{d['threshold_rule']} -> {path}", file=sys.stderr)
    print(cands[d["chosen"]])
    print(d["threshold"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
