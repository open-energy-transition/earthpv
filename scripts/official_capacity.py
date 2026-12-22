"""Official and published PV capacity figures each evidence atlas is compared against.

**Why.** An atlas's Best estimate is a satellite count, and a reader's first question is how
it compares with the figures they already know: a national register, the statistics office,
or a published estimate. Each atlas draws its own total and its own per-province figures
next to those, in the "Against other figures" section, alongside the panels its country
imported from China (Ember, `scripts/ember_import_ceiling.py`).

**None of them is ground truth for this map.** A register counts what is registered (and
often AC for large plants), a statistics office what reaches it, a published estimate what
its own method sees; each entry's `scope` says which. The page shows the figures side by
side and never scores the atlas against them.

Two kinds of entry:

- **From a register on disk** (`REGISTERS`): Germany's MaStR per Land at its commissioning
  cutoff, France's ODRE register per region at the year-end vintage after the imagery,
  India's MNRE state-wise register for the imagery's centre month
  (`scripts/validate_india_mnre.py`), Poland's URE installation list summed by
  voivodeship (`URE_WORKBOOK`, downloaded from `URE_URL`), and Texas's and California's
  utility-scale plants from EIA-860M summed by county (`EIA860M_WORKBOOK`, from
  `EIA860M_URL`). A register whose input is not on disk keeps the entry the YAML already has.
- **From a cited document** (`PUBLISHED`): typed in from the source, which `url` names, and
  checked against a fresh download of it (2026-10-29). Where a country publishes nothing
  national, IRENA's Renewable Capacity Statistics stand in, with IRENA's own flag for
  whether the figure came from an official source, an unofficial one or its own estimate.

The vintage picked is the one nearest the end of the atlas's imagery window.

Region keys are the atlas's own province names (geoBoundaries or Overture ADM1, quirks
included); `atlas.official_capacity` refuses a key the page does not have.

    python scripts/official_capacity.py     # rewrites configs/external/official_capacity.yaml
"""

from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "configs" / "external" / "official_capacity.yaml"

