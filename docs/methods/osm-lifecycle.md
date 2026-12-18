# Planned and under-construction parks

!!! info "Status: shipped 2026-12-17, published pages refigured country by country"
    Solar parks OpenStreetMap tags as planned or disused are not counted, a park tagged as
    under construction counts only where Sentinel-2 shows panels, and the atlas map draws both
    kinds with outlines of their own. Every atlas built from now on applies it. The published
    pages are refigured as each country's tags are pulled; the table at the end lists those
    done, and a page not in it still counts such parks as built.

OpenStreetMap maps solar parks before they are built and after they stop generating. The
tagging scheme for this is the
[lifecycle prefix](https://wiki.openstreetmap.org/wiki/Lifecycle_prefix): a park being built
is `construction:power=plant` (or the older `power=construction` with `construction=plant`),
one that is only proposed is `proposed:power=plant` (or `power=proposed`), and one taken out
of service is `disused:power=plant` or `abandoned:power=plant`. Mappers often keep the
unprefixed `plant:source=solar` on such a park.

The atlases read their hand-mapped installations from a label pull that takes every feature
tagged `generator:source=solar` or `plant:source=solar`, and until 17 December 2026 that pull
read no lifecycle tag at all. A park mapped as `construction:power=plant` with
`plant:source=solar` was counted in Verified exactly like a finished one. A survey of the
published countries that day found such parks holding about 4.1 GWp at the ground-mount land
constant (0.05 kWp per m&sup2; of site), most of it in the United Kingdom (about 2.0 GWp, 13%
of its Verified figure), Portugal, Ireland, Austria and Finland (each about a tenth of theirs).
In Kosovo two parks tagged as built but named as planned ("Solar4Kosovo 1 PV - planned",
"Parku Solar 100MW - Planned") held 196 of the 210 MWp the first build counted.

## The rule

The project owner set it on 17 December 2026, for every atlas:

| What OpenStreetMap says | Counted | On the map |
| --- | --- | --- |
| **Planned**: `power=proposed` or `power=planned`, a `proposed:` or `planned:` key | no | dotted outline, hollow marker |
| **Under construction**: `power=construction`, a `construction:` key, or `construction=*` | the share of its outline with panels on Sentinel-2 | dashed outline, light fill, filled marker |
| **Disused or abandoned**: `power=disused` and the like, `disused:`, `abandoned:` or `was:` keys | no | not drawn |
| **Tagged as built, but named or dated as not built** | yes, until a person decides | not drawn until then |

The [Europe atlas](../atlas-europe.md) draws neither planned parks nor parks under
construction (owner, 17 December 2026). Each country's own atlas still draws both, and
Europe's total, the sum of its countries, still counts them as above.

**Under construction is counted in part, not dropped.** A park under construction often has
part of its rows standing, and an OpenStreetMap tag can lag the ground by months either way.
The share counted is the ground screen's `det_frac`: the fraction of the outline the country's
own segmentation model lights up on its Sentinel-2 composite, at the threshold its atlas was
built with (`scripts/screen_osm_ground_perimeters.py`, the screen that already decides how
much of a mapped outline above 5 km&sup2; counts). It is floored at the finished installations
mapped inside the outline, which count in full, and it never exceeds the outline. A park whose
outline shows no panels counts nothing.

**Planned is dropped outright.** Nothing generates there yet. If the tag is out of date and
the park has been built, the screen shows it: the map's hover card for a planned park says
"tag may be out of date" when more than a fifth of its outline shows panels, so a mapper can
retag it. The model's own outlines of such a park are mapping leads like any other: a planned
park holds back no lead, so a built one comes back as a lead.

**A name is not a tag.** Names are free text in any language, and "Solar Park Phase 2
(planned extension)" may be a finished first phase. A park tagged as built whose name says
planned, proposed or under construction (in the languages of the published countries), or
whose `start_date` lies in the future, is listed for a person in
`results/<aoi>_osm_lifecycle/review.csv` and counts as built until someone decides. Decisions
go into `configs/osm_lifecycle_overrides.yaml` with who decided and when; Kosovo's two parks
are the first entries. Better still is to correct the tag in OpenStreetMap, which every map
using it then reads.

## What reads it

`earthpv.osm_lifecycle` holds the rule; `scripts/osm_lifecycle.py` runs it in a country's
chain before `export`:

1. **pull**: every `plant:source=solar` feature's tags in the country (outlines come from the
   label pull, so only the tags travel), plus solar generators whose `power` or a lifecycle
   key says not built, and features that carry the lifecycle on the source tag itself
   (`construction:plant:source=solar`, which the label pull never sees: those are drawn but
   were never counted). Written to `data/labels/<aoi>_osm_lifecycle.parquet`.
2. **screen**: `det_frac` for every planned and under-construction outline at the run's own
   rasters and threshold.
3. **review**: the name and date flags, for a person.
4. **publish**, after the atlas: the map layer, `docs/assets/labels/osm_lifecycle/<aoi>.geojson`,
   which the page fetches at run time like its calibration areas, so a page moved onto a new
   template gets it without a rebuild.

