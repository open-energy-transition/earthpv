#!/usr/bin/env python
"""Regional atlases: set up every country a region still lacks, run them, combine them.

A regional atlas is one file, `configs/combined/<region>.yaml` (EuropePV is
`configs/combined/europe.yaml`): its `members`, each either a country whose evidence atlas
already exists or one carrying a `setup:` block (iso3, iso2, Geofabrik region(s), wave). This
script takes such a file from nothing to a combined page, reusing the country machinery:

    python scripts/regional_atlas.py status europe
    python scripts/regional_atlas.py setup  europe --wave 1
    python scripts/regional_atlas.py prep   europe --wave 1     # launches one systemd unit
    python scripts/regional_atlas.py queue  europe              # launches the country queue
    python scripts/regional_atlas.py build  europe              # earthpv combine-atlas

`setup` (idempotent, no network beyond geoBoundaries) writes for each new member:
  * its AOI block in configs/aoi.yaml: bbox from geoBoundaries ADM0, `grid_origin` snapped to
    the global 0.1 degree lattice, `division.iso3`, the region's `compose_window`,
    `cell_selection: duckdb`, empty `val_tiles` (scripts/pick_val_region.py fills them);
  * the localized-ResNet training config `configs/terramind_pv_v<NN>r_resnet50_<aoi>.yaml`
    (owner, 2026-11-19: every new atlas trains a ResNet-50; the United Kingdom's recipe, next
    free version number), which `run_country_compute.sh`'s generic case picks up;
  * `configs/atlas/<aoi>.yaml` (title; `prep` adds the cities from the extract);
  * links `data/{composites,chips,predictions}/<aoi>` and `data/models/<tag>` onto the bulk
    disks (`setup_defaults.composites_root`/`data_root`; never aidisc, CLAUDE.md), except
    chips under `chips_root: local`, which stay a real directory in data/chips (aidisc's
    NVMe: training reads them at random, which the SD card is slow at);
  * its row in `configs/queue/<region>.rows`, which `run_country_queue.sh` reads, with the
    Geofabrik region as seventh field so its labels come from the extract.

`prep` runs `scripts/prepare_country_vida.sh` (VIDA + OSM fill + the Geofabrik extract), then
the cities and the per-cell building counts, member by member in queue order, as one unit
(`earthpv-<region>-prep`); the queue waits for each country's VIDA link by itself. `queue`
starts `run_country_queue.sh` limited to the region's new members (QUEUE_ONLY), which shares
the network lane and the GPU with every other queue instance. `--name` gives a later batch its
own unit (`earthpv-<region>-<name>-queue`, `-prep`) beside one still running.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
os.chdir(REPO)

AOI_YAML = REPO / "configs" / "aoi.yaml"
RESNET_TEMPLATE = REPO / "configs" / "terramind_pv_v49r_resnet50_united_kingdom.yaml"
QUEUE_DIR = REPO / "configs" / "queue"
QMARK = REPO / "data" / "country_queue_markers"
PY = REPO / ".pixi" / "envs" / "default" / "bin" / "python"


# ------------------------------------------------------------------------------ config

def region_path(region: str) -> Path:
    p = Path(region)
    return p if p.suffix == ".yaml" else REPO / "configs" / "combined" / f"{region}.yaml"


def load_region(region: str) -> dict:
    import yaml

    cfg = yaml.safe_load(region_path(region).read_text())
    cfg.setdefault("setup_defaults", {})
    return cfg


def new_members(cfg: dict, wave: int | None = None, only: list[str] | None = None) -> list:
    """(aoi, spec) for members with a `setup:` block, in wave then file order."""
    rows = [(aoi, spec) for aoi, spec in cfg["members"].items()
            if isinstance(spec, dict) and spec.get("setup")]
    if wave is not None:
        rows = [r for r in rows if int(r[1]["setup"].get("wave", 1)) == wave]
    if only:
        rows = [r for r in rows if r[0] in only]
    return sorted(rows, key=lambda r: int(r[1]["setup"].get("wave", 1)))


def aoi_blocks() -> dict:
    import yaml

    return yaml.safe_load(AOI_YAML.read_text()).get("aois") or {}


def model_config(aoi: str) -> Path | None:
    hits = sorted(REPO.glob(f"configs/terramind_pv_v*r_resnet50_{aoi}.yaml"))
    return hits[-1] if hits else None


def model_tag(aoi: str) -> str | None:
    c = model_config(aoi)
    return c.stem.removeprefix("terramind_pv_") if c else None


def next_version() -> int:
    """One above every model version used anywhere: configs, model dirs, compute cases."""
    seen = set()
    for p in list(REPO.glob("configs/terramind_pv_v*.yaml")) + list((REPO / "data" / "models").glob("v*")):
        m = re.match(r"(?:terramind_pv_)?v(\d+)", p.name)
        if m:
            seen.add(int(m.group(1)))
    for m in re.finditer(r"MODEL_TAG=v(\d+)", (REPO / "scripts" / "run_country_compute.sh").read_text()):
        seen.add(int(m.group(1)))
    return max(seen) + 1


# ------------------------------------------------------------------------------ setup

def adm0_bbox(iso3: str) -> tuple[float, float, float, float]:
    """The country's bounding box from geoBoundaries ADM1 (the union compose clips to), rounded
    outward to 0.1 degree."""
    from earthpv.density import fetch_geoboundaries

    g = fetch_geoboundaries(iso3, "ADM1")
    if g is None:
        g = fetch_geoboundaries(iso3, "ADM0")
    if g is None:
        raise SystemExit(f"{iso3}: geoBoundaries has neither ADM1 nor ADM0")
    minx, miny, maxx, maxy = g.to_crs("EPSG:4326").total_bounds
    f = lambda v: math.floor(v * 10) / 10  # noqa: E731
    c = lambda v: math.ceil(v * 10) / 10   # noqa: E731
    return f(minx), f(miny), c(maxx), c(maxy)


AOI_TEMPLATE = """
  # {date} ({region} regional atlas, scripts/regional_atlas.py setup): {label}, national, on
  # the localized-ResNet chain (run_country_compute.sh's generic case, {tag}). bbox from
  # geoBoundaries {iso3} ADM1; labels from the Geofabrik extract ({geofabrik}).
  {aoi}:
    bbox: [{minx}, {miny}, {maxx}, {maxy}]
    division: {{ name: {label}, country: {iso2}, subtype: country, iso3: {iso3} }}
    # On the global 0.1 degree lattice (earthpv.global_grid), so this country's cells are
    # global cells and its atlas combines with its neighbours' without re-binning. Never
    # change it once compose has run: it names every cell.
    grid_origin: [{gx}, {gy}]
    compose_window: ["{w0}", "{w1}"]
    cell_selection: duckdb
    # Filled by scripts/pick_val_region.py --write, which only writes into an empty list.
    val_tiles: []