# Hand-entered from the cited document. `mw` is the national figure the page draws,
# `range` its stated uncertainty where it has one, `regions` keyed by the atlas's names.
PUBLISHED: dict[str, list[dict]] = {
    "belgium": [{
        "id": "elia",
        "name": "Elia",
        "title": "Photovoltaic power production estimation and forecast on Belgian grid (ods032)",
        "publisher": "Elia",
        "kind": "statistics",
        "url": "https://opendata.elia.be/explore/dataset/ods032/",
        "as_of": "2026-09-30",
        # `monitoredcapacity` at 2026-09-30 10:00 UTC, queried from Elia's open-data API on
        # 2026-11-09; the three regions sum to the national figure. ods032 ends on 2026-10-26
        # (ods209 continues it, without the Flanders and Wallonia rows).
        "mw": 12128.3,
        "scope": "The solar capacity Elia, the transmission system operator, monitors for its "
                 "generation estimates on 30 September 2026, the last day of the imagery "
                 "window. Elia's dataset gives it in MW and does not say whether that is panel "
                 "(DC) or inverter (AC) capacity.",
        "regions": {
            "Vlaams Gewest": 8713.8,
            "Wallonne Gewest": 3083.1,
            "Brussels Hoofdstedelijk": 331.4,
        },
    }],
    "denmark": [{
        "id": "ens",
        "name": "Energistyrelsen",
        "title": "Solcelleudbygningen i Danmark pr. 3. kvartal 2026",
        "publisher": "Energistyrelsen (Danish Energy Agency)",
        "kind": "register",
        "url": "https://ens.dk/media/8490/download",
        "as_of": "2026-09-30",
        # "Pr. 30. september 2026 er der registreret 175.455 nettilsluttede solcelleanlæg
        # svarende til ca. 5.468 MW" (Tabel 1, from the agency's master data register,
        # extracted 2026-10-01), in the quarterly note of 2 October 2026, downloaded
        # 2026-11-12. Of it 3,164 MW is 83 plants without subsidy or self-consumption (the
        # large parks), 1,128 MW self-consumption systems, 238 MW tendered plants and 938 MW
        # earlier support schemes. No regional figures.
        "mw": 5468.0,
        "scope": "Grid-connected solar PV registered on 30 September 2026, the last day of the "
                 "imagery window, from the energy agency's master data register: every "
                 "installation, household rooftops included. 3.2 GW of it is 83 large plants "
                 "without subsidy or self-consumption. Given in MW, without saying whether "
                 "panel (DC) or inverter (AC) capacity.",
    }],
    "italy": [{
        "id": "gse",
        "name": "GSE",
        "title": "Solare Fotovoltaico, Rapporto Statistico 2025",
        "publisher": "Gestore dei Servizi Energetici",
        "kind": "statistics",
        "url": "https://www.gse.it/documenti_site/Documenti%20GSE/Rapporti%20statistici/"
               "Solare%20Fotovoltaico%20-%20Rapporto%20Statistico%202025.pdf",
        "as_of": "2025-12-31",
        # "Potenza Installata (MW)", 2025, per region (page 14 of the October 2026 report,
        # downloaded 2026-11-12), summed into this page's five ADM1 macro-regions (ISTAT's
        # ripartizioni; Trentino-Alto Adige is the two provinces); the regions round to
        # 43,688 against the national 43,687. Of the national figure 14,296 MW is
        # ground-mounted (33%). The latest year-end, nine months before the imagery window
        # ends; Italy installed 6,520 MW in 2025.
        "mw": 43687.0,
        "scope": "Installed panel (DC) capacity at the end of 2025 from the energy services "
                 "operator's statistical report: every installation in operation, household "
                 "rooftops included; 14.3 GW of it is ground-mounted.",
        "regions": {
            "Nord-Ovest": 9695.0,
            "Nord-Est": 10769.0,
            "Centro": 8326.0,
            "Sud": 9115.0,
            "Isole": 5783.0,
        },
    }],
    "luxembourg": [{
        "id": "ilr",
        "name": "ILR",
        "title": "Statistiques du marché électricité 2025",
        "publisher": "Institut Luxembourgeois de Régulation",
        "kind": "statistics",
        "url": "https://www.ilr.lu/wp-content/uploads/publication/"
               "ILR_infographie_statistiques-marches_electricite_20260625-1.pdf",
        "as_of": "2025-12-31",
        # "Puissance installée par source d'énergie", Photovoltaïque 746,35 MW (+35.8% on
        # 2024), in the regulator's June 2026 infographic (CC BY 4.0), downloaded 2026-11-11;
        # the latest year-end, nine months before the imagery window ends. No canton figures.
        "mw": 746.35,
        "scope": "Installed solar PV at the end of 2025 from the energy regulator's market "
                 "statistics: every installation connected to the grid, household rooftops "
                 "included. Given in MW, without saying whether panel (DC) or inverter (AC) "
                 "capacity.",
    }],
    "netherlands": [{
        "id": "cbs",
        "name": "CBS",
        "title": "Zonnestroom; vermogen en vermogensklasse, bedrijven en woningen, regio (85005NED)",
        "publisher": "Centraal Bureau voor de Statistiek",
        "kind": "statistics",
        "url": "https://www.cbs.nl/nl-nl/cijfers/detail/85005NED",
        "as_of": "2025-12-31",
        # `OpgesteldVermogenVanZonnepanelen` for all sectors and dwellings (E007161), 2025,
        # status "nader voorlopig", from CBS's OData API on 2026-11-10 (table modified
        # 2026-06-12); the latest year, nine months before the imagery window ends. Of the
        # national figure 6,222.2 MWp is large ground-mounted, 10,564.4 large rooftop and
        # 12,639.9 small (up to 15 kWp). 445.9 MWp has no province, so the twelve sum to
        # 28,980.6.
        "mw": 29426.5,
        "scope": "Installed panel (DC) capacity at the end of 2025 from the statistics office, "
                 "provisional: every installation, household rooftops included. 12.6 GWp of it "
                 "is systems of 15 kWp or less and 6.2 GWp large ground-mounted; 446 MWp is "
                 "not assigned to a province.",
        "regions": {
            "Groningen": 1984.0,
            "Fryslân": 1470.7,
            "Drenthe": 1816.1,
            "Overijssel": 2395.5,
            "Flevoland": 1350.2,
            "Gelderland": 3918.7,
            "Utrecht": 1576.9,
            "Noord-Holland": 2662.0,
            "Zuid-Holland": 3464.7,
            "Zeeland": 1121.1,
            "Noord-Brabant": 4998.1,
            "Limburg": 2222.6,
        },
    }],
    "portugal": [{
        "id": "dgeg",
        "name": "DGEG",
        "title": "Estatísticas rápidas das renováveis, n.º 262, setembro de 2026",
        "publisher": "Direção-Geral de Energia e Geologia",
        "kind": "statistics",
        "url": "https://www.dgeg.gov.pt/pt/estatistica/energia/publicacoes/"
               "estatisticas-rapidas-das-renovaveis/",
        "as_of": "2026-09-30",
        # "Potência instalada", Fotovoltaica, column 2026 (to September, provisional), in the
        # bulletin's workbook dgeg-arr-q-2026-09.xlsx, downloaded 2026-11-10: 3,936 MW
        # conventional, 2,626 self-consumption (UPAC), 649 small production (UPP), 167
        # micro/mini and 18 concentrating. Its regions are NUTS II, which the districts on
        # this page do not nest in, so no regions.
        "mw": 7396.0,
        "scope": "Installed solar PV at the end of September 2026, the last month of the "
                 "imagery window, from the energy directorate's monthly renewables bulletin "
                 "(provisional): power plants, 2.6 GW of self-consumption units, small "
                 "production units and micro and mini generation. Given in MW, without saying "
                 "whether panel (DC) or inverter (AC) capacity.",
    }],
    "spain": [{
        "id": "ree",
        "name": "REE",
        "title": "El sistema eléctrico español en 2025",
        "publisher": "Red Eléctrica",
        "kind": "statistics",
        "url": "https://www.ree.es/sites/default/files/2026-03/1103_NP_ISE_2025.pdf",
        "as_of": "2025-12-31",
        # "Casi 50 GW": 33.1% of the 150.8 GW mix that includes self-consumption, as the note
        # puts it. REE's data API returned 500s for installed capacity on 2026-11-08 and its
        # regional notes give no capacity total for the largest PV regions, so no provinces.
        "mw": 49900.0,
        "scope": "National solar PV at the end of 2025 from the grid operator's annual system "
                 "report: 33.1% of a 150.8 GW generation mix, self-consumption included.",
    }],
    "pakistan": [{
        "id": "transitionzero",
        "name": "TransitionZero",
        "title": "Shedding light on Pakistan's distributed solar revolution",
        "publisher": "TransitionZero and PRIED",
        "kind": "estimate",
        "url": "https://www.transitionzero.org/"
               "shedding-light-on-pakistans-distributed-solar-revolution",
        "as_of": "2025-10",
        # 27.53 GW distributed (+/- 18.2%: 22.57-32.49 GW) plus 1.5 GW of utility-scale
        # plants from TZ-SAM, "around 29 GW" in the source; the range carries the
        # distributed figure's own +/- 18.2% and the utility-scale 1.5 GW unchanged.
        "mw": 29030.0,
        "range": [24070.0, 33990.0],
        "scope": "Satellite-sampling estimate: 27.53 GW of distributed rooftop and ground PV "
                 "(range 22.57 to 32.49 GW) from 0.3 m imagery of sampled areas extrapolated "
                 "nationally, plus 1.5 GW of utility-scale plants from TZ-SAM.",
        "regions": {
            "Punjab": 15700.0,
            "Khyber Pakhtunkhwa": 6160.0,
            "Sindh": 3500.0,
            "Islamabad Capital Territory": 610.0,
            "Azad Kashmir": 540.0,
            "Balochistan": 910.0,
            "Gilgit-Baltistan": 120.0,
        },
        "regions_scope": "Distributed PV only: the 1.5 GW of utility-scale plants is not "
                         "split by province, so the provinces sum to 27.53 GW.",
    }],
    "south_africa": [{
        "id": "ntcsa",
        "name": "NTCSA (Eskom)",
        "title": "Weekly System Status Report, 2026 week 43",
        "publisher": "National Transmission Company South Africa",
        "kind": "estimate",
        "url": "https://www.ntcsa.co.za/wp-content/uploads/2026/10/"
               "Weekly_System_Status_Report_2026_w43.pdf",
        "as_of": "2026-09",
        # 2,780.2 MW of PV contracted with NTCSA (installed capacity, week 43) plus the
        # Sept-26 row of "Estimated Rooftop PV" (9,430.1 MW), the end of the imagery window.
        "mw": 12210.3,
        "scope": "2,780.2 MW of utility-scale PV contracted with NTCSA plus 9,430.1 MW of "
                 "'estimated rooftop PV', Eskom's demand-side estimate of every PV installation "
                 "without an NTCSA contract, rooftop and ground-mounted. The report marks its "
                 "values as unverified and not yet official.",
        "regions": {
            "Eastern Cape": 797.1, "Free State": 650.2, "Gauteng": 3055.7,
            "KwaZulu-Natal": 1375.1, "Limpopo": 579.7, "Mpumalanga": 704.9,
            "Nothern Cape": 758.4, "North West": 681.2, "Western Cape": 827.8,
        },
        "regions_scope": "Estimated rooftop and other uncontracted PV only: the 2,780.2 MW of "
                         "contracted utility-scale PV is not split by province.",
    }],
    "poland": [{
        "id": "are",
        "name": "ARE",
        "title": "Energetyka w liczbach: moc osiągalna, OZE - fotowoltaika",
        "publisher": "Agencja Rynku Energii",
        "kind": "statistics",
        "url": "https://www.are.waw.pl/badania-statystyczne/energetyka-w-liczbach",
        "as_of": "2026-08",
        "mw": 27105.5,
        "scope": "National PV capacity at the end of August 2026 from the energy statistics "
                 "agency's monthly series; its size implies it includes the prosumer "
                 "microinstallations URE's list leaves out (about 13.7 GW).",
    }],
    "texas": [{
        "id": "eia_epm",
        "name": "EIA",
        "title": "Electric Power Monthly, table 6.2.B: net summer capacity using primarily "
                 "renewable energy sources, by state, August 2026",
        "publisher": "U.S. Energy Information Administration",
        "kind": "statistics",
        "url": "https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_6_02_b",
        "as_of": "2026-08-31",
        # Texas, August 2026 (downloaded 2026-11-13, data/external/eia/
        # epm_table_6_02_b_2026-08.html): utility-scale solar PV 33,670.9 MW net summer
        # capacity, estimated small-scale PV 3,529.6 MW, estimated total solar PV 37,200.5 MW;
        # solar thermal 0. The month nearest the end of the imagery window (September 2026)
        # the table had published.
        "mw": 37200.5,
        "scope": "All solar PV in Texas at the end of August 2026, a month before the imagery "
                 "window ends: 33.7 GW of utility-scale plants (net summer capacity, an "
                 "inverter (AC) rating) and EIA's estimate of 3.5 GW of small-scale systems "
                 "below 1 MW, household rooftops included.",
    }],
    "california": [{
        "id": "eia_epm",
        "name": "EIA",
        "title": "Electric Power Monthly, table 6.2.B: net summer capacity using primarily "
                 "renewable energy sources, by state, August 2026",
        "publisher": "U.S. Energy Information Administration",
        "kind": "statistics",
        "url": "https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_6_02_b",
        "as_of": "2026-08-31",
        # California, August 2026 (the table Texas's entry was read from, data/external/eia/
        # epm_table_6_02_b_2026-08.html): utility-scale solar PV 24,177.0 MW net summer
        # capacity, solar thermal 917.8 MW, estimated small-scale PV 21,240.1 MW, estimated
        # total solar PV 45,417.1 MW, estimated total solar 46,334.9 MW. Total solar, since
        # the atlas counts the state's concentrated solar power plants at their rating.
        "mw": 46334.9,
        "scope": "All solar power in California at the end of August 2026, a month before the "
                 "imagery window ends: 24.2 GW of utility-scale PV plants (net summer "
                 "capacity, an inverter (AC) rating), 0.9 GW of solar thermal plants and EIA's "
                 "estimate of 21.2 GW of small-scale PV below 1 MW, household rooftops "
                 "included.",
    }],
    "florida": [{
        "id": "eia_epm",
        "name": "EIA",
        "title": "Electric Power Monthly, table 6.2.B: net summer capacity using primarily "
                 "renewable energy sources, by state, August 2026",
        "publisher": "U.S. Energy Information Administration",
        "kind": "statistics",
        "url": "https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_6_02_b",
        "as_of": "2026-08-31",
        # Florida, August 2026 (the table Texas's entry was read from, data/external/eia/
        # epm_table_6_02_b_2026-08.html): utility-scale solar PV 13,343.1 MW net summer
        # capacity, estimated small-scale PV 3,369.4 MW, estimated total solar PV 16,712.5 MW;
        # solar thermal 0. Florida's imagery window closes in April 2026, so this counts
        # what was built in the four months after it too.
        "mw": 16712.5,
        "scope": "All solar PV in Florida at the end of August 2026, four months after the "
                 "imagery window ends: 13.3 GW of utility-scale plants (net summer capacity, "
                 "an inverter (AC) rating) and EIA's estimate of 3.4 GW of small-scale systems "
                 "below 1 MW, household rooftops included.",
    }],
    "oregon": [{
        "id": "eia_epm",
        "name": "EIA",
        "title": "Electric Power Monthly, table 6.2.B: net summer capacity using primarily "
                 "renewable energy sources, by state, August 2026",
        "publisher": "U.S. Energy Information Administration",
        "kind": "statistics",
        "url": "https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_6_02_b",
        "as_of": "2026-08-31",
        # Oregon, August 2026 (the table Texas's entry was read from, data/external/eia/
        # epm_table_6_02_b_2026-08.html): utility-scale solar PV 1,463.3 MW net summer
        # capacity, estimated small-scale PV 600.5 MW, estimated total solar PV 2,063.8 MW;
        # solar thermal 0.
        "mw": 2063.8,
        "scope": "All solar PV in Oregon at the end of August 2026, a month before the imagery "
                 "window ends: 1.5 GW of utility-scale plants (net summer capacity, an "
                 "inverter (AC) rating) and EIA's estimate of 0.6 GW of small-scale "
                 "systems below 1 MW, household rooftops included.",
    }],
    "washington": [{
        "id": "eia_epm",
        "name": "EIA",
        "title": "Electric Power Monthly, table 6.2.B: net summer capacity using primarily "
                 "renewable energy sources, by state, August 2026",
        "publisher": "U.S. Energy Information Administration",
        "kind": "statistics",
        "url": "https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_6_02_b",
        "as_of": "2026-08-31",
        # Washington, August 2026 (the table Texas's entry was read from, data/external/eia/
        # epm_table_6_02_b_2026-08.html): utility-scale solar PV 348.3 MW net summer
        # capacity, estimated small-scale PV 618.0 MW, estimated total solar PV 966.3 MW;
        # solar thermal 0.
        "mw": 966.3,
        "scope": "All solar PV in Washington at the end of August 2026, a month before the imagery "
                 "window ends: 0.3 GW of utility-scale plants (net summer capacity, an "
                 "inverter (AC) rating) and EIA's estimate of 0.6 GW of small-scale "
                 "systems below 1 MW, household rooftops included.",
    }],
    "turkiye": [{
        "id": "teias",
        "name": "TEİAŞ",
        "title": "Türkiye Elektrik Üretim-İletim İstatistikleri 2025, table 9",
        "publisher": "Türkiye Elektrik İletim A.Ş.",
        "kind": "statistics",
        "url": "https://www.teias.gov.tr/turkiye-elektrik-uretim-iletim-istatistikleri",
        "as_of": "2025-12-31",
        "mw": 25926.7,
        "scope": "National installed solar capacity at the end of 2025 from the transmission "
                 "operator's annual statistics, licensed and unlicensed plants.",
    }],
    # ---- EuropePV wave 1 and the United Kingdom (2026-11-25; configs/combined/europe.yaml).
    # Each figure was read from the document `url` names on 2026-11-25; the comment quotes it.
    "austria": [{
        "id": "e-control",
        "name": "E-Control",
        "title": "Elektrizitaetsstatistik, monthly data set (el_dataset_mn.csv)",
        "publisher": "E-Control (Austrian energy regulator)",
        "kind": "statistics",
        "url": "https://www.e-control.at/statistik/e-statistik/data",
        "as_of": "2026-09-30",
        # Series KOMP "Brutto-Engpassleistung", Gliederung1 "PV", VO "Best", REG "AT", unit kW:
        # 2026-09 = 10,885,111 kW (file "aktualisiert 2026-10-29"). The year-end 2025
        # Bestandsstatistik gives 9,939.2 MW in 546,436 plants (feed-in meter points); its
        # footnote defines PV capacity as the maximum possible feed-in power. No figures by
        # Land: E-Control's grid-connection survey groups by grid operator, whose areas it says
        # do not match the Land borders.
        "mw": 10885.1,
        "scope": "Grid-connected solar PV at the end of September 2026, the last month of the "
                 "imagery window, from the energy regulator's monthly statistics: every "
                 "installation with a feed-in meter, household rooftops included. Defined as "
                 "the maximum possible feed-in power, so closer to an inverter (AC) rating "
                 "than to panel capacity.",
    }],
    "switzerland": [{
        "id": "bfe-statistik",
        "name": "BFE / Swissolar",
        "title": "Statistik Sonnenenergie, Referenzjahr 2025",
        "publisher": "Swiss Federal Office of Energy (BFE) and Swissolar",
        "kind": "statistics",
        "url": "https://pubdb.bfe.admin.ch/de/publication/download/12679",
        # p. 6, "Gesamte installierte Leistung ... nach Anschlussart": "Total installierte
        # Leistung 8'170.1 | 9'498.6" (2024 | 2025), of which 9,490.1 grid-connected; p. 23:
        # "installierten Nennleistung auf der DC-Seite, gemessen bei STC". Published 9 July
        # 2026; a cohort model from sales, no cantons. The cantons come from the federal plant
        # register below (`switzerland_bfe`).
        "as_of": "2025-12-31",
        "mw": 9498.6,
        "scope": "All solar PV in operation at the end of 2025, household rooftops and "
                 "off-grid systems included, as panel (DC) capacity, from the federal "
                 "statistic, which estimates the fleet from sales. Nine months before the "
                 "imagery window ends; no 2026 figure is published yet.",
    }],
    "czechia": [{
        "id": "eru",
        "name": "ERU",
        "title": "Ctvrtletni zprava o provozu ES CR, III. ctvrtleti 2026",
        "publisher": "Energeticky regulacni urad (Czech energy regulator)",
        "kind": "statistics",
        "url": "https://eru.gov.cz/sites/default/files/obsah/prilohy/eruelektroq32026.pdf",
        "as_of": "2026-09-30",
        # Summary table "Instalovany vykon [MW] (kapitola 5)": "Fotovoltaicke 5 074,1";
        # chapter 5 table "Instalovany vykon v krajich CR [MW]", FVE column (sums to 5,073.9).
        # Excludes 432.9 MW of plants over 100 kW not yet reported to the market operator by
        # 30.9.2026. Chapter 4.4 by size: <= 10 kW 1,583.7, 10-30 kW 487.7, 30-100 kW 487.9
        # MW. Downloaded 2026-11-25.
        "mw": 5074.1,
        "scope": "Solar PV at the end of September 2026, the last day of the imagery window, "
                 "from the energy regulator's quarterly report: licensed plants and every "
                 "unlicensed plant the distribution operators report, household rooftops "
                 "included; 0.4 GW of larger plants not yet reported is missing. Given in MW, "
                 "without saying whether panel (DC) or inverter (AC) capacity.",
        "regions": {
            "Hlavní město Praha": 121.8, "Jihočeský kraj": 487.9,
            "Jihomoravský kraj": 783.7, "Karlovarský kraj": 92.5, "Kraj Vysočina": 263.3,
            "Královéhradecký kraj": 279.7, "Liberecký kraj": 207.5,
            "Moravskoslezský kraj": 329.9, "Olomoucký kraj": 279.6,
            "Pardubický kraj": 265.3, "Plzeňský kraj": 422.1, "Středočeský kraj": 744.6,
            "Ústecký kraj": 460.7, "Zlínský kraj": 335.3,
        },
    }],
    "hungary": [{
        "id": "mekh",
        "name": "MEKH",
        "title": "2025 legmeghatarozobb folyamatai (presentation, 12 May 2026)",
        "publisher": "Magyar Energetikai es Kozmu-szabalyozasi Hivatal (Hungarian energy regulator)",
        "kind": "statistics",
        "url": "https://rekk.hu/downloads/events/F%C3%BCl%C3%B6p%20P%C3%A9ter_MEKH_20260512.pdf",
        "as_of": "2025-12-31",
        # Table rows "Ipari PV 4029 4740", "HMKE 2690 2913", "SCTE 537 696" (2024, 2025):
        # industrial, household-sized (<= 50 kVA) and own-use PV, 8,349 MW at the end of 2025.
        # No 2026 figure found.
        "mw": 8349.0,
        "scope": "Solar PV at the end of 2025 from the energy regulator: industrial plants "
                 "(4.7 GW), household-sized plants up to 50 kVA (2.9 GW) and own-use plants "
                 "(0.7 GW). Nine months before the imagery window ends. Given in MW, without "
                 "saying whether panel (DC) or inverter (AC) capacity.",
    }, {
        "id": "mekh-hmke",
        "name": "MEKH, HMKE",
        "title": "HMKE_2025_Statisztika.xlsx, sheets HMKE PV and HMKE PV telepulesi bontasban",
        "publisher": "Magyar Energetikai es Kozmu-szabalyozasi Hivatal",
        "kind": "register",
        "url": "https://www-wb.mekh.hu/api/v1/media/content/81c93747-0f00-4bc8-a885-715729329659",
        "as_of": "2025-12-31",
        # Sheet "HMKE PV", "Osszesen (MW)", "2025 december vegen" = 2,910.29; the settlement
        # sheet (3,155 settlements) summed by county through the KSH 2025 gazetteer, Budapest
        # (260.9 MW) into Pest, whose polygon holds it on this page.
        "mw": 2910.3,
        "scope": "Household-sized PV plants (up to 50 kVA) only, at the end of 2025, from the "
                 "grid operators' reports to the regulator, by county. Budapest is counted in "
                 "Pest, as the map draws it.",
        "regions": {
            "Baranya": 127.8, "Borsod-Abaúj-Zemplén": 149.5, "Bács-Kiskun": 201.2,
            "Békés": 107.6, "Csongrád-Csanád": 165.9, "Fejér": 154.0,
            "Győr-Moson-Sopron": 159.8, "Hajdú-Bihar": 162.3, "Heves": 71.0,
            "Jász-Nagykun-Szolnok": 81.6, "Komárom-Esztergom": 82.4, "Nógrád": 38.3,
            "Pest": 794.5, "Somogy": 104.8, "Szabolcs-Szatmár-Bereg": 156.8, "Tolna": 70.2,
            "Vas": 82.2, "Veszprém": 118.7, "Zala": 81.5,
        },
    }],
    "slovenia": [{
        "id": "mope",
        "name": "MOPE",
        "title": "Slovenija vec kot potrojila soncne kapacitete v stirih letih (30 January 2026)",
        "publisher": "Ministrstvo za okolje, podnebje in energijo (Slovenian energy ministry)",
        "kind": "statistics",
        "url": "https://www.gov.si/novice/2026-01-30-slovenija-vec-kot-potrojila-soncne-"
               "kapacitete-v-stirih-letih/",
        "as_of": "2025-12-31",
        # "Konec leta 2025 je bilo postavljenih 1.571 MW kapacitet soncnih elektrarn"; table 1,
        # 2025: individual self-supply 63,730 plants / 815 MW, community self-supply 538 / 36,
        # plants with metered output 5,373 / 720. Earlier years are ELES's official data.
        "mw": 1571.0,
        "scope": "Solar PV at the end of 2025 from the energy ministry, household self-supply "
                 "systems (0.8 GW) included. Nine months before the imagery window ends. Given "
                 "in MW, without saying whether panel (DC) or inverter (AC) capacity.",
    }],
    "croatia": [{
        "id": "hep-hops",
        "name": "HEP ODS + HOPS",
        "title": "Desetogodisnji (2026.-2035.) plan razvoja distribucijske mreze, table 2-3; "
                 "HOPS security-of-supply report 2025",
        "publisher": "HEP Operator distribucijskog sustava and Hrvatski operator prijenosnog sustava",
        "kind": "statistics",
        "url": "https://www.hep.hr/ods/UserDocsImages/dokumenti/Javne_rasprave/2026/10g_plan_2026/"
               "10g_2026_2035.pdf",
        "as_of": "2025-12-31",
        # HEP ODS table 2-3, p. 34, at 30.09.2025: "Sunce 36.703 | 577 | 623.822 | 441.716 |
        # 37.280 | 1.065.538" (kW, distribution grid); HOPS: "na 110 kV iznosi: ... suncane
        # elektrane 119,2 MW" at the end of 2025. Summed: 1,184.7 MW, both connection power.
        # Self-supply customers: 29,903, 240,818 kW (p. 72).
        "mw": 1184.7,
        "scope": "Solar PV connected to the distribution grid at the end of September 2025 "
                 "(1,065.5 MW, household self-supply included) plus the transmission grid at "
                 "the end of 2025 (119.2 MW), as connection power, roughly an inverter (AC) "
                 "rating. A year before the imagery window ends; no 2026 figure was found.",
    }],
    "romania": [{
        "id": "transelectrica-anre",
        "name": "Transelectrica + ANRE",
        "title": "Situatia capacitatii instalate la nivelul SEN (01.10.2026); situatie "
                 "prosumatori septembrie 2026",
        "publisher": "Transelectrica (transmission operator) and ANRE (energy regulator)",
        "kind": "statistics",
        "url": "https://www.transelectrica.ro/documents/10179/45094/7productie23.xls/"
               "4ed0d546-a1b7-4bde-a25f-656057902e3d",
        "as_of": "2026-09-30",
        # Transelectrica, 01.10.2026: "Solara | 1003 | 4613.9 | 4510.455" (licensed plants,
        # installed and net MW); ANRE, prosumers at 30.09.2026, Tabelul 2 "Total 4389.69" MW
        # (394,868 prosumers; 99.7% of prosumer capacity solar at the end of 2025). Summed:
        # 9,003.6 MW. Prosumers are not licensed producers, so the two should not overlap; not
        # confirmed by either source.
        "mw": 9003.6,
        "scope": "Licensed solar plants on 1 October 2026 (4.6 GW, transmission operator) plus "
                 "prosumers on 30 September 2026 (4.4 GW, energy regulator), household "
                 "rooftops included: the end of the imagery window. Given in MW, without "
                 "saying whether panel (DC) or inverter (AC) capacity.",
    }, {
        "id": "anre-prosumers",
        "name": "ANRE prosumers",
        "title": "Situatie prosumatori, septembrie 2026",
        "publisher": "Autoritatea Nationala de Reglementare in domeniul Energiei",
        "kind": "register",
        "url": "https://anre.ro/wp-content/uploads/2026/11/situatie-prosumatori_septembrie_2026.pdf",
        "as_of": "2026-09-30",
        # Tabelul nr. 6, prosumers by county at 30.09.2026, total installed power (MW):
        # natural persons 2,273.53 and legal persons 2,116.17, 394,868 prosumers (e.g. "AB
        # 7555 730 8285 45.33 42.14 87.47"). County names as geoBoundaries ROU ADM1.
        "mw": 4389.7,
        "scope": "Prosumers only (households and businesses producing for their own use, "
                 "nearly all of it solar), by county, at the end of the imagery window. "
                 "Licensed solar plants are not in these figures.",
        "regions": {
            "Alba": 87.47, "Arad": 149.21, "Arges": 149.93, "Bacau": 87.0, "Bihor": 179.63,
            "Bistrita-Nasaud": 80.67, "Botosani": 62.61, "Braila": 58.4, "Brasov": 103.27,
            "Bucuresti": 138.38, "Buzau": 97.79, "Calarasi": 71.63, "Caras-Severin": 44.11,
            "Cluj": 154.74, "Constanta": 142.67, "Covasna": 40.89, "Dambovita": 102.62,
            "Dolj": 170.93, "Galati": 72.47, "Giurgiu": 65.09, "Gorj": 78.11,
            "Harghita": 92.98, "Hunedoara": 71.82, "Ialomita": 54.04, "Iasi": 144.22,
            "Ilfov": 310.32, "Maramures": 89.75, "Mehedinti": 59.83, "Mures": 136.02,
            "Neamt": 89.98, "Olt": 112.75, "Prahova": 135.45, "Salaj": 57.15,
            "Satu Mare": 99.95, "Sibiu": 100.9, "Suceava": 146.03, "Teleorman": 68.44,
            "Timis": 209.8, "Tulcea": 42.3, "Valcea": 95.39, "Vaslui": 56.15, "Vrancea": 78.79,
        },
    }],
    "greece": [{
        "id": "dapeep",
        "name": "DAPEEP",
        "title": "Miniaio Deltio ELAPE, August 2026 (v2.0, 13.11.2026)",
        "publisher": "DAPEEP (renewable energy sources operator)",
        "kind": "register",
        "url": "https://www.dapeep.gr/wp-content/uploads/2026/11/"
               "41_AUG_2026_min_DELTIO_ELAPE_v_2.0_13.11.2026.pdf",
        "as_of": "2026-08-31",
        # Table "EGKATESTIMENI ISCHYS MONADON APE (MW)", row "F/B", total 12.033,02, of which
        # rooftop programme ("F/B Stegon") 370,70. Interconnected system only; HEDNO's August
        # 2026 bulletin gives 51.45 MW more on the non-interconnected islands, and net-metered
        # systems are in neither.
        "mw": 12033.0,
        "scope": "Solar PV in the register of the interconnected system at the end of August "
                 "2026, a month before the imagery window ends, household rooftop programme "
                 "included. Net-metered systems and the non-interconnected islands are not "
                 "in it. Given in MW, without saying whether panel (DC) or inverter (AC) "
                 "capacity.",
    }],
    "bulgaria": [{
        "id": "eso",
        "name": "ESO",
        "title": "Statisticheska knizhka 2025",
        "publisher": "Elektroenergien sistemen operator (transmission operator)",
        "kind": "statistics",
        "url": "https://www.eso.bg/fileObj.php?oid=5908",
        "as_of": "2025-12-31",
        # Table "INSTALIRANI MOSHTNOSTI 2025": "FETs 6 104 MW" (+33.6% on 2024). No official
        # 2026 figure found.
        "mw": 6104.0,
        "scope": "Installed solar PV at the end of 2025 from the transmission operator's "
                 "statistical yearbook. Nine months before the imagery window ends. Given in "
                 "MW, without saying whether panel (DC) or inverter (AC) capacity, or whether "
                 "household systems are all included.",
    }],
    "united_kingdom": [{
        "id": "desnz",
        "name": "DESNZ",
        "title": "Solar photovoltaics deployment (ET 6.3, October 2026 edition)",
        "publisher": "Department for Energy Security and Net Zero",
        "kind": "statistics",
        "url": "https://assets.publishing.service.gov.uk/media/6ae0cc0c16428df537606259/"
               "ET_6.3_SOLAR_PV_OCT_26.xlsx",
        "as_of": "2026-09-30",
        # Commentary: "as of the end of September 2026 there is a total of 23.4 GW of solar
        # capacity in the UK across 2,160,000 installations"; Table_4_by_Region, Sep 2026:
        # TOTAL 23,402.084, England (nine regions) 20,111.203, Wales 1,836.142, Scotland
        # 939.349, Northern Ireland 424.769, unallocated 90.621. OGL v3. The edition for
        # October 2026, the window's last month, is due 26 November 2026.
        "mw": 23402.1,
        "scope": "Solar PV at the end of September 2026, a month before the imagery window "
                 "ends, household rooftops included, as total installed capacity; the "
                 "department notes that some unsubsidised installations below 150 kW are not "
                 "yet in its sources. 91 MW is not assigned to a nation.",
        "regions": {
            "England": 20111.2, "Wales": 1836.1, "Scotland": 939.3,
            "Northern Ireland": 424.8,
        },
    }],
    # ---- EuropePV, the Baltics (2026-12-02; imagery May-Sep 2026). Each figure was read
    # from the document `url` names on 2026-12-02; the comment quotes it. None of the three
    # publishes an official figure by region.
    "estonia": [{
        "id": "elering",
        "name": "Elering",
        "title": "Elektri tarbimine ja tootmine",
        "publisher": "Elering (Estonian transmission system operator)",
        "kind": "statistics",
        "url": "https://www.elering.ee/elektri-tarbimine-ja-tootmine",
        "as_of": "2025-01-01",
        # "Eesti elektrisusteemiga on 2025. aasta alguse seisuga liitunud 695 MW tuuleparke ja
        # 1210 MW paikeseparke." Read on the live page 2026-12-02; no later official figure.
        "mw": 1210.0,
        "scope": "Solar PV connected to the Estonian power system at the start of 2025, from "
                 "the transmission operator, household systems included. Twenty months before "
                 "the imagery window ends; no later official figure is published. Given in "
                 "MW, without saying panel (DC) or inverter (AC).",
    }, {
        "id": "etek",
        "name": "Taastuvenergia Koda",
        "title": "Taastuvenergia aastaraamat 2025",
        "publisher": "Eesti Taastuvenergia Koda (Estonian Renewable Energy Chamber)",
        "kind": "statistics",
        "url": "https://www.taastuvenergeetika.ee/wp-content/uploads/2026/07/"
               "ETEK_aastaraamat_2025.pdf",
        "as_of": "2025-12-31",
        # Section 3.1.2: "Vorguettevotjatelt parinevate koondandmete jargi on Eesti
        # elektrivorguga uhendatud paikeseelektrijaamade koguvoimsus 1430 MW ning 2025. aastal
        # liitus vorguga 105 MW jagu uusi jaamu"; figure 17 source "Elering, Elektrilevi,
        # Imatra, Viru Elektrivorgud".
        "mw": 1430.0,
        "scope": "Grid-connected solar PV at the end of 2025, compiled by the renewable energy "
                 "chamber from the network operators' data, household systems included; an "
                 "industry association's figure, not an official one. Nine months before the "
                 "imagery window ends.",
    }],
    "latvia": [{
        "id": "csp",
        "name": "CSP",
        "title": "ENA040, Elektriska jauda un sarazota elektroenergija no atjaunigiem "
                 "energoresursiem 1990 - 2025",
        "publisher": "Centrala statistikas parvalde (Central Statistical Bureau of Latvia)",
        "kind": "statistics",
        "url": "https://data.stat.gov.lv/pxweb/lv/OSP_PUB/START__NOZ__EN__ENA/ENA040/",
        "as_of": "2025-12-31",
        # Row "Saules mikrogeneratori un elektrostacijas", column "Elektriska jauda (MW)", 2025 =
        # 1242 (2024 = 660, which matches Eurostat's AC figure 660.406). Updated 2026-05-20.
        "mw": 1242.0,
        "scope": "Solar PV at the end of 2025 from the statistics bureau, microgenerators "
                 "(household systems) included. Nine months before the imagery window ends; "
                 "Latvia added over 0.5 GW of large parks in 2026. Given in MW, without saying "
                 "panel (DC) or inverter (AC); its 2024 value matches Eurostat's inverter "
                 "(AC) figure.",
    }],
    "lithuania": [{
        "id": "lea",
        "name": "Energy Agency",
        "title": "Nacionaline elektros energijos generacija Lietuvoje, 2026 m. rugsejo men.",
        "publisher": "Lietuvos energetikos agentura (Lithuanian Energy Agency), data from EPSO-G",
        "kind": "statistics",
        "url": "https://www.ena.lt/uploads/NEL-generacija/2026/"
               "NEL-2026-09-generacija-20261006.pdf",
        "as_of": "2026-09-30",
        # "Saules elektriniu irengtoji galia per 2026 m. isaugo 18,8 proc., (602 MW) palyginti
        # su 2025 metais ir s. m. rugpjuti sieke 3 803 MW", footnote "EPSO-G, 2026-09-30" (the
        # sentence says August, the footnote and the September report date it 30 September);
        # prosumers' installations "2026 m. rugsejo men. buvo 2 715 MW".
        "mw": 3803.0,
        "scope": "Solar PV at the end of September 2026, the last day of the imagery window, "
                 "from the energy agency's monthly report on the transmission group's data: "
                 "power plants and prosumers (2.7 GW of it household and business systems). "
                 "Given in MW, without saying panel (DC) or inverter (AC).",
    }],
    # ---- EuropePV, Finland (2026-12-10; imagery May-Sep 2026). Read on 2026-12-09 and
    # 2026-12-10 from the documents `url` names; the comments quote them. No official figure
    # by region: the industry association's maakunta shares cover only its plants of 1 MW and
    # over, so they are left out.
    "finland": [{
        "id": "energiavirasto",
        "name": "Energiavirasto",
        "title": "Aurinkosahkon tuotantokapasiteetti kasvoi yli neljanneksen vuonna 2025 - "
                 "eniten kasvua teollisessa mittaluokassa",
        "publisher": "Energiavirasto (Finnish Energy Authority)",
        "kind": "statistics",
        "url": "https://energiavirasto.fi/-/aurinkosahkon-tuotantokapasiteetti-kasvoi-yli-"
               "neljanneksen-vuonna-2025-eniten-kasvua-teollisessa-mittaluokassa",
        "as_of": "2025-12-31",
        # Press release of 11 June 2026: "Energiaviraston alustavien tietojen mukaan vuoden 2025
        # lopussa Suomessa oli asennettua aurinkosahkokapasiteettia noin 1600 megawattia, josta
        # sahkoverkkoon kytkettya pientuotantoa oli 1251 megawattia ja teollisen kokoluokan
        # laitosten kapasiteettia 326 megawattia. Verkkoon kytkematonta kapasiteettia oli
        # arviolta noin 24 megawattia." Plants over 1 MW: "aurinkosahkokapasiteetti on
        # ilmoitettu invertteri- eli AC-tehona"; the off-grid systems are "asennettu
        # erityisesti vapaa-ajan asuntoihin". energiavirasto.fi sits behind a bot check; the
        # text was read from the agency's copy of the release on ePressi.
        "mw": 1600.0,
        "scope": "All solar PV at the end of 2025 from the energy authority's preliminary "
                 "figures: 1,251 MW of grid-connected systems under 1 MW (household rooftops "
                 "included), 326 MW of plants over 1 MW as inverter (AC) capacity, and an "
                 "estimated 24 MW off-grid, mostly on holiday cabins. Nine months before the "
                 "imagery window ends.",
    }, {
        "id": "suomen-uusiutuvat",
        "name": "Suomen Uusiutuvat",
        "title": "Aurinkovoimatilasto, vahintaan 1 MW:n aurinkovoimalat, 30.6.2026",
        "publisher": "Suomen Uusiutuvat ry (Finnish renewable energy association)",
        "kind": "statistics",
        "url": "https://suomenuusiutuvat.fi/media/aurinkovoima-30.6.2026.pdf",
        "as_of": "2026-06-30",
        # Summary page "Yhteenveto, 30.6.2026": "Kapasiteetti - kumulatiivinen (MW) 842 MW",
        # 45 parks of at least 1 MW, rated power of the installed panels ("nimellisteho"). It
        # puts the end of 2025 at 364 MW, against the energy authority's 326 MW (AC).
        "mw": 842.0,
        "scope": "Solar parks of 1 MW and over only, at the end of June 2026, three months "
                 "before the imagery window ends, from the renewable energy industry "
                 "association's own survey, not an official figure. Rated power of the "
                 "installed panels (DC). Smaller plants and household rooftops are not in it.",
    }],
    # ---- EuropePV, Norway (2026-12-11; imagery May-Sep 2026). Read on 2026-12-09 from the
    # documents `url` names; the comments quote them. No official figure by county is
    # entered: SSB publishes capacity nationally only.
    "norway": [{
        "id": "ssb",
        "name": "SSB",
        "title": "Hoyeste stromproduksjon noensinne (8 May 2026); Statistikkbanken 10431: "
                 "Kraftstasjoner, etter krafttype",
        "publisher": "Statistisk sentralbyra (Statistics Norway)",
        "kind": "statistics",
        "url": "https://www.ssb.no/energi-og-industri/energi/statistikk/elektrisitet/artikler/"
               "hoyeste-stromproduksjon-noensinne-05052026",
        "as_of": "2025-12-31",
        # "Samlet installert ytelse for all produksjon i Norge var 41 247 MW i 2025. Dette
        # fordelte seg slik pa de ulike produksjonstypene: Vannkraft: 34 666 MW, Vindkraft:
        # 5 063 MW, Solkraft: 918 MW, Varmekraft: 600 MW"; definition: "nominell pastemplet
        # ytelse i kW / kVA ... pa maskiner installert pr 31.12 i oppgavearet". Statbank table
        # 10431, Solkraft, "Ytelse (MW)": 2020-2025 = 106, 155, 301, 619, 790, 918 (updated
        # 2026-05-08, official statistics), queried from the SSB API 2026-12-09.
        "mw": 918.0,
        "scope": "Solar PV at the end of 2025 from the statistics office's electricity "
                 "statistics, as the nominal rating of installed machines. It does not say "
                 "whether household systems or off-grid cabin systems are in it. Nine months "
                 "before the imagery window ends.",
    }],
    # ---- EuropePV, Ireland (2026-12-11; imagery May-Sep 2026). Read on 2026-12-09 from the
    # documents `url` names; the comments quote them. Both cover the Republic only, not
    # Northern Ireland; neither gives a figure by county.
    "ireland": [{
        "id": "seai",
        "name": "SEAI",
        "title": "Ireland's Energy Supply & Security of Supply 2025 (First Look, 10 July 2026), "
                 "section 4.4",
        "publisher": "Sustainable Energy Authority of Ireland",
        "kind": "statistics",
        "url": "https://www.seai.ie/sites/default/files/2026-07/"
               "First_Look_Energy_Supply_and_Security_of_Supply_2025.pdf",
        "as_of": "2025-12-31",
        # Section 4.4 "Solar-PV Generation - Installed Capacity": "After adding 0.77 GW of
        # capacity during 2025, Ireland's total installed solar-PV capacity (AC) at the end of
        # 2025 was 2.09 GW." Fig 4.12 (10-year series, "Installed solar - PV AC capacitiy (GW)" [sic],
        # rooftop and solar farms): 2024 = 1.32, 2025 = 2.09. Read 2026-12-09.
        "mw": 2090.0,
        "scope": "All solar PV in the Republic of Ireland (not Northern Ireland) at the end of "
                 "2025 from the national energy authority's statistics, rooftop systems and "
                 "utility-scale solar farms, as inverter (AC) capacity. Nine months before the "
                 "imagery window ends.",
    }, {
        "id": "solar-ireland",
        "name": "Solar Ireland",
        "title": "Scale of Solar Report 2026",
        "publisher": "Solar Ireland (industry association)",
        "kind": "statistics",
        "url": "https://solarireland.ie/sites/default/files/2026-06/ScaleOfSolarReport2026_1.pdf",
        "as_of": "2026-05-31",
        # Executive Summary: "Ireland's connected solar capacity reached 2.7 GW by the end of May
        # 2026". Technology breakdown: "2.7 GW TOTAL Connected Solar Capaity by May 2026": "1.59 GW
        # Utility-scale", "58 MW Small Scale Generation", "88 MW Minigen", "819 MW Microgen",
        # "177 MW Autoproduction (Non-Exporting)"; "ESB Networks provided data on Ireland's total
        # operational solar capacity as of 12 June 2026, with rooftop connections reported up to
        # 31 May 2026." Read 2026-12-09.
        "mw": 2700.0,
        "scope": "Connected solar PV in the Republic of Ireland at the end of May 2026, four "
                 "months before the imagery window ends, compiled by the solar industry "
                 "association from the distribution operator ESB Networks' data: 1.59 GW "
                 "utility-scale, 0.82 GW microgeneration (household rooftops) and 0.18 GW "
                 "non-exporting autoproduction; an industry association's figure, not an "
                 "official one. It does not say panel (DC), inverter (AC) or export capacity.",
    }],
    # ---- EuropePV, Serbia, Bosnia and Herzegovina and North Macedonia (2026-12-16; imagery
    # May-Sep 2026). Read on 2026-12-16 from the documents `url` names; the comments quote
    # them. No official 2026 total was found for any of the three, and none publishes
    # capacity by the page's regions.
    "serbia": [{
        "id": "aers",
        "name": "AERS",
        "title": "Izvestaj o radu Agencije za energetiku Republike Srbije za 2025. godinu, "
                 "Tabela 3-1",
        "publisher": "Agencija za energetiku Republike Srbije (Energy Agency, the regulator)",
        "kind": "statistics",
        "url": "https://www.aers.rs/media/Files/Izvestaji/Godisnji/"
               "Izvestaj%20Agencije%202025.pdf",
        "as_of": "2025-12-31",
        # Table 3-1 "Kapaciteti za proizvodnju elektricne energije u 2025. godini (bez APKM)":
        # "Solarne elektrane 195 [MW] 243.484 [MWh]"; all solar plants are on the distribution
        # grid. Prosumers are given only as energy. The distribution operator's annual report
        # for 2025 (GI_2025, p. 25) has the same plants as 195,384 kVA in 209 plants.
        "mw": 195.0,
        # The regulator's tables leave out the territory this page does not cover either.
        "scope": "Solar plants at the end of 2025 from the energy regulator's annual report. "
                 "Prosumers (households and businesses producing for their own use) are not in "
                 "it. Nine months before the imagery window ends. Given in MW, without saying "
                 "whether panel (DC) or inverter (AC) capacity.",
    }, {
        "id": "eds-prosumers",
        "name": "EDS prosumers",
        "title": "Registar kupaca - proizvodjaca (domacinstva; ostali kupci - proizvodjaci; "
                 "stambene zajednice)",
        "publisher": "Elektrodistribucija Srbije (distribution operator)",
        "kind": "register",
        "url": "https://elektrodistribucija.rs/pdf/OSTALI_KP.pdf",
        "as_of": "2026-12-15",
        # Register totals, "Ukupna instalisana snaga proizvodnih objekata [kW]": households
        # 67.044,52 (DOMACINSTVA.pdf) and other prosumers 115.410,13 (OSTALI_KP.pdf), both
        # "Datum poslednjeg azuriranja: 15.12.2026."; housing communities about 70 kW
        # (STAMBENA_ZAJEDNICA.pdf, 16.4.2026). Each row gives a connection date, so a total at
        # the end of the window could be summed, but the PDFs' text does not extract whole.
        "mw": 182.5,
        "scope": "Prosumers only (households, businesses and public bodies producing for their "
                 "own use, nearly all of it solar on roofs) in the distribution operator's "
                 "registers on 15 December 2026, two and a half months after the imagery window "
                 "ends. Installed capacity, without saying panel (DC) or inverter (AC).",
    }],
    "bosnia_herzegovina": [{
        "id": "nosbih-derk",
        "name": "NOS BiH / DERK",
        "title": "Indikativni plan razvoja proizvodnje 2027-2036, section 3",
        "publisher": "Nezavisni operator sistema u BiH (system operator), published by DERK "
                     "(the state electricity regulator)",
        "kind": "statistics",
        "url": "https://www.derk.ba/DocumentsPDFs/"
               "Indikativni-plan-razvoja-proizvodnje-2027-2036.pdf",
        "as_of": "2025-12-31",
        # "Ukupna instalisana snaga solarnih elektrana na prenosnoj mrezi iznosi 305,59 MW, dok
        # je na distributivnoj mrezi instalisana snaga malih solarnih elektrana 608,80 MW, tako
        # da je ukupna instalisana snaga solarnih elektrana 914,39 MW." DERK's annual report
        # for 2025 gives the same two parts and adds that some capacity, "prema procjenama oko
        # 50 MW", producing for its own use cannot be recorded precisely. The entity
        # regulators' figures (FERK, RERS) differ in scope and date and are not entered.
        "mw": 914.4,
        "scope": "Solar plants at the end of 2025 from the system operator's generation plan: "
                 "306 MW on the transmission grid and 609 MW of small plants on the distribution "
                 "grid. The regulator estimates about 50 MW more producing for its own use that "
                 "is not recorded. Nine months before the imagery window ends. Given in MW, "
                 "without saying whether panel (DC) or inverter (AC) capacity.",
    }],
    "north_macedonia": [{
        "id": "erc",
        "name": "ERC",
        "title": "Godisen izvestaj za raboteneto na RKE vo 2025 godina",
        "publisher": "Regulatorna komisija za energetika i vodni uslugi (the energy regulator)",
        "kind": "statistics",
        "url": "https://www.erc.org.mk/odluki/32026.04.28%20-%20RKE%20GI%202025.pdf",
        "as_of": "2025-12-31",
        # Chart 2.1 (p. 32 of the report): solar (FEC) 962,6 MW, 30.44% of installed capacity;
        # Table 2.3: "FEC 1.458 963 30,44% 1.180 19,28%" (plants, MW, share, GWh, share); 115,10
        # MW added in 2025. Prosumers separately: 1.990 in 2025, "nivniot vkupen instaliran
        # kapacitet iznesuva 33 MW". Whether the 962.6 MW includes them is not said; there are
        # more prosumers than counted plants, so probably not.
        "mw": 962.6,
        "scope": "Solar plants at the end of 2025 from the energy regulator's annual report, "
                 "1,458 of them. The regulator counts 33 MW of prosumers (households and "
                 "businesses producing for their own use) separately. Nine months before the "
                 "imagery window ends. Given in MW, without saying whether panel (DC) or "
                 "inverter (AC) capacity.",
    }],
    "canada": [{
        "id": "statcan",
        "name": "Statistics Canada",
        "title": "Table 25-10-0022-01: installed plants, annual generating capacity by type of "
                 "electricity generation, 2025",
        "publisher": "Statistics Canada",
        "kind": "statistics",
        "url": "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=2510002201",
        "as_of": "2025-12-31",
        # The table's CSV (https://www150.statcan.gc.ca/n1/tbl/csv/25100022-eng.zip, released
        # 2026-10-19), "Solar power", "Total all classes of electricity producer", 2025, kW:
        # Canada 5,728,514; the 13 province and territory rows sum to it. Note 7: "Starting in
        # 2024, solar capacity totals also include systems below 100 kW." Not stated as AC or
        # DC; its 2024 row matches NRCan's 5.29 GW AC (IEA PVPS National Survey Report Canada
        # 2024: 1,718 MW distributed + 3,572 MW centralized, 7,351 MW DC) within 1 MW.
        "mw": 5728.5,
        "scope": "All solar capacity in Canada at the end of 2025 from the annual survey of "
                 "generating stations, by province; since 2024 it includes systems below "
                 "100 kW. Nine months before the imagery window ends. Not stated as panel (DC) "
                 "or inverter (AC) capacity; for 2024 it matches Natural Resources Canada's "
                 "inverter (AC) figure, which puts the panels about 40% higher.",
        "regions": {
            "Alberta": 2348.4, "British Columbia": 54.9, "Manitoba": 40.1,
            "New Brunswick": 29.0, "Newfoundland and Labrador": 1.2,
            "Northwest Territories": 5.6, "Nova Scotia": 135.9, "Nunavut": 0.3,
            "Ontario": 2886.5, "Prince Edward Island": 84.5, "Quebec": 16.4,
            "Saskatchewan": 110.8, "Yukon": 14.8,
        },
    }],
    # ---- EuropePV, Albania, Kosovo, Montenegro and Moldova (2026-12-17; imagery May-Sep 2026).
    # Read on 2026-12-17 from the documents `url` names; the comments quote them. None
    # publishes capacity by the page's regions.
    "albania": [{
        "id": "ere",
        "name": "ERE",
        "title": "Raporti Vjetor 2025 (annual report on the energy sector and ERE's activity)",
        "publisher": "Enti Rregullator i Energjise (the energy regulator)",
        "kind": "statistics",
        "url": "https://www.ere.gov.al/images/files/2026/07/14/RAPORTI_VJETOR_2025.pdf",
        "as_of": "2025-12-31",
        # p. 38 (and p. 15): "Kapaciteti i instaluar i impianteve fotovoltaike per vitin 2025
        # arrin ne 631,07 MW, duke perbere rreth 18 % te kapacitetit total"; p. 123: of 980.624
        # MW licensed, "kapaciteti total i instaluar qe ka hyre ne prodhim deri ne vitin 2025
        # eshte 631,07 MW". Table 4 (p. 39): 83.93 MW (distribution, regulated price) + 132.00
        # (distribution, free market) + 410.00 (transmission, Karavasta 140 MW among them),
        # plus KESH's 5.14 MW floating Qyrsaq plant. Self-producers (net metering, up to 500
        # kW): 3,551 at the end of 2025 (p. 218), with no capacity given.
        "mw": 631.1,
        "scope": "Licensed solar plants in production at the end of 2025 from the energy "
                 "regulator's annual report, about 52 plants: 410 MW on the transmission grid "
                 "and 216 MW on the distribution grid, plus a 5 MW floating plant. The 3,551 "
                 "self-producers (households and businesses producing for their own use) are "
                 "counted without a capacity and are not in it. Nine months before the imagery "
                 "window ends. Given in MW, without saying whether panel (DC) or inverter (AC) "
                 "capacity.",
    }],
    "kosovo": [{
        "id": "ero",
        "name": "ERO",
        "title": "Raporti vjetor 2025, Tab. 6.5",
        "publisher": "Zyra e Rregullatorit per Energji (Energy Regulatory Office)",
        "kind": "statistics",
        "url": "https://ero-ks.org/zrre/sites/default/files/Publikimet/Raportet%20Vjetor/"
               "Raporti%20vjetor%202025.pdf",
        "as_of": "2025-12-31",
        # Tab. 6.5 "Kapacitetet gjeneruese ne sistemin elektroenergjetik te Kosoves" (p. 93)
        # lists 14 solar plants, 14.00 MW in operation before 2025 and the six that entered
        # commercial operation in 2025, "me fuqi totale te instaluar prej 21.48 MW" (p. 10);
        # the sum, 35.48 MW, is ours: the table gives no solar subtotal. The same report's Tab.
        # 6.8 (p. 95) has "Centrale fotovoltaike 23.00" MW, and the grid operator's list of
        # installed capacities of 16 February 2026 (KOSTT, Table 4) has 14.002 MW, without the
        # 2025 plants. Prosumers: 283 solar self-consumption authorizations, 11.062 MW, in 2025
        # alone (Tab. 3.9); no total in place is published.
        "mw": 35.5,
        "scope": "The 14 licensed solar plants at the end of 2025 in the energy regulator's "
                 "annual report, 14 MW from before 2025 and 21.5 MW that entered commercial "
                 "operation that year, summed from its table of generating units. Prosumers "
                 "(households and businesses producing for their own use) are not in it: 11 MW "
                 "of them were authorized in 2025 alone. Nine months before the imagery window "
                 "ends. Given in MW, without saying whether panel (DC) or inverter (AC) "
                 "capacity.",
    }],
    "montenegro": [{
        "id": "regagen",
        "name": "REGAGEN",
        "title": "Izvjestaj o stanju energetskog sektora Crne Gore za 2025. godinu",
        "publisher": "Regulatorna agencija za energetiku i regulisane komunalne djelatnosti "
                     "(the energy regulator)",
        "kind": "statistics",
        "url": "https://regagen.co.me/wp-content/uploads/2026/07/"
               "2026.07.27_Izvjestaj-energetika-2025.pdf",
        "as_of": "2025-12-31",
        # p. 37: "solarne elektrane - 5,93% (66,123 MW)"; Table 1.2.1 (pp. 35-36): plants
        # 31.851 MW (our sum) and "Kupci-proizvodjaci SE 34,272" MW; p. 35: "evidentirana su
        # 7.942 kupca-proizvodjaca, ukupne instalisane snage 34,284 MW" (0.012 MW of it small
        # hydro). Three plants of 2025 (12.05 MW) were still in trial operation.
        "mw": 66.1,
        "scope": "Solar at the end of 2025 from the energy regulator's report on the sector: "
                 "32 MW of plants and 34 MW of prosumers (households and businesses producing "
                 "for their own use) on its register. Nine months before the imagery window "
                 "ends. Given in MW, without saying whether panel (DC) or inverter (AC) "
                 "capacity.",
    }, {
        "id": "ministry-balance",
        "name": "Ministry of Energy",
        "title": "Izvjestaj o realizaciji energetskog bilansa za 2025. godinu",
        "publisher": "Ministarstvo energetike i rudarstva (Ministry of Energy and Mining)",
        "kind": "statistics",
        "url": "https://wapi.gov.me/download/ec51a16e-be1f-43bc-a8a9-970a75512ed7?version=1.0",
        "as_of": "2025-12-31",
        # p. 4: "kapaciteti SE iznose oko 110 MW ... programima EPCG ugradnje solarnih panela
        # kod kupaca-proizvodjaca cija je ukupna snaga iznosila oko 80 MW i pustanjem u rad
        # vise komercijalnih solarnih elektrana koje su sa vec postojecim dostigle instalisani
        # kapacitet od blizu 30 MW". It agrees with the regulator on the plants; the
        # prosumers are the gap (about 80 against 34 MW), which neither explains.
        "mw": 110.0,
        "scope": "Solar at the end of 2025 from the ministry's report on the energy balance, "
                 "given as about 110 MW: about 80 MW of prosumer panels installed under the "
                 "utility's programmes and nearly 30 MW of commercial plants. Its prosumer figure "
                 "is more than twice the regulator's. Nine months before the imagery window "
                 "ends. Given in MW, without saying whether panel (DC) or inverter (AC) "
                 "capacity.",
    }],
    "moldova": [{
        "id": "anre",
        "name": "ANRE",
        "title": "Raport privind activitatea ANRE in anul 2025",
        "publisher": "Agentia Nationala pentru Reglementare in Energetica (the energy regulator)",
        "kind": "statistics",
        "url": "https://anre.md/storage/upload/administration/reports/1645/"
               "Raportul%20de%20activitate%202025..pdf",
        "as_of": "2025-12-31",
        # p. 19: renewable capacity "inclusiv mecanismul de contorizare si facturare neta, in
        # anul 2025 a fost de 982,8 MW"; Figure 12's label for solar in 2025: 719.2 MW (400.8
        # MW in 2024). Net metering (Table 10, p. 21): 5,032 consumers, 114,814 kW; net billing
        # (Table 11, p. 22): 3,553 users, 85,383.1 kW. Neither this nor CNED says whether the
        # left bank of the Dniester is in it; the report's table of local generation leaves
        # out the Cuciurgan plant there, so probably not.
        "mw": 719.2,
        "scope": "Solar at the end of 2025 from the energy regulator's annual report, "
                 "prosumers included (115 MW under net metering and 85 MW under net billing). "
                 "It does not say whether the left bank of the Dniester, which the page "
                 "covers, is included; its tables leave out the left bank's power plant, so "
                 "probably not. Nine months before the imagery window ends. Given in MW, "
                 "without saying whether panel (DC) or inverter (AC) capacity.",
    }, {
        "id": "cned",
        "name": "CNED",
        "title": "Installed capacities",
        "publisher": "Centrul National pentru Energie Durabila (the state centre for "
                     "sustainable energy, under the Ministry of Energy)",
        "kind": "statistics",
        "url": "https://cned.gov.md/en/content/installed-capacities",
        "as_of": "2026-06-30",
        # "at the end of June 2026, out of the 1,074.74 MW installed, it is attested that
        # photovoltaic installations with a total installed power of 793.38 MW are the most
        # widespread technology"; prosumers 220.40 MW (9,927) on the same page.
        "mw": 793.4,
        "scope": "Photovoltaic installations at the end of June 2026, inside the imagery "
                 "window, from the state centre for sustainable energy, prosumers included "
                 "(220 MW). Like the regulator, it does not say whether the left bank of the "
                 "Dniester is included. Given in MW, without saying whether panel (DC) or "
                 "inverter (AC) capacity.",
    }],
    "jiangsu": [{
        "id": "nea",
        "name": "NEA",
        "title": "Photovoltaic construction in the first three quarters of 2026, by province",
        "publisher": "National Energy Administration of China",
        "kind": "statistics",
        "url": "https://www.nea.gov.cn/20261116/f5a85af49499420598ce8e0adfdbba9f/c.html",
        "as_of": "2026-09-30",
        # The page's table is an image, in 10 MW (wan kW); Jiangsu's row: added Q1-Q3 1,279.3
        # (centralized 584.0, distributed 695.3, of which household 278.2); cumulative grid-
        # connected 10,247.7 (centralized 3,151.1, distributed 7,096.6, of which household
        # 2,506.1), the largest of any province. NEA publishes no breakdown by prefecture or
        # county.
        "mw": 102477.0,
        "scope": "Grid-connected solar capacity in Jiangsu at the end of September 2026, two "
                 "months before the imagery window ends: 31.5 GW of centralized plants and "
                 "71.0 GW of distributed systems, 25.1 GW of them on households. Not stated as "
                 "panel (DC) or inverter (AC) capacity. No breakdown below the province is "
                 "published.",
    }],
    "shandong": [{
        "id": "nea",
        "name": "NEA",
        "title": "Photovoltaic construction in the first three quarters of 2026, by province",
        "publisher": "National Energy Administration of China",
        "kind": "statistics",
        "url": "https://www.nea.gov.cn/20261116/f5a85af49499420598ce8e0adfdbba9f/c.html",
        "as_of": "2026-09-30",
        # The page's table is an image, in 10 MW (wan kW); Shandong's row: added Q1-Q3 285.3
        # (centralized 129.1, distributed 156.2, of which household 30.8); cumulative grid-
        # connected 9,770.1 (centralized 3,545.1, distributed 6,225.0, of which household
        # 2,970.4). End of 2016: 4,550 MW (NEA, 2017-02-04). NEA publishes no breakdown by
        # prefecture or county.
        "mw": 97701.0,
        "scope": "Grid-connected solar capacity in Shandong at the end of September 2026, two "
                 "months before the imagery window ends: 35.5 GW of centralized plants and "
                 "62.3 GW of distributed systems, 29.7 GW of them on households. Not stated as "
                 "panel (DC) or inverter (AC) capacity. No breakdown below the province is "
                 "published.",
    }],
    # ---- Tunisia (2026-12-22; imagery Apr-Sep 2026). Read on 2026-12-22 from the document
    # `url` names; the comments quote it. ONEM publishes national figures only, no split by
    # governorate, so no regions are entered.
    "tunisia": [{
        "id": "onem",
        "name": "ONEM",
        "title": "Conjoncture energetique, septembre 2026 (pp. 34, 37, 38)",
        "publisher": "Observatoire National de l'Energie et des Mines (Ministry of Industry, "
                     "Mines and Energy)",
        "kind": "statistics",
        "url": "https://www.energiemines.gov.tn/fileadmin/docs-u1/"
               "Conjoncture_%C3%A9nerg%C3%A9tique__septembre_2026.pdf",
        "as_of": "2026-09-30",
        # The bulletin gives no PV total; `mw` is the sum of its rows in service at the end of
        # September 2026. p. 34: "environ 543 MW de toitures photovoltaiques ont ete installee
        # a fin septembre 2026 dans le secteur residentiel et 150 MW sur la moyenne et la haute
        # tension dans les secteurs industriel, tertiaire et agrigulture" [sic]; p. 38 repeats
        # them (AUTOPRODUCTION, Basse tension "Environ 543 MW installes", MT/HT "Mise en
        # service des projets d'une puissance totale de 150 MW"). p. 37, CONCESSION: "Projet
        # Kairouan de 100MW: Mise en service en decembre 2025", "Projet de Sidi Bouzid de 50 MW
        # Mise en service en avril 2026", "Projet de Tozeur 50 MW: Mise en service en avril
        # 2026" = 200 MW. p. 38, AUTORISATION: programme 2017-2020 "Mise en service de 18
        # projets: 04 projets de 10 MW chacun. 14 Projets de 1MW chacun" = 54 MW; 5th call
        # "Mise en service de 05 projets: 04 projets de 2 MW chacun. 01 projet de 1 MW" = 9 MW;
        # STEG: "Centrale photovoltaique Tozeur 1 de 10MW" (Apr 2022) and "Tozeur 2 de 10MW"
        # (Jun 2022) = 20 MW. 543 + 150 + 200 + 54 + 9 + 20 = 976. Units "MW" as printed, AC
        # or DC not stated (the Kairouan plant is 120 MWp per its developer, so the 100 MW is
        # likely AC). Downloaded and read 2026-12-22.
        "mw": 976.0,
        "scope": "All solar PV in service at the end of September 2026, the last day of the "
                 "imagery window, from the energy ministry's monthly bulletin, summed here from "
                 "its rows (the bulletin prints no total): about 543 MW of low-voltage "
                 "residential rooftops, 150 MW of medium- and high-voltage self-generation, "
                 "200 MW of concession plants, 63 MW under the authorization regime and the "
                 "utility's 20 MW. Given in MW, without saying whether panel (DC) or inverter "
                 "(AC) capacity.",
    }],
}

