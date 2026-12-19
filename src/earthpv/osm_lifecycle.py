"""OpenStreetMap solar parks that are not built: planned, under construction, disused.

The label pull (`overpass._SELECTORS`) takes every feature tagged `generator:source=solar` or
`plant:source=solar` and never read a lifecycle tag, so a park mapped as `power=construction`,
`construction:power=plant`, `proposed:power=plant` or `power=proposed` beside an unprefixed
`plant:source=solar` was counted in Verified as if it were built. A worldwide survey on
2026-12-17 found such features holding about 4.1 GWp at the land constant inside 19 published
atlases (the United Kingdom's 1,969 MWp, 13% of its Verified; Portugal, Ireland, Austria and
Finland each about a tenth), and Kosovo's two parks tagged `power=plant` but NAMED as planned
held 196 of its 210 MWp.

The owner's rule (2026-12-17):

* **planned** (`power=proposed|planned`, `proposed:`/`planned:` lifecycle keys) and
  **disused** (`power=disused|abandoned|...`, `disused:`/`abandoned:`/`was:` keys) are not
  counted: no panels stand there, or none that still generate.
* **under construction** (`power=construction`, `construction:` keys, `construction=*`) counts
  only for the share of its outline where the model sees panels on Sentinel-2 (the ground
  screen's `det_frac`, the rule outlines above 5 km2 already follow), floored at any built
  installation mapped inside it.
* a park **tagged as built but named or dated as not built** (a name such as "... - planned",
  a `start_date` in the future) is put on a list for a person to decide: names are free text,
  so nothing is dropped on a name alone. Decisions go into
  `configs/osm_lifecycle_overrides.yaml`; until then it counts as built.
* planned and under-construction parks stay VISIBLE on every atlas map (owner, same day): the
  page draws them from `docs/assets/labels/osm_lifecycle/<aoi>.geojson`, fetched at run time
  like the calibration areas, so a page moved onto the template gets them without a rebuild.
* in training they are burned as ignore (`chips`), from the next retrain on: neither PV nor
  background, since a tag can lag the build either way.

Files: `data/labels/<aoi>_osm_lifecycle.parquet` (the pull: every lifecycle-tagged, name- or
date-flagged solar feature in the AOI, with its tags), `results/<aoi>_osm_lifecycle/screen.csv`
(the ground screen over them) and `review.csv` (the flags awaiting a decision).
`scripts/osm_lifecycle.py` runs the steps; `prepare_national_osm_solar.py` applies the rule.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

STATUSES = ("planned", "construction", "disused")
# Tags whose lifecycle-prefixed form says what the feature WILL be or WAS: `construction:power`,
# `proposed:plant:source`, ... A prefixed `name` or `operator` (`was:name`) says nothing about
# whether panels stand there, so only these suffixes count.
_SUFFIXES = ("power", "plant:source", "generator:source", "plant:method", "generator:method",
             "plant:output:electricity", "generator:output:electricity")
_DISUSED = ("disused", "abandoned", "was", "demolished", "razed", "removed")
_PLANNED = ("proposed", "planned")
_NOT_A_STATE = {"no", "completed", "finished"}

# Phrases that mark a park NAMED as not built yet, in the languages of the published atlases.
# Matched case-insensitively as substrings, so stems ("planowan", "proyectad") catch every
# ending. Deliberately narrow: "project", "future" and "insaat" open too many built parks'
# names. A match is a flag for a person, never a verdict.
NAME_PHRASES = (
    # English, German, French
    "planned", "proposed", "under construction", "in construction", "under development",
    "geplant", "in planung", "im bau", "en projet", "en construction", "projeté",
    # Spanish, Portuguese, Italian, Dutch
    "en construcción", "en construccion", "en proyecto", "proyectad", "planificad",
    "em construção", "em construcao", "projetad", "planejad", "planead",
    "in costruzione", "in progetto", "progettat", "in aanbouw", "gepland",
    # Polish, Czech, Slovak, Slovenian, Croatian, Serbian, Bosnian (Latin)
    "planowan", "w budowie", "projektowan", "plánovan", "ve výstavbě", "vo výstavbe",
    "připravovan", "načrtovan", "v gradnji", "planiran", "u izgradnji",
    # Cyrillic: Serbian, Macedonian, Bulgarian, Russian, Ukrainian
    "планиран", "у изградњи", "во изградба", "в строеж", "строящ", "в строительстве",
    "планируем", "проектируем", "будується", "планован",
    # Albanian, Romanian, Hungarian, Turkish, Greek
    "planifikuar", "në ndërtim", "ne ndertim", "planificat", "în construcție",
    "în construcţie", "in constructie", "tervezett", "épülő", "építés alatt", "planlanan",
    "yapım aşamasında", "inşa halinde", "υπό κατασκευή", "υπο κατασκευη",
    # Nordic, Baltic
    "suunniteltu", "rakenteilla", "planerad", "under byggnad", "under uppförande", "planlagt",
    "under bygging", "under opførelse", "planeeritav", "ehitusel", "plānot", "būvniecībā",
    "planuojam", "statoma",
    # Japanese, Chinese, Vietnamese, Indonesian, Arabic
    "建設中", "計画", "在建", "规划", "拟建", "筹建", "đang xây dựng", "dự kiến",
    "rencana", "dalam pembangunan", "akan dibangun", "قيد الإنشاء", "مخطط", "مقترح",
)
NAME_RE = re.compile("|".join(re.escape(p) for p in NAME_PHRASES), re.IGNORECASE)
# A start date from next year on: a park that is to open then is not built now.
FUTURE_START_RE = r"^(202[7-9]|20[3-9][0-9])"

OVERRIDES = Path("configs/osm_lifecycle_overrides.yaml")
KWP_PER_M2_LAND = 0.05  # capacity_calibration.DEFAULT_KWP_PER_M2_LAND, for "if built"


def _prefixed(tags: dict, prefixes) -> list[str]:
    return [k for k in tags
            if any(k == f"{p}:{s}" for p in prefixes for s in _SUFFIXES)
            and str(tags[k]).lower() not in _NOT_A_STATE]


def classify(tags: dict) -> str | None:
    """`planned`, `construction`, `disused` or None (nothing in the tags says not built).

    The main `power` value decides first (a feature IS what `power` says). Otherwise the
    furthest-along lifecycle wins: a park with `construction:power` and a leftover
    `proposed:power` is being built."""
    power = str(tags.get("power", "")).lower()
    if power in ("disused", "abandoned", "demolished", "razed", "removed"):
        return "disused"
    if power == "construction":
        return "construction"
    if power in ("proposed", "planned"):
        return "planned"
    if _prefixed(tags, ("construction",)) or (
            "construction" in tags and str(tags["construction"]).lower() not in _NOT_A_STATE):
        return "construction"
    if _prefixed(tags, _PLANNED) or any(
            str(tags.get(k, "")).lower() in ("plant", "generator", "yes") for k in _PLANNED):
        return "planned"
    if _prefixed(tags, _DISUSED) or any(
            str(tags.get(k, "")).lower() == "yes" for k in ("disused", "abandoned")):
        return "disused"
    return None


def flag(tags: dict, today: date | None = None) -> str | None:
    """Why a feature the tags call built may not be: its name, or a start date in the future.
    None when neither. A flag goes to a person (`review.csv`), never into a figure."""
    why = []
    name = " ".join(str(tags[k]) for k in tags if k == "name" or k.startswith("name:"))
    m = NAME_RE.search(name)
    if m:
        why.append(f"name contains '{m.group(0)}'")
    sd = str(tags.get("start_date", ""))
    if re.match(FUTURE_START_RE, sd) or (sd[:10] > str(today or date.today())
                                         and re.match(r"^\d{4}-\d{2}-\d{2}", sd)):
        why.append(f"start_date {sd}")
    return "; ".join(why) or None


def tag_summary(tags: dict) -> str:
    """The tags that set a feature's state, for a person reading the page: `power=...` and
    every lifecycle-prefixed or lifecycle key, in a stable order."""
    keys = ["power"] + sorted(
        k for k in tags
        if k.split(":")[0] in ("construction", *_PLANNED, *_DISUSED) and k != "power")
    return ", ".join(f"{k}={tags[k]}" for k in keys if k in tags)


def overpass_queries(bbox, timeout: int = 300) -> tuple[str, str]:
    """Two light queries for `bbox` (xmin, ymin, xmax, ymax), cheap enough for whole-country
    boxes on a public instance at capacity (overpass-api.de on 2026-12-17 asked automated
    clients for exponential backoff; a key regex over a country had timed out):

    * every `plant:source=solar` feature's TAGS only, classified here (`classify`, `flag`),
      whose matches are then fetched with geometry by id;
    * with geometry, solar generators whose `power` or a lifecycle key says not built, and
      features carrying their lifecycle on the source tag itself
      (`construction:plant:source=solar`, never in the label pull, so only for the map).
      Each clause names its RARE tag first, so the server starts from a small set rather
      than from every solar generator in the box.
    """
    xmin, ymin, xmax, ymax = bbox
    b = f"({ymin},{xmin},{ymax},{xmax})"
    plants = f'[out:json][timeout:{timeout}];nwr["plant:source"="solar"]{b};out tags;'
    gens = [*(f'nwr["power"="{v}"]["generator:source"="solar"]{b};'
              for v in ("construction", "proposed", "planned", "disused", "abandoned")),
            *(f'nwr["{p}:power"]["generator:source"="solar"]{b};'
              for p in ("construction", *_PLANNED, *_DISUSED)),
            *(f'nwr["{p}:{s}:source"="solar"]{b};' for p in ("construction", *_PLANNED)
              for s in ("plant", "generator"))]
    other = f"[out:json][timeout:{timeout}];\n(\n" + "\n".join(gens) + "\n);\nout meta geom;"
    return plants, other


def wanted(tags: dict, today: date | None = None) -> bool:
    """A plant the pull keeps: its tags say not built, or a name or date flags it."""
    return classify(tags) is not None or flag(tags, today) is not None


def elements_to_frame(elements: list[dict], today: date | None = None):
    """Overpass elements -> one row per feature: id, geometry, tags (JSON), the tag-derived
    `tag_status`, `flag`, name, rated output, start date and last edit."""
    import geopandas as gpd

    from earthpv.labels import geodesic_area_m2
    from earthpv.overpass import _element_geometry

    rows = []
    for el in elements:
        # `_geom`: an outline taken from the label pull for an element fetched as tags only.
        geom = el["_geom"] if "_geom" in el else _element_geometry(el)
        if geom is None or geom.is_empty:
            continue
        tags = el.get("tags", {})
        src = tags.get("plant:source") or tags.get("generator:source")
        rows.append({
            "id": f"osm-{el['type']}/{el['id']}",
            "tag_status": classify(tags),
            "flag": flag(tags, today),
            "kind": "plant" if any("plant:source" in k for k in tags) else "generator",
            "source_tagged": src == "solar",
            "name": tags.get("name"),
            "rated": tags.get("plant:output:electricity") or tags.get("generator:output:electricity"),
            "start_date": tags.get("start_date"),
            "tags_state": tag_summary(tags),
            "tags": json.dumps(tags, ensure_ascii=False, sort_keys=True),
            "osm_timestamp": el.get("timestamp"),
            "area_m2": float(geodesic_area_m2(geom)) if geom.geom_type != "Point" else 0.0,
            "geometry": geom,
        })
    cols = ["id", "tag_status", "flag", "kind", "source_tagged", "name", "rated", "start_date",
            "tags_state", "tags", "osm_timestamp", "area_m2"]
    if not rows:
        return gpd.GeoDataFrame(columns=cols, geometry=[], crs="EPSG:4326")
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326").drop_duplicates("id")


def load_overrides(aoi: str, path: Path = OVERRIDES) -> dict[str, dict]:
    """A person's decisions for `aoi`: OSM id -> {status, decided, by, note}. `status` is one
    of STATUSES or `built` (a flagged park that is built after all)."""
    if not path.exists():
        return {}
    import yaml

    doc = yaml.safe_load(path.read_text()) or {}
    out = {}
    for k, v in (doc.get(aoi) or {}).items():
        v = v if isinstance(v, dict) else {"status": v}
        st = str(v.get("status", "")).lower()
        if st not in (*STATUSES, "built"):
            raise ValueError(f"{path}: {aoi} {k}: status {st!r} is not one of "
                             f"{(*STATUSES, 'built')}")
        out[str(k)] = {**v, "status": st}
    return out


def pull_path(aoi: str, labels_dir: Path = Path("data/labels")) -> Path:
    return Path(labels_dir) / f"{aoi}_osm_lifecycle.parquet"


def screen_path(aoi: str) -> Path:
    return Path("results") / f"{aoi}_osm_lifecycle" / "screen.csv"


def load(aoi: str, labels_dir: Path = Path("data/labels")):
    """The AOI's pull with the final `status` (a person's decision where there is one, else
    the tags'), `decided_by`, and the screen's `imaged_frac`/`det_frac` where screened. None
    when the AOI was never pulled, which every consumer reads as "nothing to apply"."""
    import geopandas as gpd

    p = pull_path(aoi, labels_dir)
    if not p.exists():
        return None
    g = gpd.read_parquet(p)
    ov = load_overrides(aoi)
    g["status"] = g["tag_status"]
    g["decided_by"] = None
    for i, rid in enumerate(g["id"]):
        if rid in ov:
            st = ov[rid]["status"]
            g.iat[i, g.columns.get_loc("status")] = None if st == "built" else st
            g.iat[i, g.columns.get_loc("decided_by")] = str(ov[rid].get("by", "person"))
    sp = screen_path(aoi)
    if sp.exists():
        scr = pd.read_csv(sp).drop_duplicates("id").set_index("id")
        g["imaged_frac"] = g["id"].map(scr["imaged_frac"])
        g["det_frac"] = pd.to_numeric(g["id"].map(scr["det_frac"]), errors="coerce")
    else:
        g["imaged_frac"] = np.nan
        g["det_frac"] = np.nan
    return g


def status_by_id(aoi: str, labels_dir: Path = Path("data/labels")) -> dict[str, str]:
    """OSM id -> `planned` / `construction` / `disused` for every feature not built, after a
    person's decisions. Empty when the AOI was never pulled."""
    g = load(aoi, labels_dir)
    if g is None:
        return {}
    g = g[g["status"].isin(STATUSES)]
    return dict(zip(g["id"], g["status"]))


