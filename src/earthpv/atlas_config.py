"""Per-AOI content for the evidence atlas, so one template serves every country.

**The Pakistan atlas is this project's reference page, and until 2026-09-20 it was also
literally the only country the shared template described.** Every atlas built from
`templates/pv_evidence_atlas.html` carried, in its own body text, Pakistan's NEPRA
net-metering register as "independent corroboration" of ITS headline figure, Pakistan's
measured 124 bldg/km2 domain-sparsity caveat, a link to Pakistan's composition page, and a
paragraph about the hand-picked calibration quadrats behind the small-panel instruments --
which for Germany, France and Zambia rendered as "All **0** quadrats ... were chosen by a
researcher". None of it failed a build, and none of it was visible from the Pakistan page
it was written for.

So everything that is true of one country and not another now lives here, in
`configs/atlas/<aoi>.yaml`, and the builder omits whatever a country has not supplied
rather than falling back on another country's text. A country with no config file at all
still gets a complete, honest page: the map, the tiers, the composition and the
country-neutral parts of the confidence section, minus the sections that would need local
evidence to write.

Schema (every key optional; an unknown key is an error, since a typo would otherwise
silently drop the section it was meant to fill):

    title: Pakistan                        # display name; default: the AOI, title-cased
    composition_page: pakistan_atlas_composition.html   # sibling page, linked if given
    cities:                                # map annotations, [name, lon, lat]
      - [Karachi, 67.01, 24.86]
    calibration_boxes:                     # exhaustively mapped ground-truth quadrats
      - {name: Lahore DHA Phase V, stem: lahore_calib_6p61km2, status: rule1}
      # used: false = registered and declared, but no figure on the page uses it yet
      - {name: Al Wehdah, stem: al_wehdah_priority_calib_1km, status: rule1, used: false}
    confidence:                            # the "How confident should you be in this?" text
      ground_truth: "<p>...</p>"           # replaces the default ground-truth paragraph
      caveats: ["<b>...</b> ..."]          # extra <li>s under "what's outside the range"
      corroboration: "<p>...</p>"          # independent, non-satellite cross-checks
    layers:                                # extra map layers, listed under "More layers"
      - name: Transmission lines           # required; shown in the layer list and legend
        type: geojson                      # geojson | raster
        path: data/external/lines.geojson  # geojson: embedded into the page at build time
        # url: https://...                 # or fetched by the reader's browser (needs CORS);
        #                                  # raster: a {z}/{x}/{y} tile URL, or a WMS GetMap
        #                                  # URL with {bbox-epsg-3857} as its bbox
        attribution: "&copy; source"       # shown on the map and in exported PNGs
        color: "#9aa4b1"                   # geojson only; default: the page's --user colour
        visible: false                     # default false: the capacity map stays the subject
        opacity: 0.8                       # 0-1; default 1 (geojson), 0.75 (raster)
        minzoom: 0                         # raster only, optional
        maxzoom: 18
    validation:                            # the calibration tier, when it is a judgement
      score: silver                        # gold | silver | bronze; beats the derived tier
      note: "Register-checked above 400&nbsp;m&sup2;"   # replaces the badge's sub-line
      leads_checked:                       # a record: every lead in a lead file has a verdict
        made: "2026-10-31"                 # that file's `made` in configs/atlas_leads.json
        by: owner                          # who checked or declared them checked
        date: "2026-10-31"                 # when
        note: "..."                        # optional: how, where the verdicts are
      retrained_on_leads:                  # the flywheel has turned once
        leads: "2026-07-16"                # the lead file worked through, by its date
        share: 0.5                         # share of its leads >= 1 ha with a verdict (>= 1/3)
        blobs_share: 0.5                   # same for its blobs; default: `share`
        model: v16_combined_pakistan       # the localized model trained on that mapping;
                                           # absent while the retrain is still to come
        by: owner                          # who declared it
        date: "2026-11-01"                 # when
        note: "..."                        # optional: how many leads, which OSM pull
      glint_survey:                        # Gold: glint measured on the large installations
        survey: france                     # glint_pose_survey.py --name, or a summary.csv path
        eligible: 1612                     # installations >= 1 ha mapped in OpenStreetMap
        measured: 1490                     # of those, read on >= 10 clear scenes
        min_area_m2: 10000                 # the population's floor; default 10,000
        by: owner                          # who declared it
        date: "2026-11-19"                 # when
        note: "..."                        # optional: which OSM pull, census or sample
    start_here: yafi_pv2_calib_1km         # the candidate to map first, drawn as a star
    mapping_order:                         # candidates that lead the mapping order, in order
      - {stem: huth_s1w2_calib_2km, why: "One sentence: why this box comes here."}
      - al_bayda_s3w2_calib_2km            # a bare stem: placed, no sentence
    map_view: [-9.3, 35.1, 4.4, 43.8]      # [west, south, east, north] the map opens on
    region_min_part_km2: 1                 # region outlines leave out islands below this
    farm_ground_relevant: true             # small farm arrays matter here, not measured yet
    publish_cells_only: true               # publish ONLY the 0.1 degree cell capacity:
                                           # no leads, outlines, installation locations,
                                           # calibration areas, Propose control, pose
                                           # survey, data release, live OSM overlay or
                                           # Overpass query (Ukraine, owner 2026-12-17)

`map_view` frames the map where it opens, sets its height, and is where the reset button
returns. Without it the map frames the whole country with every unimaged cell. It is for a
country whose distant islands would otherwise shrink the mainland to a corner (Spain's
Canaries, Portugal's Azores and Madeira; owner, 2026-11-10): the islands stay on the map,
in every total and table, a pan away.

`region_min_part_km2` leaves the parts of a region's outline smaller than this many km²
(geodesic) out of the page, for a country whose boundary file draws every islet: Canada's
holds about 176,000, which made its outlines 14.6 MB of a 13.7 MB page. It changes the
drawing only; every cell, total and table keeps its islands. Without it every part is drawn.

`farm_ground_relevant` marks a country where small ground-mounted arrays beside fields
(solar pumps and the like, below 400 m²) matter but the farm ground-PV detector has not run.
A page names farm ground PV only where the detector ran, where farm calibration areas are
mapped (`_farm_calib_`), or where this key is set, the last two as "not measured";
everywhere else no surface mentions it (owner, 2026-12-17). It is for a country with no farm
area mapped yet, and reaches the page through `totals.small_ground_status.relevant`, so it
takes effect at the next build.

`publish_cells_only` is an owner's publication rule for a whole country (Ukraine,
2026-12-17: "don't publish for this country any leads or high resolving data and locations
of individual panels. The datasets should only provide the 0.1 x 0.1 degree cell capacity").
The page keeps the map, the per-cell table with its CSV and GeoParquet, and the national and
regional totals, and drops everything finer: the calibration areas and their fetched
GeoJSON, the Propose control, the pose survey, the data-release downloads, the live
OpenStreetMap overlay and the Overpass query, and every lead, outline and ground-PV release
card. `atlas.build_evidence_atlas` gates those surfaces on the flag and marks the page's
data block `publish_cells_only` so the template's script gates the map controls too;
`scripts/release_leads.py`, `scripts/release_polygons.py` and
`scripts/publish_calibration_areas.py` refuse the AOI outright.

`start_here` names a candidate (`candidate_quadrats/<stem>_candidate.geojson`) when which
one to map first is a judgement. `scripts/publish_calibration_areas.py` ranks it first and
stars it, on any atlas; without it an atlas gets a star, its first by rule, only where
roofclf or groundclf is unmeasured. Once the box is registered the star moves on to the next
in the ranking by itself. `start_here: none` keeps the mapping order and stars nothing, for
a country where no box should be singled out (Yemen, owner, 2026-10-31).

`mapping_order` lists candidates that lead the mapping order, in that order, ahead of the
ranking `scripts/publish_calibration_areas.py` gives the rest (`start_here`, if set, still
goes first). It records a judgement about what the next mapped boxes should measure, which
the default ranking (random town boxes, then start-here, then sampled boxes densest first)
cannot know: Yemen's second wave of random boxes, sparsest first, where the level's spread
lies (2026-12-03). An entry's `why` is the sentence the area's popup gives for its place;
on the starred box it replaces the built-in reason. A listed stem since registered drops out
and the order moves on; a stem that is neither a candidate nor registered is an error.

`validation` exists for the cases `atlas.derive_validation_score` cannot judge from files on
disk. Gold is one, and can only be set here or by `--validation-score`: it needs people to
have checked the rooftop classifier by random validation and point data inspection (owner,
2026-11-02), so the derivation stops at Silver. `note` says why a country stops where it
does: Germany's small-installation half fails its own register check (2026-10-22), and
Pakistan's has not been checked by people yet. An explicit `--validation-score` on `earthpv
atlas` still wins over this.

`validation.retrained_on_leads` is the other half of Silver and Gold (owner, 2026-11-01): the
leads have been mapped in OpenStreetMap to localize the model. At least a third
(`atlas.LEAD_SHARE_MIN`) of a lead file's leads of 1 ha and up (`atlas.LEAD_RULE_MIN_M2`; the
large installation review) and of its blobs (the solar farm review) have a human verdict (the
real ones mapped, the rest judged not solar; owner, 2026-11-19, when smaller leads stopped
reaching mappers), and the localized model was trained again on
the OpenStreetMap solar that includes that mapping. Like a quadrat's Rule-1 status it is a
declaration, not something code can derive. It names the lead file, the shares and the new
model, and once declared it stays true: "at least once" does not expire with a new lead
file. Without it `atlas.resolve_validation_badge` shows Bronze whatever the tier earned
(`atlas.leads_retrained`). Declared without `model`, it records the leads worked through and
the retrain still to come: the page stays Bronze, and its badge and banner name the retrain
as what is missing.

`validation.glint_survey` is Gold's third requirement (owner, 2026-11-19): solar glint
measured from space on a share of the country's installations of 1 ha and more mapped in
OpenStreetMap (`atlas.glint_required`: a third, never fewer than 100 or all where there are
fewer, 1,000 where a third would be more). scripts/glint_coverage.py computes `eligible` and
`measured` from a survey and prints the block. Without it a Gold page shows Silver
(`atlas.glint_surveyed`); like `retrained_on_leads` it does not lapse.

`quality` says, for a check of the page's quality checklist (`earthpv.quality.CHECKS`), what
no file on record can: `{<check>: {status, note}}`, with `status` one of done, warn, partial,
todo or na and `note` the HTML the row shows. It replaces the row the checklist would derive,
so keep it to facts the pipeline cannot read, such as how a country run before the held-out
rule got its model:

    quality:
      model: {status: partial, note: "A general model; ..."}

`validation.leads_checked` records that every lead in the country's current lead file has a
human verdict, naming the file by its `made` date; the Downloads card says so. From
2026-10-31 to 2026-11-01 it was a requirement of Silver and Gold.

`status` is the quadrat's completeness declaration, not something code can derive:
"rule1" = every visible panel mapped (so its no-PV buildings are trustworthy negatives),
"corroborated" = a visual pass supports the count without asserting completeness,
"suspect" = needs re-verification. See `docs/methods/calibration-quadrats.md`.

`used` (default true) says whether the page's figures draw on the area. A box is drawn on
the map either way, but the confidence section only claims ground truth for boxes in use:
Yemen's first area (2026-10-23) was registered before any classifier was fitted to it, and
the default prose would otherwise have told readers the page's accuracy checks rested on it.
"""

