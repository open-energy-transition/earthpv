"""The two lead files a mapper works from (owner, 2026-12-30), and the record behind them.

`<aoi>_pv_since_last_leads.geojson` holds only the leads no earlier iteration published, so
nobody checks the same outline twice. `<aoi>_pv_all_leads.geojson` holds every current lead,
since a lead that old imagery could not settle is worth another look when newer imagery is
there. Both join scripts/release_leads.py's confirmed, lead and blob files.

The record is `<out>/history/<aoi>.parquet`: every outline published so far, with its
iteration and date. A build whose leads are nearly all (`SAME_RUN_SHARE`) in the latest
iteration is a rebuild of the same model run (OpenStreetMap refreshed, verdicts applied, a
screen added) and keeps that iteration, so its new leads stay new; anything else starts the
next one. A lead counts as published before when it lies on an outline of an earlier
iteration, however its run numbered it.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

SAME_RUN_SHARE = 0.95
# About 30 m: the same array outlined by two models overlaps, this covers slivers.
MATCH_DEG = 0.0003
# Releases before the current tag, whose files mappers were given.
EARLIER_RELEASES = ("2026-10-28", "2026-11-01", "2026-11-01b")
# The split files, in the order the joined files list them.
PARTS = ("_pv_confirmed_leads.geojson", "_pv_new_leads.geojson", "_pv_blob_leads.geojson")
SINCE_LAST = "_pv_since_last_leads.geojson"
ALL = "_pv_all_leads.geojson"
# The joined files sit in this folder of the release directory, which on this machine is a
# link to the SD card (they double the release's size and /home has no room).
JOINED = "joined"
COLUMNS = ["geometry", "key", "iteration", "published"]
RESULTS = Path(__file__).resolve().parents[1] / "results"
# A review verdict that needs no second look as a "new" lead (`pv` is still to be mapped).
CHECKED = ("not_pv", "unsure")
# A lead this many times larger than the outline a person checked is a different lead.
CHECKED_AREA_RATIO = 3.0


def history_path(out: Path, aoi: str) -> Path:
    return out / "history" / f"{aoi}.parquet"


def read_parts(directory: Path, aoi: str) -> gpd.GeoDataFrame:
    """The country's confirmed, lead and blob files in `directory`, joined (may be empty)."""
    frames = []
    for suffix in PARTS:
        path = directory / f"{aoi}{suffix}"
        if path.exists():
            f = gpd.read_file(path)
            if len(f):
                frames.append(f)
    if not frames:
        return gpd.GeoDataFrame({"geometry": gpd.GeoSeries([], crs=4326)})
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs=4326)


def _keys(leads: gpd.GeoDataFrame) -> list[str]:
    rep = leads.geometry.representative_point()
    return [f"{x:.5f},{y:.5f}" for x, y in zip(rep.x, rep.y)]


def add(history: gpd.GeoDataFrame, leads: gpd.GeoDataFrame,
        date: str) -> tuple[gpd.GeoDataFrame, int]:
    """`history` with `leads` published on `date`, and the iteration they belong to."""
    if not len(leads):
        return history, int(history["iteration"].max()) if len(history) else 1
    keys = pd.Series(_keys(leads))
    latest = int(history["iteration"].max()) if len(history) else 0
    last = set(history.loc[history["iteration"] == latest, "key"]) if latest else set()
    same = latest and keys.isin(last).mean() >= SAME_RUN_SHARE
    iteration = latest if same else latest + 1
    fresh = (~keys.isin(last)).to_numpy() if same else np.ones(len(keys), bool)
    rows = gpd.GeoDataFrame({"key": keys[fresh].to_numpy(), "iteration": iteration,
                             "published": date},
                            geometry=leads.geometry.to_numpy()[fresh], crs=4326)
    if len(history):
        rows = gpd.GeoDataFrame(pd.concat([history, rows], ignore_index=True),
                                geometry="geometry", crs=4326)
    return rows[COLUMNS], iteration


