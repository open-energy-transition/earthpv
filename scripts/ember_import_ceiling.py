"""Upper ceiling per country from Ember's China solar-panel export data.

**Why.** Almost every solar panel installed since 2017 outside China, India and the United
States was made in China, and China's customs (GACC) publishes exports by destination
every month. Ember turns them into module capacity (value in USD divided by the month's
average module price) and publishes the result under CC-BY-4.0. Panels imported into a
country from January 2017 up to the end of an atlas's imagery window are therefore a
ceiling on what that atlas could have counted as built since 2017: some imported panels
sit in warehouses, are re-exported or have not been installed yet, and none imported later
can be on the imagery.

**Where it is not a ceiling**, and the atlas says so instead of calling it one:
countries whose fleet largely predates 2017 or is not supplied from China (India's
domestic manufacturing, Germany's and France's pre-2017 fleets and EU imports routed
through the Netherlands). `NOT_A_CEILING` carries the reason shown on the page.

    python scripts/ember_import_ceiling.py \\
        --csv data/external/ember_20261019/mart_solar_exports_full_release_monthly.csv

Writes configs/external/ember_china_panel_imports.yaml, which `atlas.build_evidence_atlas`
reads (one entry per AOI). Source:
https://ember-energy.org/data/china-solar-exports-data/
"""

from __future__ import annotations

import argparse
import datetime
import sys
from pathlib import Path

import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
OUT = REPO / "configs" / "external" / "ember_china_panel_imports.yaml"
URL = ("https://files.ember-energy.org/public-downloads/customs/outputs/"
       "mart_solar_exports_full_release_monthly.csv")

# AOI -> Ember's area name, where they differ from the AOI's division name.
EMBER_AREA = {"vietnam": "Viet Nam", "germany": "Germany", "turkiye": "Türkiye",
              "bosnia_herzegovina": "Bosnia Herzegovina"}