from __future__ import annotations

import functools
import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

CONFIG_DIR = Path("configs/atlas")
# `start_here: none`: rank the candidates, star none of them.
NO_STAR = "none"

_TOP_KEYS = {"title", "composition_page", "cities", "calibration_boxes", "confidence", "layers",
             "validation", "start_here", "mapping_order", "map_view", "quality",
             "small_rooftop", "region_min_part_km2", "farm_ground_relevant",
             "publish_cells_only"}
# How the rooftop estimate below 400 m2 is made: roofclf's scores (the default), or
# `roof_area`, the roof area of a building-size band at a constant fitted against a register,
# with no classifier (Germany since 2026-09-13, docs/results/germany.md).
SMALL_ROOFTOP_METHODS = ("roofclf", "roof_area")
_SMALL_ROOFTOP_KEYS = {"method", "roof_m2", "kwp_per_m2", "register", "constant_per"}
# The checks of an atlas's quality checklist (`earthpv.quality.CHECKS`, same ids), which a
# config's `quality` block may state where no file records them.
QUALITY_CHECKS = ("model", "imagery", "precision", "plausibility", "osm", "ground_truth",
                  "leads", "blobs", "large_review", "leads_mapped", "retrained", "small",
                  "small_holds", "roofclf_checked", "glint", "official")
