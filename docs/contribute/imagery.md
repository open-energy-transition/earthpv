# Imagery you may use

Every installation in OpenStreetMap was traced from aerial or satellite imagery, and the
imagery's licence decides what may be done with it. For mapping the answer is simple:
**any layer your editor's imagery menu offers may be traced into OpenStreetMap**. What
differs between layers is what else may be done with them, and that matters to EarthPV.

## Two kinds of imagery

| Kind | What its licence allows | Examples | What it may be used for |
|---|---|---|---|
| **Tracing into OpenStreetMap only** | a permission for OpenStreetMap contributors to derive data into OpenStreetMap, and nothing else | Esri World Imagery, Bing, Mapbox; Norway's Norge i bilder; Italy's PCN 2012; Hungary's FÖMI 2015-2016; many agencies' letters to OpenStreetMap | looking at it in iD or JOSM and tracing what you see. Never downloading or storing it, never running a program over it, never judging EarthPV's figures on it |
| **May be processed outside OpenStreetMap** | an open licence: download, automated processing, training a model, publishing derived data with attribution | the French IGN's BD ORTHO (Licence Ouverte 2.0), which the [OpenPVMapper](../methods/france-validation.md) rooftop dataset was detected on; the German Länder's orthophotos; the Netherlands, Czechia, Slovakia, Slovenia, Spain and Austria (CC BY 4.0); Luxembourg and Brussels (CC0); Poland (free by law) | everything the first kind allows, and also a detector, training labels and published polygons |

Between the two sit open licences with conditions: share-alike (CC BY-SA, ODbL) or
non-commercial (CC BY-NC). Then there are layers that state neither a licence nor a
permission; leave those alone unless the OpenStreetMap wiki records a permission for them.

**EarthPV's own rule.** Since 2026-11-20 a verdict EarthPV uses rests on free Sentinel-2
imagery or is an installation mapped in OpenStreetMap. So today both kinds reach EarthPV the
same way, through what you map. Imagery of the second kind could later also carry a
detector that sees panels on roofs, which Sentinel-2's 10 m pixels cannot. Whether EarthPV
admits it is still an open decision.

## Pick the best layer for your area

