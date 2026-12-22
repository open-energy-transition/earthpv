#!/usr/bin/env python
"""The size-class bridge (step 0.2 of docs/issues/europepv-below-400-release-plan.md).

The half below 400 m2 prices installations up to about 72 kWp (400 m2 of modules at
0.18 kWp/m2), but most registers cut their small class elsewhere: 10 kVA (Wallonia), 15 kWp
(the Netherlands), 20 kW (Sweden), 30 kW (Portugal), 50 kVA (Hungary), 50 kW (Poland),
100 kW (Switzerland, Czechia, Germany's published fit). A register that stops at E prices
capacity up to E; the bridge B(E) = capacity up to 72 kW / capacity up to E says how much
to scale it (B > 1 below 72, B < 1 above).

Measured here in every register on disk that sizes each unit, or bins small units finely:

* Germany: MaStR rooftop units per Gemeinde in bins (<= 10, 30, 72, 100 kW), cut-off
  2025-09-30 (`data/calibration/mastr_rooftop_counts.parquet`; the per-unit sqlite was
  deleted in a cleanup, so 15/20/36/50 are not measured there);
* Switzerland: BFE units on buildings (attached or integrated), in operation by 2026-06-30;
* Luxembourg: Leneda, every PV installation (no placement field), 2026-12-14;
* Flanders: Fluvius, every PV installation, inverter kVA, 2026-11-30;
* Catalonia: the Generalitat's register, every PV installation, end of 2023.

For each register and edge: the national B(E), and its spread across municipalities
(capacity-weighted quartiles of the municipal ratio over municipalities holding at least
100 kW up to E), which is what a single national bridge gets wrong locally. The registers
without a placement field mix in small ground plants, which pull B up slightly.

    python scripts/size_class_bridge.py   # -> results/size_class_bridge/{bridge.csv,bridge.json}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
REG = REPO / "data" / "registers"
OUT = REPO / "results" / "size_class_bridge"
EDGES = (10.0, 15.0, 20.0, 30.0, 36.0, 50.0, 100.0)
TARGET = 72.0
MIN_MUNI_KW = 100.0


def _units_switzerland() -> pd.DataFrame:
    p = pd.read_csv(REG / "switzerland" / "raw_20261125" / "ElectricityProductionPlant.csv",
                    usecols=["BeginningOfOperation", "TotalPower", "SubCategory",
                             "PlantCategory", "Municipality"])
    pv = p[(p.SubCategory == "subcat_2") & p.PlantCategory.isin(["plantcat_8", "plantcat_9"])]
    pv = pv[pd.to_datetime(pv.BeginningOfOperation, errors="coerce") <= "2026-06-30"]
    return pd.DataFrame({"muni": pv["Municipality"].astype(str), "kw": pv.TotalPower.astype(float)})


def _units_luxembourg() -> pd.DataFrame:
    t = pd.read_csv(REG / "luxembourg" / "raw_20261216" /
                    "open-data-power-generation-weekly-2026-12-14-not-grouped.csv", dtype=str)
    t = t[t["Type d'installation"] == "Installation photovoltaïque"]
    return pd.DataFrame({"muni": t["LAU2"], "kw": t["Puissance installée [kW]"].astype(float)})


def _units_flanders() -> pd.DataFrame:
    t = pd.read_csv(REG / "belgium" / "raw_20261216" / "fluvius_1_20_pv.csv", sep=";",
                    encoding="utf-8-sig", dtype={"postcode": str})
    pcm = pd.DataFrame(json.loads((REG / "belgium" / "raw_20261216" /
                                   "fluvius_1_17_postcode_gemeente_202609.json").read_text())["results"])
    pc2g = dict(zip(pcm["leveringsadres_postcode"], pcm["leveringsadres_gemeente"]))
    return pd.DataFrame({"muni": t["postcode"].map(pc2g).fillna("?"),
                         "kw": t["geinstalleerd_productievermogen_kva"].astype(float)})


def _units_catalonia() -> pd.DataFrame:
    t = pd.read_csv(REG / "catalonia" / "raw_20261216" / "cat_installacions_pv.csv",
                    dtype={"codi_municipi": str, "any": str})
    t = t[t["any"] == t["any"].max()]
    return pd.DataFrame({"muni": t["codi_municipi"], "kw": t["pot_ncia_kw"].astype(float)})


UNIT_REGISTERS = {
    "switzerland": ("BFE, units on buildings, 2026-06-30", _units_switzerland),
    "luxembourg": ("Leneda, all PV units, 2026-12-14", _units_luxembourg),
    "flanders": ("Fluvius, all PV units (kVA), 2026-11-30", _units_flanders),
    "catalonia": ("Generalitat register, all PV units, 2023", _units_catalonia),
}


def _wquart(r: np.ndarray, w: np.ndarray) -> list[float]:
    o = np.argsort(r)
    r, w = r[o], w[o]
    c = np.cumsum(w) / w.sum()
    return [round(float(r[np.searchsorted(c, q)]), 3) for q in (0.25, 0.5, 0.75)]


def bridge_from_units(u: pd.DataFrame) -> dict:
    out = {"units": int(len(u)), "mw_le_72": round(float(u.kw[u.kw <= TARGET].sum() / 1e3), 1)}
    for e in EDGES:
        num = u.kw[u.kw <= TARGET].groupby(u.muni[u.kw <= TARGET]).sum()
        den = u.kw[u.kw <= e].groupby(u.muni[u.kw <= e]).sum()
        nat = float(num.sum() / den.sum())
        j = pd.concat([num.rename("n"), den.rename("d")], axis=1).fillna(0.0)
        j = j[j.d >= MIN_MUNI_KW]
        out[f"{e:g}"] = {"national": round(nat, 4),
                         "municipal_q25_q50_q75": _wquart((j.n / j.d).to_numpy(), j.d.to_numpy()),
                         "municipalities": int(len(j))}
    return out


def bridge_germany() -> dict:
    d = pd.read_parquet(REPO / "data" / "calibration" / "mastr_rooftop_counts.parquet")
    out = {"units": int(d.n_rooftop_units.sum()), "mw_le_72": round(float(d.kw_le_72.sum() / 1e3), 1)}
    for e, col in ((10.0, "kw_le_10"), (30.0, "kw_le_30"), (100.0, "kw_le_100")):
        j = d[d[col] >= MIN_MUNI_KW]
        out[f"{e:g}"] = {"national": round(float(d.kw_le_72.sum() / d[col].sum()), 4),
                         "municipal_q25_q50_q75": _wquart((j.kw_le_72 / j[col]).to_numpy(),
                                                          j[col].to_numpy()),
                         "municipalities": int(len(j))}
    return out


def main() -> int:
    res = {"germany": {"source": "MaStR rooftop units in bins, 2025-09-30", **bridge_germany()}}
    for k, (src, fn) in UNIT_REGISTERS.items():
        res[k] = {"source": src, **bridge_from_units(fn())}
    rows = []
    for k, r in res.items():
        for e in EDGES:
            v = r.get(f"{e:g}")
            if v:
                q = v["municipal_q25_q50_q75"]
                rows.append({"register": k, "edge_kw": e, "bridge_national": v["national"],
                             "muni_q25": q[0], "muni_q50": q[1], "muni_q75": q[2],
                             "municipalities": v["municipalities"]})
    t = pd.DataFrame(rows)
    summ = (t.groupby("edge_kw").bridge_national
            .agg(["count", "min", "median", "max"]).round(4).reset_index())
    OUT.mkdir(parents=True, exist_ok=True)
    t.to_csv(OUT / "bridge.csv", index=False)
    (OUT / "bridge.json").write_text(json.dumps(
        {"target_kw": TARGET, "registers": res,
         "by_edge": summ.to_dict(orient="records")}, indent=2))
    print(t.pivot(index="edge_kw", columns="register", values="bridge_national").to_string())
    print(summ.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