_QUALITY_STATUS = {"done", "warn", "partial", "todo", "na"}
_VALIDATION_KEYS = {"score", "note", "leads_checked", "retrained_on_leads", "glint_survey"}
_GLINT_KEYS = {"survey", "eligible", "measured", "min_area_m2", "by", "date", "note"}
_LEADS_CHECKED_KEYS = {"made", "by", "date", "note"}
_RETRAINED_KEYS = {"leads", "share", "blobs_share", "model", "by", "date", "note"}
_SCORES = {"gold", "silver", "bronze"}
_CONFIDENCE_KEYS = {"ground_truth", "caveats", "corroboration"}
_BOX_KEYS = {"name", "stem", "status", "used"}
_BOX_STATUS = {"rule1", "corroborated", "suspect"}
_LAYER_KEYS = {"name", "type", "path", "url", "attribution", "color", "visible", "opacity",
               "minzoom", "maxzoom"}
_LAYER_TYPES = {"geojson", "raster"}


@dataclass(frozen=True)
class AtlasConfig:
    """What one country supplies to the shared atlas template."""

    aoi: str
    title: str
    composition_page: str = ""
    cities: tuple = ()
    calibration_boxes: tuple = ()
    ground_truth: str = ""
    caveats: tuple = ()
    corroboration: str = ""
    layers: tuple = ()
    validation_score: str = ""
    validation_note: str = ""
    # `validation.leads_checked`: the lead file (by its manifest `made` date) whose every
    # lead has a human verdict, who checked it, when, and how. Empty: not checked.
    leads_checked_made: str = ""
    leads_checked_by: str = ""
    leads_checked_date: str = ""
    leads_checked_note: str = ""
    # `validation.retrained_on_leads`: a lead file, the share of its leads and of its blobs
    # with a human verdict, and the localized model retrained on that mapping. Empty: not yet.
    retrained_leads: str = ""
    retrained_share: float | None = None
    retrained_blobs_share: float | None = None
    retrained_model: str = ""
    retrained_by: str = ""
    retrained_date: str = ""
    retrained_note: str = ""
    # `validation.glint_survey`: a glint survey of the large installations, how many were
    # eligible and how many measured (Gold, owner 2026-11-19). Empty: not yet.
    glint_survey: str = ""
    glint_eligible: int | None = None
    glint_measured: int | None = None
    glint_min_area_m2: float | None = None
    glint_by: str = ""
    glint_date: str = ""
    glint_note: str = ""
    start_here: str = ""
    # `mapping_order`: (stem, why) pairs that lead the candidates' mapping order, in order;
    # `why` (may be empty) is the sentence the area's popup gives for its place.
    mapping_order: tuple = ()
    # `map_view`: [west, south, east, north] the map opens on; empty: the whole country.
    map_view: tuple = ()
    # `region_min_part_km2`: region outline parts below this area are not drawn; None: all.
    region_min_part_km2: float | None = None
    # `farm_ground_relevant`: small farm arrays below 400 m2 matter here and are not measured
    # yet, so the page says "not measured"; False: the page names farm ground PV only where
    # the detector ran or farm calibration areas are mapped.
    farm_ground_relevant: bool = False
    # `publish_cells_only`: the owner's rule for a country whose atlas publishes ONLY the
    # 0.1 degree cell capacity (the map, the cell CSV and GeoParquet, the national and
    # regional totals) and nothing finer -- no mapping leads, no outlines, no location of
    # any single installation, no calibration areas, no Propose control, no pose survey,
    # no data release, no live OpenStreetMap overlay or Overpass query (Ukraine, owner
    # 2026-12-17). The builder gates every one of those surfaces on this flag, and
    # scripts/release_leads.py, release_polygons.py and publish_calibration_areas.py
    # refuse the AOI.
    publish_cells_only: bool = False
    # `quality`: (check, status, note) rows the quality checklist takes from the config.
    quality: tuple = ()
    # `small_rooftop`: how the rooftop estimate below 400 m2 is made. `roof_area` also names
    # the roof band it prices (m2), its kWp per m2 of roof and the register that constant
    # was fitted against; the page and the composition note describe the method from these.
    # With `constant_per` (the UK's nations) `kwp_per_m2` is {region: constant}.
    small_rooftop_method: str = "roofclf"
    small_rooftop_roof_m2: tuple = ()
    small_rooftop_kwp_per_m2: float | dict | None = None
    small_rooftop_register: str = ""
    small_rooftop_constant_per: str = ""

    # Kept so a caller can tell "this country has no config" from "this country has a
    # config that supplies nothing", which read the same otherwise and mean different
    # things when a section comes out missing.
    path: Path | None = field(default=None, compare=False)