IRENA_URL = ("https://www.irena.org/-/media/Files/IRENA/Agency/Publication/2026/Mar/"
             "IRENA_DAT_RE_Capacity_Statistics_2026.pdf")
IRENA_FLAG = {"o": "from an official national source", "u": "from an unofficial source "
              "(industry or press)", "e": "IRENA's own estimate"}
# AOI -> (year-end, MW, IRENA's flag), solar photovoltaic, 2026 edition. Only for countries
# with no national figure above: where one exists, it is the comparison.
IRENA = {
    "egypt": ("2025", 3247.0, "o"), "morocco": ("2025", 546.0, "e"),
    "namibia": ("2025", 389.0, "e"), "nigeria": ("2025", 285.0, "e"),
    "vietnam": ("2025", 19252.0, "u"), "yemen": ("2025", 456.0, "u"),
    "zambia": ("2025", 328.0, "e"),
    # First-iteration atlases (2026-11-22): the national figures exist (Australia's Clean
    # Energy Regulator, Chile's CNE, Mexico's SENER/CRE) but are not typed in yet.
    "australia": ("2025", 41065.0, "o"), "chile": ("2025", 12032.0, "o"),
    "mexico": ("2025", 12912.0, "u"),
    # First iteration (2026-11-25): ESDM's statistics and PLN's rooftop (PLTS Atap) figures
    # exist but are not typed in yet.
    "indonesia": ("2025", 1494.0, "u"),
    # EuropePV (2026-11-25): Slovakia's latest official figure is Eurostat's for 2024 (728 MW,
    # AC); its PV association reports 1,357 MW for 2025 (TASR, 19 May 2026), not official.
    "slovakia": ("2025", 1028.0, "u"),
}
# AOIs whose own national figures exist but are not in this table yet: the scope says so
# instead of claiming none was found.
IRENA_NATIONAL_PENDING = {"australia", "chile", "mexico", "indonesia"}


