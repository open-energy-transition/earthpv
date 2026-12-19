#!/usr/bin/env python
"""Pakistan pilot of open question 18: the solar capacity the grid's midday load leaves out.

ISMO's hourly system demand (FY2025, 2024-07-01 to 2025-06-30, without K-Electric) is metered
at the grid, so every kW a consumer's own panels supply never shows in it. On a sunny hour the
load is lower than on a cloudy one by that capacity times the yield per kWp. This regresses
the load on the capacity-weighted yield and reads the coefficient as the capacity, in MWp.

**What it measures, and why it is a lower bound.** Capacity that displaces grid supply in
daylight, hour by hour: grid-connected rooftop and captive PV, net-metered or not, and solar
tubewells on grid connections. It cannot see off-grid systems (they never drew on the grid),
households that left the grid, or PV whose saving batteries move to the evening, and its
confounders lean the same way: a cloudy day is cooler and wetter, so cooling and tubewell
pumping fall exactly when PV output falls. Read it beside the atlas, not against it as a
ceiling (`feedback-ember-not-ground-truth`).

**Identification.** One month at a time, the load is regressed on a fixed effect per day
(absorbs anything that moves a whole day: temperature level, rain, holidays, a load-shedding
regime), an hour-of-day profile per day type (weekday, Saturday, Sunday), hour-specific
temperature slopes, rain this hour and over the last three, and the yield. With a day
effect in, the yield is identified only by how deep a day's midday is against its own
morning and evening, compared with the other days of the month: sunny against cloudy.

Checks the fit carries: a day-block bootstrap of every monthly coefficient; a placebo that
pairs each day's load with the yield of the same hours a week later, which must come out
near zero; and the pose and loss factor, which scale the answer and are reported as
variants, not hidden in a constant.

**Errors in the yield bias the answer toward zero.** With a day effect in, all that
identifies the coefficient is each day's cloud anomaly, and a reanalysis gets hourly clouds
partly wrong; classical measurement error shrinks the slope by the share of the anomaly
that is real. So the yield is computed twice, from ERA5 and from NASA POWER's hourly
irradiance (CERES SYN1deg, satellite-observed clouds, errors independent of ERA5's), and
ERA5's is instrumented by POWER's. The ratio of the plain to the instrumented estimate is the
share of the signal ERA5 alone recovers.

Inputs, cached in `data/grid_load/pakistan/` (gitignored; ISMO's terms forbid
redistribution, so the file never leaves this machine):

- ISMO's FY2025 file, at the URL demandcast's `ismo` module keeps (the library lists files
  only behind its own authorization). Hours are interval starts in PKT (UTC+5, no DST).
- ERA5 at 0.25 deg through Open-Meteo's archive API (`models=era5`, CC BY 4.0), at one point
  per 0.5 deg node, for the nodes holding 97% of the atlas's capacity outside K-Electric's
  territory (Karachi and Lasbela districts) and 97% of its buildings. Radiation is the mean
  of the hour before each timestamp. A pose of 18 deg due south is the centre of the glint
  survey's rooftop hump (15 to 21 deg, docs/results/pv-pose.md).

    python scripts/pakistan_grid_load_pilot.py fetch        # ISMO + nodes + ERA5 (~30 min, rate-limited)
    python scripts/pakistan_grid_load_pilot.py fetch-power  # NASA POWER hourly irradiance (~15 min)
    python scripts/pakistan_grid_load_pilot.py fit          # regression, figures, summary.json

Outputs: `results/pakistan_grid_load_pilot/` (monthly.csv, variants.csv, summary.json, two
figures).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "grid_load" / "pakistan"
OUT = ROOT / "results" / "pakistan_grid_load_pilot"

ISMO_URL = ("https://cmsadmin.ismo.gov.pk/storage/uploads/documents/"
            "System%20Demand%20Profile_Hourly_ismo_iaqXjdgb8B.xlsx")
ISMO_XLSX = DATA / "ismo_system_demand_fy2025.xlsx"
START, END = "2024-07-01", "2025-06-30"
PKT = pd.Timedelta(hours=5)

ATLAS_CELLS = ROOT / "docs/assets/interactive/pakistan_evidence_atlas_capacity_by_cell.parquet"
DENSITY_GRID = ROOT / "data/predictions/pakistan/density/grid.geoparquet"
DISTRICTS = ROOT / "data/labels/pakistan_districts.parquet"
KE_DISTRICTS = ("Karachi", "Lasbela")       # K-Electric: Karachi, plus Hub, Uthal and Bela
NODE_DEG = 0.5
NODE_SHARE = 0.97

OPEN_METEO = "https://archive-api.open-meteo.com/v1/archive"
WEATHER_VARS = ["shortwave_radiation", "direct_normal_irradiance", "diffuse_radiation",
                "temperature_2m", "dew_point_2m", "precipitation", "wind_speed_10m"]
BATCH = 10                                  # locations per request
POWER_URL = "https://power.larc.nasa.gov/api/temporal/hourly/point"
POWER_VARS = ["ALLSKY_SFC_SW_DWN", "ALLSKY_SFC_SW_DNI", "ALLSKY_SFC_SW_DIFF"]
BATCH_PAUSE_S = 70                          # a location-year counts as ~26 calls; 600/minute

# Central assumptions, each varied in `fit`.
POSE = (18.0, 180.0)                        # tilt, azimuth (deg)
LOSS = 0.85                                 # inverter, soiling, wiring: AC kWh per DC kWh
GAMMA = -0.004                              # power temperature coefficient, 1/K
ATLAS_EPOCH = "composites 2025-11 to 2026-03"

# Days whose load follows another calendar: Ramadan moves meals and work to other hours,
# and public holidays empty offices. Excluded rather than modelled.
HOLIDAYS = ["2024-07-16", "2024-07-17", "2024-08-14", "2024-09-17", "2024-11-09",
            "2024-12-25", "2025-02-05", "2025-03-23", "2025-03-31", "2025-04-01",
            "2025-04-02", "2025-05-01", "2025-05-28", "2025-06-06", "2025-06-07",
            "2025-06-08", "2025-06-09"]
RAMADAN = ("2025-03-01", "2025-03-30")


# --------------------------------------------------------------------------------------
# fetch
# --------------------------------------------------------------------------------------
def read_ismo(path: Path = ISMO_XLSX) -> pd.Series:
    """The single sheet (Date serial, Hour 0-23 as interval start in PKT, MW) without
    openpyxl, which no pixi environment carries: an xlsx is zipped XML. Indexed by the
    interval start in UTC."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    z = zipfile.ZipFile(path)
    rows = {}
    for c in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iterfind(".//m:c", ns):
        v = c.find("m:v", ns)
        if v is None or c.get("t") == "s":
            continue                                    # header strings
        col, row = c.get("r")[0], int(c.get("r")[1:])
        rows.setdefault(row, {})[col] = float(v.text)
    t = pd.DataFrame.from_dict(rows, orient="index").dropna(subset=["A", "B", "C"])
    pkt = pd.Timestamp("1899-12-30") + pd.to_timedelta(t["A"], unit="D") + pd.to_timedelta(
        t["B"], unit="h")
    s = pd.Series(t["C"].to_numpy(), index=pd.DatetimeIndex(pkt - PKT, name="start_utc"),
                  name="load_mw").sort_index()
    if s.index.duplicated().any():
        raise ValueError(f"{path}: duplicated hours")
    return s


