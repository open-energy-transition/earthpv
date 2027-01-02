"""How often the mapping wheel has turned on each atlas, and the state of its models.

A turn is a retrain or refit of a detector on improved underlying data: more or newer mapped
solar, leads or verdicts fed back, hard negatives or more calibration areas.
`configs/flywheel_turns.yaml` records them, per size class and type of detector; an atlas
without an entry reads 0 turns, so a new atlas needs none. The count is drawn inside the
badge (`badge_html`, placed by `atlas.validation_badge_html`) and heads the block this module
writes into the quality section (`quality.checklist_html`), so every builder and patcher of a
page carries both.

Qualities are read from records (the checkpoint decision, the review verdicts, the register
fit); the ledger's `quality` sentences cover what no file holds.
"""

from __future__ import annotations

import functools
import html
import json
from pathlib import Path

import yaml

LEDGER = Path("configs/flywheel_turns.yaml")
LANES = ("outlines", "rooftops_small", "farm_small")
SIZES = ("very_large", "large", "mid")
STATUSES = ("localized", "general", "pooled", "neighbour", "untrained")
LANE_NAME = {"outlines": "outline model", "rooftops_small": "rooftop estimate",
             "farm_small": "farm ground estimate"}
# Verdicts needed before a share is quoted, as scripts/flywheel_status.py asks.
MIN_JUDGED = 30
MARK_START, MARK_END = "<!-- earthpv:wheel -->", "<!-- /earthpv:wheel -->"
BADGE_START, BADGE_END = "<!--wheel-->", "<!--/wheel-->"
# Colour is the method everywhere on the page: segmentation blue, rooftop amber, farm green.
LANE_COLOR = {"outlines": "var(--large,#1c6fa8)", "rooftops_small": "var(--accent,#c25e12)",
              "farm_small": "var(--ground,#245c00)"}
LANE_LABEL = {"outlines": "Outline model", "rooftops_small": "Rooftop estimate",
              "farm_small": "Farm ground estimate"}


@functools.lru_cache(maxsize=4)
def _read(path: str, mtime: float) -> dict:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    for aoi, entry in raw.items():
        unknown = set(entry) - {"turns", "model_status", "quality"}
        if unknown:
            raise ValueError(f"{path}: {aoi}: unknown key(s) {sorted(unknown)}")
        if entry.get("model_status") not in (None, *STATUSES):
            raise ValueError(f"{path}: {aoi}: model_status must be one of {STATUSES}")
        if set(entry.get("quality") or {}) - {*LANES, "held_out"}:
            raise ValueError(f"{path}: {aoi}: quality keys must be among {LANES} or held_out")
        for t in entry.get("turns") or []:
            lane, sizes = t.get("lane"), t.get("sizes") or []
            if (set(t) - {"lane", "sizes", "date", "model", "data", "used", "what"} or lane not in LANES
                    or not t.get("date") or not t.get("data") or set(sizes) - set(SIZES)
                    or (lane == "outlines") != bool(sizes)):
                raise ValueError(f"{path}: {aoi}: bad turn {t}")
    return raw


def entry(aoi: str) -> dict:
    if not LEDGER.exists():
        return {}
    return _read(str(LEDGER), LEDGER.stat().st_mtime).get(aoi) or {}


def turns(aoi: str, lane: str | None = None, size: str | None = None) -> list[dict]:
    return [t for t in entry(aoi).get("turns") or []
            if (lane is None or t["lane"] == lane)
            and (size is None or size in (t.get("sizes") or []))]


def count(aoi: str) -> int:
    return len(turns(aoi))


def label(n: int) -> str:
    return f"{n} turn" + ("" if n == 1 else "s")


def _wheel_svg(n: int) -> str:
    """A wheel with the count at its hub: a turning arrow once it has turned, else dashed."""
    ring = ('<circle cx="20" cy="20" r="16" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-dasharray="3 4" opacity="0.55"/>' if not n else
            '<path d="M29.2 6.9A16 16 0 1 1 20 4" fill="none" stroke="currentColor" '
            'stroke-width="3" stroke-linecap="round"/>'
            '<path d="M18.5 0L26 4L18.5 8Z" fill="currentColor"/>')
    return ('<svg width="40" height="40" viewBox="0 0 40 40" aria-hidden="true" '
            f'style="flex:none">{ring}<text x="20" y="25.5" text-anchor="middle" '
            f'font-size="16" font-weight="700" fill="currentColor">{n}</text></svg>')


