# Argentina: the solar parks, on the general model, a first iteration

Argentina was run in December 2026 by a volunteer, Javier Kipen, on a laptop, with an AI
assistant (Claude) running the pipeline. There are no calibration quadrats and no register was
used. No model was trained on Argentina's own OpenStreetMap labels, so the page runs on the
released general model. This is a **first iteration**: every unmapped model outline above
100,000 m&sup2; has been through a person's review, the smaller ones have not.

Interactive: [Argentina under Countries](../atlas-argentina.md).

## Headline

| | |
| --- | --- |
| Verified | **2,106.4 MWp** (90% 1,467 to 3,048) |
| Best estimate | **2,647.3 MWp** (90% 2,188 to 3,510) |
| Generation | not computed: the sunlight lookup (PVGIS) failed during the run |
| Grid | 2,490 imaged cells of 0.1&deg;, of the 27,881 that cover the country; 24 regions (the provinces and the city of Buenos Aires, borders from the Instituto Geográfico Nacional) |
| Imagery | Sentinel-2 L2A, November 2025 to March 2026; Salta and Jujuy, whose summers are cloudy, May to September 2026; median scene 6 January 2026 |
| Model | `earthpv_segmentation_v28` (the released general model) at threshold 0.3 |

!!! warning "A map of the solar parks, with large new parks in Mendoza missing"
    Argentina has **no calibration quadrats**, so nothing here measures rooftops below
    400 m&sup2;. Best is 2,641.4 MWp ground and 5.9 MWp rooftop.

    CAMMESA, the grid operator, counts **2,464 MW** of solar at the end of 2025 and
    **3,054 MW** at the end of November 2026
    ([as reported by Shale24](https://www.shale24.com/renovables/las-renovables-sumaron-1200-mw-2026-genneia-ypf-luz-aluar-pcr-aes-coral-energia-estrenaron-parques-o-ampliaciones-industria-argentina-n2397)).
    The report does not say whether that is panel (DC) or inverter (AC) capacity, and this
    page counts panels, so the two are not directly comparable. That the totals are close does
    not show that the map is complete: the regions below differ in both directions.

None of these figures is ground truth for this map.

## Against the official regions

CAMMESA's regions as [pv magazine](https://www.pv-magazine-latam.com/2026/02/19/la-capacidad-instalada-fotovoltaica-en-argentina-se-acerca-a-los-25-gw/)
gave them in February 2026 (2,483 MW in all, cut-off date not stated), beside this page's Best:

| Region | CAMMESA, MW | Best, MWp |
| --- | ---: | ---: |
| Cuyo (San Juan, Mendoza) | 1,095 | 824.6 |
| Northwest (Jujuy, Salta, Catamarca, La Rioja, Tucumán, Santiago del Estero) | 869 | 1,191.5 |
| Northeast (Chaco, Misiones, Corrientes, Formosa) | 310 | 365.6 |
| Centre (Córdoba, San Luis) | 198 | 198.8 |

**Cuyo is short because of Mendoza.** The page holds 63.1 MWp there, while four parks that
opened in Mendoza in 2025 and 2026 come to about 755 MW: El Quemado (305 MW), Anchoris
(180 MW), San Rafael (180 MW) and Malargüe I (90 MW). The first stage of El Quemado and most of
San Rafael came online only in late December 2025, inside the imagery window, and the rest in
2026. The two largest sites OpenStreetMap maps in Mendoza cover 27 and 17 hectares, too small
for any of the four. Cells were chosen by the project's usual rule (at least 1,000 buildings, or
a mapped installation), which skips open land where nobody has mapped a park yet. That may be
why some of these parks are missing; it was not checked park by park, and no extra cells were
added for them. Imaging the cells around known new parks would be a possible next step.

## The review of the very large outlines

The model drew 63 outlines above 100,000 m&sup2; with no mapped solar nearby (33.7 km&sup2;).
One person judged them all on the project's review page:

| Verdict | Outlines | Area, km&sup2; | Counted |
| --- | ---: | ---: | --- |
| Solar | 13 | 9.4 | yes |
| Not solar | 44 | 22.6 | no |
| Unsure | 6 | 1.7 | no |

At the site density the page uses for parks (0.05 kWp per m&sup2;), the 13 come to about
470 MWp, most of what Best adds to Verified.

**How the reviewer prepared.** The reviewer was new to reading satellite images, so the AI
assistant first put together practice material: 83 detections in San Juan province, with
Sentinel-2 images from different dates, sharper photos, and news where there was any. Going
through them together showed what solar parks look like from above, and what looks like them but
is not.

The reviewer then judged all 63 places on the project's own page, which shows Sentinel-2 only,
and only those answers are used here. The reviewer had seen the places before, with the
assistant's opinion. There was no second reviewer.

The review page also printed November 2025 to March 2026 for places in Salta and Jujuy, whose
images are from May to September 2026.

## What the page holds

- **Verified** is 434 OpenStreetMap features: 133 of 400 m&sup2; and up hold 2,102.7 MWp and
  301 smaller ones 3.7 MWp. Best adds 540.9 MWp; the per-cell floor (Verified plus whatever a
  person judged solar) lifts Best in 68 cells.
- Parks are priced by site area times a fixed density measured on parks elsewhere, so a park
  outlined too large or too small shifts its figure by the same share.
- **By province**, San Juan (761.5 MWp), Jujuy (442.5) and Salta (404.3) hold 61% of Best,
  then Chaco (339.5) and La Rioja (190.3). A cell counts in the province that holds its centre.
- **Solar thermal**: the scan found no solar thermal plant, so the page counts no CSP.

## Province borders

The borders come from Argentina's Instituto Geográfico Nacional, simplified to about 100 m,
not from geoBoundaries as on other pages. In the geoBoundaries file Buenos Aires and Entre Ríos
carry each other's names, La Rioja is spelled "La Roja", and the coarse Jujuy border puts the
country's largest mapped park (796 hectares) in Salta. The switch did not change the national
total. The review file `results/argentina_oversize_review/review.csv` was made before it and
still carries the old names.

As in the geoBoundaries file, the Tierra del Fuego region covers the main island's Argentine
part and the islands beside it (Isla de los Estados included), not the other territories in the
official province.

## Open

- **Mendoza's new parks**: decide whether to image extra cells around the four named above, or
  map them in OpenStreetMap first.
- **Coverage**: cells were imaged only if they hold at least 1,000 buildings or a mapped
  installation. A park on empty land that nobody has mapped is not on this page.
- **Random-cell check**: not done, so nothing measures how many installations the page misses.
- **Large installation review**: 201 unmapped outlines of 10,000 to 100,000 m&sup2;
  (6.3 km&sup2;), in JOSM. Greenhouses are a common false alarm here.
- **Plausibility check**: 9 regions fail and 13 are suspect of 24, on the ground-to-rooftop
  ratio, which has almost no rooftop capacity to divide by here.
- **Localized model**: none trained yet.
- **Calibration areas**: none drawn yet, so no rooftop estimate below 400 m&sup2;.