def irena(year: str, mw: float, flag: str, national_pending: bool = False) -> dict:
    tail = ("The country's own national figures are not on this page yet."
            if national_pending else
            "No national register or statistic was found for this country.")
    return {
        "id": "irena",
        "name": "IRENA",
        "title": "Renewable Capacity Statistics 2026, solar photovoltaic",
        "publisher": "International Renewable Energy Agency",
        "kind": "statistics",
        "url": IRENA_URL,
        "as_of": f"{year}-12-31",
        "mw": mw,
        "scope": f"National on- and off-grid solar PV at the end of {year}, {IRENA_FLAG[flag]}. "
                 + tail,
    }

# MaStR Land code (first two digits of the AGS) -> the atlas's Overture region name.
GERMAN_LAENDER = {
    "01": "Schleswig-Holstein", "02": "Hamburg", "03": "Niedersachsen", "04": "Bremen",
    "05": "Nordrhein-Westfalen", "06": "Hessen", "07": "Rheinland-Pfalz",
    "08": "Baden-Württemberg", "09": "Bayern", "10": "Saarland", "11": "Berlin",
    "12": "Brandenburg", "13": "Mecklenburg-Vorpommern", "14": "Sachsen",
    "15": "Sachsen-Anhalt", "16": "Thüringen",
}
# The France atlas covers metropolitan France; ODRE's overseas regions are not on it.
FRANCE_VINTAGE = "311224"  # 2024-12-31, the first year-end after the 2024 imagery window
FRANCE_OVERSEAS = {"La Réunion", "Guadeloupe", "Martinique", "Guyane", "Mayotte"}