def _badge(n: int, words: str, pips: str = "", title: str = "") -> str:
    """The badge's wheel row. Spans and SVG only: the patcher finds the badge by its first
    closing tag of its own element."""
    return (f'{BADGE_START}<span class="vscore-turns" title="{html.escape(title, quote=True)}" '
            'style="display:flex;align-items:center;gap:9px;margin-top:8px;padding-top:7px;'
            'border-top:1px solid color-mix(in srgb,currentColor 22%,transparent);'
            f'color:var(--ink,inherit)">{_wheel_svg(n)}<span style="display:block;'
            'text-align:left;font-size:12.5px;font-weight:600;line-height:1.3">'
            f'<span style="display:block">{words}</span>{pips}</span></span>{BADGE_END}')


def badge_html(aoi: str) -> str:
    """One dot per turn, coloured by detector, hollow where the atlas does not use it."""
    ts = sorted(turns(aoi), key=lambda t: (LANES.index(t["lane"]), str(t["date"])))
    dots = "".join(
        '<span style="display:inline-block;width:8px;height:8px;border-radius:50%;'
        f'box-sizing:border-box;border:1.5px solid {LANE_COLOR[t["lane"]]};background:'
        f'{LANE_COLOR[t["lane"]] if t.get("used", True) else "transparent"}"></span>'
        for t in ts)
    pips = (f'<span style="display:flex;flex-wrap:wrap;gap:3px;margin-top:4px">{dots}</span>'
            if dots else "")
    title = "; ".join(f"{LANE_LABEL[lane]}: {label(len(turns(aoi, lane)))}" for lane in LANES
                      if turns(aoi, lane)) or "Set up, not yet turned"
    n = len(ts)
    return _badge(n, f"mapping wheel turn{'' if n == 1 else 's'}", pips, title)


def badge_overview_html(turned: int, total: int) -> str:
    """The combined atlas's badge row: in how many member countries the wheel has turned."""
    return _badge(turned, f"of {total} countries have turned the mapping wheel")


def _decision(aoi: str) -> dict:
    p = Path("results") / f"{aoi}_checkpoint_decision.json"
    return json.loads(p.read_text()) if p.exists() else {}


def model_status(aoi: str) -> str | None:
    """`localized`, `general`, `general_small` (too little mapped solar to train one here),
    `pooled`, `neighbour`, or None where nothing records it."""
    if entry(aoi).get("model_status"):
        return entry(aoi)["model_status"]
    winner = _decision(aoi).get("winner")
    if winner is None:
        return None
    return {"v5": "general", "general_only": "general_small"}.get(winner, "localized")


STATUS_LINE = {
    "localized": "Localized: trained on the solar mapped here.",
    "general": "General: it did as well as or better than a model trained on the solar mapped "
               "here, so it is the one used.",
    "general_small": "General: too little solar is mapped here to train and test a localized "
                     "model.",
    "untrained": "General: no model has been trained on the solar mapped here yet.",
    "pooled": "Pooled: trained on several countries' maps, this one's among them.",
    "neighbour": "Borrowed: trained on a neighbouring state's map.",
    None: "No record of how this page's model was chosen.",
}
STATUS_SHORT = {"localized": "localized", "general": "general", "general_small": "general",
                "pooled": "pooled", "neighbour": "borrowed", "untrained": "general", None: "not recorded"}


def _outdated(aoi: str, decision: dict) -> bool:
    """Whether the atlas now runs a model newer than the one the decision file scored."""
    used = [t for t in turns(aoi, "outlines") if t.get("used", True) and t.get("model")]
    if not used:
        return False
    newest = max(used, key=lambda t: str(t["date"]))["model"]
    chosen = str(decision.get("chosen_checkpoint", ""))
    return "snapshots" not in chosen and newest not in chosen


def _held_out(aoi: str) -> str:
    """The shipped model's score on the held-out region, or '' where none is on record.
    The ledger's `quality: held_out` replaces the sentence where the record's own counts would
    mislead (Philippines: panel rows of a few parks, repeated over overlapping chips)."""
    own = (entry(aoi).get("quality") or {}).get("held_out")
    if own:
        return own
    d = _decision(aoi)
    if _outdated(aoi, d):
        return ""
    s, winner = d.get("scores") or {}, d.get("winner")
    if winner not in ("local", "v5") or winner not in s:
        return ""
    root = s[winner]
    m = root.get("matched") or root
    found, n = m.get("detected_ge500"), m.get("installations_ge500")
    if found is None or not n:
        return ""
    share = f" ({found / n:.0%})" if n >= 20 else ""
    out = (f"In a region held out from training it found {found:,} of {n:,} mapped "
           f"installations of 500 m&sup2; and up{share}")
    other = s.get("v5" if winner == "local" else "local") or {}
    om = other.get("matched") or other
    if om.get("detected_ge500") is not None:
        out += (f", against {om['detected_ge500']:,} for the "
                f"{'general' if winner == 'local' else 'localized'} model")
    iou = m.get("pixel_iou", root.get("pixel_iou"))
    if iou is not None:
        out += f"; its outlines overlap the mapped ones with a pixel IoU of {iou:.2f}"
    out += "."
    if n < 20:
        out += " Too few installations to say much."
    return out


