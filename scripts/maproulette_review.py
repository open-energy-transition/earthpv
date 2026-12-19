"""A review page's open leads as a MapRoulette challenge, judged in iD or JOSM (pilot, 2026-11-19).

The review pages (`oversize_review.py`) show each outline as four panels, the fourth Esri World
Imagery fetched by script and saved beside the page. Esri's terms do not allow that (Master
Agreement 3.2(c): no scraping, downloading or storing Data), and a verdict given there stays
outside OpenStreetMap. This puts the same outlines in a MapRoulette challenge instead:

* one task per open outline, named by the review's `code` (the feature's `id`), so a verdict
  joins back to review.csv exactly as the page's export does;
* the three Sentinel-2 panels the model saw (true colour, native 10 m pixels, false colour),
  rendered by `oversize_review._s2_panels` into one picture per task and shown in the task's
  instructions. Copernicus data may be published with its attribution, which the picture
  carries; nothing from Esri or Mapbox is in it;
* high-resolution imagery is the editors' own (Esri, Bing, Mapbox in iD, JOSM and MapRoulette's
  map), used under their arrangements with OpenStreetMap and stored nowhere;
* a mapper who finds solar maps it and marks the task Fixed, so a PV verdict arrives as an
  OpenStreetMap feature. No model score is shown, as on the page.

    pixi run python scripts/maproulette_review.py build --aoi pakistan --kind large
    # -> data/large_review/pakistan_maproulette/: the tasks (line-by-line GeoJSON), one
    #    picture per task in images/, challenge.md (the challenge's text and settings),
    #    release_notes.md and manifest.json. Publish the pictures where the tasks point
    #    (challenge.md has the `gh release create` line), then create the challenge.
    pixi run python scripts/maproulette_review.py verdicts --aoi pakistan --kind large \\
        --tasks <the task CSV downloaded from the challenge's page>
    # -> one verdict file per mapper in the page's export format; apply each as usual:
    pixi run large-review apply --aoi pakistan --reviewer "<mapper> (OpenStreetMap)" \\
        --verdicts <that file>

Status to verdict (`STATUS_VERDICT`): Fixed and Already_Fixed are PV, Not_An_Issue is not PV
(the page's bright-roof verdict when its comment or tags say "bright roof"), Too_Hard ("Can't
Complete") is unsure; Skipped, Created and the rest leave the lead blank, so it keeps its bin's
price and stays open. A task whose MapRoulette review is Rejected or Disputed stays blank until
that is settled. A challenge belongs to one draw: `verdicts` refuses a review.csv redrawn since
`build` (manifest.json's draw id) and any task the build did not write.

Leave the challenge's "exportable properties" empty: MapRoulette's CSV export (2026-11)
writes their header but not their values, which shifts every column after Tags.

Everything is done on the website, logged in with OpenStreetMap: MapRoulette switched API keys
off in v4.11.0 after its October 2026 security incident (scripts get HTTP 401; personal access
tokens are planned, maproulette-backend issue 1288), so this script calls no MapRoulette API.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

import oversize_review as orv  # noqa: E402

RELEASE_REPO = "open-energy-transition/earthpv"
# MapRoulette's task status names (maproulette-backend Task.statusMap) -> the page's verdicts.
STATUS_VERDICT = {"Fixed": "pv", "Already_Fixed": "pv", "Not_An_Issue": "no_pv",
                  "Too_Hard": "unsure"}
OPEN_REVIEW = {"Rejected", "Disputed"}  # a MapRoulette review that has not settled the task
BRIGHT = re.compile(r"bright[\s_-]*roof", re.I)
PLACE = {"rooftop": "on a roof", "ground_adjacent": "on the ground beside a building",
         "no_building": "on open ground"}
NEEDED = ("TaskID", "TaskName", "TaskStatus", "Mapper", "ReviewStatus", "Comments")


def _paths(aoi: str, kind: str, out: Path | None) -> tuple[Path, Path]:
    """review.csv of the review and the directory this script writes to."""
    k = orv.KINDS[kind]
    return (REPO / "results" / f"{aoi}{k.suffix}" / "review.csv",
            out or k.packages / f"{aoi}_maproulette")


def _rel(p: Path) -> Path:
    """`p` relative to the repository where it lies inside it, as the commands are run there."""
    try:
        return p.relative_to(REPO)
    except ValueError:
        return p


def _legend(lines: list[str]):
    """The picture's fourth panel: what the task is and the imagery's attribution."""
    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("RGB", (orv.PANEL, orv.PANEL), (28, 28, 28))
    d = ImageDraw.Draw(im)
    big, font = ImageFont.load_default(size=30), ImageFont.load_default(size=19)
    y = 22
    for i, line in enumerate(lines):
        if not line:
            y += 14
            continue
        f = big if i == 0 else font
        for part in textwrap.wrap(line, 40 if i else 24) or [""]:
            d.text((22, y), part, fill=(235, 235, 235), font=f)
            y += 40 if i == 0 else 26
    return im


def _render_job(job: tuple) -> tuple[str, bool]:
    from PIL import Image

    code, geom, comp, origin, epoch, path, context_m, detail_m, legend = job
    try:
        panels, *_ = orv._s2_panels(geom, comp, origin, epoch, context_m, detail_m)
        sheet = Image.new("RGB", (2 * orv.PANEL, 2 * orv.PANEL))
        for i, p in enumerate([*panels, _legend(legend)]):
            sheet.paste(p, ((i % 2) * orv.PANEL, (i // 2) * orv.PANEL))
        tmp = path.with_suffix(".tmp.jpg")
        sheet.save(tmp, "JPEG", quality=84)
        tmp.replace(path)
        return code, True
    except Exception as e:  # noqa: BLE001 -- one bad outline must not stop the build
        print(f"  {code}: not rendered: {e}", flush=True)
        return code, False


def _round(coords):
    if isinstance(coords, (int, float)):
        return round(coords, 6)
    return [_round(c) for c in coords]


def _copernicus(epoch: str) -> str:
    years = sorted(set(re.findall(r"(?:19|20)\d\d", epoch)))
    span = f"{years[0]}-{years[-1]}" if len(years) > 1 else (years[0] if years else "")
    return f"Contains modified Copernicus Sentinel data {span}".strip()


INSTRUCTIONS = """\
**Is there solar PV inside or touching the yellow outline?** The model drew it {{place}}, \
about {{area_ha}} ha, in {{region}}.