def germany_mastr() -> dict | None:
    import pandas as pd

    gem = REPO / "data" / "calibration" / "mastr_gemeinden.parquet"
    meta = REPO / "data" / "calibration" / "mastr_meta.json"
    if not gem.exists() or not meta.exists():
        return None
    g = pd.read_parquet(gem)
    g["mw"] = (g["kw_rooftop"] + g["kw_ground"]) / 1e3
    by_land = g.groupby(g["ags"].str[:2])["mw"].sum()
    unknown = set(by_land.index) - set(GERMAN_LAENDER)
    if unknown:
        raise SystemExit(f"MaStR: Land codes with no name: {sorted(unknown)}")
    cutoff = json.loads(meta.read_text())["cutoff"]
    return {
        "id": "mastr",
        "name": "MaStR register",
        "title": "Marktstammdatenregister, rooftop and ground-mounted PV",
        "publisher": "Bundesnetzagentur",
        "kind": "register",
        "url": "https://www.marktstammdatenregister.de/MaStR/Datendownload",
        "as_of": cutoff,
        "mw": round(float(g["mw"].sum()), 1),
        "scope": "Every registered building-mounted and ground-mounted PV unit commissioned "
                 f"by {cutoff}, module capacity. Registration is mandatory for grid-connected "
                 "PV; plug-in balcony units are not included.",
        "regions": {GERMAN_LAENDER[k]: round(float(v), 1) for k, v in by_land.items()},
    }


