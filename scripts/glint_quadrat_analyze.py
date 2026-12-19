"""Per-pixel glint analysis of a full year over a Rule-1 calibration quadrat.

Reads the cube written by scripts/glint_quadrat_year.py and asks four questions:

1. Spikes. Does any 10 m pixel brighten, in all four 10 m bands at once, far above its
   own year-long baseline and above its immediate neighbourhood, on a clear date? How
   often does that happen on pixels carrying mapped PV against verified PV-free roofs
   (Rule-1: every visible panel is mapped, so an unmapped roof is a negative)?
2. Per installation. Which fraction of the mapped installations got at least one spike
   in a year, by size, against the SAME polygons moved onto PV-free roofs of similar size
   (a matched null that keeps pixel count and sub-pixel fill)?
3. Smaller signal. Even without single-date spikes, does the ensemble of PV pixels carry
   a date-dependent excess brightness that follows the specular geometry? Per scene, the
   regression slope of the local high-pass residual on PV fill (gamma_t, reflectance at
   100% fill) with a block-jackknife SE.
4. Density. Do per-cell spike counts / integrated scores track mapped PV area?

Run each quadrat on the current year and on a pre-boom placebo year (same pixels,
same labels, panels mostly not there yet). Anything PV-specific must vanish there.

Usage:
  .pixi/envs/default/bin/python scripts/glint_quadrat_analyze.py prep --quadrat Q --tag T
  .pixi/envs/default/bin/python scripts/glint_quadrat_analyze.py report
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from earthpv import glint  # noqa: E402
from earthpv.config import DATA_DIR  # noqa: E402

log = logging.getLogger("glint_quadrat_analyze")
ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "data" / "labels"
CUBE_ROOT = DATA_DIR / "glint" / "quadrat_year"
VIS_NIR = ("B02", "B03", "B04", "B08")
# + 1 (saturated) and 11 (snow): Lahore's bright cumulus is sometimes classed as snow
SCL_CLOUD = (1, 3, 8, 9, 10, 11)
ROOFCLF_NAME = {"lahore_calib_6p61km2": "lahore", "sundar_calib_4p34km2": "sundar"}

# spike rule
Z_SPIKE = 5.0          # every one of B02 B03 B04 B08 at least this many robust sigmas
H_MIN = 0.02           # and B08 at least +0.02 reflectance above background
SIGMA_FLOOR = 0.004
BG_BOX = 11            # local background box (110 m)
CLOUD_BOX = 9          # neighbourhood for the cloud veto (90 m)
CLOUD_MAX = 0.05
TOL_CAP = 6.0          # deg between the panel's reflected sun ray and the view ray
CAP_TILT = (15.0, 35.0)  # typical rooftop frame tilts


# ----------------------------------------------------------------- labels

def grid_transform(grid, res=10.0):
    from rasterio.transform import from_origin
    return from_origin(grid["x0"], grid["y1"], res, res)


def frac_raster(geoms, grid, ss=10):
    """Area fraction of each 10 m pixel covered by `geoms` (1 m supersampling)."""
    from rasterio.features import rasterize
    H, W = grid["height"], grid["width"]
    if len(geoms) == 0:
        return np.zeros((H, W), np.float32)
    m = rasterize([(g, 1) for g in geoms], out_shape=(H * ss, W * ss),
                  transform=grid_transform(grid, 10.0 / ss), dtype=np.uint8)
    return m.reshape(H, ss, W, ss).mean((1, 3)).astype(np.float32)


def poly_pixels(geoms, grid, ss=10, min_m2=5.0):
    """For each polygon: flat indices of the 10 m pixels it covers by >= min_m2 (always
    at least its best pixel), and its overlap in m2 there."""
    from rasterio.features import rasterize
    H, W = grid["height"], grid["width"]
    ids = rasterize([(g, i + 1) for i, g in enumerate(geoms)], out_shape=(H * ss, W * ss),
                    transform=grid_transform(grid, 10.0 / ss), dtype=np.int32)
    rr, cc = np.nonzero(ids)
    pid = ids[rr, cc] - 1
    pix = (rr // ss) * W + (cc // ss)
    key = pid.astype(np.int64) * (H * W) + pix
    uk, cnt = np.unique(key, return_counts=True)
    upid, upix = uk // (H * W), uk % (H * W)
    out = [dict(pix=np.array([], int), m2=np.array([]))] * len(geoms)
    order = np.argsort(upid, kind="stable")
    upid, upix, cnt = upid[order], upix[order], cnt[order] * (10.0 / ss) ** 2
    bounds = np.searchsorted(upid, np.arange(len(geoms) + 1))
    for i in range(len(geoms)):
        a, b = bounds[i], bounds[i + 1]
        if a == b:
            continue
        p, m = upix[a:b], cnt[a:b]
        keep = (m >= min_m2) | (m == m.max())
        out[i] = dict(pix=p[keep], m2=m[keep])
    return out


def load_labels(quadrat, grid):
    b = gpd.read_file(LABELS / f"{quadrat}_boundary.geojson").to_crs(grid["epsg"])
    pv = gpd.read_parquet(LABELS / f"{quadrat}_overpass_solar.parquet").to_crs(grid["epsg"])
    pv = pv[pv.geometry.type.isin(["Polygon", "MultiPolygon"])].copy()
    pv["area_m2"] = pv.area
    pv = pv[pv.area_m2 > 1.0].reset_index(drop=True)
    bld = gpd.read_parquet(ROOT / "data" / "roofclf" / "buildings.geoparquet",
                           filters=[("quadrat", "==", ROOFCLF_NAME[quadrat])])
    bld = bld.to_crs(grid["epsg"]).reset_index(drop=True)
    inside = frac_raster(list(b.geometry), grid, ss=2) >= 0.5
    pvf = frac_raster(list(pv.geometry), grid)
    bf = frac_raster(list(bld.geometry), grid, ss=5)
    return dict(boundary=b, pv=pv, bld=bld, inside=inside, pv_frac=pvf, bld_frac=bf)


# ----------------------------------------------------------------- cube

def load_cube(qdir: Path):
    grid = json.loads((qdir / "grid.json").read_text())
    sc = pd.read_parquet(qdir / "scenes.parquet")
    sc = sc[sc["has_bands"]].sort_values("datetime").reset_index(drop=True)
    T, H, W = len(sc), grid["height"], grid["width"]
    R = {b: np.full((T, H, W), np.nan, np.float32) for b in VIS_NIR + ("B11", "B12")}
    scl = np.zeros((T, H, W), np.uint8)
    for t, r in sc.iterrows():
        z = np.load(qdir / "scenes" / f"{r.item_id}.npz")
        for b in R:
            dn = z[b].astype(np.float32)
            R[b][t] = np.where(dn > 0, (dn - r.boa_offset) / 1e4, np.nan)
        scl[t] = z["SCL"]
    return grid, sc, R, scl


def _lk_shift(img, ref, m):
    """One Lucas-Kanade step with gain/offset: img ~ a + b*ref + b*(dy*gy + dx*gx)."""
    gy, gx = np.gradient(ref)
    X = np.c_[np.ones(m.sum()), ref[m], gy[m], gx[m]]
    c = np.linalg.lstsq(X, img[m], rcond=None)[0]
    return np.array([c[2] / c[1], c[3] / c[1]])


def coregister(R, scl, clear_frac):
    """Sub-pixel shift of every scene onto the clear-scene median (B04 + B08 estimates
    averaged), applied to all bands. Returns the per-scene (dy, dx) in pixels.

    Without it, the PV-vs-roof contrast swings sign from date to date in the 10 m bands
    only: the signature of a scene-to-scene misregistration of a few metres meeting a
    roof/road/tree pattern that PV pixels sample differently from the rest."""
    T = scl.shape[0]
    good = clear_frac >= 0.8
    shifts = np.zeros((T, 2))
    refs = {b: np.nanmedian(R[b][good], axis=0) for b in ("B04", "B08")}
    for t in range(T):
        m0 = np.isfinite(R["B04"][t]) & ~np.isin(scl[t], SCL_CLOUD)
        m0[:3] = m0[-3:] = False
        m0[:, :3] = m0[:, -3:] = False
        if m0.mean() < 0.3:
            continue
        d = np.zeros(2)
        for _ in range(3):
            est = []
            for b in ("B04", "B08"):
                img = ndimage.shift(np.nan_to_num(R[b][t]), d, order=3, mode="nearest")
                est.append(_lk_shift(img, refs[b], m0 & np.isfinite(refs[b])))
            d = d + np.mean(est, axis=0)
            if np.abs(np.mean(est, axis=0)).max() < 0.005:
                break
        shifts[t] = d
        for b in R:
            x = R[b][t]
            ok = np.isfinite(x)
            R[b][t] = np.where(ok, ndimage.shift(np.nan_to_num(x), d, order=3, mode="nearest"), np.nan)
    return shifts


def specular_normal(sc: pd.DataFrame) -> pd.DataFrame:
    tilt, az = glint.required_orientation(sc.sun_zen.values, sc.sun_az.values,
                                          sc.view_zen.values, sc.view_az.values)
    return pd.DataFrame({"spec_tilt": tilt, "spec_az": az}, index=sc.index)


def box_mean(x, m, size):
    num = ndimage.uniform_filter(np.where(m, x, 0.0), size, mode="nearest")
    den = ndimage.uniform_filter(m.astype(np.float32), size, mode="nearest")
    with np.errstate(invalid="ignore", divide="ignore"):
        return num / den


def highpass(R, scl):
    """Per pixel/scene/band: h = (R - temporal median) - local background, plus the
    pixel's robust temporal sigma of h, and the per-pixel clear mask."""
    T = scl.shape[0]
    valid = np.isfinite(R["B08"])
    cloud = np.isin(scl, SCL_CLOUD).astype(np.float32)
    nbr = np.stack([ndimage.uniform_filter(cloud[t], CLOUD_BOX, mode="nearest") for t in range(T)])
    clear = valid & (nbr <= CLOUD_MAX)
    # spike eligibility gates on a RING (15x15 minus the central 5x5), not on the pixel:
    # a real glint is often saturated and flagged as cloud by SCL itself
    s15 = np.stack([ndimage.uniform_filter(cloud[t], 15, mode="nearest") for t in range(T)]) * 225
    s5 = np.stack([ndimage.uniform_filter(cloud[t], 5, mode="nearest") for t in range(T)]) * 25
    elig = valid & ((s15 - s5) / 200.0 <= CLOUD_MAX)
    # scenes need a mostly clear window to give a usable local background
    scene_clear = clear.reshape(T, -1).mean(1)
    H = {}
    S = {}
    for b in VIS_NIR + ("B11", "B12"):
        x = np.where(clear, R[b], np.nan)
        base = np.nanmedian(x, axis=0)
        r = R[b] - base
        h = np.full_like(r, np.nan)
        for t in range(T):
            m = clear[t] & np.isfinite(r[t])
            bg = box_mean(r[t], m, BG_BOX)
            d = r[t] - bg
            # second pass: drop outliers (glints, small clouds) from the background
            s = 1.4826 * np.nanmedian(np.abs(d[m])) if m.any() else np.nan
            m2 = m & (np.abs(d) < 4 * s)
            bg = box_mean(r[t], m2, BG_BOX)
            h[t] = np.where(elig[t], r[t] - bg, np.nan)
        hc = np.where(clear, h, np.nan)
        sig = 1.4826 * np.nanmedian(np.abs(hc - np.nanmedian(hc, axis=0)), axis=0)
        H[b] = h
        S[b] = np.maximum(sig, SIGMA_FLOOR)
        # the pixel's own static local contrast: a scene-wide contrast change (haze,
        # adjacency) moves h in proportion to it, for PV and non-PV pixels alike
        okb = np.isfinite(base)
        H["contrast_" + b] = np.where(okb, base - box_mean(np.nan_to_num(base), okb, BG_BOX), np.nan)
    return H, S, clear, elig, scene_clear