def nodes() -> pd.DataFrame:
    """0.5 deg nodes carrying the atlas's Best outside K-Electric's territory and its
    buildings, each with its share of both."""
    import geopandas as gpd

    cap = pd.read_parquet(ATLAS_CELLS, columns=["lon0", "lat0", "mwp_best"])
    bld = pd.read_parquet(DENSITY_GRID, columns=["lon0", "lat0", "n_buildings"])
    cells = cap.merge(bld, on=["lon0", "lat0"], how="outer").fillna(0.0)
    lon, lat = cells.lon0 + 0.05, cells.lat0 + 0.05
    dist = gpd.read_parquet(DISTRICTS).to_crs(4326)
    ke = dist[dist["name"].isin(KE_DISTRICTS)].union_all()
    cells["ke"] = gpd.GeoSeries(gpd.points_from_xy(lon, lat), crs=4326).within(ke).to_numpy()
    nk = cells[~cells.ke].assign(
        lon=(np.floor(lon / NODE_DEG) * NODE_DEG + NODE_DEG / 2)[~cells.ke],
        lat=(np.floor(lat / NODE_DEG) * NODE_DEG + NODE_DEG / 2)[~cells.ke])
    g = nk.groupby(["lon", "lat"])[["mwp_best", "n_buildings"]].sum().reset_index()
    keep = set()
    for col in ("mwp_best", "n_buildings"):
        o = g.sort_values(col, ascending=False)
        c = o[col].cumsum() / o[col].sum()
        keep |= set(o.index[: int((c < NODE_SHARE).sum()) + 1])
    g = g.loc[sorted(keep)].reset_index(drop=True)
    g["w_pv"] = g.mwp_best / g.mwp_best.sum()
    g["w_bldg"] = g.n_buildings / g.n_buildings.sum()
    g.attrs["mwp_best_non_ke"] = float(cells.loc[~cells.ke, "mwp_best"].sum())
    g.attrs["mwp_best_ke"] = float(cells.loc[cells.ke, "mwp_best"].sum())
    return g