def _bucket(aoi: str, name: str) -> str:
    """Held-out recall in one size bucket of the shipped model."""
    d = _decision(aoi)
    if _outdated(aoi, d) or (entry(aoi).get("quality") or {}).get("held_out"):
        return ""
    root = (d.get("scores") or {}).get(d.get("winner")) or {}
    m = root.get("matched") or root
    # The buckets are read at the score's own threshold: quote them only where that is it.
    if m.get("detected_ge500") != root.get("detected_ge500"):
        return ""
    for b in root.get("by_bucket") or []:
        if b.get("bucket") == name and b.get("installations"):
            return (f"Held-out region: found {b['detected']:,} of {b['installations']:,} "
                    "mapped arrays of 500 to 1,000 m&sup2;.")
    return ""


def _judged(r: dict | None) -> str:
    """What people found of this run's outlines of one size."""
    if not r or not r["queue"]:
        return ""
    out = f"{r['checked']:,} of {r['queue']:,} outlines checked by people."
    pv = r["s2_pv"] + r["page_pv"]
    n = pv + r["s2_not"] + r["page_not"]
    if n >= MIN_JUDGED:
        out += f" Of {n:,} judged on imagery, {pv / n:.0%} were solar."
    return out


def _rows(aoi: str, totals: dict, farm_areas: bool, band: dict) -> list[dict]:
    """One row per size class and detector: size, detector, turns (None = not measured),
    quality."""
    from earthpv import atlas_config, quality

    cfg = atlas_config.load(aoi)
    notes = entry(aoi).get("quality") or {}
    outline = f"Outline model, {STATUS_SHORT[model_status(aoi)]}"
    rows = []
    for size, name, kind in (("very_large", "Above 10 ha", "oversize"),
                             ("large", "1 to 10 ha", "large"),
                             ("mid", "400 m&sup2; to 1 ha", None)):
        text = (_judged(quality._review(aoi, kind)) if kind else _bucket(aoi, "500-1000"))
        rows.append({"size": name, "detector": outline,
                     "turns": len(turns(aoi, "outlines", size)), "quality": text})

    roof = bool((totals.get("small_rooftop_status") or {}).get("measured"))
    ground = bool((totals.get("small_ground_status") or {}).get("measured"))
    roofband = cfg.small_rooftop_method == "roof_area"
    text = notes.get("rooftops_small", "")
    if roof and roofband and band.get("loo_median_ape") is not None:
        text = (f"Each of {band['n_municipalities']:,} register areas predicted from the "
                f"others is off by {100 * band['loo_median_ape']:.0f}% at the median.")
    rows.append({"size": "Rooftops below 400 m&sup2;",
                 "detector": ("Roofband, roof area priced against a register" if roofband
                              else "Rooftop classifier") if roof else "None yet",
                 "turns": len(turns(aoi, "rooftops_small")) if roof else None,
                 "quality": text if roof else ""})
    # Farm arrays only where they are relevant (owner, 2026-12-17), as the checklist reads it.
    if (ground or farm_areas or cfg.farm_ground_relevant
            or (totals.get("small_ground_status") or {}).get("relevant")):
        rows.append({"size": "Farm arrays below 400 m&sup2;",
                     "detector": "Farm ground detector" if ground else "None yet",
                     "turns": len(turns(aoi, "farm_small")) if ground else None,
                     "quality": notes.get("farm_small", "") if ground else ""})
    return rows