Then:

- `prepare_national_osm_solar.py` (the atlas's `--osm-solar` file) drops planned and disused
  features before its dissolve and credits a park under construction at its `det_frac`, by the
  same `screen_credit` the atlas already reapplies after its own dissolve. The file gains a
  `lifecycle` column.
- `export` leaves planned and disused parks out of the mapped reference, so they hold back no
  lead and count as no recall target.
- `chips` burns not-built outlines as ignore (`-1`) rather than as panels: the model is never
  taught that a cleared field or a fenced meadow is a solar park.
- The atlas page writes `osm_lifecycle` into its totals and one sentence into "How the estimate
  is built".

Without a lifecycle pull, `osm_solar` builds the file as before and the page says nothing on
the matter. With a pull that finds parks under construction but no screen of them, it stops
rather than count them in full.

## How to map them

Map a park being built as `construction:power=plant` with `plant:source=solar`,
`plant:method=photovoltaic` and `plant:output:electricity=yes`, and change the first tag to
`power=plant` once it is finished. A park that exists only in planning documents shows nothing
on the imagery: leave it out, or map it as `proposed:power=plant` from a source you may use.
The [lead mapping guide](../contribute/leads.md#6-work-through-the-leads) says the same.

## What changed on each page

Each page was rebuilt twice from one tree, once with its OpenStreetMap file as published and once under the rule; the published page took the second's figures only where the first reproduced it (`scripts/patch_atlas_figures.py`), so nothing else on it moved. Counts are of the outlines the map draws; the before and after figures are the pages' own.

| Country | Planned, not counted (MWp had they been built) | Under construction (MWp counted of the outline's) | Disused | Verified, MWp | Best, MWp |
| --- | --- | --- | --- | --- | --- |
| Australia | 2 (113 MWp) | 9 (603 of 1,570 MWp) | 6 | 17,965.3 &rarr; 17,848.4 | 43,561.1 &rarr; 43,444.2 |
| Austria | none | 4 (94 of 157 MWp) | none | 750.7 &rarr; 687.8 | 938.2 &rarr; 878.5 |
| Bulgaria | none | 12 (18 of 23 MWp) | none | 2,661.2 &rarr; 2,655.9 | 2,928.3 &rarr; 2,923.1 |
| California | 1 (under 1 MWp) | none | 15 | 27,118.1 &rarr; 27,019.9 | 32,426.9 &rarr; 32,328.7 |
| Croatia | 1 (6 MWp) | 1 (8 of 10 MWp) | none | 291.3 &rarr; 289.2 | 369.0 &rarr; 366.8 |
| Finland | 8 (44 MWp) | none | none | 408.0 &rarr; 364.5 | 482.6 &rarr; 439.1 |
| Hungary | 1 (18 MWp) | 1 (0 of 12 MWp) | none | 4,409.9 &rarr; 4,392.3 | 4,673.9 &rarr; 4,672.2 |
| India | none | 4 (309 of 730 MWp) | none | 70,266.0 &rarr; 70,240.7 | 102,779.7 &rarr; 102,754.4 |
| Ireland | 20 (668 MWp) | 6 (34 of 135 MWp) | none | 1,312.2 &rarr; 1,162.5 | 1,403.0 &rarr; 1,258.0 |
| Kosovo | 2 (196 MWp) | none | none | 13.9 &rarr; 13.9 | 22.2 &rarr; 22.2 |
| Netherlands | 1 (4 MWp) | 10 (141 of 143 MWp) | none | 3,708.6 &rarr; 3,675.4 | 5,161.4 &rarr; 5,131.8 |
| Poland | 1 (73 MWp) | 6 (8 of 11 MWp) | none | 6,604.1 &rarr; 6,531.3 | 9,110.2 &rarr; 9,085.4 |
| Portugal | 32 (2,359 MWp) | 21 (116 of 1,283 MWp) | none | 5,830.5 &rarr; 5,209.3 | 6,193.6 &rarr; 5,580.5 |
| Romania | 1 (under 1 MWp) | 3 (156 of 158 MWp) | none | 3,002.8 &rarr; 2,999.8 | 3,318.0 &rarr; 3,315.0 |
| Spain | 1 (2 MWp) | 9 (63 of 418 MWp) | none | 39,379.3 &rarr; 39,193.6 | 41,776.7 &rarr; 41,591.0 |
| Turkey | 15 (34 MWp) | 1 (0 of 326 MWp) | none | 10,714.9 &rarr; 10,681.4 | 17,598.4 &rarr; 17,564.9 |
| United Kingdom | 22 (1,056 MWp) | 41 (640 of 1,338 MWp) | 2 | 14,680.7 &rarr; 13,313.4 | 21,228.7 &rarr; 20,055.5 |

Kosovo's two planned parks were left out by the owner's decision before its first publication, so its figures do not change; the rule now draws them.