def _fail(aoi: str, msg: str) -> None:
    raise ValueError(f"configs/atlas/{aoi}.yaml: {msg}")


def publishes_cells_only(aoi: str) -> bool:
    """True when the AOI's atlas config sets `publish_cells_only` (owner, 2026-12-17,
    Ukraine): the country publishes only its 0.1 degree cell capacity, so the release
    surfaces -- lead files, outline files, calibration areas, the OSM lifecycle layer --
    refuse it. Named as a function so scripts can ask without loading the whole config."""
    return load(aoi).publish_cells_only


def _parse_map_view(aoi: str, raw) -> tuple:
    """`map_view` as (west, south, east, north) in degrees, or () when absent."""
    if raw is None:
        return ()
    if (not isinstance(raw, list) or len(raw) != 4
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in raw)):
        _fail(aoi, "`map_view` must be [west, south, east, north] in degrees")
    w, s, e, n = (float(v) for v in raw)
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        _fail(aoi, f"`map_view` {raw} is not a box: need west < east and south < north")
    return (w, s, e, n)


def _parse_min_part(aoi: str, raw) -> float | None:
    """`region_min_part_km2` as a positive number of km², or None when absent."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw <= 0:
        _fail(aoi, "`region_min_part_km2` must be a positive number of km²")
    return float(raw)


def _parse_flag(aoi: str, key: str, raw) -> bool:
    """A yes/no key as a bool, False when absent."""
    if raw is None:
        return False
    if not isinstance(raw, bool):
        _fail(aoi, f"`{key}` must be true or false")
    return raw


def _parse_mapping_order(aoi: str, raw) -> tuple:
    """`mapping_order` as ((stem, why), ...); each entry a stem or {stem, why}."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        _fail(aoi, "`mapping_order` must be a list of stems or {stem, why} entries")
    out, seen = [], set()
    for e in raw:
        if isinstance(e, str):
            e = {"stem": e}
        if not isinstance(e, dict) or not isinstance(e.get("stem"), str) or set(e) - {"stem", "why"}:
            _fail(aoi, f"`mapping_order` entry {e!r} must be a stem or {{stem, why}}")
        stem, why = e["stem"].strip(), str(e.get("why") or "").strip()
        if stem in seen:
            _fail(aoi, f"`mapping_order` lists {stem!r} twice")
        seen.add(stem)
        out.append((stem, " ".join(why.split())))
    return tuple(out)