# Imagery window end for AOIs whose configs/aoi.yaml has no compose_window: Pakistan's
# published atlas states "Oct 2025 - Jun 2026"; Germany's carries no date at all.
CUTOFF_OVERRIDE = {"pakistan": "2026-06"}
NOT_A_CEILING = {
    "germany": "most of Germany's fleet was built before 2017, and much of the EU's "
               "Chinese supply arrives through the Netherlands",
    "france": "a large part of France's fleet was built before 2017, and much of the EU's "
              "Chinese supply arrives through the Netherlands",
    "india": "India makes a large share of its own panels and restricts Chinese ones for "
             "public projects",
    # Installed ~21.8 GW by Feb 2025 against 15.3 GW of direct imports from China by then.
    "poland": "much of Poland's Chinese supply arrives through other EU countries, and its "
              "installed fleet already exceeded its direct imports from China in early 2025",
    # Ember, 2017-01..2026-08: 226.7 GW of panels against 29.4 GWp installed (CBS, end 2025).
    "netherlands": "the Netherlands is the EU's main port of entry for Chinese panels: since "
                   "2017 it has imported nearly eight times its installed fleet, most of it "
                   "passed on to other countries",
    # Ember, 2017-02..2026-08: 155.2 MW of panels against 746.35 MW installed (ILR, end 2025).
    "luxembourg": "Luxembourg buys most of its panels through its neighbours: its installed "
                  "fleet at the end of 2025 was nearly five times the panels it imported "
                  "directly from China since 2017",
    # Ember, 2017-01..2026-08: 17.4 GW of panels against 43.7 GW installed at the end of 2025,
    # 19.3 GW of it by the end of 2016 (GSE, Rapporto Statistico 2025).
    "italy": "Italy built over 19 GW before 2017, and much of the EU's Chinese supply arrives "
             "through the Netherlands: its fleet at the end of 2025 was two and a half times "
             "the panels it imported directly from China since 2017",
    # Ember, 2017-01..2026-08: 4.35 GW of panels against 5.47 GW registered on 2026-09-30
    # (Energistyrelsen).
    "denmark": "much of Denmark's Chinese supply arrives through other EU countries: its "
               "registered fleet in September 2026 was a quarter larger than all the panels it "
               "imported directly from China since 2017",
    # Ember, 2017-01..2026-08: 36.1 GW of cells from China against 6.2 GW of panels.
    "turkiye": "Turkey assembles most of its own panels: since 2017 China has shipped it about "
               "six times as much capacity in solar cells as in finished panels",
    # Ember, 2017-01..2026-08: 51.7 GW of cells from China (99% of it since 2024) against
    # 5.7 GW of panels; IRENA has 1.5 GW installed at the end of 2025.
    "indonesia": "Indonesia assembles panels of its own: since 2017 China has shipped it about "
                 "nine times as much capacity in solar cells as in finished panels, nearly all "
                 "of it since 2024",
    # EuropePV (2026-11-25). Ember, 2017-01..2026-08, panels, against the installed figures in
    # configs/external/official_capacity.yaml. Greece (26.8 GW against 12.0 GW, DAPEEP 2026-08)
    # and Croatia (3.2 GW against 1.2 GW) stay ceilings: their imports exceed their fleets.
    # 1.07 GW against 10.9 GW (E-Control, 2026-09).
    "austria": "much of Austria's Chinese supply arrives through other EU countries: its fleet "
               "in September 2026 was ten times the panels it imported directly from China "
               "since 2017",
    # 4.0 GW to 2026-08 against 9.0 GW (Transelectrica + ANRE, 30 September 2026); about
    # 1.4 GW stood at the end of 2016 (RPIA, via pv magazine, 2017-03-08).
    "romania": "much of Romania's Chinese supply arrives through other EU countries: its fleet "
               "in September 2026 was more than twice the panels it imported directly from "
               "China since 2017",
    # 0.80 GW against 9.5 GW (BFE, end of 2025).
    "switzerland": "Switzerland buys most of its panels through EU countries: its fleet at the "
                   "end of 2025 was about twelve times the panels it imported directly from "
                   "China since 2017",
    # 0.82 GW against 5.07 GW (ERU, 2026-09); ~2 GW was built in 2009-2010.
    "czechia": "much of Czechia's fleet was built before 2017, and most of its Chinese supply "
               "arrives through other EU countries: its fleet in September 2026 was six times "
               "the panels it imported directly from China since 2017",
    # 0.10 GW against 1.03 GW (IRENA, end of 2025).
    "slovakia": "Slovakia buys nearly all its panels through other EU countries: its fleet at "
                "the end of 2025 was ten times the panels it imported directly from China "
                "since 2017",
    # 3.26 GW against 8.35 GW (MEKH, end of 2025).
    "hungary": "much of Hungary's Chinese supply arrives through other EU countries: its fleet "
               "at the end of 2025 was two and a half times the panels it imported directly "
               "from China since 2017",
    # 20.1 GW against 1.57 GW (MOPE, end of 2025): Koper is a port of entry for central Europe.
    "slovenia": "Slovenia's port of Koper is an entry point for central Europe: since 2017 it "
                "has imported about thirteen times its installed fleet, most of it passed on "
                "to other countries",
    # 3.49 GW against 6.10 GW (ESO, end of 2025); ~1 GW was built before 2017.
    "bulgaria": "about 1 GW of Bulgaria's fleet was built before 2017, and much of its Chinese "
                "supply arrives through other EU countries: its fleet at the end of 2025 was "
                "nearly twice the panels it imported directly from China since 2017",
    # 1.28 GW to 2025-12 against 1.60 GW (Energiavirasto, end of 2025); 1.32 GW to 2026-06
    # against about 2.1 GW once the 0.48 GW of parks added in the first half of 2026 are in
    # (Suomen Uusiutuvat, 2026-06-30). Little was built before 2017.
    "finland": "much of Finland's Chinese supply arrives through other EU countries: its fleet "
               "at the end of 2025 was a quarter larger than the panels it imported directly "
               "from China since 2017",
    # 1.40 GW to 2025-12 against 2.09 GW AC (SEAI, end of 2025); 1.68 GW to 2026-05 against
    # 2.7 GW (Solar Ireland, end of May 2026). Little was built before 2017.
    "ireland": "much of Ireland's Chinese supply arrives through other European countries: "
               "its fleet at the end of 2025 was one and a half times the panels it imported "
               "directly from China since 2017",
    # 0.54 GW to 2025-12 against 0.92 GW (SSB, end of 2025); 0.11 GW stood at the end of 2020.
    "norway": "much of Norway's Chinese supply arrives through other European countries: its "
              "fleet at the end of 2025 was 1.7 times the panels it imported directly from "
              "China since 2017",
    # 16.3 GW against 23.4 GW (DESNZ, 2026-09); ~12 GW was built before 2017.
    "united_kingdom": "about half of the United Kingdom's fleet was built before 2017: in "
                      "September 2026 it was nearly one and a half times the panels it "
                      "imported directly from China since 2017",
    # EuropePV, the Baltics (2026-12-02). Ember panels to the date of the fleet figure in
    # configs/external/official_capacity.yaml (data through 2026-08).
    # 1.38 GW to 2025-12 against 1.43 GW (Taastuvenergia Koda, network operators' data, end of
    # 2025); 1.28 GW to 2024-12 against 1.21 GW (Elering, start of 2025). Close to even.
    "estonia": "Estonia's fleet at the end of 2025 already matched all the panels it imported "
               "directly from China since 2017, so part of its supply arrives through other EU "
               "countries",
    # 0.96 GW to 2025-12 against 1.24 GW (CSP, 2025).
    "latvia": "much of Latvia's Chinese supply arrives through other EU countries: its fleet at "
              "the end of 2025 was about a quarter larger than the panels it imported directly "
              "from China since 2017",
    # 3.55 GW to 2026-08 against 3.69 GW (LEA/EPSO-G, 2026-08-27) and 3.80 GW (2026-09-30); at
    # the end of 2025 imports (3.34 GW) still exceeded the fleet (3.20 GW, revised).
    "lithuania": "Lithuania's fleet in August 2026 already exceeded all the panels it imported "
                 "directly from China since 2017, so part of its supply arrives through other "
                 "EU countries",
    # Japan (2026-12-04). Ember panels 2017-01..2026-08: 62.8 GW (5.9-7.0 GW a year). METI's
    # FIT/FIP table A (data/registers/japan/): 40.3 GW in operation at 2017-06-30 (the oldest
    # table on the portal), 78.4 GW at 2026-06-30, both the lesser of panel and inverter
    # output. Imports exceed what was added since mid-2017 (38.0 GW), so they bound the
    # post-2017 fleet, but not the whole fleet the atlas counts.
    # 0.54 GW to 2025-12 (0.56 GW to 2026-08) against 0.91 GW of plants at the end of 2025
    # (NOS BiH); 14 MW stood at the end of 2016 (DERK). UN Comtrade has China as the origin of
    # 92% of the panels Bosnia and Herzegovina reported importing in 2022-2025, by value.
    "bosnia_herzegovina": "much of Bosnia and Herzegovina's Chinese supply arrives through "
                          "other countries: its fleet at the end of 2025 was more than one and "
                          "a half times the panels it imported directly from China since 2017",
    # 0.25 GW to 2025-12 (0.26 GW to 2026-07) against 0.96 GW of plants at the end of 2025
    # (ERC); 17 MW stood at the end of 2016 (IRENA). UN Comtrade has China as the origin of
    # 96-98% of the panels North Macedonia reported importing in 2023-2025, by value.
    "north_macedonia": "most of North Macedonia's Chinese supply arrives through other "
                       "countries: its fleet at the end of 2025 was nearly four times the "
                       "panels it imported directly from China since 2017",
    # 0.16 GW to 2025-12 (0.18 GW to 2026-08) against 0.72 GW of solar at the end of 2025,
    # prosumers included (ANRE); a few MW stood before 2017.
    "moldova": "most of Moldova's Chinese supply arrives through other countries: its "
               "fleet at the end of 2025 was more than four times the panels it "
               "imported directly from China since 2017",
    # 1.8 GWp to 2026-08 against 5.7 GW at the end of 2025 (Statistics Canada); 2.26 GW AC
    # stood at the end of 2016 (NRCan). UN Comtrade has Viet Nam 32.9%, Malaysia 30.6%,
    # Indonesia 11.7% and China 10.6% of Canada's panel imports in 2025 by value (Viet Nam
    # 68.2%, China 8.0% in 2024); duties on Chinese modules ran 2021-03-25 to 2026-09-17.
    "canada": "most of Canada's panels come from Southeast Asia, Chinese modules carried "
              "duties from 2021 to 2026, and over 40% of its fleet was built before 2017",
    "japan": "about half of Japan's fleet was built before 2017: over 40 GW was already in "
             "operation under the feed-in tariff by mid-2017, against 62.8 GW of panels "
             "imported directly from China since 2017",
}