def france_odre() -> dict | None:
    import pandas as pd

    path = REPO / "data" / "register" / f"odre_solaire_{FRANCE_VINTAGE}.csv"
    if not path.exists():
        return None
    df = pd.read_csv(path, sep=";", low_memory=False)
    df = df[df["technologie"].astype(str).str.startswith("Photo")]
    df["mw"] = pd.to_numeric(df["puismaxinstallee"], errors="coerce") / 1e3
    by_region = df.groupby("region")["mw"].sum()
    by_region = by_region[~by_region.index.isin(FRANCE_OVERSEAS)]
    as_of = f"20{FRANCE_VINTAGE[4:]}-{FRANCE_VINTAGE[2:4]}-{FRANCE_VINTAGE[:2]}"
    return {
        "id": "odre",
        "name": "ODRE register",
        "title": "Registre national des installations de production d'électricité, "
                 f"vintage {as_of}",
        "publisher": "ODRE (RTE, Enedis and the distribution operators)",
        "kind": "register",
        "url": "https://odre.opendatasoft.com/explore/dataset/"
               "registre-national-installation-production-stockage-electricite-agrege-"
               f"{FRANCE_VINTAGE}/",
        "as_of": as_of,
        "mw": round(float(by_region.sum()), 1),
        "scope": "Every grid-connected PV installation in metropolitan France at the year-end "
                 "after the imagery, installations below 36 kW as per-commune aggregates; "
                 "overseas regions left out.",
        "regions": {k: round(float(v), 1) for k, v in by_region.items()},
    }