"""


def add_aoi_block(aoi: str, spec: dict, cfg: dict, tag: str) -> bool:
    """Insert the AOI block before the top-level `seasons:` block, written atomically (a
    running queue re-reads configs/aoi.yaml every tick)."""
    import datetime as dt

    import yaml

    from earthpv.global_grid import snap_down

    if aoi in aoi_blocks():
        return False
    s = spec["setup"]
    minx, miny, maxx, maxy = adm0_bbox(s["iso3"])
    gx, gy = snap_down(minx, miny)
    w0, w1 = s.get("compose_window") or cfg["setup_defaults"]["compose_window"]
    block = AOI_TEMPLATE.format(
        date=dt.date.today().isoformat(), region=cfg["name"], label=spec.get("label", aoi),
        tag=tag, iso3=s["iso3"], iso2=s["iso2"], geofabrik=s["geofabrik"], aoi=aoi,
        minx=minx, miny=miny, maxx=maxx, maxy=maxy, gx=gx, gy=gy, w0=w0, w1=w1)
    text = AOI_YAML.read_text()
    marker = "\nseasons:"
    if marker not in text:
        raise SystemExit(f"{AOI_YAML}: no top-level `seasons:` block to insert before")
    head, tail = text.split(marker, 1)
    new = head.rstrip("\n") + "\n" + block + marker + tail
    parsed = yaml.safe_load(new)
    if aoi not in (parsed.get("aois") or {}):
        raise SystemExit(f"{aoi}: the insert did not parse as an AOI")
    tmp = AOI_YAML.with_name(".aoi.yaml.tmp")
    tmp.write_text(new)
    tmp.replace(AOI_YAML)
    return True


def write_model_config(aoi: str, label: str, version: int) -> Path:
    text = RESNET_TEMPLATE.read_text()
    tag = f"v{version}r_resnet50_{aoi}"
    text = text.replace("The United Kingdom's localized", f"{label}'s localized")
    text = text.replace("the United Kingdom's own chips", f"{label}'s own chips")
    text = text.replace("combined_united_kingdom", f"combined_{aoi}")
    text = text.replace("v49r_resnet50_united_kingdom", tag)
    if "united_kingdom" in text or "United Kingdom" in text:
        raise SystemExit(f"{RESNET_TEMPLATE}: template text changed; update write_model_config")
    out = REPO / "configs" / f"terramind_pv_{tag}.yaml"
    out.write_text(text)
    return out


ATLAS_CONFIG = """# {label}'s evidence atlas content (src/earthpv/atlas_config.py for the schema).
#
# {label}, national, a member of the {region} regional atlas (configs/combined/{region}.yaml),
# set up {date} by scripts/regional_atlas.py. No calibration quadrats and no record-level
# register used yet, so the builder's default no-ground-truth text stands. The segmentation is
# a ResNet-50 localized on {label}'s own OpenStreetMap labels and ships only if it beats v28 on
# a held-out region (results/{aoi}_checkpoint_decision.json records which one did). Numbers
# belong in docs/results/{aoi}.md; nothing here quotes a figure a rebuild could change.