def pending_review(aoi: str, labels_dir: Path = Path("data/labels")):
    """Flagged features the tags call built and no person has decided yet."""
    g = load(aoi, labels_dir)
    if g is None:
        return None
    ov = load_overrides(aoi)
    return g[g["flag"].notna() & g["tag_status"].isna() & ~g["id"].isin(ov)]


def ignore_not_built(labels, aoi: str, labels_dir: Path = Path("data/labels"),
                     id_col: str = "osm_id"):
    """Training labels (`chips._overpass_labels`' frame) with every park not built burned as
    ignore: size 0 and placement `small`, so `_burn_mask` writes -1 over it and no positive
    chip is seeded on it. Ignore rather than background because a tag can lag the build in
    either direction: a park tagged planned may stand by the imagery's date. Unchanged for an
    AOI never pulled, so chips cut before the rule reproduce."""
    status = status_by_id(aoi, labels_dir)
    if not status or id_col not in labels.columns:
        return labels
    hit = labels[id_col].isin(status).to_numpy()
    if not hit.any():
        return labels
    labels = labels.copy()
    for c in ("area_m2", "inst_area_m2"):
        if c in labels.columns:
            labels.loc[hit, c] = 0.0
    labels.loc[hit, "placement"] = "small"
    log.info("%s: %d label features OSM tags as not built are burned as ignore", aoi,
             int(hit.sum()))
    return labels