def india_mnre() -> dict | None:
    import pandas as pd

    d = REPO / "results" / "india_mnre_validation"
    paths = [d / "comparison_by_state.csv", d / "summary.json", d / "mnre_source.json"]
    if not all(p.exists() for p in paths):
        return None
    states = pd.read_csv(paths[0])
    summary = json.loads(paths[1].read_text())
    source = json.loads(paths[2].read_text())
    month = summary["register_month"]
    return {
        "id": "mnre",
        "name": "MNRE register",
        "title": "MNRE state-wise installed solar capacity (via MoSPI eSankhyiki)",
        "publisher": "Ministry of New and Renewable Energy",
        "kind": "register",
        "url": source["url"],
        "as_of": month,
        "mw": round(float(summary["register_all_india_row"]["total"]), 1),
        "scope": "Ground-mounted, rooftop, hybrid and off-grid/KUSUM solar at the end of "
                 f"{month}, the centre of the imagery window. Utility-scale plants are "
                 "usually reported in AC, below their module capacity.",
        "regions": {r["name"]: round(float(r["total"]), 1) for _, r in states.iterrows()},
    }


URE_URL = "https://www.ure.gov.pl/download/9/16535/MAPAOZEna30092026nastroneURE.xlsx"
URE_WORKBOOK = REPO / "data" / "external" / "ure" / "MAPAOZEna30092026nastroneURE.xlsx"
# URE's lower-case Polish voivodeship -> the atlas's geoBoundaries name.
VOIVODESHIPS = {
    "dolnośląskie": "Lower Silesian Voivodeship",
    "kujawsko-pomorskie": "Kuyavian-Pomeranian Voivodeship",
    "lubelskie": "Lublin Voivodeship", "lubuskie": "Lubusz Voivodeship",
    "łódzkie": "Łódź Voivodeship", "małopolskie": "Lesser Poland Voivodeship",
    "mazowieckie": "Masovian Voivodeship", "opolskie": "Opole Voivodeship",
    "podkarpackie": "Subcarpathian Voivodeship", "podlaskie": "Podlaskie Voivodeship",
    "pomorskie": "Pomeranian Voivodeship", "śląskie": "Silesian Voivodeship",
    "świętokrzyskie": "Świętokrzyskie Voivodeship",
    "warmińsko-mazurskie": "Warmian-Masurian Voivodeship",
    "wielkopolskie": "Greater Poland Voivodeship",
    "zachodniopomorskie": "West Pomeranian Voivodeship",
}


def xlsx_rows(path: Path):
    """The first sheet of an .xlsx as {column letter: text} dicts, stdlib only (no
    environment here carries openpyxl)."""
    import re
    import xml.etree.ElementTree as ET
    import zipfile

    m = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(m + "t"))
                  for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(m + "si")]
    for row in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(m + "row"):
        out = {}
        for c in row.findall(m + "c"):
            v = c.find(m + "v")
            if c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(m + "t"))
            elif v is None:
                continue
            else:
                val = shared[int(v.text)] if c.get("t") == "s" else v.text
            out[re.match(r"[A-Z]+", c.get("r")).group()] = val
        yield out


def poland_ure() -> dict | None:
    if not URE_WORKBOOK.exists():
        return None
    rows = list(xlsx_rows(URE_WORKBOOK))
    head = rows[0]
    if not (head.get("D", "").startswith("Województwo") and head.get("G", "").startswith("Moc")
            and head.get("H") == "Rodzaj OZE"):
        raise SystemExit(f"URE: unexpected header {head}")
    by_voi: dict[str, float] = {}
    for r in rows[1:]:
        if r.get("H") == "PVA":  # elektrownia fotowoltaiczna
            name = VOIVODESHIPS[r["D"].strip()]
            by_voi[name] = by_voi.get(name, 0.0) + float(r["G"])
    return {
        "id": "ure",
        "name": "URE register",
        "title": "Instalacje odnawialnych źródeł energii, stan na 30 września 2026 r.",
        "publisher": "Urząd Regulacji Energetyki",
        "kind": "register",
        "url": URE_URL,
        "as_of": "2026-09-30",
        "mw": round(sum(by_voi.values()), 1),
        "scope": "Every PV installation above microinstallation size (over 50 kW) in the energy "
                 "regulator's list, summed by voivodeship; prosumer microinstallations are not "
                 "in it.",
        "regions": {k: round(v, 1) for k, v in sorted(by_voi.items())},
        "regions_scope": "Installations above 50 kW only, so the bulk of rooftop PV, about "
                         "13.7 GW of prosumer microinstallations nationally (ARE), is outside "
                         "these figures.",
    }


EIA860M_URL = ("https://www.eia.gov/electricity/data/eia860m/xls/september_generator2026.xlsx")
EIA860M_WORKBOOK = REPO / "data" / "external" / "eia" / "september_generator2026.xlsx"


def eia860m_state(aoi: str, state: str, name: str, thermal: bool = False) -> dict | None:
    """A US state's utility-scale solar per county from EIA-860M, the monthly inventory of
    every operating generator of 1 MW and up, as of September 2026 (the last month of the
    imagery window). Nameplate (AC) capacity summed by EIA's own county name, which matches
    the page's county names (geoBoundaries ADM2) one for one up to letter case and
    punctuation (EIA writes one Kern County row as KERN, and Florida's St. Lucie as St Lucie); counties without a plant are left out, and so is a county
    the page does not draw (no imaged cell, so no region row in the density run's
    `regions.geoparquet`), which `atlas.official_capacity` would refuse; the state total
    keeps it and `regions_scope` names it. `thermal` adds the solar thermal generators, for
    a page that counts its concentrated solar power plants. The `Operating` sheet is the
    workbook's first."""
    if not EIA860M_WORKBOOK.exists():
        return None
    rows = list(xlsx_rows(EIA860M_WORKBOOK))
    head = next((i for i, r in enumerate(rows[:10]) if r.get("A") == "Entity ID"), None)
    if head is None or rows[head].get("G") != "Plant State" or rows[head].get("H") != "County" \
            or not rows[head].get("M", "").startswith("Nameplate Capacity") \
            or rows[head].get("P") != "Technology":
        raise SystemExit(f"EIA-860M: unexpected header {rows[head] if head is not None else None}")
    techs = {"Solar Photovoltaic"}
    if thermal:
        techs |= {"Solar Thermal with Energy Storage", "Solar Thermal without Energy Storage"}
    regions_path = REPO / "data" / "predictions" / aoi / "density" / "regions.geoparquet"
    on_page: set[str] = set()
    if regions_path.exists():
        import pyarrow.parquet as pq

        on_page = set(pq.read_table(regions_path, columns=["name"]).column("name").to_pylist())
    # EIA drops the punctuation geoBoundaries keeps (Florida: "Miami Dade", "St Lucie" for
    # Miami-Dade, St. Lucie), so names are matched on letters and spaces only.
    def norm(s: str) -> str:
        return " ".join(s.casefold().replace(".", " ").replace("-", " ").split())

    page_name = {norm(k): k for k in on_page}
    by_county: dict[str, float] = {}
    for r in rows[head + 1:]:
        if r.get("G") == state and r.get("P") in techs:
            county = r["H"].strip()
            county = page_name.get(norm(county), county)
            by_county[county] = by_county.get(county, 0.0) + float(r["M"])
    off_page = ({k: v for k, v in by_county.items() if k not in on_page}
                if regions_path.exists() else {})
    scope = ("Utility-scale plants of 1 MW and up only, in the counties that have one; rooftop "
             "systems are outside these figures.")
    if off_page:
        scope += (" Not drawn here: " + ", ".join(
            f"{k} County ({v:,.0f} MW)" for k, v in sorted(off_page.items()))
            + ", where no cell was imaged.")
    what = ("solar PV and solar thermal generator" if thermal
            else "solar PV generator")
    return {
        "id": "eia860m",
        "name": "EIA-860M",
        "title": "Preliminary Monthly Electric Generator Inventory, September 2026",
        "publisher": "U.S. Energy Information Administration",
        "kind": "register",
        "url": EIA860M_URL,
        "as_of": "2026-09-30",
        "mw": round(sum(by_county.values()), 1),
        "scope": f"Every operating utility-scale {what} in {name} (1 MW and up) at "
                 "the end of September 2026, the last month of the imagery window, at "
                 "nameplate inverter (AC) capacity; systems below 1 MW are not in it. Where "
                 f"EIA reports it, the panel (DC) capacity of the same {'PV ' if thermal else ''}"
                 f"plants is about {EIA_DC_AC_PCT[aoi]}% higher.",
        "regions": {k: round(v, 1) for k, v in sorted(by_county.items()) if k not in off_page},
        "regions_scope": scope,
    }


# Panel (DC) over inverter (AC) capacity, in percent above AC, over the state's PV plants
# whose every generator reports both in EIA-860M (September 2026): Texas 1.29; California
# 1.275 (941 of 984 plants, 30,615.6 MW DC on 24,012.2 MW AC).
# Florida 1.362 (213 of 229 plants), Oregon 1.306 (149 of 152), Washington 1.303 (9 of 10),
# all 2026-12-11.
EIA_DC_AC_PCT = {"texas": 29, "california": 28, "florida": 36, "oregon": 31, "washington": 30}


def texas_eia860m() -> dict | None:
    return eia860m_state("texas", "TX", "Texas")


def california_eia860m() -> dict | None:
    return eia860m_state("california", "CA", "California", thermal=True)


def florida_eia860m() -> dict | None:
    return eia860m_state("florida", "FL", "Florida")


def oregon_eia860m() -> dict | None:
    return eia860m_state("oregon", "OR", "Oregon")


def washington_eia860m() -> dict | None:
    return eia860m_state("washington", "WA", "Washington")


# Switzerland's federal plant register (BFE "Elektrizitaetsproduktionsanlagen", downloaded
# 2026-11-25 by scripts/pv_register_prep.py's raw folder): canton code -> the atlas's names.
BFE_PLANTS = REPO / "data" / "registers" / "switzerland" / "raw_20261125" / "ElectricityProductionPlant.csv"
BFE_URL = ("https://data.geo.admin.ch/ch.bfe.elektrizitaetsproduktionsanlagen/csv/2056/"
           "ch.bfe.elektrizitaetsproduktionsanlagen.zip")