def fetch_weather(nd: pd.DataFrame, path: Path) -> pd.DataFrame:
    """ERA5 hourly at each node, resumable per batch (a rate limit stops a long fetch)."""
    parts_dir = path.parent / "weather_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    for i in range(0, len(nd), BATCH):
        part = parts_dir / f"batch_{i:04d}.parquet"
        if part.exists():
            continue
        b = nd.iloc[i:i + BATCH]
        q = urllib.parse.urlencode({
            "latitude": ",".join(f"{x:.3f}" for x in b.lat),
            "longitude": ",".join(f"{x:.3f}" for x in b.lon),
            "start_date": START, "end_date": (pd.Timestamp(END) + pd.Timedelta(days=1)).date(),
            "hourly": ",".join(WEATHER_VARS), "models": "era5", "timezone": "GMT"})
        for attempt in range(8):
            try:
                with urllib.request.urlopen(f"{OPEN_METEO}?{q}", timeout=180) as r:
                    js = json.load(r)
                break
            except Exception as e:  # noqa: BLE001 -- 429s and resets: wait and retry
                wait = 90 * (attempt + 1)
                print(f"  batch {i}: {e}; retry in {wait} s", flush=True)
                time.sleep(wait)
        else:
            raise SystemExit(f"batch {i}: gave up")
        js = js if isinstance(js, list) else [js]
        frames = []
        for (k, node), loc in zip(b.iterrows(), js):
            h = pd.DataFrame(loc["hourly"])
            h["time"] = pd.to_datetime(h["time"])
            h["node"] = k
            frames.append(h)
        pd.concat(frames).to_parquet(part)
        print(f"  weather {min(i + BATCH, len(nd))}/{len(nd)} nodes", flush=True)
        time.sleep(BATCH_PAUSE_S)
    w = pd.concat([pd.read_parquet(p) for p in sorted(parts_dir.glob("batch_*.parquet"))])
    w.to_parquet(path)
    return w