![The Sentinel-2 composite the model read: true colour, 10 m pixels, false colour]({{s2_image}})

The picture is the Sentinel-2 composite the model read (__EPOCH__): true colour around the \
outline, its native 10 m pixels close in, and a false colour (shortwave infrared, near \
infrared, red) in which panels read dark purple. It has the right date: it shows \
installations built after the high-resolution imagery was taken. Judge the texture on \
high-resolution imagery in the editor (Esri World Imagery, Esri Clarity, Bing, Mapbox), and \
compare two of them before deciding there is nothing.

- **Solar**: map it, then **Mark as Fixed**. Trace the panels from the imagery, never from \
the yellow outline: on a roof the outline is about 2.5 times the array. Panels on a roof: \
`power=generator`, `generator:source=solar`, `generator:method=photovoltaic`, \
`location=roof`, one way per contiguous group. A ground-mounted park: its site as \
`power=plant`, `plant:source=solar`, `plant:method=photovoltaic`, \
`plant:output:electricity=yes`. If you see solar but cannot map it now, skip the task.
- **Already in OpenStreetMap**: **Mark as Already Fixed**.
- **Not solar**: **Mark as Not an Issue**, but only when the imagery is recent enough to \
show panels if they were there. The usual look-alikes are dark or blue metal roofs, wet or \
tarred roofs, greenhouses and shade netting, solar water heaters, car parks, water, dark \
fields, rock and shadow. If the outline sits on a very bright roof (white or light metal, a \
reflective coating), write **bright roof** in the comment.
- **Can't tell**: **Mark as Can't Complete**, with a comment if you can. The lead stays \
open for someone else.