SWISS_CANTONS = {
    "AG": "Aargau", "AR": "Appenzell Ausserrhoden", "AI": "Appenzell Innerrhoden",
    "BL": "Basel-Landschaft", "BS": "Basel-Stadt", "BE": "Bern", "FR": "Fribourg",
    "GE": "Genève", "GL": "Glarus", "GR": "Graubünden", "JU": "Jura", "LU": "Luzern",
    "NE": "Neuchâtel", "NW": "Nidwalden", "OW": "Obwalden", "SH": "Schaffhausen",
    "SZ": "Schwyz", "SO": "Solothurn", "SG": "St. Gallen", "TG": "Thurgau", "TI": "Ticino",
    "UR": "Uri", "VS": "Valais", "VD": "Vaud", "ZG": "Zug", "ZH": "Zürich",
}


def switzerland_bfe(cutoff: str = "2026-09-30") -> dict | None:
    """Every PV unit in the federal register in operation by the end of the imagery window,
    summed per canton. The register holds every plant in the guarantee-of-origin system (all
    above 30 kVA, smaller ones registered voluntarily or for the one-off subsidy); it runs
    ~9% below the federal statistic at the end of 2025 (8,659 against 9,498.6 MW), and
    registrations lag commissioning by months.

    A canton the page does not draw is left out of `regions`, as `eia860m_state` does, since
    `atlas.official_capacity` would refuse it; the national figure keeps it and
    `regions_scope` names it. The density run counts each 0.1-degree cell in the canton
    holding its centre, and Basel-Stadt (37 km2) holds none: 41% of it lies in a cell
    centred in Basel-Landschaft, the rest in one centred across the German border, so the
    page has no row for it (2026-12-02; the atlas build had failed on it)."""
    if not BFE_PLANTS.exists():
        return None
    import pandas as pd

    p = pd.read_csv(BFE_PLANTS, usecols=["BeginningOfOperation", "TotalPower", "SubCategory",
                                         "Canton"])
    pv = p[(p.SubCategory == "subcat_2")
           & (pd.to_datetime(p.BeginningOfOperation, errors="coerce") <= pd.Timestamp(cutoff))]
    unknown = set(pv.Canton.dropna()) - set(SWISS_CANTONS)
    if unknown:
        raise SystemExit(f"BFE register: canton codes without a name: {sorted(unknown)}")
    by = pv.groupby("Canton").TotalPower.sum() / 1000.0
    regions = {SWISS_CANTONS[c]: round(float(v), 1) for c, v in sorted(by.items())}
    regions_path = REPO / "data" / "predictions" / "switzerland" / "density" / "regions.geoparquet"
    off_page: dict[str, float] = {}
    if regions_path.exists():
        import pyarrow.parquet as pq

        on_page = set(pq.read_table(regions_path, columns=["name"]).column("name").to_pylist())
        off_page = {k: v for k, v in regions.items() if k not in on_page}
    entry = {
        "id": "bfe-register",
        "name": "BFE plant register",
        "title": "Elektrizitaetsproduktionsanlagen (ch.bfe.elektrizitaetsproduktionsanlagen)",
        "publisher": "Swiss Federal Office of Energy (BFE)",
        "kind": "register",
        "url": BFE_URL,
        "as_of": cutoff,
        "mw": round(float(pv.TotalPower.sum() / 1000.0), 1),
        "scope": "Every photovoltaic unit in the federal plant register in operation by the end "
                 "of the imagery window, by canton: all plants above 30 kVA and the smaller ones "
                 "registered for the guarantee of origin or the one-off subsidy. It runs about "
                 "9% below the federal statistic, and the latest months are not all "
                 "registered yet.",
        "regions": {k: v for k, v in regions.items() if k not in off_page},
    }
    if off_page:
        one = len(off_page) == 1
        entry["regions_scope"] = (
            "Not drawn here: " + ", ".join(f"{k} ({v:,.0f} MW)" for k, v in off_page.items())
            + f", which hold{'s' if one else ''} the centre of none of the atlas's 0.1-degree "
            f"cells: {'its' if one else 'their'} cells count towards a neighbouring canton or, where the centre lies "
            "across the border, towards none.")
    return entry


def xlsx_sheet_rows(path: Path, sheet: str):
    """One named sheet of an .xlsx as (row number, {column letter: text}), stdlib only, as
    `xlsx_rows` (which reads the first sheet)."""
    import re
    import xml.etree.ElementTree as ET
    import zipfile

    m = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    r = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(m + "t"))
                  for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(m + "si")]
    rels = {x.get("Id"): x.get("Target")
            for x in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    part = None
    for s in ET.fromstring(z.read("xl/workbook.xml")).iter(m + "sheet"):
        if s.get("name") == sheet:
            t = rels[s.get(r + "id")].lstrip("/")
            part = t if t.startswith("xl/") else "xl/" + t
    if part is None:
        raise SystemExit(f"{path.name}: no sheet named {sheet!r}")
    for row in ET.fromstring(z.read(part)).iter(m + "row"):
        out = {}
        for c in row.findall(m + "c"):
            v = c.find(m + "v")
            if c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(m + "t"))
            elif v is None:
                continue
            else:
                val = shared[int(v.text)] if c.get("t") == "s" else v.text
            out[re.match(r"[A-Z]+", c.get("r")).group()] = val
        yield int(row.get("r")), out


METI_PREFECTURES = REPO / "data" / "registers" / "japan" / "A_pref202606.xlsx"
METI_URL = "https://www.fit-portal.go.jp/PublicInfoSummary"
# METI's prefecture names -> the atlas's geoBoundaries JPN ADM1 names (which add "Prefecture"
# to some and not others).
JAPAN_PREFECTURES = {
    "北海道": "Hokkaido", "青森県": "Aomori", "岩手県": "Iwate", "宮城県": "Miyagi",
    "秋田県": "Akita", "山形県": "Yamagata", "福島県": "Fukushima", "茨城県": "Ibaraki",
    "栃木県": "Tochigi", "群馬県": "Gunma", "埼玉県": "Saitama", "千葉県": "Chiba",
    "東京都": "Tokyo", "神奈川県": "Kanagawa", "新潟県": "Niigata", "富山県": "Toyama",
    "石川県": "Ishikawa Prefecture", "福井県": "Fukui Prefecture", "山梨県": "Yamanashi",
    "長野県": "Nagano", "岐阜県": "Gifu Prefecture", "静岡県": "Shizuoka",
    "愛知県": "Aichi Prefecture", "三重県": "Mie Prefecture", "滋賀県": "Shiga",
    "京都府": "Kyoto Prefecture", "大阪府": "Osaka Prefecture", "兵庫県": "Hyogo Prefecture",
    "奈良県": "Nara Prefecture", "和歌山県": "Wakayama Prefecture",
    "鳥取県": "Tottori Prefecture", "島根県": "Shimane", "岡山県": "Okayama Prefecture",
    "広島県": "Hiroshima", "山口県": "Yamaguchi", "徳島県": "Tokushima Prefecture",
    "香川県": "Kagawa Prefecture", "愛媛県": "Ehime Prefecture", "高知県": "Kochi Prefecture",
    "福岡県": "Fukuoka Prefecture", "佐賀県": "Saga Prefecture",
    "長崎県": "Nagasaki Prefecture", "熊本県": "Kumamoto", "大分県": "Oita",
    "宮崎県": "Miyazaki Prefecture", "鹿児島県": "Kagoshima Prefecture",
    "沖縄県": "Okinawa Prefecture",
}


def japan_meti() -> dict | None:
    """Solar capacity in operation under the FIT/FIP schemes per prefecture at the end of June
    2026, from METI's table A (都道府県別認定・導入量, `METI_PREFECTURES`, downloaded from
    `METI_URL` 2026-12-04): sheet ②-1 (new certifications) plus ②-2 (installations migrated
    from the pre-2012 surplus-purchase scheme), solar columns only, kW."""
    if not METI_PREFECTURES.exists():
        return None
    # sheet -> (below-10 kW column, at-or-above-10 kW column); the migrated sheet has no
    # "of which with on-site generation" column, so its letters sit one to the left.
    sheets = {"表A②－１": ("B", "D"), "表A②－２": ("B", "C")}
    small: dict[str, float] = {}
    large: dict[str, float] = {}
    for sheet, (cs, cl) in sheets.items():
        rows = dict(xlsx_sheet_rows(METI_PREFECTURES, sheet))
        head = rows[4]
        if not (head.get(cs, "").startswith("10kW未満") and head.get(cl, "").startswith("10kW以上")):
            raise SystemExit(f"METI {sheet}: column layout changed ({head})")
        total = None
        for r, d in rows.items():
            name = d.get("A", "")
            if name == "合計":
                total = (float(d[cs]), float(d[cl]))
            elif name in JAPAN_PREFECTURES:
                p = JAPAN_PREFECTURES[name]
                small[p] = small.get(p, 0.0) + float(d[cs]) / 1000.0
                large[p] = large.get(p, 0.0) + float(d[cl]) / 1000.0
            elif r > 5 and name and not name.startswith(("※", "注", "（", "(")):
                raise SystemExit(f"METI {sheet}: row {r} {name!r} is not a known prefecture")
        if total is None:
            raise SystemExit(f"METI {sheet}: no 合計 row")
    if len(small) != 47:
        raise SystemExit(f"METI: {len(small)} prefectures, expected 47")
    by = {p: small[p] + large[p] for p in small}
    s_mw, l_mw = sum(small.values()), sum(large.values())
    return {
        "id": "meti-fit",
        "name": "METI",
        "title": "FIT/FIP information disclosure: certified and introduced capacity by "
                 "prefecture (table A), end of June 2026",
        "publisher": "Agency for Natural Resources and Energy (METI)",
        "kind": "register",
        "url": METI_URL,
        "as_of": "2026-06-30",
        "mw": round(sum(by.values()), 1),
        "scope": "Solar capacity in operation under the feed-in tariff and feed-in premium "
                 "schemes at the end of June 2026, the newest table published before the "
                 "imagery window ends in November: new certifications plus the installations "
                 "migrated from the pre-2012 surplus-purchase scheme, by prefecture. "
                 f"{s_mw:,.0f} MW is in systems below 10 kW, almost all household rooftops, "
                 f"and {l_mw:,.0f} MW in systems of 10 kW or more. METI counts the lesser of "
                 "panel and inverter output, so for overpanelled plants it is close to "
                 "inverter (AC) capacity. PV built outside the schemes (self-consumption, "
                 "corporate power-purchase agreements) is not in it.",
        "regions": {k: round(v, 1) for k, v in sorted(by.items())},
    }


REGISTERS = {"germany": germany_mastr, "france": france_odre, "india": india_mnre,
             "poland": poland_ure, "texas": texas_eia860m, "california": california_eia860m,
             "switzerland": switzerland_bfe, "japan": japan_meti,
             "florida": florida_eia860m, "oregon": oregon_eia860m,
             "washington": washington_eia860m}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()

    old = (yaml.safe_load(a.out.read_text()) or {}).get("aois", {}) if a.out.exists() else {}
    out: dict[str, list[dict]] = {}
    for aoi in sorted(set(PUBLISHED) | set(REGISTERS) | set(IRENA) | set(old)):
        # A national total first, then a register that only covers part of the fleet (URE,
        # EIA-860M).
        entries = list(PUBLISHED.get(aoi, []))
        if aoi in REGISTERS:
            reg = REGISTERS[aoi]()
            if reg is None:
                reg = [e for e in old.get(aoi, []) if e.get("kind") == "register"]
                print(f"  {aoi}: register input not on disk, keeping {len(reg)} existing entry")
            else:
                reg = [reg]
            entries = entries + reg if aoi in ("poland", "texas", "california", "switzerland", "florida", "oregon",
                                       "washington") \
                else reg + entries
        if aoi in IRENA:
            entries.append(irena(*IRENA[aoi], national_pending=aoi in IRENA_NATIONAL_PENDING))
        if entries:
            out[aoi] = entries
        for e in entries:
            n = len(e.get("regions") or {})
            print(f"  {aoi:13s} {e['name']:22s} {e['as_of']:10s} {e['mw']:12,.0f} MW  {n} regions")

    doc = {
        "note": "Figures each evidence atlas draws beside its own in 'Against other figures'. "
                "None is ground truth for the atlas: `scope` says what each counts.",
        "retrieved": datetime.date.today().isoformat(),
        "aois": out,
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("# Written by scripts/official_capacity.py; do not edit by hand.\n"
                     + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