def _parse_small_rooftop(aoi: str, raw) -> dict:
    """`small_rooftop` as the AtlasConfig fields it fills; roofclf when absent."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _fail(aoi, "`small_rooftop` must be a mapping")
    unknown = set(raw) - _SMALL_ROOFTOP_KEYS
    if unknown:
        _fail(aoi, f"unknown small_rooftop key(s) {sorted(unknown)}; "
                   f"expected {sorted(_SMALL_ROOFTOP_KEYS)}")
    method = raw.get("method", "roofclf")
    if method not in SMALL_ROOFTOP_METHODS:
        _fail(aoi, f"`small_rooftop.method` must be one of {list(SMALL_ROOFTOP_METHODS)}")
    if method == "roofclf":
        if set(raw) - {"method"}:
            _fail(aoi, "`small_rooftop` takes `roof_m2`, `kwp_per_m2`, `register` and "
                       "`constant_per` only with `method: roof_area`")
        return {}
    band, kwp, register = raw.get("roof_m2"), raw.get("kwp_per_m2"), raw.get("register")
    if (not isinstance(band, list) or len(band) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in band)
            or not 0 <= band[0] < band[1]):
        _fail(aoi, "`small_rooftop.roof_m2` must be [smallest, largest] roof in m2")
    per = raw.get("constant_per")
    if per is not None and (not isinstance(per, str) or not per.strip()):
        _fail(aoi, "`small_rooftop.constant_per` must name the regions the constant varies by")

    def _rate(v) -> bool:
        return not isinstance(v, bool) and isinstance(v, (int, float)) and 0 < v < 1

    if per:
        # One constant per region (scripts/sub400_band.py fit with the register entry's
        # `constant_per`): {region: kWp per m2}.
        if (not isinstance(kwp, dict) or not kwp
                or not all(isinstance(k, str) and _rate(v) for k, v in kwp.items())):
            _fail(aoi, "with `constant_per`, `small_rooftop.kwp_per_m2` must map each region "
                       "to kWp per m2 of roof, between 0 and 1")
        kwp = {k: float(v) for k, v in kwp.items()}
    else:
        if not _rate(kwp):
            _fail(aoi, "`small_rooftop.kwp_per_m2` must be kWp per m2 of roof, between 0 and 1 "
                       "(or a mapping per region with `constant_per`)")
        kwp = float(kwp)
    if not isinstance(register, str) or not register.strip():
        _fail(aoi, "`small_rooftop.register` must name the register the constant was fitted on")
    return {"small_rooftop_method": method,
            "small_rooftop_roof_m2": (float(band[0]), float(band[1])),
            "small_rooftop_kwp_per_m2": kwp,
            "small_rooftop_register": register.strip(),
            "small_rooftop_constant_per": (per or "").strip()}


def _parse_cities(aoi: str, raw) -> tuple:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        _fail(aoi, "`cities` must be a list of [name, lon, lat]")
    out = []
    for entry in raw:
        if not isinstance(entry, (list, tuple)) or len(entry) != 3:
            _fail(aoi, f"city {entry!r} must be [name, lon, lat]")
        name, lon, lat = entry
        try:
            lon, lat = float(lon), float(lat)
        except (TypeError, ValueError):
            _fail(aoi, f"city {name!r} has a non-numeric coordinate")
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            _fail(aoi, f"city {name!r} is at {lon},{lat}, which is not a lon/lat pair")
        out.append([str(name), lon, lat])
    return tuple(out)


def _parse_quality(aoi: str, raw) -> tuple:
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        _fail(aoi, "`quality` must be a mapping of check -> {status, note}")
    out = []
    for check, entry in raw.items():
        if check not in QUALITY_CHECKS:
            _fail(aoi, f"quality check {check!r} is not one of {list(QUALITY_CHECKS)}")
        if not isinstance(entry, dict) or set(entry) - {"status", "note"}:
            _fail(aoi, f"quality.{check} must be a mapping of `status` and `note`")
        if entry.get("status") not in _QUALITY_STATUS:
            _fail(aoi, f"quality.{check}.status must be one of {sorted(_QUALITY_STATUS)}")
        if not str(entry.get("note") or "").strip():
            _fail(aoi, f"quality.{check} needs a `note`")
        out.append((check, entry["status"], " ".join(str(entry["note"]).split())))
    return tuple(out)


def _parse_boxes(aoi: str, raw) -> tuple:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        _fail(aoi, "`calibration_boxes` must be a list of {name, stem, status}")
    out = []
    for entry in raw:
        if not isinstance(entry, dict):
            _fail(aoi, f"calibration box {entry!r} must be a mapping")
        unknown = set(entry) - _BOX_KEYS
        if unknown:
            _fail(aoi, f"calibration box {entry.get('stem')!r} has unknown key(s) "
                       f"{sorted(unknown)}; expected {sorted(_BOX_KEYS)}")
        if not entry.get("name") or not entry.get("stem"):
            _fail(aoi, f"calibration box {entry!r} needs both `name` and `stem`")
        status = entry.get("status", "corroborated")
        if status not in _BOX_STATUS:
            _fail(aoi, f"calibration box {entry['stem']!r} has status {status!r}; "
                       f"expected one of {sorted(_BOX_STATUS)}")
        used = entry.get("used", True)
        if not isinstance(used, bool):
            _fail(aoi, f"calibration box {entry['stem']!r}: `used` must be true or false")
        out.append({"name": str(entry["name"]), "stem": str(entry["stem"]),
                    "status": status, "used": used})
    stems = [b["stem"] for b in out]
    dupes = sorted({s for s in stems if stems.count(s) > 1})
    if dupes:
        _fail(aoi, f"calibration box stem(s) listed twice: {dupes}")
    return tuple(out)


def _parse_layers(aoi: str, raw) -> tuple:
    """Validate `layers:`. Files are only checked for existence here; `atlas` embeds them.

    A layer is configuration, not pipeline output: it never enters a capacity figure and
    the page lists it under "More layers", off by default unless `visible: true`.
    """
    if raw is None:
        return ()
    if not isinstance(raw, list):
        _fail(aoi, "`layers` must be a list of mappings")
    out = []
    for entry in raw:
        if not isinstance(entry, dict):
            _fail(aoi, f"layer {entry!r} must be a mapping")
        name = entry.get("name")
        unknown = set(entry) - _LAYER_KEYS
        if unknown:
            _fail(aoi, f"layer {name!r} has unknown key(s) {sorted(unknown)}; "
                       f"expected {sorted(_LAYER_KEYS)}")
        if not name:
            _fail(aoi, f"layer {entry!r} needs a `name`")
        kind = entry.get("type", "geojson")
        if kind not in _LAYER_TYPES:
            _fail(aoi, f"layer {name!r} has type {kind!r}; expected one of {sorted(_LAYER_TYPES)}")
        path, url = entry.get("path"), entry.get("url")
        if kind == "geojson" and bool(path) == bool(url):
            _fail(aoi, f"geojson layer {name!r} needs exactly one of `path` or `url`")
        if kind == "raster":
            if path or not url:
                _fail(aoi, f"raster layer {name!r} needs a tile `url` and no `path`")
            if "{z}" not in url and "{bbox-epsg-3857}" not in url:
                _fail(aoi, f"raster layer {name!r}: url needs {{z}}/{{x}}/{{y}} or "
                           "{bbox-epsg-3857}")
        if url and not str(url).startswith(("https://", "http://")):
            _fail(aoi, f"layer {name!r}: url must be http(s)")
        if path and not Path(path).exists():
            _fail(aoi, f"layer {name!r}: {path} does not exist")
        color = entry.get("color")
        if color is not None and not (isinstance(color, str) and color.startswith("#")
                                      and len(color) in (4, 7)):
            _fail(aoi, f"layer {name!r}: color must be a #rgb or #rrggbb hex string")
        opacity = entry.get("opacity")
        if opacity is not None and not (isinstance(opacity, (int, float)) and 0 < opacity <= 1):
            _fail(aoi, f"layer {name!r}: opacity must be in (0, 1]")
        out.append({k: entry[k] for k in _LAYER_KEYS if k in entry} | {"type": kind})
    names = [layer["name"] for layer in out]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        _fail(aoi, f"layer name(s) listed twice: {dupes}")
    return tuple(out)


@functools.lru_cache(maxsize=None)
def load(aoi: str, config_dir: Path = CONFIG_DIR) -> AtlasConfig:
    """Read `<config_dir>/<aoi>.yaml`, or return an empty config if there is none.

    A missing file is normal and not a warning: it is what a country looks like before
    anyone has written its page-specific content, and every section it would fill is
    optional by construction. A file that exists but cannot be parsed IS an error --
    silently serving a country the empty config is how the template came to ship another
    country's text in the first place.
    """
    default_title = aoi.replace("_", " ").title()
    path = Path(config_dir) / f"{aoi}.yaml"
    if not path.exists():
        return AtlasConfig(aoi=aoi, title=default_title)

    import yaml

    raw = yaml.safe_load(path.read_text()) or {}
    if not isinstance(raw, dict):
        _fail(aoi, "top level must be a mapping")
    unknown = set(raw) - _TOP_KEYS
    if unknown:
        _fail(aoi, f"unknown key(s) {sorted(unknown)}; expected {sorted(_TOP_KEYS)}")

    conf = raw.get("confidence") or {}
    if not isinstance(conf, dict):
        _fail(aoi, "`confidence` must be a mapping")
    unknown = set(conf) - _CONFIDENCE_KEYS
    if unknown:
        _fail(aoi, f"unknown confidence key(s) {sorted(unknown)}; "
                   f"expected {sorted(_CONFIDENCE_KEYS)}")
    caveats = conf.get("caveats") or []
    if not isinstance(caveats, list) or any(not isinstance(c, str) for c in caveats):
        _fail(aoi, "`confidence.caveats` must be a list of HTML strings")

    val = raw.get("validation") or {}
    if not isinstance(val, dict):
        _fail(aoi, "`validation` must be a mapping")
    unknown = set(val) - _VALIDATION_KEYS
    if unknown:
        _fail(aoi, f"unknown validation key(s) {sorted(unknown)}; "
                   f"expected {sorted(_VALIDATION_KEYS)}")
    score = str(val.get("score") or "").strip().lower()
    if score and score not in _SCORES:
        _fail(aoi, f"validation.score {score!r} is not one of {sorted(_SCORES)}")
    checked = val.get("leads_checked") or {}
    if not isinstance(checked, dict):
        _fail(aoi, "`validation.leads_checked` must be a mapping")
    unknown = set(checked) - _LEADS_CHECKED_KEYS
    if unknown:
        _fail(aoi, f"unknown validation.leads_checked key(s) {sorted(unknown)}; "
                   f"expected {sorted(_LEADS_CHECKED_KEYS)}")
    if checked and not all(checked.get(k) for k in ("made", "by", "date")):
        _fail(aoi, "`validation.leads_checked` needs `made`, `by` and `date`")
    retrained = val.get("retrained_on_leads") or {}
    if not isinstance(retrained, dict):
        _fail(aoi, "`validation.retrained_on_leads` must be a mapping")
    unknown = set(retrained) - _RETRAINED_KEYS
    if unknown:
        _fail(aoi, f"unknown validation.retrained_on_leads key(s) {sorted(unknown)}; "
                   f"expected {sorted(_RETRAINED_KEYS)}")
    # No `model` yet: the leads are worked through and the retrain is still to come, which
    # `atlas.lead_rule_gaps` reports as the one gap left (Germany, 2026-11-13).
    if retrained and not all(retrained.get(k) for k in ("leads", "by", "date")):
        _fail(aoi, "`validation.retrained_on_leads` needs `leads`, `by` and `date`")
    shares = {}
    for k in ("share", "blobs_share"):
        v = retrained.get(k)
        if v is None:
            shares[k] = None
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
            _fail(aoi, f"`validation.retrained_on_leads.{k}` must be a share between 0 and 1")
        shares[k] = float(v)
    glint = val.get("glint_survey") or {}
    if not isinstance(glint, dict):
        _fail(aoi, "`validation.glint_survey` must be a mapping")
    unknown = set(glint) - _GLINT_KEYS
    if unknown:
        _fail(aoi, f"unknown validation.glint_survey key(s) {sorted(unknown)}; "
                   f"expected {sorted(_GLINT_KEYS)}")
    if glint and not all(glint.get(k) not in (None, "") for k in
                         ("survey", "eligible", "measured", "by", "date")):
        _fail(aoi, "`validation.glint_survey` needs `survey`, `eligible`, `measured`, `by` "
                   "and `date`")
    for k in ("eligible", "measured"):
        v = glint.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
            _fail(aoi, f"`validation.glint_survey.{k}` must be a count")
    if glint and glint["measured"] > glint["eligible"]:
        _fail(aoi, "`validation.glint_survey.measured` exceeds `eligible`")
    floor = glint.get("min_area_m2")
    if floor is not None and (isinstance(floor, bool) or not isinstance(floor, (int, float))):
        _fail(aoi, "`validation.glint_survey.min_area_m2` must be a number")

    return AtlasConfig(
        aoi=aoi,
        title=str(raw.get("title") or default_title),
        composition_page=str(raw.get("composition_page") or ""),
        cities=_parse_cities(aoi, raw.get("cities")),
        calibration_boxes=_parse_boxes(aoi, raw.get("calibration_boxes")),
        ground_truth=str(conf.get("ground_truth") or "").strip(),
        caveats=tuple(c.strip() for c in caveats),
        corroboration=str(conf.get("corroboration") or "").strip(),
        layers=_parse_layers(aoi, raw.get("layers")),
        validation_score=score,
        validation_note=str(val.get("note") or "").strip(),
        leads_checked_made=str(checked.get("made") or "").strip(),
        leads_checked_by=str(checked.get("by") or "").strip(),
        leads_checked_date=str(checked.get("date") or "").strip(),
        leads_checked_note=str(checked.get("note") or "").strip(),
        retrained_leads=str(retrained.get("leads") or "").strip(),
        retrained_share=shares["share"],
        retrained_blobs_share=shares["blobs_share"],
        retrained_model=str(retrained.get("model") or "").strip(),
        retrained_by=str(retrained.get("by") or "").strip(),
        retrained_date=str(retrained.get("date") or "").strip(),
        retrained_note=str(retrained.get("note") or "").strip(),
        glint_survey=str(glint.get("survey") or "").strip(),
        glint_eligible=glint.get("eligible"),
        glint_measured=glint.get("measured"),
        glint_min_area_m2=float(floor) if floor is not None else None,
        glint_by=str(glint.get("by") or "").strip(),
        glint_date=str(glint.get("date") or "").strip(),
        glint_note=str(glint.get("note") or "").strip(),
        start_here=str(raw.get("start_here") or "").strip(),
        mapping_order=_parse_mapping_order(aoi, raw.get("mapping_order")),
        map_view=_parse_map_view(aoi, raw.get("map_view")),
        region_min_part_km2=_parse_min_part(aoi, raw.get("region_min_part_km2")),
        farm_ground_relevant=_parse_flag(aoi, "farm_ground_relevant",
                                         raw.get("farm_ground_relevant")),
        publish_cells_only=_parse_flag(aoi, "publish_cells_only",
                                       raw.get("publish_cells_only")),
        quality=_parse_quality(aoi, raw.get("quality")),
        **_parse_small_rooftop(aoi, raw.get("small_rooftop")),
        path=path,
    )
