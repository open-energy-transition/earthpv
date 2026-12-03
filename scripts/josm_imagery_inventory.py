#!/usr/bin/env python
"""Which aerial imagery in JOSM's list may EarthPV process outside OSM? (2026-12-03)

Reads JOSM's imagery index (the machine-readable form of https://josm.openstreetmap.de/wiki/Maps)
and writes one row per orthophoto layer (categories photo and historicphoto) for Europe and
Pakistan, with what its licence allows:

- ``process``: an open licence (CC0, CC BY, Datenlizenz Deutschland, Licence Ouverte, ...)
  that allows downloading the imagery, running a model over it, training on it and publishing
  derived data with attribution. The imagery OpenPVMapper is made on (IGN BD ORTHO, Licence
  Ouverte 2.0) is of this kind.
- ``process-conditions``: open, but with share-alike or non-commercial terms.
- ``osm-tracing-only``: the only permission is to derive data into OpenStreetMap (Esri, Bing,
  Mapbox and many agencies' letters to OSM). Never downloaded, stored or run through a model;
  usable only inside an OSM editor.
- ``not-stated``: the index gives neither a licence nor a permission.

``basis`` says where the call comes from: ``agency`` (the publisher's own licence page, read on
the date in the source), ``secondary`` (a compiled list, e.g. the OSM wiki's list of the German
Länder's licences), or ``index`` (only what the JOSM and ELI entries say). An ``index`` row
marked ``osm-tracing-only`` may well be open data too: it stays tracing-only until its licence is
read. A licence that allows processing does not by itself admit the imagery to EarthPV's
capacity or training: the 2026-11-20 rule names Sentinel-2 and OSM only (see
docs/issues/europepv-below-400-plan.md, part 4b).

    python scripts/josm_imagery_inventory.py --josm josm_maps.xml --eli imagery.geojson

Without --josm or --eli the index is downloaded (JOSM's is about 12 MB and slow).
Writes results/josm_imagery_licences.csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
JOSM_URL = "https://josm.openstreetmap.de/maps"
ELI_URL = "https://osmlab.github.io/editor-layer-index/imagery.geojson"
NS = {"j": "http://josm.openstreetmap.de/maps-1.0"}
CATEGORIES = ("photo", "historicphoto")
COUNTRIES = set(
    "AD AL AT BA BE BG BY CH CY CZ DE DK EE ES FI FO FR GB GG GI GR HR HU IE IM IS IT JE LI LT "
    "LU LV MC MD ME MK MT NL NO PL PT RO RS SE SI SK SM TR UA VA XK PK".split()
)

PROCESS, CONDITIONS = "process", "process-conditions"
OSM_ONLY, NOT_STATED = "osm-tracing-only", "not-stated"

MAFEU = ("https://wiki.openstreetmap.org/wiki/User:Mafeu/OpenGeoData_Services_der_"
         "Bundesl%C3%A4nder_in_Deutschland_und_Stand_der_Verwendbarkeit_f%C3%BCr_OSM")

# Calls checked on 2026-12-03, matched on the JOSM id; the first match wins.
# (id regex, use, licence, basis, source)
VERIFIED: list[tuple[str, str, str, str, str]] = [
    # Worldwide layers
    (r"^EsriWorldImagery(Clarity)?$", OSM_ONLY, "Esri: tracing into OSM only", "agency",
     "https://wiki.openstreetmap.org/wiki/Esri"),
    (r"^Bing$", OSM_ONLY, "Microsoft: tracing into OSM only", "agency",
     "https://wiki.openstreetmap.org/wiki/Bing_Maps"),
    (r"^Mapbox$", OSM_ONLY, "Mapbox: tracing into OSM only", "agency",
     "https://wiki.openstreetmap.org/wiki/Vertical_Aerial_Photographs"),
    (r"^osmim-imagicode-", OSM_ONLY, "imagico.de: images for OSM mapping", "agency",
     "https://imagico.de/map/osmim_tiles.php"),
    (r"^OpenAerialMapMosaic$", PROCESS, "CC BY 4.0 per image (OpenAerialMap)", "secondary",
     "http://openaerialmap.org/legal/"),
    (r"^EOXAT20(1[89]|2\d)CLOUDLESS$", CONDITIONS, "CC BY-NC-SA 4.0 (Sentinel-2, 10 m)",
     "secondary", "https://s2maps.eu"),
    (r"^landsat$", PROCESS, "public domain (USGS)", "secondary",
     "https://www.usgs.gov/centers/eros/data-citation"),
    # France: the imagery of OpenPVMapper and DeepPVMapper
    (r"^fr\.(ign\.bdortho|orthohr)", PROCESS, "Licence Ouverte 2.0 (Etalab)", "agency",
     "https://geoservices.ign.fr/bdortho"),
    # Germany: every Land's DOP is open (the OSM wiki's list of the Länder, edited 2026-08-28)
    (r"^(DE-NRW-|Berlin-|Hessen-DOP20)", PROCESS, "dl-de/zero-2.0", "secondary", MAFEU),
    (r"^(Niedersachsen-DOP20|Mecklenburg-Vorpommern_DOP)$", PROCESS, "CC BY 4.0", "secondary",
     MAFEU),
    (r"^(Brandenburg-DOP20c|GEOSN-|LSA-DOP20|Rheinland-Pfalz-DOP20|Thuringia-DOP20|"
     r"Saarland-DOP20|Baden_Württemberg-DOP20|hamburg-20cm)", PROCESS, "dl-de/by-2.0",
     "secondary", MAFEU),
    # Benelux, Alps, central Europe, Iberia
    (r"^Actueel_ortho", PROCESS, "CC BY 4.0", "agency",
     "https://data.overheid.nl/dataset/77581-luchtfoto-beeldmateriaal-2026-5cm---8cm-rgb-open-data"),
    (r"^lu\.geoportail\.opendata\.", PROCESS, "CC0", "agency", "https://data.public.lu/en/usage/"),
    (r"^swisstopo_swissimage$", PROCESS, "swisstopo open government data (source to be named)",
     "agency", "https://www.swisstopo.admin.ch/en/orthoimage-swissimage-10"),
    (r"^CUZK", PROCESS, "CC BY 4.0", "agency",
     "https://geoportal.gov.cz/php/micka/record/basic/CZ-CUZK-ORTOFOTO-R?dlang=eng"),
    (r"^Geoportal2-(Time-)?PL-", PROCESS, "free for any use (Polish geodetic law, 2020)",
     "agency", "https://www.geoportal.gov.pl/en/dane/ortofotomapa"),
    (r"^gku-nlc", PROCESS, "CC BY 4.0", "agency",
     "https://www.skgeodesy.sk/geoportal-en/zbgis/orthophotomosaic"),
    (r"^GURS-DOF025$", PROCESS, "CC BY 4.0", "agency",
     "https://www.e-prostor.gov.si/en/access-to-geodetic-data/"),
    (r"^PNOA-Spain$", PROCESS, "CC BY 4.0", "agency", "https://pnoa.ign.es/pnoa-imagen"),
    # France beyond BD ORTHO
    (r"^ortho_express_20\d\d$", PROCESS, "Licence Ouverte 2.0 (Etalab)", "agency",
     "https://data.geopf.fr/csw?service=CSW&version=2.0.2&request=GetRecordById&id=IGNF_ORTHO-EXPRESS"
     "&outputSchema=http://www.isotc211.org/2005/gmd&elementSetName=full"),
    (r"^pleiades_20\d\d$", OSM_ONLY, "unclear: IGN's record says Licence Ouverte, the Pléiades "
     "licence beneath is institutional and non-commercial; ask IGN before any processing",
     "agency", "https://data.geopf.fr/csw?REQUEST=GetRecordById&SERVICE=CSW&VERSION=2.0.2"
     "&elementSetName=full&ID=IGNF_ORTHO-SAT_PLEIADES"),
    (r"^mayotte_pleiades_", OSM_ONLY, "CNES / Airbus, no licence found", "index", ""),
    # Belgium: the newest edition read; the older editions are the same publisher's series
    (r"^SPWLAST$", PROCESS, "CC BY 4.0", "agency",
     "https://metawal.wallonie.be/geonetwork/srv/api/records/dfc9f3a2-adff-4b7f-ab77-8a890c4cabbb"),
    (r"^OrthoVlaanderen$", PROCESS, "Flemish model licence for free reuse (attribution)", "agency",
     "https://metadata.vlaanderen.be/srv/api/records/f5304d6d-0dd4-43fd-a726-427af31e8d61"),
    (r"^URBISOrtho$", PROCESS, "CC0", "agency",
     "https://geobru-geonetwork.irisnet.be/geonetwork/srv/api/records/"
     "791c9293-e20e-4189-8bdc-e73f8b2fa54c"),
    (r"^SPW20\d\d$", PROCESS, "CC BY 4.0 (as the newest edition)", "secondary", ""),
    (r"^OrthoVlaanderen\d", PROCESS, "Flemish free-reuse licence (as the newest edition)",
     "secondary", ""),
    (r"^URBIS20\d\d", PROCESS, "CC0 (as the newest edition)", "secondary", ""),
    # Portugal, Croatia, Austria
    (r"^ORTOS_DGT_(2018|2021_RGB|2021_IRG)$", PROCESS, "CC BY 4.0", "agency",
     "https://dados.gov.pt/datasets/ortofotos-25-cm-portugal-continental-2018"),
    (r"^ORTOS_DGT_2023$", OSM_ONLY, "Airbus DS licence (Pléiades Neo): downloads for Portuguese "
     "public bodies only, the public WMS for viewing", "agency",
     "https://www.dgterritorio.gov.pt/sites/default/files/ficheiros-dgt/"
     "Termo_de_utilizacao-OrtoSat2023.pdf"),
    (r"^dgu-dof-", PROCESS, "Croatian open licence (attribution, date, changes marked)", "agency",
     "https://registri.nipp.hr/api/izvori/1884/pdf/"),
    (r"^basemap\.at-orthofoto$", PROCESS, "CC BY 4.0", "agency", "https://basemap.at/en"),
    # Nordic and Baltic countries
    (r"^mml-orto$", PROCESS, "CC BY 4.0 (the open product is 0.5 m)", "agency",
     "https://www.maanmittauslaitos.fi/en/opendata-licence-cc40"),
    (r"^(sdfi_orto|Geodatastyrelsen_Denmark)$", PROCESS, "CC BY 4.0 (the spring orthophoto; "
     "the summer one is not free)", "agency", "https://dataforsyningen.dk/terms"),
    (r"^Maaamet-Estonia_Ortho$", PROCESS, "Maa- ja Ruumiamet open data licence (2025): "
     "attribution with date; a 2026 bill would cap the public resolution", "agency",
     "https://geoportaal.maaruum.ee/opendata-licence"),
    (r"^LV_ORTHOPHOTO_[1-6]$", PROCESS, "CC BY 4.0 (cycles 1 to 6)", "agency",
     "https://www.lgia.gov.lv/en/atvertie-dati"),
    (r"^LV_ORTHOPHOTO(_[78])?$", OSM_ONLY, "cycles 7 and 8 are a paid service, free to state "
     "bodies only", "agency", "https://www.lgia.gov.lv/en/atvertie-dati"),
    (r"^stockholm-orto$", OSM_ONLY, "unclear: the index says CC0, the city's product "
     "specification keeps its copyright", "secondary", ""),
    (r"^gothenburg-ortho", PROCESS, "CC0", "agency", "https://catalog.goteborg.se/catalog/6/datasets/892"),
    (r"^geovekst-nib", OSM_ONLY, "Norge digitalt licence: a licensed product; OSM may trace from "
     "the viewing service", "agency", "https://www.kartverket.no/en/api-and-data/terms-of-use"),
    (r"^ORT10LT$", OSM_ONLY, "allowed in 2013 only as a background in OSM editors; no open "
     "licence found", "secondary", ""),
    # Tracing into OSM only, read
    (r"^bg-maf-orthophoto-latest$", OSM_ONLY, "public access limited (INSPIRE 13(1)(d)); copies "
     "are sold with a non-distribution declaration", "agency",
     "https://inspireportal.egov.bg/geonetwork/srv/api/records/b13b693f-3702-49f4-897c-9021b84e83e3"),
    (r"^PCN-", OSM_ONLY, "permission for OSM only; local copies forbidden", "secondary",
     "https://wiki.openstreetmap.org/wiki/Italy/PCN"),
    (r"^FOMI_", OSM_ONLY, "consent for OSM; archive free of charge by law, no licence for "
     "derived data", "secondary", "https://wiki.openstreetmap.org/wiki/Hungary/Ortofot%C3%B3k"),
]

# What the index's own licence, permission and attribution fields say, when nothing above
# matched. (regex over those fields, use, licence)
AUTO: list[tuple[str, str, str]] = [
    (r"publicdomain/zero|\bCC0\b|Licence_CC0", PROCESS, "CC0 (as indexed)"),
    (r"by-nc|BY-NC", CONDITIONS, "CC BY-NC (as indexed)"),
    (r"by-sa|BY-SA|ShareAlike", CONDITIONS, "CC BY-SA (as indexed)"),
    (r"\bODbL\b", CONDITIONS, "ODbL (as indexed)"),
    (r"creativecommons\.org/licenses/by/|CC[- ]BY\b", PROCESS, "CC BY (as indexed)"),
    (r"dl-de/zero|dl-zero", PROCESS, "dl-de/zero-2.0 (as indexed)"),
    (r"dl-de/by|Datenlizenz", PROCESS, "dl-de/by-2.0 (as indexed)"),
    (r"etalab|[Ll]icence-[Oo]uverte", PROCESS, "Licence Ouverte (as indexed)"),
    (r"open-government-licence", PROCESS, "OGL (as indexed)"),
]


def fetch(url: str, dest: Path) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": "earthpv-imagery-inventory/0.1"})
    with urllib.request.urlopen(req, timeout=600) as r:
        dest.write_bytes(r.read())
    return dest


def text(e: ET.Element, tag: str) -> str:
    c = e.find(f"j:{tag}", NS)
    return (c.text or "").strip() if c is not None else ""


def classify(i: str, fields: str) -> tuple[str, str, str, str]:
    for pat, use, lic, basis, src in VERIFIED:
        if re.search(pat, i):
            return use, lic, basis, src
    for pat, use, lic in AUTO:
        if re.search(pat, fields):
            return use, lic, "index", ""
    return NOT_STATED, "", "index", ""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--josm", type=Path, help="saved copy of https://josm.openstreetmap.de/maps")
    ap.add_argument("--eli", type=Path, help="saved copy of the editor-layer index GeoJSON")
    ap.add_argument("--out", type=Path, default=REPO / "results/josm_imagery_licences.csv")
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="josm_imagery_"))
    josm = a.josm or fetch(JOSM_URL, tmp / "josm_maps.xml")
    eli_path = a.eli or fetch(ELI_URL, tmp / "imagery.geojson")
    eli = {f["properties"]["id"]: f["properties"]
           for f in json.loads(eli_path.read_text())["features"]}

    rows = []
    for e in ET.parse(josm).getroot().findall("j:entry", NS):
        cat = text(e, "category")
        ccs = sorted({c.text for c in e.findall("j:country-code", NS) if c.text})
        if cat not in CATEGORIES or (ccs and not set(ccs) & COUNTRIES):
            continue
        i, p = text(e, "id"), eli.get(text(e, "id"), {})
        perm = text(e, "permission-ref")
        osm_perm = p.get("permission_osm") or ("permission-ref" if perm else "")
        lic_url = p.get("license_url", "")
        fields = " ".join([lic_url, perm, text(e, "terms-of-use-url"), text(e, "attribution-text"),
                           text(e, "terms-of-use-text"), text(e, "eula")])
        use, lic, basis, src = classify(i, fields)
        if use == NOT_STATED and osm_perm:
            use, lic = OSM_ONLY, "OSM permission only (as indexed)"
        rows.append({
            "country": "/".join(ccs) or "world", "category": cat, "name": text(e, "name"),
            "josm_id": i, "date": text(e, "date"), "max_zoom": text(e, "max-zoom"), "use": use, "licence": lic, "basis": basis,
            "source": src, "osm_permission": osm_perm, "licence_url": lic_url,
            "terms_of_use_url": text(e, "terms-of-use-url"), "permission_ref": perm,
            "attribution": text(e, "attribution-text"),
            "service_host": re.sub(r"^\w+://([^/]+).*$", r"\1", text(e, "url")),
        })
    rows.sort(key=lambda r: (r["country"] == "world", r["country"], r["category"], r["name"]))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} layers -> {a.out}")
    tally = Counter((r["country"], r["category"] == "photo", r["use"]) for r in rows)
    for cc in sorted({r["country"] for r in rows}):
        cur = {u: tally[(cc, True, u)] for u in (PROCESS, CONDITIONS, OSM_ONLY, NOT_STATED)}
        old = sum(tally[(cc, False, u)] for u in (PROCESS, CONDITIONS, OSM_ONLY, NOT_STATED))
        print(f"  {cc:6s} current: process {cur[PROCESS]:3d}, conditions {cur[CONDITIONS]:2d}, "
              f"tracing only {cur[OSM_ONLY]:3d}, not stated {cur[NOT_STATED]:3d};  historic {old}")


if __name__ == "__main__":
    main()