def fetch_power(nd: pd.DataFrame, path: Path) -> pd.DataFrame:
    """NASA POWER hourly GHI, DNI and DHI at each node (UTC labels), resumable per node."""
    parts_dir = path.parent / "power_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    s0, s1 = pd.Timestamp(START) - pd.Timedelta(days=1), pd.Timestamp(END) + pd.Timedelta(days=1)
    for k, r in nd.iterrows():
        part = parts_dir / f"node_{k:04d}.parquet"
        if part.exists():
            continue
        q = urllib.parse.urlencode({
            "parameters": ",".join(POWER_VARS), "community": "RE", "format": "JSON",
            "longitude": f"{r.lon:.3f}", "latitude": f"{r.lat:.3f}", "time-standard": "UTC",
            "start": s0.strftime("%Y%m%d"), "end": s1.strftime("%Y%m%d")})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(f"{POWER_URL}?{q}", timeout=180) as resp:
                    par = json.load(resp)["properties"]["parameter"]
                break
            except Exception as e:  # noqa: BLE001 -- throttling and resets: wait and retry
                print(f"  node {k}: {e}; retry", flush=True)
                time.sleep(30 * (attempt + 1))
        else:
            raise SystemExit(f"node {k}: gave up")
        t = pd.DataFrame(par).replace(-999.0, np.nan)
        t.index = pd.to_datetime(t.index, format="%Y%m%d%H")
        t.index.name = "label"
        t.assign(node=k).reset_index().to_parquet(part)
        if k % 20 == 0:
            print(f"  power node {k}/{len(nd)}", flush=True)
        time.sleep(1.0)
    pw = pd.concat([pd.read_parquet(p) for p in sorted(parts_dir.glob("node_*.parquet"))])
    pw.to_parquet(path)
    return pw


def cmd_fetch_power(_args) -> None:
    nd = pd.read_csv(DATA / "nodes.csv", index_col="node")
    pw = fetch_power(nd, DATA / "power.parquet")
    print(f"power done: {pw['node'].nunique()} nodes, {len(pw)} rows")


def cmd_fetch(_args) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    if not ISMO_XLSX.exists():
        req = urllib.request.Request(ISMO_URL, headers={"User-Agent": "earthpv-research"})
        ISMO_XLSX.write_bytes(urllib.request.urlopen(req, timeout=120).read())
    load = read_ismo()
    load.to_frame().to_parquet(DATA / "ismo_load.parquet")
    print(f"ISMO: {len(load)} hours, {load.index.min()} to {load.index.max()} UTC, "
          f"mean {load.mean():,.0f} MW")
    nd = nodes()
    nd.to_csv(DATA / "nodes.csv", index_label="node")
    (DATA / "nodes_meta.json").write_text(json.dumps(nd.attrs, indent=2))
    print(f"{len(nd)} nodes of {NODE_DEG} deg; atlas Best outside K-Electric "
          f"{nd.attrs['mwp_best_non_ke']:,.1f} MWp (inside {nd.attrs['mwp_best_ke']:,.1f})")
    fetch_weather(nd, DATA / "weather.parquet")
    print("weather done")


# --------------------------------------------------------------------------------------
# fit
# --------------------------------------------------------------------------------------
def yield_per_kwp(w: pd.DataFrame, nd: pd.DataFrame, tilt: float, azimuth: float,
                  loss: float = LOSS) -> pd.Series:
    """Capacity-weighted AC output per kWp DC, per hour, indexed by the interval START in
    UTC (Open-Meteo stamps each hour's mean radiation at its end)."""
    import pvlib

    out = None
    for k, g in w.groupby("node"):
        g = g.sort_values("time")
        mid = pd.DatetimeIndex(g["time"] - pd.Timedelta(minutes=30), tz="UTC")
        sp = pvlib.solarposition.get_solarposition(mid, nd.at[k, "lat"], nd.at[k, "lon"])
        poa = pvlib.irradiance.get_total_irradiance(
            tilt, azimuth, sp["apparent_zenith"], sp["azimuth"],
            g["direct_normal_irradiance"].to_numpy(), g["shortwave_radiation"].to_numpy(),
            g["diffuse_radiation"].to_numpy(),
            dni_extra=pvlib.irradiance.get_extra_radiation(mid), model="haydavies")
        e = np.nan_to_num(poa["poa_global"].to_numpy(), nan=0.0).clip(min=0.0)
        tc = pvlib.temperature.sapm_cell(
            e, g["temperature_2m"].to_numpy(), g["wind_speed_10m"].to_numpy() / 3.6,
            **pvlib.temperature.TEMPERATURE_MODEL_PARAMETERS["sapm"]["open_rack_glass_polymer"])
        ac = loss * (e / 1000.0) * (1 + GAMMA * (tc - 25.0))
        s = pd.Series(ac * nd.at[k, "w_pv"], index=mid.tz_localize(None) - pd.Timedelta(minutes=30))
        out = s if out is None else out.add(s, fill_value=0.0)
    return out.rename("yield")


