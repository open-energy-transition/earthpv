#!/usr/bin/env python
"""EuropePV's generation: its capacity layout run through atlite on PyPSA-Eur's cutout.

Deliberately small, so it can be read in one sitting. It imports nothing from EarthPV and
makes exactly two atlite calls per weather year, with PyPSA-Eur's own solar resource
settings (configs/europepv.yaml `pv`):

1. `cutout.pv(..., matrix=M, index=rows)`: hourly output in MW of every (country,
   placement) row. M[row, cell] is that row's capacity in the cell, in MW
   (europepv_cutout_by_country.parquet, from scripts/europepv_layout.py), cells in
   `cutout.grid` order (y-major).
2. `cutout.pv(..., aggregate_time="mean")`: every cell's mean capacity factor, for the
   yield map and the EuropePV page's generation figure.

Capacities are module (DC) MWp and no `dc_ac_ratio` is passed, so the output is per unit
of DC capacity with no inverter limit. CSP is not PV and is left out, and so is the
capacity outside the cutout (the Canary Islands, Madeira, the Azores; the layout's
summary.json names it). Writes, under <layout>/atlite/<year>/: profiles.nc
(generation_mw per row and hour, capacity_mw per row), capacity_factor.nc (per cell) and
summary.json (per row and country: MW, TWh, kWh/kWp).

    python scripts/europepv_atlite.py --year 2024   # in an environment with atlite 0.8
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import atlite
import numpy as np
import pandas as pd
import scipy.sparse as sp
import yaml

ROWS = {"rooftop": "best_roof_mw", "ground": "best_ground_mw", "unsplit": "best_unk_mw"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--year", required=True)
    ap.add_argument("--config", type=Path, default=Path("configs/europepv.yaml"))
    ap.add_argument("--layout", type=Path, default=Path("data/europepv"))
    args = ap.parse_args()
    cfg = yaml.safe_load(args.config.read_text())
    grid = cfg["cutout"]

    cutout = atlite.Cutout(grid["weather"][args.year])
    x, y = cutout.data["x"].to_numpy(), cutout.data["y"].to_numpy()
    nx, ny = len(x), len(y)
    # The layout indexes cells from the cutout's south-west centre, as atlite stores them.
    assert np.allclose(x, grid["x"][0] + grid["dx"] * np.arange(nx)), "cutout x is not the grid"
    assert np.allclose(y, grid["y"][0] + grid["dy"] * np.arange(ny)), "cutout y is not the grid"
    gx, gy = cutout.grid["x"].to_numpy(), cutout.grid["y"].to_numpy()
    assert np.allclose(gx[:nx], x) and np.allclose(gy[::nx], y), "cutout.grid is not y-major"

    cells = pd.read_parquet(args.layout / "europepv_cutout_by_country.parquet")
    inside = (cells["kx"] >= 0) & (cells["kx"] < nx) & (cells["ky"] >= 0) & (cells["ky"] < ny)
    # A weather file may stop short of the configured grid. What the layout holds on the cells
    # it lacks would vanish here, unlike the islands beyond the grid, which are left out.
    gnx = round((grid["x"][1] - grid["x"][0]) / grid["dx"]) + 1
    gny = round((grid["y"][1] - grid["y"][0]) / grid["dy"]) + 1
    lost = cells[~inside & cells["kx"].between(0, gnx - 1) & cells["ky"].between(0, gny - 1)]
    lost = lost.groupby("country")[list(ROWS.values())].sum().sum(axis=1)
    missing_mw = lost.sum()
    if missing_mw > 0:
        raise SystemExit(f"{grid['weather'][args.year]} covers {nx} x {ny} of the grid's "
                         f"{gnx} x {gny} cells and would drop {missing_mw:,.6g} MW of the "
                         f"layout ({', '.join(lost.index[lost > 0])}).")
    cells = cells[inside]
    rows, r, c, v = [], [], [], []
    for country in sorted(cells["country"].unique()):
        for place, col in ROWS.items():
            sel = cells[(cells["country"] == country) & (cells[col] > 0)]
            if sel.empty:
                continue
            r += [len(rows)] * len(sel)
            c += list(sel["ky"] * nx + sel["kx"])  # atlite stacks cells as (y, x)
            v += list(sel[col])
            rows.append((country, place))
    matrix = sp.csr_matrix((v, (r, c)), shape=(len(rows), ny * nx))
    index = pd.Index([f"{k} {p}" for k, p in rows], name="row")
    cap = pd.Series(np.asarray(matrix.sum(axis=1)).ravel(), index=index)

    out = args.layout / "atlite" / args.year
    out.mkdir(parents=True, exist_ok=True)
    pv = dict(cfg["pv"])
    gen = cutout.pv(**pv, matrix=matrix, index=index, aggregate_time=None)
    ds = gen.rename("generation_mw").to_dataset()
    ds["capacity_mw"] = ("row", cap.reindex(ds["row"].to_numpy()).to_numpy())
    ds.attrs.update(cutout=grid["name"], weather_year=str(args.year),
                    capacity="module (DC) MWp", panel=str(pv["panel"]),
                    orientation=json.dumps(pv["orientation"]),
                    dc_ac_ratio="none: output per unit of DC capacity, no inverter limit")
    ds.to_netcdf(out / "profiles.nc")
    cf = cutout.pv(**pv, aggregate_time="mean")
    cf.rename("capacity_factor").to_dataset().to_netcdf(out / "capacity_factor.nc")

    twh = gen.sum("time").to_series().reindex(cap.index) / 1e6
    by_row = pd.DataFrame({"country": [k for k, _ in rows], "mw": cap, "twh": twh})
    by_row["kwh_per_kwp"] = by_row["twh"] * 1e6 / by_row["mw"]
    by_c = by_row.groupby("country")[["mw", "twh"]].sum()
    by_c["kwh_per_kwp"] = by_c["twh"] * 1e6 / by_c["mw"]
    rnd = lambda d: {k: round(float(val), 3) for k, val in d.items() if k != "country"}  # noqa: E731
    summary = {
        "year": str(args.year), "hours": int(gen.sizes["time"]), "cutout": grid["name"],
        "pv": pv, "mw": round(float(cap.sum()), 1), "twh": round(float(twh.sum()), 2),
        "kwh_per_kwp": round(float(twh.sum() * 1e6 / cap.sum()), 1),
        "rows": {k: rnd(d) for k, d in by_row.to_dict("index").items()},
        "countries": {k: rnd(d) for k, d in by_c.to_dict("index").items()},
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"{args.year}: {len(rows)} rows, {cap.sum():,.0f} MW, {twh.sum():,.1f} TWh "
          f"({summary['kwh_per_kwp']:.0f} kWh/kWp) -> {out}")


if __name__ == "__main__":
    main()