More imagery here: [Google satellite]({{google}}) · [Bing aerial]({{bing}}) · \
[Esri Wayback]({{wayback}})
"""


def cmd_build(a) -> int:
    import geopandas as gpd
    import pandas as pd

    from earthpv.config import Settings
    from earthpv.density import _grid_origin

    k = orv.KINDS[a.kind]
    review, out = _paths(a.aoi, a.kind, a.out)
    rev = pd.read_csv(review)
    draw = orv._draw_id(rev)
    open_ = rev[rev["verdict"].fillna("").eq("")].reset_index(drop=True)
    if open_.empty:
        raise SystemExit(f"{review}: every outline has a verdict; nothing to put in a challenge")
    cands = gpd.read_parquet(orv.candidates_path(a.aoi), columns=["geometry"])
    geoms = cands.geometry.loc[open_["candidate_index"]].to_numpy()
    s = Settings.load()
    cfg = s.aois[a.aoi]
    origin = _grid_origin(a.aoi, cfg, s)
    epoch = orv._epoch(a.aoi, cfg)
    credit = _copernicus(epoch)
    tag = a.tag or f"review-imagery-{a.aoi}-{a.kind}-{draw}"
    base = a.image_base or f"https://github.com/{RELEASE_REPO}/releases/download/{tag}/"
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    comp = REPO / f"data/composites/{a.aoi}/composites"

    jobs = []
    for r, g in zip(open_.itertuples(), geoms):
        path = images / f"{a.aoi}_{a.kind}_{r.code}.jpg"
        if a.force or not path.exists():
            legend = [r.code, f"about {r.area_m2 / 1e4:.1f} ha, {PLACE.get(r.placement, '')}",
                      str(r.region), "", "Yellow: the model's outline.",
                      f"Sentinel-2 composite, {epoch}: the imagery the model read.", "",
                      "Judge the texture on the editor's high-resolution imagery.", "", credit]
            jobs.append((r.code, g, comp, origin, epoch, path, k.context_min_m, k.detail_m,
                         legend))
    failed = []
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        for n, (code, ok) in enumerate(pool.map(_render_job, jobs, chunksize=4), 1):
            if not ok:
                failed.append(code)
            if n % 100 == 0 or n == len(jobs):
                print(f"  {n} of {len(jobs)} pictures rendered", flush=True)

    tasks = out / f"{a.aoi}_{a.kind}_maproulette.geojson"
    codes = []
    with tasks.open("w") as f:
        for r, g in zip(open_.itertuples(), geoms):
            name = f"{a.aoi}_{a.kind}_{r.code}.jpg"
            if not (images / name).exists():
                continue
            p = g.representative_point()
            lat, lon = round(p.y, 6), round(p.x, 6)
            gi = g.__geo_interface__
            props = {
                "code": r.code,
                "area_ha": round(float(r.area_m2) / 1e4, 2),
                "place": PLACE.get(r.placement, "where the model drew it"),
                "region": str(r.region),
                "s2_image": base + name,
                "google": f"https://www.google.com/maps/@{lat},{lon},180m/data=!3m1!1e3",
                "bing": f"https://www.bing.com/maps?cp={lat}~{lon}&lvl=19&style=a",
                "wayback": f"https://livingatlas.arcgis.com/wayback/#mapCenter={lon}%2C{lat}%2C18",
            }
            feature = {"type": "Feature", "id": r.code, "properties": props,
                       "geometry": {"type": gi["type"], "coordinates": _round(gi["coordinates"])}}
            f.write(json.dumps({"type": "FeatureCollection", "features": [feature]}) + "\n")
            codes.append(r.code)

    title = f"EarthPV: large solar installations in {a.aoi.replace('_', ' ').title()} (pilot)"
    instructions = INSTRUCTIONS.replace("__EPOCH__", epoch)
    (out / "challenge.md").write_text(f"""# MapRoulette challenge: {title}