def weighted(w: pd.DataFrame, nd: pd.DataFrame, col: str) -> pd.Series:
    """Building-weighted mean of a weather variable, indexed by the interval start (UTC):
    an instantaneous value stamped at the hour's end is shifted back by half an hour by
    averaging the two stamps either side of the interval's middle."""
    x = w.assign(v=w[col] * w["node"].map(nd["w_bldg"])).groupby("time")["v"].sum()
    if col == "precipitation":                   # an hourly sum, stamped at the hour's end
        return x.shift(-1).rename(col)
    return ((x + x.shift(-1)) / 2).rename(col)


def frame(load: pd.Series, w: pd.DataFrame, nd: pd.DataFrame, y: pd.Series) -> pd.DataFrame:
    d = pd.DataFrame({"load": load})
    d["yield"] = y.reindex(d.index)
    for col in ("temperature_2m", "dew_point_2m", "precipitation"):
        d[col] = weighted(w, nd, col).reindex(d.index)
    d["rain3"] = d["precipitation"].rolling(3, min_periods=1).sum()
    local = d.index + PKT
    d["date"] = local.normalize()
    d["hour"] = local.hour
    d["daytype"] = np.select([local.dayofweek == 6, local.dayofweek == 5], [2, 1], 0)
    d["month"] = local.to_period("M")
    bad = set(pd.to_datetime(HOLIDAYS)) | set(pd.date_range(*RAMADAN))
    d = d[~d["date"].isin(bad)].dropna()
    full = d.groupby("date")["load"].transform("size") == 24
    return d[full]


def design(d: pd.DataFrame, ycol: str = "yield", controls: str = "full") -> tuple:
    """Design matrix of the monthly regression; the yield column is the last one."""
    n = len(d)
    days = pd.get_dummies(d["date"]).to_numpy(float)
    hd = pd.get_dummies(d["hour"].astype(str) + "_" + d["daytype"].astype(str)).to_numpy(float)
    cols = [days, hd]
    if controls in ("full", "temp"):
        h = pd.get_dummies(d["hour"]).to_numpy(float)
        t = d["temperature_2m"].to_numpy()[:, None]
        cols.append(h * (t - t.mean()))
    if controls == "full":
        cols.append(d[["precipitation", "rain3", "dew_point_2m"]].to_numpy(float)
                    - d[["precipitation", "rain3", "dew_point_2m"]].to_numpy(float).mean(0))
    cols.append(d[ycol].to_numpy(float).reshape(n, 1))
    return np.hstack(cols), d["load"].to_numpy(float)


def coef(X: np.ndarray, y: np.ndarray) -> float:
    """Minimum-norm least squares (the day and day-type profiles are collinear, which moves
    no estimable coefficient); the capacity is minus the yield's coefficient, in MWp."""
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    return -float(b[-1])


def _resid(C: np.ndarray, v: np.ndarray) -> np.ndarray:
    return v - C @ np.linalg.lstsq(C, v, rcond=None)[0]


def estimates(d: pd.DataFrame, controls: str = "full") -> dict:
    """Capacity (MWp) by plain least squares on ERA5's yield and on POWER's, and by ERA5's
    instrumented by POWER's, all after partialling out the same controls (Frisch-Waugh)."""
    X, y = design(d, "yield", controls)
    C = X[:, :-1]
    ry, rx = _resid(C, y), _resid(C, X[:, -1])
    out = {"ols_era5": -float(rx @ ry / (rx @ rx)), "yield_resid_sd": float(rx.std())}
    if "yield_power" in d:
        rz = _resid(C, d["yield_power"].to_numpy(float))
        out["ols_power"] = -float(rz @ ry / (rz @ rz))
        out["iv"] = -float(rz @ ry / (rz @ rx))
        out["first_stage_r"] = float(np.corrcoef(rz, rx)[0, 1])
    return out