def spikes(H, S, elig):
    """Weakest-band z, and spikes: every 10 m band >= Z_SPIKE sigma, B08 >= H_MIN, on a
    compact object (<= 40 px) whose surrounding ring (1-4 px out) is NOT anomalous
    (median z < 1, 90th pct < 3). Cloud fragments, haze edges and wet patches brighten
    their surroundings too; a glint does not."""
    z = np.stack([H[b] / S[b] for b in VIS_NIR])            # (4, T, H, W)
    zmin = np.nanmin(z, axis=0)
    cand = (zmin >= Z_SPIKE) & (H["B08"] >= H_MIN) & elig
    spk = np.zeros_like(cand)
    weak = np.nan_to_num(zmin, nan=0.0) >= 3.0
    for t in range(cand.shape[0]):
        if not cand[t].any():
            continue
        lab, _ = ndimage.label(weak[t] | cand[t])
        ids = np.unique(lab[cand[t]])
        objs = ndimage.find_objects(lab)
        for i in ids:
            sl = objs[i - 1]
            y0, y1 = max(sl[0].start - 5, 0), sl[0].stop + 5
            x0, x1 = max(sl[1].start - 5, 0), sl[1].stop + 5
            comp = lab[y0:y1, x0:x1] == i
            if comp.sum() > 40:
                continue
            ring = ndimage.binary_dilation(comp, iterations=4) & ~ndimage.binary_dilation(comp)
            # a neighbouring glint must not veto this one: drop other candidates' pixels
            ring &= ~ndimage.binary_dilation(cand[t, y0:y1, x0:x1] & ~comp)
            zr = zmin[t, y0:y1, x0:x1][ring]
            zr = zr[np.isfinite(zr)]
            if len(zr) < 8 or len(zr) < 0.5 * ring.sum():
                continue
            if np.median(zr) < 1.0 and np.percentile(zr, 90) < 3.0:
                spk[t, y0:y1, x0:x1] |= comp & cand[t, y0:y1, x0:x1]
    return zmin.astype(np.float32), spk