Built {date.today().isoformat()} by scripts/maproulette_review.py from {_rel(review)}
(draw {draw}): {len(codes)} open outlines, {k.title.lower()}.

## 1. Publish the pictures

    gh release create {tag} --repo {RELEASE_REPO} --prerelease \\
        --title "Review imagery: {a.aoi} {k.title.lower()} (draw {draw})" \\
        --notes-file {_rel(out / 'release_notes.md')} \\
        {_rel(images)}/*.jpg

Every task's `s2_image` points at `{base}`.

## 2. Create the challenge on maproulette.org (Create challenge; no API since v4.11.0)

- **Name**: {title}
- **Blurb**: Is it solar? Outlines a satellite model drew where OpenStreetMap has no solar
  yet: map the real ones.
- **Description**: EarthPV finds solar installations in Sentinel-2 imagery and counts them in
  an atlas of each country's solar capacity. These are its outlines of 1 to 10 ha that no
  mapped solar lies within 100 m of. Each one you settle replaces a guess in the atlas with a
  person's judgement, and each one you map becomes training data for the next model.
  https://open-energy-transition.github.io/earthpv/contribute/
- **Instructions**: the block below (Markdown with mustache tags).
- **Tasks**: upload `{_rel(tasks)}`, line-by-line GeoJSON. Leave the OSM/External
  id property empty: each task is named by its feature `id`, the review's code.
- **Default basemap**: Esri World Imagery. **Difficulty**: normal.
- **Check-in comment**: `Map solar PV found by EarthPV mapping leads #tracethesun #earthpv`
- **Priority rules** (largest first, as on the page): high when `area_ha` > 3, medium when
  `area_ha` > 1.5, low otherwise.
- **Exportable properties**: leave empty (see scripts/maproulette_review.py).
- **Discoverable**: off until the owner decides who may answer.

## Instructions

{instructions}""")
    (out / "release_notes.md").write_text(
        f"One picture per outline of EarthPV's {k.title.lower()} for {a.aoi} (draw {draw}), "
        f"shown in the tasks of its MapRoulette challenge: the Sentinel-2 composite the model "
        f"read ({epoch}) in true colour around the outline, at its native 10 m pixels and in "
        f"false colour (SWIR, NIR, red), with the model's outline in yellow.\n\n"
        f"{credit}. The outlines are EarthPV model output (ODbL, like every EarthPV data "
        f"release). No commercial high-resolution imagery is included.\n")
    (out / "manifest.json").write_text(json.dumps({
        "aoi": a.aoi, "kind": a.kind, "review_csv": str(_rel(review)),
        "draw_id": draw, "built": date.today().isoformat(), "epoch": epoch,
        "release_tag": tag, "image_base": base, "tasks": str(_rel(tasks)),
        "n_tasks": len(codes), "codes": codes}, indent=1))
    print(f"{len(codes)} tasks -> {tasks}\npictures in {images}; challenge text and settings in "
          f"{out / 'challenge.md'}")
    if failed:
        print(f"{len(failed)} outlines could not be rendered and are not tasks (build again "
              f"retries them): {failed[:8]}")
    return 0


def cmd_verdicts(a) -> int:
    import pandas as pd

    review, out = _paths(a.aoi, a.kind, a.out)
    man = json.loads((out / "manifest.json").read_text())
    rev = pd.read_csv(review)
    if orv._draw_id(rev) != man["draw_id"]:
        raise SystemExit(f"{review} was redrawn since the challenge was built (draw "
                         f"{man['draw_id']}): its codes name other outlines now")
    vdir = out / "verdicts"
    tasks = a.tasks
    t = pd.read_csv(tasks, dtype=str, keep_default_na=False)
    missing = [c for c in NEEDED if c not in t.columns]
    if missing:
        raise SystemExit(f"{tasks}: not a MapRoulette task export (no {missing})")
    if "Tags" not in t.columns:
        t["Tags"] = ""
    stray = sorted(set(t["TaskName"]) - set(man["codes"]))
    if stray:
        raise SystemExit(f"{tasks}: {len(stray)} tasks this build did not write ({stray[:6]}): "
                         "another challenge or another draw")
    verdict = t["TaskStatus"].map(STATUS_VERDICT).fillna("")
    bright = verdict.eq("no_pv") & (t["Comments"].str.contains(BRIGHT)
                                    | t["Tags"].str.contains(BRIGHT))
    verdict = verdict.mask(bright, "bright_roof")
    held = verdict.ne("") & t["ReviewStatus"].isin(OPEN_REVIEW)
    verdict = verdict.mask(held, "")
    no_mapper = verdict.ne("") & t["Mapper"].eq("")
    verdict = verdict.mask(no_mapper, "")
    t["verdict"] = verdict
    t["note"] = [f"MapRoulette task {i}, {s}" + (f": {c}" if c else "")
                 for i, s, c in zip(t["TaskID"], t["TaskStatus"],
                                    t["Comments"].str.replace(r"\s*\n---\n\s*", " | ",
                                                              regex=True)
                                                 .str.replace("\n", " "))]

    print(f"{len(t)} tasks: " + ", ".join(f"{n} {s}" for s, n in
                                         t["TaskStatus"].value_counts().items()))
    judged = t[t["verdict"].ne("")]
    if held.any():
        print(f"{int(held.sum())} left blank: their MapRoulette review is Rejected or Disputed")
    if no_mapper.any():
        print(f"{int(no_mapper.sum())} left blank: a status but no mapper named")
    vdir.mkdir(parents=True, exist_ok=True)
    k = orv.KINDS[a.kind]
    for mapper, g in judged.groupby("Mapper"):
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", mapper).strip("_") or "mapper"
        f = vdir / k.export.format(aoi=a.aoi).replace(".csv", f"_mr_{slug}.csv")
        pd.DataFrame({"code": g["TaskName"], "imagery_date": "", "verdict": g["verdict"],
                      "note": g["note"]}).to_csv(f, index=False)
        counts = g["verdict"].value_counts().to_dict()
        print(f"  {mapper}: {len(g)} verdicts {counts} -> {_rel(f)}\n"
              f"    pixi run {k.task} apply --aoi {a.aoi} --reviewer \"{mapper} (OpenStreetMap)\" "
              f"--verdicts {_rel(f)}")
    if judged.empty:
        print("no verdicts yet")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("build", "verdicts"):
        p = sub.add_parser(name)
        p.add_argument("--aoi", required=True)
        p.add_argument("--kind", choices=sorted(orv.KINDS), default="large")
        p.add_argument("--out", type=Path, default=None,
                       help="default: <the kind's packages>/<aoi>_maproulette")
    b = sub.choices["build"]
    b.add_argument("--tag", default=None, help="the release the pictures go to "
                   "(default review-imagery-<aoi>-<kind>-<draw id>)")
    b.add_argument("--image-base", default=None, help="URL the pictures are served from "
                   "(default: that release's download URL)")
    b.add_argument("--workers", type=int, default=4)
    b.add_argument("--force", action="store_true", help="render pictures that exist again")
    v = sub.choices["verdicts"]
    v.add_argument("--tasks", type=Path, required=True,
                   help="the task CSV downloaded from the challenge's page")
    a = ap.parse_args()
    from earthpv import atlas_config
    atlas_config.refuse_if_publish_cells_only([a.aoi], "review challenge or review pictures")
    orv.K = orv.KINDS[a.kind]
    return cmd_build(a) if a.cmd == "build" else cmd_verdicts(a)


if __name__ == "__main__":
    raise SystemExit(main())