def fit_month(d: pd.DataFrame, ycol: str = "yield", controls: str = "full",
              n_boot: int = 0, seed: int = 0) -> dict:
    """Point estimates, and with `n_boot` a day-block bootstrap of each (5-95%)."""
    g = d if ycol == "yield" else d.assign(**{"yield": d[ycol]})
    out = {**estimates(g, controls), "n_days": int(d["date"].nunique())}
    out["mwp"] = out["ols_era5"]
    if n_boot:
        rng = np.random.default_rng(seed)
        days = d["date"].unique()
        by_day = {k: v for k, v in g.groupby("date")}
        reps = []
        for _ in range(n_boot):
            pick = rng.choice(days, size=len(days), replace=True)
            b = pd.concat([by_day[k].assign(date=k + pd.Timedelta(seconds=i))
                           for i, k in enumerate(pick)])
            reps.append(estimates(b, controls))
        for key in ("ols_era5", "ols_power", "iv"):
            if key in out:
                lo, hi = np.percentile([r[key] for r in reps], [5, 95])
                out[f"{key}_lo"], out[f"{key}_hi"] = float(lo), float(hi)
    return out


def power_yield(pw: pd.DataFrame, w: pd.DataFrame, nd: pd.DataFrame, tilt: float,
                azimuth: float, loss: float = LOSS, shift_h: int = 0) -> pd.Series:
    """The same yield from NASA POWER's GHI, DNI and DHI (ERA5's temperature and wind for the
    cell temperature), each label read as the start of its hour plus `shift_h`."""
    pw = pw.rename(columns={"ALLSKY_SFC_SW_DWN": "shortwave_radiation",
                            "ALLSKY_SFC_SW_DNI": "direct_normal_irradiance",
                            "ALLSKY_SFC_SW_DIFF": "diffuse_radiation"})
    pw = pw.assign(time=pw["label"] + pd.Timedelta(hours=1 + shift_h))   # to an end stamp
    met = w[["node", "time", "temperature_2m", "wind_speed_10m"]]
    m = pw.merge(met, on=["node", "time"], how="inner")
    m[["shortwave_radiation", "direct_normal_irradiance", "diffuse_radiation"]] = m[
        ["shortwave_radiation", "direct_normal_irradiance", "diffuse_radiation"]].fillna(0.0)
    return yield_per_kwp(m, nd, tilt, azimuth, loss).rename("yield_power")


def power_shift(pw: pd.DataFrame, w: pd.DataFrame, nd: pd.DataFrame) -> tuple[int, dict]:
    """The hour offset that best lines POWER's yield up with ERA5's (correlation of the
    capacity-weighted series), and the correlation at each offset tried."""
    ref = yield_per_kwp(w, nd, *POSE)
    cors = {}
    for k in (-1, 0, 1):
        yp = power_yield(pw, w, nd, *POSE, shift_h=k)
        both = pd.concat([ref, yp], axis=1).dropna()
        cors[k] = float(both.corr().iloc[0, 1])
    return max(cors, key=cors.get), cors


def midday_index(load: pd.Series) -> pd.Series:
    """demandcast's index: the 3 h around solar noon (10:30-13:30 solar time, about
    11:00-14:00 PKT at 70 E) over the 2 h from 07:00 and from 15:00, median per month."""
    local = load.copy()
    local.index = local.index + PKT + pd.Timedelta(minutes=30)     # interval middles
    h = local.index.hour
    day = local.index.normalize()
    mid = local[(h >= 11) & (h < 14)].groupby(day[(h >= 11) & (h < 14)]).mean()
    sh = local[((h >= 7) & (h < 9)) | ((h >= 15) & (h < 17))]
    sh = sh.groupby(sh.index.normalize()).mean()
    r = (mid / sh).dropna()
    return r.groupby(r.index.to_period("M")).median()