title: {label}
"""


def write_atlas_config(aoi: str, label: str, region: str) -> Path | None:
    import datetime as dt

    out = REPO / "configs" / "atlas" / f"{aoi}.yaml"
    if out.exists():
        return None
    out.write_text(ATLAS_CONFIG.format(label=label, region=region, aoi=aoi,
                                       date=dt.date.today().isoformat()))
    return out


def link(path: Path, target: Path) -> str:
    target.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        return "kept" if Path(os.readlink(path)).resolve() == target.resolve() else \
            f"EXISTS -> {os.readlink(path)} (left alone)"
    if path.exists():
        return "EXISTS as a real directory (left alone)"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(str(target) + "/")
    return "linked"


def queue_row(aoi: str, spec: dict, cfg: dict) -> str:
    s = spec["setup"]
    b = aoi_blocks()[aoi]["bbox"]
    # The Overpass tile grid, used only if the extract path ever fails: ~1.5 degree tiles.
    tiles = f"{max(1, math.ceil((b[2] - b[0]) / 1.5))}x{max(1, math.ceil((b[3] - b[1]) / 1.5))}"
    floor = s.get("min_buildings") or ""
    if floor == cfg["setup_defaults"].get("min_buildings", 1000):
        floor = ""
    gf = s["geofabrik"] if isinstance(s["geofabrik"], str) else ",".join(s["geofabrik"])
    # `compose_after: <aoi>` (setup block): the queue's sixth field, a country whose compose
    # must finish before this one's starts (labels may pull earlier).
    after = s.get("compose_after") or ""
    return f"{aoi}|{','.join(str(v) for v in b)}|{s['iso3']}|{tiles}|{floor}|{after}|{gf}"


def write_queue_rows(cfg: dict) -> Path:
    """Every set-up member of the region, in priority order (wave, then file order)."""
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    blocks = aoi_blocks()
    rows = [queue_row(a, s, cfg) for a, s in new_members(cfg) if a in blocks]
    out = QUEUE_DIR / f"{cfg['name']}.rows"
    head = (f"# Written by scripts/regional_atlas.py setup {cfg['name']} from "
            f"configs/combined/{cfg['name']}.yaml; do not edit by hand.\n"
            "# aoi | bbox | ISO3 | Overpass tiles | building floor | compose after | Geofabrik\n")
    tmp = out.with_name(f".{out.name}.tmp")
    tmp.write_text(head + "\n".join(rows) + "\n")
    tmp.replace(out)
    return out


def cmd_setup(a) -> int:
    cfg = load_region(a.region)
    d = cfg["setup_defaults"]
    comp_root, data_root = Path(d["composites_root"]), Path(d["data_root"])
    chips_root = d.get("chips_root") or str(data_root / "chips")
    for aoi, spec in new_members(cfg, a.wave, a.only):
        label = spec.get("label", aoi.replace("_", " ").title())
        tag = model_tag(aoi)
        if tag is None:
            cpath = write_model_config(aoi, label, next_version())
            tag = model_tag(aoi)
            print(f"{aoi}: wrote {cpath.relative_to(REPO)}")
        added = add_aoi_block(aoi, spec, cfg, tag)
        print(f"{aoi}: AOI block {'added' if added else 'already in configs/aoi.yaml'}")
        ac = write_atlas_config(aoi, label, cfg["name"])
        if ac:
            print(f"{aoi}: wrote {ac.relative_to(REPO)}")
        chips = REPO / "data" / "chips" / aoi
        if chips_root == "local":
            if chips.is_symlink():
                print(f"{aoi}: data/chips/{aoi} EXISTS -> {os.readlink(chips)} (left alone)")
            else:
                chips.mkdir(parents=True, exist_ok=True)
                print(f"{aoi}: data/chips/{aoi} local directory")
        else:
            print(f"{aoi}: data/chips/{aoi} {link(chips, Path(chips_root) / aoi)}")
        for path, target in (
            (REPO / "data" / "composites" / aoi, comp_root / aoi),
            (REPO / "data" / "predictions" / aoi, data_root / "predictions" / aoi),
            (REPO / "data" / "models" / tag, data_root / "models" / tag),
        ):
            print(f"{aoi}: {path.relative_to(REPO)} {link(path, target)}")
    rows = write_queue_rows(cfg)
    print(f"queue rows: {rows.relative_to(REPO)}")
    return 0


# ------------------------------------------------------------------------------ prep

def cities_from_extract(pbf: Path, iso3: str, n: int = 16) -> list[list]:
    """The country's largest places (place=city, then town) from its extract, inside its
    geoBoundaries border, by OSM `population`."""
    import shapely
    from shapely.geometry import Point

    from earthpv.density import fetch_geoboundaries
    sys.path.insert(0, str(REPO / "scripts"))
    from labels_from_pbf import _loc, _tags, osmium_bin

    out = subprocess.run([osmium_bin(), "tags-filter", str(pbf), "n/place=city,town",
                          "-f", "opl", "-o", "-"], check=True, capture_output=True,
                         text=True).stdout
    border = fetch_geoboundaries(iso3, "ADM1").to_crs("EPSG:4326").geometry.union_all()
    rows = []
    for line in out.splitlines():
        parts = line.split(" ")
        f = {p[0]: p[1:] for p in parts[1:] if p}
        t = _tags(f.get("T", ""))
        pt = _loc("x" + f.get("x", "") + "y" + f.get("y", ""))
        if pt is None or not shapely.contains(border, Point(pt)):
            continue
        try:
            pop = int(re.sub(r"[^0-9]", "", t.get("population", "")) or 0)
        except ValueError:
            pop = 0
        name = t.get("name:en") or t.get("name")
        if not name:
            continue
        rows.append((t.get("place") == "city", pop, name, round(pt[0], 3), round(pt[1], 3)))
    rows.sort(key=lambda r: (not r[0], -r[1]))
    seen, picked = set(), []
    for is_city, pop, name, x, y in rows:
        if name in seen:
            continue
        seen.add(name)
        picked.append([name, x, y])
        if len(picked) >= n:
            break
    return picked


def write_cities(aoi: str, pbf: Path, iso3: str) -> int:
    import yaml

    path = REPO / "configs" / "atlas" / f"{aoi}.yaml"
    text = path.read_text()
    if re.search(r"^cities:", text, re.M):
        return 0
    cities = cities_from_extract(pbf, iso3)
    lines = "\n".join(f"  - [{json.dumps(c[0], ensure_ascii=False)}, {c[1]}, {c[2]}]"
                      for c in cities)
    new = text.rstrip("\n") + "\n\n# The largest places in the Geofabrik extract (place=city, then town, by\n" \
        "# population), written by scripts/regional_atlas.py prep.\ncities:\n" + lines + "\n"
    yaml.safe_load(new)
    path.write_text(new)
    return len(cities)


def cell_counts(aoi: str) -> str:
    from earthpv.compose import populated_cells
    from earthpv.config import Settings

    s = Settings.load()
    c = populated_cells(aoi, s.aois[aoi], s, 1, include_labels=False)
    tot = int(c.n.sum())
    out = REPO / "data" / "cells_cache" / f"{aoi}_cell_counts.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    c.to_csv(out, index=False)
    parts = [f"{len(c)} cells with any building ({tot:,} buildings)"]
    for f in (1000, 2000):
        sel = c[c.n >= f]
        parts.append(f"floor {f}: {len(sel)} cells ({100 * sel.n.sum() / max(1, tot):.1f}%)")
    return "; ".join(parts)


def cmd_prep_one(a) -> int:
    """VIDA + fill + extract (prepare_country_vida.sh), cities, cell counts: one member."""
    cfg = load_region(a.region)
    spec = cfg["members"][a.aoi]
    s = spec["setup"]
    gf = s["geofabrik"] if isinstance(s["geofabrik"], str) else ",".join(s["geofabrik"])
    env = {**os.environ, "HOME_DATA": cfg["setup_defaults"]["data_root"]}
    rc = subprocess.run(["bash", "scripts/prepare_country_vida.sh", a.aoi, s["iso3"], gf],
                        env=env).returncode
    if rc != 0:
        print(f"{a.aoi}: prepare_country_vida.sh failed rc={rc}")
        return rc
    pbfs = sorted(Path(cfg["setup_defaults"]["data_root"], "geofabrik").glob(
        f"{a.aoi}_*/*.osm.pbf"))
    pbfs = [p for p in pbfs if Path(str(p) + ".ok").exists()]
    if pbfs:
        print(f"{a.aoi}: {write_cities(a.aoi, pbfs[-1], s['iso3'])} cities written")
    print(f"{a.aoi}: {cell_counts(a.aoi)}")
    # The register half below 400 m2 (EuropePV): where configs/external/pv_registers.yaml has
    # an entry, fit its constant now that the footprints are in (minutes). Never fatal: the
    # fit is an input for later, and the country's queue does not wait for it.
    import yaml

    regs = yaml.safe_load((REPO / "configs" / "external" / "pv_registers.yaml").read_text()) or {}
    if a.aoi in regs:
        rc = subprocess.run([str(PY), "scripts/sub400_band.py", "fit", "--aoi", a.aoi]).returncode
        print(f"{a.aoi}: register fit rc={rc} (results/sub400_band/{a.aoi}_fit.json)")
    return 0


def cmd_prep(a) -> int:
    """One unit preparing every member of the wave, in queue order (the link is shared)."""
    cfg = load_region(a.region)
    aois = [aoi for aoi, _ in new_members(cfg, a.wave, a.only)]
    unit = f"earthpv-{cfg['name']}-{a.name}-prep" if a.name else f"earthpv-{cfg['name']}-prep"
    log = f"data/{cfg['name']}_{a.name}_prep.log" if a.name else f"data/{cfg['name']}_prep.log"
    loop = " ; ".join(
        f"echo \"$(date '+%F %T') PREP[{x}]: start\" >> {log} ; "
        f"{PY} scripts/regional_atlas.py prep-one {a.region} {x} >> {log} 2>&1 ; "
        f"echo \"$(date '+%F %T') PREP[{x}]: rc=$?\" >> {log}"
        for x in aois)
    cmd = ["systemd-run", "--user", "--collect", f"--unit={unit}",
           f"--working-directory={REPO}", "-p", "MemoryMax=12G", "bash", "-c", loop]
    if a.dry_run:
        print(" ".join(cmd))
        return 0
    subprocess.run(cmd, check=True)
    print(f"launched {unit} for {', '.join(aois)}; log {log}")
    return 0


# ------------------------------------------------------------------------------ queue

def cmd_queue(a) -> int:
    cfg = load_region(a.region)
    blocks = aoi_blocks()
    aois = [aoi for aoi, _ in new_members(cfg, a.wave, a.only) if aoi in blocks]
    unit = f"earthpv-{cfg['name']}-{a.name}-queue" if a.name else f"earthpv-{cfg['name']}-queue"
    if subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit]).returncode == 0:
        raise SystemExit(f"{unit} is already running; give this batch its own --name")
    cmd = ["systemd-run", "--user", "--collect", f"--unit={unit}",
           f"--working-directory={REPO}", "-p", "LimitNOFILE=65536:65536", "-p", "MemoryMax=4G",
           f"--setenv=QUEUE_ONLY={' '.join(aois)}",
           f"--setenv=HOME_DATA={cfg['setup_defaults']['data_root']}",
           "bash", "scripts/run_country_queue.sh"]
    if a.dry_run:
        print(" ".join(cmd))
        return 0
    subprocess.run(cmd, check=True)
    print(f"launched {unit}: {' '.join(aois)}")
    return 0


# ------------------------------------------------------------------------------ status

def member_stage(aoi: str, spec: dict, blocks: dict) -> dict:
    from earthpv.atlas import ATLAS_INPUTS_NAME

    st = {"aoi": aoi}
    pred = Path(spec.get("pred_dir", "data/predictions")) if isinstance(spec, dict) else Path("data/predictions")
    dens = pred / aoi / "density"
    st["aoi_block"] = aoi in blocks
    iso3 = ((blocks.get(aoi) or {}).get("division") or {}).get("iso3") or \
        ((spec or {}).get("setup") or {}).get("iso3")
    st["vida"] = bool(iso3) and (REPO / "data" / "vida" / f"{iso3}.parquet").exists()
    st["labels"] = (REPO / "data" / "labels" / f"{aoi}_overpass_solar.parquet").exists()
    comp = REPO / "data" / "composites" / aoi / "composites"
    # Cell directories, one readdir: globbing every tif on the spinning disk takes minutes.
    st["cells"] = len(os.listdir(comp)) if comp.exists() else 0
    st["compose_done"] = (QMARK / f"{aoi}_compose_done").exists()
    st["atlas"] = (dens / "grid.geoparquet").exists() and (
        (dens / ATLAS_INPUTS_NAME).exists() or bool((spec or {}).get("osm_solar")))
    st["published"] = (REPO / "docs" / "assets" / "interactive" /
                       f"{aoi}_pv_evidence_atlas.html").exists()
    log = REPO / "data" / f"{aoi}_pipeline.log"
    st["last"] = log.read_text().strip().splitlines()[-1][20:110] if log.exists() and log.stat().st_size else ""
    return st


def cmd_status(a) -> int:
    cfg = load_region(a.region)
    blocks = aoi_blocks()
    print(f"{'member':20} {'aoi':4} {'vida':4} {'lbl':4} {'cells':>6} {'comp':4} {'dens':4} "
          f"{'site':4}  last pipeline line")
    yn = lambda v: "yes" if v else "-"  # noqa: E731
    for aoi, spec in cfg["members"].items():
        st = member_stage(aoi, spec or {}, blocks)
        print(f"{aoi:20} {yn(st['aoi_block']):4} {yn(st['vida']):4} {yn(st['labels']):4} "
              f"{st['cells']:6d} {yn(st['compose_done']):4} {yn(st['atlas']):4} "
              f"{yn(st['published']):4}  {st['last']}")
    return 0


# ------------------------------------------------------------------------------ build

def cmd_build(a) -> int:
    cmd = [str(PY), "-m", "earthpv.cli", "combine-atlas", "--config", str(region_path(a.region))]
    if a.skip_controls:
        cmd.append("--skip-controls")
    print(" ".join(cmd))
    return subprocess.run(cmd).returncode


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("status", "setup", "prep", "queue", "build"):
        sp = sub.add_parser(name)
        sp.add_argument("region")
        if name in ("setup", "prep", "queue"):
            sp.add_argument("--wave", type=int, default=None)
            sp.add_argument("--only", nargs="*", default=None)
        if name in ("prep", "queue"):
            sp.add_argument("--dry-run", action="store_true")
            sp.add_argument("--name", default=None,
                            help="unit name part, for a batch beside a running unit")
        if name == "build":
            sp.add_argument("--skip-controls", action="store_true")
    po = sub.add_parser("prep-one")
    po.add_argument("region")
    po.add_argument("aoi")
    a = p.parse_args()
    return {"status": cmd_status, "setup": cmd_setup, "prep": cmd_prep, "prep-one": cmd_prep_one,
            "queue": cmd_queue, "build": cmd_build}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