Esri, Bing and Mapbox cover the world, but a national or regional orthophoto is often
sharper, newer, and flown on a known date. In JOSM, the **Imagery** menu lists the layers
for the area on screen, grouped by country; in iD, open the background panel (`B`). Load a
local layer beside Esri, check its date, trace from the newest picture, and put the layer's
name in the `source` tag. See [Map with JOSM, step 3](josm.md#3-check-the-imagery-and-add-more-layers).

What JOSM's list holds per country, sorted by kind on 2026-12-03. The counts are the
country's current orthophoto layers in JOSM's list: may be processed (including those with
conditions), tracing only, licence not stated.

| Country | May be processed outside OpenStreetMap | Tracing only, or unclear | Layers |
|---|---|---|---|
| Germany | every Land's orthophotos, 20 cm (dl-de/zero, dl-de/by-2.0 or CC BY 4.0) | city layers (Mainz, Worms, Freiburg, Erlangen, Stuttgart). Bavaria, Schleswig-Holstein and Bremen are open but not in JOSM's list: not for tracing | 25 / 12 / 1 |
| France | BD ORTHO and ORTHO HR, 20 cm; ORTHO Express 2025 and 2026; metropolitan layers of 4 to 10 cm (Licence Ouverte) | IGN's Pléiades satellite mosaic (unclear; ask IGN before processing it), Mayotte | 19 / 9 / 6 |
| Spain | PNOA, 25 cm (CC BY 4.0); Catalonia, the Basque Country, Navarre, Aragon, Valencia, Madrid; the Balearic Islands (CC BY-SA) | Castile and León, the Canary Islands | 8 / 2 / 0 |
| Italy | South Tyrol (CC0), Bologna (ODbL); Tuscany, Emilia-Romagna and Aosta Valley (CC BY 4.0, not in JOSM's list) | PCN 2012, national: OpenStreetMap only, local copies forbidden | 4 / 2 / 1 |
| Netherlands | Beeldmateriaal, 7.5 to 8 cm, yearly (CC BY 4.0) | none | 2 / 0 / 0 |
| Poland | Geoportal's orthophoto, true orthophoto and time series (free by law) | city layers, mostly unstated | 6 / 4 / 12 |
| Belgium | Flanders, 15 cm (free reuse); Wallonia, 25 cm (CC BY 4.0); Brussels, 5 cm (CC0) | Flanders' preliminary imagery | 3 / 0 / 1 |
| Austria | basemap.at Orthofoto (CC BY 4.0); BEV's orthophotos, 20 cm, with a bulk download (CC BY 4.0, not in JOSM's list) | Tyrol, Vienna, Vorarlberg, Styria (permission letters; licence not read) | 1 / 7 / 1 |
| Switzerland | SWISSIMAGE, 10 cm (swisstopo open data) | cantons and cities: 17 with permission letters, 17 unstated | 1 / 17 / 17 |
| Czechia | ČÚZK, 12.5 cm (CC BY 4.0) | Prague, Plzeň, Hradec Králové (unstated) | 4 / 0 / 6 |
| Portugal | DGT 2018 and 2021 north (CC BY 4.0) | OrtoSat 2023: Airbus imagery, for viewing | 3 / 1 / 0 |
| Denmark | the spring orthophoto, yearly (CC BY 4.0) | none | 2 / 0 / 0 |
| Slovakia | orthophoto mosaic, 15 to 20 cm (CC BY 4.0) | none | 3 / 0 / 0 |
| Slovenia | DOF025, 25 cm (CC BY 4.0) | Ljubljana (unstated) | 1 / 0 / 1 |
| Croatia | DGU's orthophoto 2023-2024 (Croatian open licence) | Zagreb 2018 | 2 / 1 / 0 |
| Luxembourg | 10 cm, winter 2025 (CC0) | two land-consolidation layers of 2015 | 2 / 2 / 0 |
| Sweden | Gothenburg (CC0); Lantmäteriet's historic orthophotos (CC0); Lantmäteriet's current orthophotos, 16 cm (CC BY 4.0 after applying for access; not in JOSM's list, not agreed for OpenStreetMap) | Stockholm (unclear), Kalmar, Linköping, Sollentuna | 2 / 7 / 0 |
| Finland | NLS, 0.5 m (CC BY 4.0) | Helsinki and Turku regions | 1 / 6 / 0 |
| Estonia | Maa- ja Ruumiamet (open licence of 2025) | cadastre and forestry overlays | 1 / 2 / 0 |
| Latvia | cycles 1 to 6, to 2018 (CC BY 4.0) | cycles 7 and 8, 2019 to 2024 | 0 / 1 / 0 |
| Lithuania | none | ORT10LT | 0 / 1 / 0 |
| Norway | none | Norge i bilder | 0 / 5 / 0 |
| Hungary | none | FÖMI 2015-2016, city layers | 0 / 12 / 1 |
| Bulgaria | none | the agriculture ministry's orthophoto | 0 / 4 / 0 |
| United Kingdom | none | Hampshire 2013, Surrey 2007-2009 | 0 / 2 / 1 |
| Greece, Romania, Pakistan | none: no local layer | only the worldwide layers | 0 / 0 / 0 |
| Worldwide | OpenAerialMap (CC BY 4.0 per image, sparse) | Esri World Imagery and its Clarity beta, Bing, Mapbox | 10 / 4 / 0 |

The worldwide count also holds Landsat and EOX's Sentinel-2 mosaics, which are open but far
too coarse to trace rooftop panels from.

## Things to avoid

- **Never download or store Esri, Bing or Mapbox tiles, or feed them to a program.** Their
  terms allow tracing in an editor, nothing more.
- **Do not trace from an open layer that is not in your editor's list** unless its publisher
  has agreed to OpenStreetMap's licence. An open licence alone, such as CC BY 4.0, is not
  that agreement. That is why Bavaria's, Schleswig-Holstein's and Bremen's open orthophotos
  are missing from JOSM's list.
- **Do not judge EarthPV's figures on high-resolution imagery.** Map what you see. EarthPV's
  review pages run on Sentinel-2 ([Check large installations](review.md)).

## Know an open orthophoto that is missing?

Orthophotos are an EU high-value dataset: since 9 June 2024, member states must publish
them under CC BY 4.0 or a freer licence, with a bulk download (Norway and the rest of the
EEA since 1 August 2026). Several agencies have not done so yet (Hungary, Greece, Romania,
Bulgaria, Italy's national AGEA set, Latvia since 2019, Lithuania). If you find one that
has, or a regional set we have missed, [share it](local-data.md) with a link and its
licence.

For a country with no open imagery, such as Pakistan, imagery that may be processed has to
be bought: see [Calibration data from bought imagery](../bought-imagery-calibration.md).

## The full list

All 582 orthophoto layers in JOSM's list for Europe and Pakistan, current and historic, are
in
[`results/josm_imagery_licences.csv`](https://github.com/open-energy-transition/earthpv/blob/main/results/josm_imagery_licences.csv),
one row per layer with its licence and the page it was read from.
`scripts/josm_imagery_inventory.py` rebuilds it from JOSM's
[imagery index](https://josm.openstreetmap.de/wiki/Maps). Its `basis` column says how sure
each row is:

- `agency`: read on the publisher's own page (93 layers);
- `secondary`: taken from a compiled list, such as the OpenStreetMap wiki's list of the
  German Länder (119);
- `index`: taken only from what the JOSM entry says (370). An `index` row marked
  tracing-only may well be open data whose licence the entry does not name.