def cmd_fit(args) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    load = pd.read_parquet(DATA / "ismo_load.parquet")["load_mw"]
    w = pd.read_parquet(DATA / "weather.parquet")
    nd = pd.read_csv(DATA / "nodes.csv", index_col="node")
    meta = json.loads((DATA / "nodes_meta.json").read_text())
    pw = pd.read_parquet(DATA / "power.parquet") if (DATA / "power.parquet").exists() else None

    y0 = yield_per_kwp(w, nd, *POSE)
    d = frame(load, w, nd, y0)
    shift, cors = (None, {})
    if pw is not None:
        shift, cors = power_shift(pw, w, nd)
        d["yield_power"] = power_yield(pw, w, nd, *POSE, shift_h=shift).reindex(d.index)
        d = d.dropna(subset=["yield_power"])
        print(f"POWER label offset {shift:+d} h (correlation with ERA5 by offset: "
              f"{ {k: round(v, 3) for k, v in cors.items()} })")
    d["yield_placebo"] = np.nan
    for _m, g in d.groupby("month"):            # the same hours a week later, same month
        dates = np.sort(g["date"].unique())
        nxt = {a: dates[(i + 7) % len(dates)] for i, a in enumerate(dates)}
        key = pd.MultiIndex.from_arrays([g["date"].map(nxt), g["hour"]])
        yy = g.set_index(["date", "hour"])["yield"]
        d.loc[g.index, "yield_placebo"] = yy.reindex(key).to_numpy()

    rows = []
    for m, g in d.groupby("month"):
        r = {"month": str(m), **fit_month(g, n_boot=args.boot, seed=int(m.ordinal))}
        r["placebo_mwp"] = fit_month(g.drop(columns="yield_power", errors="ignore"),
                                     "yield_placebo")["mwp"]
        r["no_controls_mwp"] = fit_month(g, controls="none")["mwp"]
        r["temp_only_mwp"] = fit_month(g, controls="temp")["mwp"]
        r["mean_load_mw"] = float(g["load"].mean())
        r["midday_yield"] = float(g.loc[g["hour"].between(11, 13), "yield"].mean())
        rows.append(r)
        iv = (f"  IV {r['iv'] / 1000:6.1f} ({r['iv_lo'] / 1000:5.1f}-{r['iv_hi'] / 1000:5.1f})"
              f"  POWER {r['ols_power'] / 1000:5.1f}  r1 {r['first_stage_r']:.2f}"
              if "iv" in r and "iv_lo" in r else "")
        print(f"{m}: ERA5 {r['mwp'] / 1000:6.1f} GWp (90% {r.get('ols_era5_lo', np.nan) / 1000:5.1f}-"
              f"{r.get('ols_era5_hi', np.nan) / 1000:5.1f}){iv}  placebo "
              f"{r['placebo_mwp'] / 1000:5.1f}  days {r['n_days']}", flush=True)
    monthly = pd.DataFrame(rows)
    monthly["midday_index"] = monthly["month"].map(
        {str(k): v for k, v in midday_index(load).items()})
    monthly.to_csv(OUT / "monthly.csv", index=False)

    # Pose and loss scale every month alike: report them once, on the last quarter's months.
    variants = []
    last_q = d[d["month"] >= d["month"].max() - 2]
    for name, tilt, az, loss in [("central 18/180", *POSE, LOSS), ("tilt 5", 5.0, 180.0, LOSS),
                                 ("tilt 30", 30.0, 180.0, LOSS), ("azimuth 150", 18.0, 150.0, LOSS),
                                 ("loss 0.75", *POSE, 0.75), ("loss 0.95", *POSE, 0.95)]:
        same_pose = (tilt, az) == POSE
        yv = y0 * loss / LOSS if same_pose else yield_per_kwp(w, nd, tilt, az, loss)
        g = last_q.assign(**{"yield": yv.reindex(last_q.index).to_numpy()})
        if pw is not None:
            pv = (g["yield_power"] * loss / LOSS if same_pose else
                  power_yield(pw, w, nd, tilt, az, loss, shift).reindex(last_q.index))
            g = g.assign(yield_power=np.asarray(pv))
        per = [estimates(gm) for _, gm in g.groupby("month")]
        variants.append({"variant": name, **{k: float(np.mean([e[k] for e in per]))
                                             for k in ("ols_era5", "iv") if k in per[0]}})
    pd.DataFrame(variants).to_csv(OUT / "variants.csv", index=False)

    q = monthly.tail(3)
    summary = {
        "load": "ISMO actual metered hourly system demand, FY2025, without K-Electric",
        "weather": "ERA5 via Open-Meteo archive and NASA POWER hourly (CERES SYN1deg), "
                   "0.5 deg nodes", "n_nodes": int(len(nd)),
        "excluded": "Ramadan 2025-03-01..30, Eid and public holidays, incomplete days",
        "pose_tilt_azimuth": list(POSE), "loss": LOSS,
        "power_label_offset_h": shift, "power_offset_correlations": cors,
        "last_quarter_months": q["month"].tolist(),
        "last_quarter_ols_era5_mwp": float(q["ols_era5"].mean()),
        "last_quarter_iv_mwp": float(q["iv"].mean()) if "iv" in q else None,
        "full_year_ols_era5_mwp": float(monthly["ols_era5"].mean()),
        "full_year_iv_mwp": float(monthly["iv"].mean()) if "iv" in monthly else None,
        "attenuation_ols_over_iv": (float(monthly["ols_era5"].sum() / monthly["iv"].sum())
                                    if "iv" in monthly else None),
        "atlas_best_non_ke_mwp": meta["mwp_best_non_ke"], "atlas_epoch": ATLAS_EPOCH,
        "placebo_median_abs_mwp": float(monthly["placebo_mwp"].abs().median()),
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    figures(monthly, d, meta)
    print(json.dumps(summary, indent=2))


def figures(monthly: pd.DataFrame, d: pd.DataFrame, meta: dict) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 4.2))
    x = np.arange(len(monthly))
    for key, col, lab, off in [("ols_era5", "#7a9cc0", "ERA5 yield, least squares", -0.12),
                               ("iv", "#2a6fb0", "ERA5 instrumented by NASA POWER", 0.12)]:
        if f"{key}_lo" not in monthly:
            continue
        ax.errorbar(x + off, monthly[key] / 1000,
                    yerr=[(monthly[key] - monthly[f"{key}_lo"]) / 1000,
                          (monthly[f"{key}_hi"] - monthly[key]) / 1000],
                    fmt="o", color=col, capsize=3, label=f"{lab} (90%)")
    ax.plot(x, monthly["placebo_mwp"] / 1000, "x", color="#999999", label="placebo (yield a week later)")
    ax.axhline(meta["mwp_best_non_ke"] / 1000, color="#c77700", ls="--",
               label=f"atlas Best outside K-Electric ({ATLAS_EPOCH})")
    ax.axhline(0, color="#444444", lw=0.6)
    ax.set_xticks(x, monthly["month"], rotation=45, ha="right")
    ax.set_ylabel("GWp")
    ax.set_title("Pakistan: solar capacity missing from ISMO's hourly load, FY2025")
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "monthly_capacity.png", dpi=150)

    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4), sharey=True)
    for ax, m in zip(axes, [d["month"].min(), d["month"].min() + 4, d["month"].max()]):
        g = d[d["month"] == m]
        daily = g.groupby("date")["yield"].sum()
        lo, hi = daily.quantile([1 / 3, 2 / 3])
        for sel, lab, c in [(daily <= lo, "cloudiest third", "#7a7a7a"),
                            (daily >= hi, "sunniest third", "#d08a00")]:
            p = g[g["date"].isin(daily.index[sel])]
            prof = p.groupby("hour")["load"].mean()
            ax.plot(prof.index, prof / prof.mean(), color=c, label=lab)
        ax.set_title(str(m))
        ax.set_xlabel("hour (PKT)")
    axes[0].set_ylabel("load / daily mean")
    axes[0].legend(fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "sunny_vs_cloudy_profiles.png", dpi=150)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    sub.add_parser("fetch-power")
    f = sub.add_parser("fit")
    f.add_argument("--boot", type=int, default=300, help="day-block bootstrap replicates")
    args = ap.parse_args()
    {"fetch": cmd_fetch, "fetch-power": cmd_fetch_power, "fit": cmd_fit}[args.cmd](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