def _cutoff(aoi: str, cfg: dict, data_end: str) -> str:
    if aoi in CUTOFF_OVERRIDE:
        end = CUTOFF_OVERRIDE[aoi]
    elif cfg.get("compose_window"):
        end = str(cfg["compose_window"][1])[:7]
    else:
        end = data_end
    return min(end, data_end)


def main() -> int:
    from earthpv.config import Settings

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--csv", type=Path, required=True, help=f"Ember's monthly file ({URL})")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--aoi", action="append",
                    help="update only this AOI, keeping the file's other entries (repeatable)")
    a = ap.parse_args()

    d = pd.read_csv(a.csv)
    d = d[(d["Commodity type"] == "Panels") & (d["Area type"] == "Country or economy")]
    d["month"] = d["Date"].str[:7]
    data_end = d["month"].max()

    aois = Settings.load().aois
    kept = yaml.safe_load(a.out.read_text()) if a.aoi and a.out.exists() else {}
    out = dict(kept.get("aois", {}))
    for aoi, cfg in sorted(aois.items()):
        div = (cfg or {}).get("division") or {}
        if div.get("subtype") != "country" or (a.aoi and aoi not in a.aoi):
            continue
        area = EMBER_AREA.get(aoi, div.get("name"))
        s = d[d["Area"] == area]
        if s.empty:
            print(f"  {aoi}: no Ember area named {area!r}, skipped")
            continue
        to = _cutoff(aoi, cfg, data_end)
        mwp = float(s.loc[s["month"] <= to, "Capacity (MW)"].sum())
        entry = {"ember_area": area, "from": s["month"].min(), "to": to,
                 "mwp": round(mwp, 1), "ceiling": aoi not in NOT_A_CEILING}
        if aoi in NOT_A_CEILING:
            entry["why_not"] = NOT_A_CEILING[aoi]
        out[aoi] = entry
        print(f"  {aoi:13s} {area:13s} {entry['from']}..{to}  {mwp:10,.0f} MWp  "
              f"{'ceiling' if entry['ceiling'] else 'NOT a ceiling'}")

    doc = {
        "source": "Ember, China's Solar PV Exports (China customs, GACC), CC-BY-4.0",
        "url": "https://ember-energy.org/data/china-solar-exports-data/",
        "data_through": data_end,
        "retrieved": kept.get("retrieved", datetime.date.today().isoformat()),
        "method": "Sum of Ember's monthly panel capacity (MW, export value / average module "
                  "price) to each country from the first month of the record to the end of "
                  "the atlas's imagery window.",
        "aois": dict(sorted(out.items())),
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("# Written by scripts/ember_import_ceiling.py; do not edit by hand.\n"
                     + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