_CSS = """<style>
.wheel{margin:0 0 28px}
.wheel-key{display:flex;gap:18px;align-items:baseline;flex-wrap:wrap;margin:0 0 14px}
.wheel-n{font-family:var(--font-serif);font-size:44px;font-weight:600;line-height:1;color:var(--ink)}
.wheel-say{flex:1 1 320px;font-size:16.5px;line-height:1.6;color:var(--ink-2)}
.wheel table{width:100%;border-collapse:collapse;font-size:14px;line-height:1.5}
.wheel th,.wheel td{text-align:left;vertical-align:top;padding:8px 14px 8px 0;border-top:1px solid color-mix(in srgb,var(--muted) 30%,transparent);color:var(--ink-2)}
.wheel th{font-weight:600;color:var(--ink)}
.wheel-h{font-family:var(--font-serif);font-size:18px;font-weight:600;color:var(--ink);margin:20px 0 6px}
.wheel p{margin:0 0 10px;font-size:14.5px;line-height:1.6;color:var(--ink-2)}
</style>"""


def section_html(aoi: str, totals: dict, farm_areas: bool = False,
                 band: dict | None = None) -> str:
    """The block at the head of the quality section: the turn count, then the models."""
    from earthpv import atlas, quality

    n = count(aoi)
    say = ("<b>The mapping wheel is set up and has not turned yet.</b> A turn is counted each "
           "time a detector is trained again on better data."
           if not n else
           f"<b>The mapping wheel has turned {'once' if n == 1 else f'{n} times'} here</b>, "
           f"last on {quality._date(max(str(t['date']) for t in turns(aoi)))}: each turn is a "
           "detector trained again on better data.")
    lr = atlas.leads_retrained(aoi)
    under = [f"{r['checked']:,} of {r['queue']:,} {what}"
             for kind, what in (("large", "large outlines"), ("oversize", "very large outlines"))
             if (r := quality._review(aoi, kind)) and r["checked"]]
    if lr["mapped"] and not lr["retrained"]:
        say += " The next turn is under way: the leads are checked and the retrain is to come."
    elif under:
        say += f" Checked on the current run: {' and '.join(under)}."

    status = model_status(aoi)
    model = [STATUS_LINE[status], _held_out(aoi), (entry(aoi).get("quality") or {}).get(
        "outlines", "")]
    body = []
    for r in _rows(aoi, totals or {}, farm_areas, band or {}):
        turned = "not measured" if r["turns"] is None else str(r["turns"])
        text = r["quality"] or ("Not measured." if r["turns"] is None else
                                "No separate score on record.")
        body.append(f'<tr><th scope="row">{r["size"]}</th><td>{r["detector"]}</td>'
                    f"<td>{turned}</td><td>{text}</td></tr>")
    history = "".join(
        f"<tr><td>{quality._date(str(t['date']))}</td>"
        f'<th scope="row"><span style="display:inline-block;width:9px;height:9px;border-radius:'
        f'50%;margin-right:7px;background:{LANE_COLOR[t["lane"]]}"></span>'
        f"{LANE_LABEL[t['lane']]}</th><td>Trained again on {t['data']}."
        f"{'' if t.get('used', True) else ' The atlas does not use this run.'}</td></tr>"
        for t in sorted(turns(aoi), key=lambda t: str(t["date"])))
    if history:
        history = ('<div class="wheel-h">The turns so far</div><div style="overflow-x:auto">'
                   f"<table><tbody>{history}</tbody></table></div>")
    return "\n".join([
        MARK_START, _CSS, '<div class="wheel" id="wheel">',
        f'<div class="wheel-key"><span class="wheel-n">{label(n)}</span>'
        f'<span class="wheel-say">{say}</span></div>',
        '<div class="wheel-h">The models behind this atlas</div>',
        f'<p>Array outline model, 400 m&sup2; and up. {" ".join(x for x in model if x)}</p>',
        '<div style="overflow-x:auto"><table><thead><tr><th>Size</th><th>Detected by</th>'
        "<th>Turns</th><th>Quality on record</th></tr></thead>",
        f"<tbody>{''.join(body)}</tbody></table></div>",
        history, "</div>", MARK_END])


def overview_html(countries: dict[str, str]) -> str:
    """The combined atlas's line: `countries` maps each member's aoi to its name."""
    turned = sorted((name, count(aoi)) for aoi, name in countries.items() if count(aoi))
    say = (f"The mapping wheel has turned in {len(turned)} of {len(countries)} countries: "
           + ", ".join(f"{html.escape(name)} ({label(n)})" for name, n in turned) + "."
           if turned else
           f"The mapping wheel is set up in all {len(countries)} countries and has not turned "
           "yet in any.")
    return (f'{MARK_START}<p class="qa-sum" id="wheel"><b>{say}</b> Each country\'s atlas '
            f"lists its turns and models.</p>{MARK_END}")