def load(out: Path, aoi: str, made: str | None) -> gpd.GeoDataFrame:
    """The country's record. The first call rebuilds it from the files already published
    (the earlier releases beside `out`, then `out`'s own, dated `made`) and saves it, so it
    must run before a build overwrites those files."""
    path = history_path(out, aoi)
    if path.exists():
        return gpd.read_parquet(path)
    history = gpd.GeoDataFrame({"key": pd.Series(dtype=str), "iteration": pd.Series(dtype=int),
                                "published": pd.Series(dtype=str)},
                               geometry=gpd.GeoSeries([], crs=4326))[COLUMNS]
    for tag in EARLIER_RELEASES:
        leads = read_parts(out.parent / f"pv_new_leads_{tag}", aoi)
        history, _ = add(history, leads, tag.rstrip("b"))
    if made:
        history, _ = add(history, read_parts(out, aoi), made)
    if len(history):
        save(history, out, aoi)
    return history


def save(history: gpd.GeoDataFrame, out: Path, aoi: str) -> None:
    path = history_path(out, aoi)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    history.to_parquet(tmp)
    tmp.replace(path)


def seen_before(leads: gpd.GeoDataFrame, earlier: gpd.GeoDataFrame) -> list[str | None]:
    """Per lead, the date an outline of `earlier` under it was first published, else None."""
    if not len(leads) or not len(earlier):
        return [None] * len(leads)
    # Degrees on purpose: a matching tolerance, not a measurement.
    near = shapely.buffer(leads.geometry.representative_point().to_numpy(), MATCH_DEG, quad_segs=4)
    i, j = earlier.sindex.query(near, predicate="intersects")
    first = pd.Series(earlier["published"].to_numpy()[j]).groupby(i).min()
    return [first.get(n) for n in range(len(leads))]


def checked_before(leads: gpd.GeoDataFrame, aoi: str, results: Path = RESULTS) -> np.ndarray:
    """Which leads lie on an outline a person rejected or could not settle on a review page,
    in any run. The review CSVs are read, not the calibration table, since rejected outlines
    are in no published file and a later run would otherwise list them as new."""
    out = np.zeros(len(leads), bool)
    for page in ("oversize", "large"):
        path = results / f"{aoi}_{page}_review" / "review.csv"
        if not path.exists() or not len(leads):
            continue
        r = pd.read_csv(path)
        r = r[r["verdict"].isin(CHECKED)]
        if not len(r):
            continue
        near = shapely.buffer(shapely.points(r["lon"], r["lat"]), MATCH_DEG, quad_segs=4)
        i, j = leads.sindex.query(near, predicate="intersects")
        fits = (leads["area_m2"].to_numpy(float)[j]
                <= CHECKED_AREA_RATIO * r["area_m2"].to_numpy(float)[i])
        out[j[fits]] = True
    return out


def _write(leads: gpd.GeoDataFrame, path: Path) -> dict:
    path.parent.mkdir(exist_ok=True)
    path.unlink(missing_ok=True)
    if len(leads):
        leads.to_file(path, driver="GeoJSON", layer_options={"COORDINATE_PRECISION": "7"})
    else:
        path.write_text('{"type": "FeatureCollection", "features": []}\n')
    return {"file": path.name, "n": len(leads), "size_bytes": path.stat().st_size}


def combine(out: Path, aoi: str, made: str,
            history: gpd.GeoDataFrame) -> tuple[dict, gpd.GeoDataFrame]:
    """Write the country's two joined files from its split files in `out`. Returns the
    manifest's `since_last` and `all` entries (without links) and the record with these leads
    added, to be saved once the files are published."""
    leads = read_parts(out, aoi)
    updated, iteration = add(history, leads, made)
    earlier = updated[updated["iteration"] < iteration]
    before = seen_before(leads, earlier)
    new = np.array([d is None for d in before], bool) & ~checked_before(leads, aoi)
    leads["first_published"] = [d or made for d in before]
    leads["new_since_last"] = new
    since = _write(leads[new], out / JOINED / f"{aoi}{SINCE_LAST}")
    since["previous"] = str(earlier["published"].max()) if len(earlier) else None
    return {"since_last": since, "all": _write(leads, out / JOINED / f"{aoi}{ALL}")}, updated