# ----------------------------------------------------------------- prep

def prep(quadrat: str, tag: str, seed: int = 0):
    qdir = CUBE_ROOT / quadrat / tag
    out = qdir / "analysis"
    out.mkdir(exist_ok=True)
    grid, sc, R, scl = load_cube(qdir)
    lab = load_labels(quadrat, grid)
    sc = pd.concat([sc, specular_normal(sc)], axis=1)
    log.info("%s %s: %d scenes with bands", quadrat, tag, len(sc))
    cf = (~np.isin(scl, SCL_CLOUD) & np.isfinite(R["B08"])).reshape(len(sc), -1).mean(1)
    sh = coregister(R, scl, cf)
    sc["shift_dy"], sc["shift_dx"] = sh[:, 0], sh[:, 1]
    log.info("co-registration: median |shift| %.3f px, max %.3f px",
             float(np.median(np.hypot(*sh.T))), float(np.hypot(*sh.T).max()))
    Hh, S, clear, elig, scene_clear = highpass(R, scl)
    sc["scene_clear"] = scene_clear
    zmin, spk = spikes(Hh, S, elig)
    inside = lab["inside"]
    # spikes: ring-gated pixels on scenes >= 80% clear; ensemble: strictly clear pixels
    usable = elig & inside[None] & (scene_clear[:, None, None] >= 0.8)
    usable_strict = clear & inside[None] & (scene_clear[:, None, None] >= 0.5)
    spk &= usable
    T, Hn, Wn = spk.shape

    pvf, bf = lab["pv_frac"], lab["bld_frac"]
    pv_any = ndimage.binary_dilation(pvf > 0, iterations=2)
    cls = np.full(pvf.shape, "", object)
    cls[(bf >= 0.5) & ~pv_any] = "roof_noPV"
    cls[(bf < 0.1) & ~pv_any] = "open_noPV"
    for lo, hi, name in [(1e-6, 0.05, "pv_00-05"), (0.05, 0.15, "pv_05-15"),
                         (0.15, 0.30, "pv_15-30"), (0.30, 0.60, "pv_30-60"), (0.60, 1.01, "pv_60+")]:
        cls[(pvf >= lo) & (pvf < hi)] = name
    cls[~inside] = ""

    # 1. pixel spike rates
    n_clear_px = usable.sum(0)
    n_spk_px = spk.sum(0)
    rows = []
    for c in sorted(set(cls.ravel()) - {""}):
        m = cls == c
        rows.append(dict(cls=c, n_px=int(m.sum()), pixel_scenes=int(n_clear_px[m].sum()),
                         spikes=int(n_spk_px[m].sum()),
                         px_with_spike=int((n_spk_px[m] > 0).sum())))
    px = pd.DataFrame(rows)
    px["rate_per_1e4_pixel_scenes"] = 1e4 * px.spikes / px.pixel_scenes
    px["frac_px_with_spike"] = px.px_with_spike / px.n_px
    px.to_csv(out / "pixel_spike_rates.csv", index=False)

    # 2. per installation, with a matched null on PV-free roofs
    pv = lab["pv"]
    inst = poly_pixels(list(pv.geometry), grid)
    spk_flat = spk.reshape(T, -1)
    usable_flat = usable.reshape(T, -1)
    zmin_flat = np.where(usable_flat, zmin.reshape(T, -1), np.nan)

    def inst_stats(pixsets):
        res = []
        for d in pixsets:
            p = d["pix"]
            if len(p) == 0:
                res.append((0, 0, np.nan, np.nan, ""))
                continue
            s = spk_flat[:, p].any(1)
            n_clear = int(usable_flat[:, p].all(1).sum())
            zm = np.nanmax(zmin_flat[:, p], axis=1) if n_clear else np.full(T, np.nan)
            res.append((int(s.sum()), n_clear,
                        float(np.nanmax(zm)) if np.isfinite(zm).any() else np.nan,
                        float(np.nanpercentile(zm, 95)) if np.isfinite(zm).any() else np.nan,
                        ",".join(map(str, np.nonzero(s)[0]))))
        return res

    st = inst_stats(inst)
    idf = pd.DataFrame({
        "osm_id": pv["id"].astype(str).values, "area_m2": pv.area_m2.values,
        "placement": pv.get("placement", pd.Series([""] * len(pv))).values,
        "n_px": [len(d["pix"]) for d in inst],
        "max_fill": [float(d["m2"].max() / 100) if len(d["m2"]) else np.nan for d in inst],
        "n_spike_scenes": [s[0] for s in st], "n_clear": [s[1] for s in st],
        "zmax": [s[2] for s in st], "z95": [s[3] for s in st], "spike_t": [s[4] for s in st],
    })
    # orientation from the array's own outline: panel rows run along the long axis of the
    # minimum rotated rectangle, the panels face perpendicular to it (southern half-plane)
    face_az, elong = [], []
    for g in pv.geometry:
        r = g.minimum_rotated_rectangle
        xy = np.asarray(r.exterior.coords)[:4]
        e1, e2 = xy[1] - xy[0], xy[2] - xy[1]
        l1, l2 = np.hypot(*e1), np.hypot(*e2)
        long_ = e1 if l1 >= l2 else e2
        ax = np.degrees(np.arctan2(long_[0], long_[1])) % 180.0   # long-axis azimuth
        fa = (ax + 90.0) % 360.0
        if not 90.0 <= fa <= 270.0:
            fa = (fa + 180.0) % 360.0
        face_az.append(fa)
        elong.append(max(l1, l2) / max(min(l1, l2), 1e-6))
    idf["face_az"] = face_az
    idf["elong"] = elong

    # glint capability predicted from the outline alone: either rectangle axis (its
    # southern direction) as the facing, any tilt 10-35 deg, within TOL_CAP of the
    # specular direction on a spike-eligible scene (>= 80% clear)
    good_t = np.nonzero(scene_clear >= 0.8)[0]
    az_grid = np.arange(90, 271, 1.0)
    tl_grid = np.arange(CAP_TILT[0], CAP_TILT[1] + 1, 1.0)
    TT, AA = np.meshgrid(tl_grid, az_grid, indexing="ij")
    inlobe = np.zeros((T, len(az_grid)), bool)
    for t in good_t:
        x = sc.iloc[t]
        mis = glint.misalignment_deg(x.sun_zen, x.sun_az, x.view_zen, x.view_az, TT, AA)
        inlobe[t] = (mis <= TOL_CAP).any(0)
    f1 = np.asarray(face_az)
    f2 = (f1 + 90.0) % 360.0
    f2 = np.where((f2 >= 90) & (f2 <= 270), f2, (f2 + 180.0) % 360.0)
    cap = inlobe[:, np.clip(np.round(f1 - 90).astype(int), 0, 180)] | \
        inlobe[:, np.clip(np.round(f2 - 90).astype(int), 0, 180)]
    idf["n_cap_dates"] = cap.sum(0)
    idf["cap_t"] = [",".join(map(str, np.nonzero(cap[:, k])[0])) for k in range(cap.shape[1])]

    # pixel-connected clusters: installations that share a 10 m pixel are one unit
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    ii = np.concatenate([np.full(len(d["pix"]), i) for i, d in enumerate(inst)])
    pp = np.concatenate([d["pix"] for d in inst])
    npx = Hn * Wn
    A = coo_matrix((np.ones(len(ii)), (ii, len(inst) + pp)),
                   shape=(len(inst) + npx, len(inst) + npx))
    _, comp = connected_components(A, directed=False)
    idf["cluster"] = comp[:len(inst)]
    idf["pidx"] = np.arange(len(inst))

    in_q = pv.centroid.within(lab["boundary"].union_all()).values
    idf = idf[in_q].reset_index(drop=True)

    # cluster table: union of member pixels, total PV area, spike scenes
    crow = []
    for cid, grp in idf.groupby("cluster"):
        p = np.unique(np.concatenate([inst[k]["pix"] for k in grp.pidx]))
        s = spk_flat[:, p].any(1)
        crow.append(dict(cluster=cid, n_inst=len(grp), pv_m2=float(grp.area_m2.sum()),
                         n_px=len(p), n_spike_scenes=int(s.sum()),
                         n_clear=int(usable_flat[:, p].all(1).sum()),
                         spike_t=",".join(map(str, np.nonzero(s)[0]))))
    pd.DataFrame(crow).to_parquet(out / "clusters.parquet")

    # matched null: each PV polygon translated onto a random PV-free roof of similar size,
    # at least 30 m from any mapped PV
    bld = lab["bld"]
    neg = bld[(bld.has_pv == 0)].copy()
    pv_union = pv.buffer(30).union_all()
    neg = neg[~neg.intersects(pv_union)]
    neg = neg[neg.centroid.within(lab["boundary"].union_all())]
    rng = np.random.default_rng(seed)
    neg_area = neg.roof_area_m2.values
    neg_cent = np.c_[neg.centroid.x.values, neg.centroid.y.values]
    from shapely.affinity import translate
    moved, src = [], []
    pv_in = pv[in_q].reset_index(drop=True)
    for i, g in enumerate(pv_in.geometry):
        a = g.area
        ok = np.nonzero((neg_area >= 1.2 * a) & (neg_area <= 6 * a + 200))[0]
        if len(ok) == 0:
            ok = np.argsort(np.abs(neg_area - 2 * a))[:20]
        j = rng.choice(ok)
        c = g.centroid
        moved.append(translate(g, neg_cent[j, 0] - c.x, neg_cent[j, 1] - c.y))
        src.append(i)
    # second null: PV-free roofs on the SAME street-grid orientation (roof rectangle axis
    # within 7 deg of the array's, modulo 90), so the null samples the same sector/roofs
    def axis90(g):
        r = g.minimum_rotated_rectangle
        xy = np.asarray(r.exterior.coords)[:4]
        e = xy[1] - xy[0]
        return np.degrees(np.arctan2(e[0], e[1])) % 90.0
    neg_ax = np.array([axis90(g) for g in neg.geometry])
    moved_o, src_o = [], []
    for i, g in enumerate(pv_in.geometry):
        a = g.area
        pax = idf.face_az.values[i] % 90.0
        dax = np.abs((neg_ax - pax + 45.0) % 90.0 - 45.0)
        ok = np.nonzero((dax <= 7.0) & (neg_area >= 1.2 * a) & (neg_area <= 6 * a + 200))[0]
        if len(ok) == 0:
            ok = np.nonzero(dax <= 7.0)[0]
        if len(ok) == 0:
            continue
        j = rng.choice(ok)
        c = g.centroid
        moved_o.append(translate(g, neg_cent[j, 0] - c.x, neg_cent[j, 1] - c.y))
        src_o.append(i)
    po = poly_pixels(moved_o, grid)
    sto = inst_stats(po)
    pd.DataFrame({"src": src_o, "n_px": [len(d["pix"]) for d in po],
                  "n_spike_scenes": [x[0] for x in sto], "n_clear": [x[1] for x in sto],
                  "spike_t": [x[4] for x in sto]}).to_parquet(out / "null_orient_installations.parquet")
    null_pix = poly_pixels(moved, grid)
    nst = inst_stats(null_pix)
    ndf = pd.DataFrame({
        "src": src, "area_m2": [g.area for g in moved],
        "n_px": [len(d["pix"]) for d in null_pix],
        "max_fill": [float(d["m2"].max() / 100) if len(d["m2"]) else np.nan for d in null_pix],
        "n_spike_scenes": [s[0] for s in nst], "n_clear": [s[1] for s in nst],
        "zmax": [s[2] for s in nst], "z95": [s[3] for s in nst], "spike_t": [s[4] for s in nst],
    })
    idf.to_parquet(out / "installations.parquet")
    ndf.to_parquet(out / "null_installations.parquet")

    # 3. ensemble excess per scene: h ~ a + g_other*pvf_other + g_cap*pvf_cap + d*bld_frac
    #    + k*contrast, with a 200 m block jackknife (closed form via per-block X'X)
    capable_geoms = [pv_in.geometry.iloc[k] for k in np.nonzero(idf.n_cap_dates.values > 0)[0]]
    pvf_cap = frac_raster(capable_geoms, grid)
    pvf_oth = np.clip(pvf - pvf_cap, 0, None)
    blk = (np.arange(Hn)[:, None] // 20) * 1000 + (np.arange(Wn)[None] // 20)
    rows = []

    def fit_jk(X, y, bl, cols):
        ub, inv = np.unique(bl, return_inverse=True)
        p = X.shape[1]
        XtX_b = np.zeros((len(ub), p, p))
        Xty_b = np.zeros((len(ub), p))
        np.add.at(XtX_b, inv, X[:, :, None] * X[:, None, :])
        np.add.at(Xty_b, inv, X * y[:, None])
        A, v = XtX_b.sum(0), Xty_b.sum(0)
        if np.linalg.matrix_rank(A) < p:
            return {name: (np.nan, np.nan) for name in cols}
        beta = np.linalg.solve(A, v)
        jk = []
        for u in range(len(ub)):
            Au = A - XtX_b[u]
            # a block holding all of one regressor's pixels leaves it unidentified: skip
            if np.linalg.matrix_rank(Au) < p:
                continue
            jk.append(np.linalg.solve(Au, v - Xty_b[u]))
        jk = np.array(jk)
        n = len(jk)
        se = np.sqrt((n - 1) / n * ((jk - jk.mean(0)) ** 2).sum(0)) if n > 2 else np.full(p, np.nan)
        return {name: (beta[k], se[k]) for name, k in cols.items()}

    for t in range(T):
        m = usable_strict[t] & (cls != "")
        if m.sum() < 1000:
            continue
        rec = dict(t=t)
        for b in VIS_NIR + ("B11", "B12"):
            y = Hh[b][t][m]
            ok = np.isfinite(y)
            # clip extreme outliers so a single glint/cloud pixel cannot drive gamma
            q = np.nanpercentile(np.abs(y[ok]), 99.5)
            yy = np.clip(y[ok], -q, q)
            con = np.nan_to_num(Hh["contrast_" + b][m][ok])
            one = np.ones(ok.sum())
            r1 = fit_jk(np.c_[one, pvf[m][ok], bf[m][ok], con], yy, blk[m][ok], {"": 1})
            r2 = fit_jk(np.c_[one, pvf_oth[m][ok], pvf_cap[m][ok], bf[m][ok], con], yy, blk[m][ok],
                        {"oth": 1, "cap": 2})
            rec[f"gamma_{b}"], rec[f"se_{b}"] = r1[""]
            rec[f"gamma_oth_{b}"], rec[f"se_oth_{b}"] = r2["oth"]
            rec[f"gamma_cap_{b}"], rec[f"se_cap_{b}"] = r2["cap"]
        rows.append(rec)
    gdf = pd.DataFrame(rows)
    sc2 = sc.reset_index().rename(columns={"index": "t"})
    gdf = gdf.merge(sc2, on="t", how="left")
    gdf["n_spk_pv"] = [int(spk[t][np.char.startswith(cls.astype(str), "pv_")].sum()) for t in gdf.t]
    gdf["n_spk_roof"] = [int(spk[t][cls == "roof_noPV"].sum()) for t in gdf.t]
    gdf["n_spk_open"] = [int(spk[t][cls == "open_noPV"].sum()) for t in gdf.t]
    gdf.to_csv(out / "scene_gamma.csv", index=False)

    # 4. density cells (100 m and 200 m): spike counts and integrated score vs mapped PV
    score = np.nansum(np.where(usable, np.clip(zmin - 3.0, 0, 10), 0), axis=0)
    for cell in (10, 20):
        r_ = np.arange(Hn) // cell
        c_ = np.arange(Wn) // cell
        cid = r_[:, None] * 10000 + c_[None]
        d = pd.DataFrame({"cid": cid.ravel(), "inside": inside.ravel(),
                          "pv_m2": (pvf * 100).ravel(), "bld_m2": (bf * 100).ravel(),
                          "spikes": n_spk_px.ravel(), "score": score.ravel(),
                          "pixel_scenes": n_clear_px.ravel()})
        g = d.groupby("cid").agg(inside=("inside", "mean"), pv_m2=("pv_m2", "sum"),
                                 bld_m2=("bld_m2", "sum"), spikes=("spikes", "sum"),
                                 score=("score", "sum"), pixel_scenes=("pixel_scenes", "sum"))
        g = g[g.inside >= 0.99]
        g.to_csv(out / f"cells_{cell * 10}m.csv")

    # per-pixel seasonal response: slope of h on the centred sun zenith (deg), strictly
    # clear scenes only; positive = brighter than usual when the sun is low (winter)
    zc = sc.sun_zen.values - np.nanmean(sc.sun_zen.values[scene_clear >= 0.5])
    seas = {}
    for b in ("B02", "B04", "B08"):
        hb = np.where(usable_strict, Hh[b], np.nan)
        w = np.where(np.isfinite(hb), zc[:, None, None], np.nan)
        hm = hb - np.nanmean(hb, axis=0)
        wm = w - np.nanmean(w, axis=0)
        seas[b] = (np.nansum(hm * wm, axis=0) / np.nansum(wm * wm, axis=0)).astype(np.float32)
    for cell in (10, 20):
        r_ = np.arange(Hn) // cell
        c_ = np.arange(Wn) // cell
        cid = (r_[:, None] * 10000 + c_[None]).ravel()
        f = out / f"cells_{cell * 10}m.csv"
        g = pd.read_csv(f).set_index("cid")
        d = pd.DataFrame({"cid": cid, "seas_B08": seas["B08"].ravel(),
                          "seas_B04": seas["B04"].ravel()}).groupby("cid").mean()
        g = g.join(d)
        g.to_csv(f)
    np.savez_compressed(out / "maps.npz", zmin=zmin.astype(np.float16), spk=spk, usable=usable,
                        seas_B02=seas["B02"], seas_B04=seas["B04"], seas_B08=seas["B08"],
                        pv_frac=pvf, bld_frac=bf, inside=inside, cls=cls.astype(str))
    sc.to_csv(out / "scenes.csv", index=False)
    log.info("prep done: %s", out)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("prep")
    p.add_argument("--quadrat", required=True)
    p.add_argument("--tag", required=True)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.cmd == "prep":
        prep(args.quadrat, args.tag)


if __name__ == "__main__":
    main()
