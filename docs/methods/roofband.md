# Roofband: rooftop PV below 400 m² priced against a register

Roofband estimates rooftop PV on buildings below 400 m², where Sentinel-2 cannot outline an
array, in countries with a public register of PV installations per municipality. It adds up
the roof area of buildings in a size band, for example 200 to 400 m², in each municipality.
One constant, fitted so that this roof area matches the register's small-PV capacity across
all municipalities, then turns roof area into kilowatts.

It runs on the published atlases of Germany (MaStR), the United Kingdom (DESNZ) and
Switzerland (the BFE plant register). Their pages call it "Roofband priced against
&lt;register&gt;".

## What it does not do

Roofband observes nothing on any roof:

- **No satellite measurement of PV.** Roofband reads no Sentinel-2 reflectance and no other
  imagery. A roof gets capacity because of its area and its municipality's register total,
  not because panels were seen on it.
- **No survey or sample.** The register counts every registered installation. Nothing is
  mapped by hand in sample areas, and nothing is extrapolated from one.
- **No share of PV roofs per size.** The method does not estimate what fraction of roofs of
  a given size carry PV. The band is a proxy for the building stock that carries small PV,
  and the constant absorbs everything else.

Satellite data enters in two places only. The building footprints come from VIDA, a merge of
footprints that Google and Microsoft traced from imagery, filled from OpenStreetMap where VIDA
has holes. And segmentation outlines and OpenStreetMap's PV mapping decide which roofs Best
already counts, so those roofs are left out (step 5 below).

The method that does read each roof from the satellite is [roofclf](roofclf.md). It sets its
level from calibration areas mapped by hand. Estimating the share of PV roofs per roof size
from randomly drawn areas is a third method, the sample (M6 in the
[below-400 m² release plan](https://github.com/open-energy-transition/earthpv/blob/main/docs/issues/europepv-below-400-release-plan.md)). It has not been
run yet.

## Inputs

| Input | What it gives | File |
|---|---|---|
| Building footprints | every roof's area and position | `data/vida/<ISO3>.parquet` (VIDA with its OpenStreetMap fill) |
| Municipal boundaries | which municipality each roof is in | the register's entry in `configs/external/pv_registers.yaml` |
| The register | small rooftop PV in kW per municipality | the same entry; tables made by `scripts/pv_register_prep.py` |
| Segmentation candidates and the national OpenStreetMap solar pull | what Best already counts | the atlas's own inputs |

## How it works

1. **Roofs in the band.** Every footprint whose area lies in the band is taken from the
   footprint file in one pass, as its centre point and area, clipped to the country's
   border. Germany and Switzerland use 200-400 m². The United Kingdom uses 25-400 m², because
   British houses are small.
2. **Roof area per municipality.** Each roof joins the municipality its centre lies in. A
   is the band's roof area in municipality m, and R is the register's small-PV kW there.
3. **One constant.** k = sum of R over municipalities / sum of A over municipalities, in kW
   per m² of band roof. A bootstrap over municipalities gives its 90% interval. Where one
   constant is badly off in part of a country, each region gets its own: the United Kingdom
   has one per nation, because a single constant priced Northern Ireland at twice its
   register.
4. **The test.** Each municipality is predicted from a constant fitted on all the others
   (leave one out), and the page reports how far off that is. The median error per
   municipality is the headline figure. The capacity-weighted error and the rank correlation
   are kept beside it.
5. **The map.** Each roof in the band gets k times its own area, summed per 0.1° cell. Roofs
   under a segmentation outline, a mapped solar plant or a large mapped rooftop array are
   dropped, because Best already counts them. Rooftop PV below 400 m² that is mapped in
   OpenStreetMap is combined with the estimate, not added. The register already counted
   those arrays, so a cell's small rooftop figure is the larger of the roofband estimate and
   the mapped capacity.

A register that gives only a national total sets k the same way, from the national roof area.
There is then no municipal test, and the page says the geography is not measured.

## What the constant means

k is not a panel density. It combines three things at once:

- how many roofs carry PV;
- how much capacity a PV roof holds;
- how much small PV sits on roofs outside the band.

So it differs widely between countries:

| Country | Band | k (kW per m² of band roof) | Register |
|---|---|---:|---|
| Switzerland | 200-400 m² | 0.0353 | units up to 100 kW on buildings |
| Germany | 200-400 m² | 0.0349 | rooftop units up to 100 kW |
| Hungary (register test, on no atlas) | 200-400 m² | 0.0143 | household-sized plants up to 50 kVA |
| United Kingdom | 25-400 m² | 0.0017 (Northern Ireland) to 0.0040 (Wales) | domestic PV, any size |

No constant carries over from one country to another. A country's level needs its own
register or another figure.

## Choosing the band

`sub400_band.py bands` fits six candidate bands against a municipal register: 200-400,
100-400, 50-400, 25-400, 100-200 and 50-100 m². The default, 200-400 m², is kept unless
another band lowers both the median and the capacity-weighted error by at least 10%
(`band_roof.choose_band`). That way a band is never chosen on a difference within the fit's
own noise. Every roof below 400 m² wins where houses are small, as in the United Kingdom.

## How well it works

Leave-one-out error per municipality on the published atlases:

| Country | Units | Median error | Capacity-weighted error |
|---|---:|---:|---:|
| United Kingdom | 650 constituencies | 19.8% | 22.4% |
| Switzerland | 2,104 communes | 23.0% | 26.8% |
| Germany | Gemeinden | 35.6% (published fit); 31.4% refitted on VIDA footprints, 10,629 Gemeinden | 30.1% (refit) |

Germany's published half was fitted on the building list of its national roofclf scoring.
The footprint-only refit (`results/sub400_band/germany_fit.json`) prices the same register a
little better.

Roofband assumes small PV is spread in proportion to band roof area. It fails where uptake
depends on the kind of place. Against Hungary's register of household plants per settlement,
its median error is 88%. Settlements in the smallest fifth by size hold 0.59 of what roofband
gives them, and those in the largest fifth hold 1.17 times as much. Using Pakistan's roofclf
scores to weight Hungary's roofs places the same total far better (51%). The [release plan](https://github.com/open-energy-transition/earthpv/blob/main/docs/issues/europepv-below-400-release-plan.md)
records that comparison and the gates a register fit must pass before a page carries it.

Two limits hold everywhere:

- **A correct national total does not show the geography is right.** In Germany the total
  lands within a few percent of the register while the median municipality is out by about
  a third.
- **The figure says where small rooftop PV is likely, at the register's level.** It cannot
  tell one street's or village's uptake from the next, and it inherits the register's
  scope: the United Kingdom's DESNZ count leaves out schools, farms and businesses.

## Code and commands

```bash
python scripts/pv_register_prep.py <aoi>            # the register as per-municipality tables
python scripts/sub400_band.py bands --aoi <aoi>     # score the candidate bands
python scripts/sub400_band.py fit   --aoi <aoi>     # the constant, its interval, the test
python scripts/sub400_band.py build --aoi <aoi> --osm-solar <national OSM solar pull>
earthpv atlas --aoi <aoi> --osm-solar <national OSM solar pull> \
  --sub400-central-cells data/predictions/<aoi>/sub400_band/sub400_central_incremental_buildings.parquet
```

The method lives in `src/earthpv/band_roof.py`. A country's atlas config names it with
`small_rooftop: {method: roof_area, roof_m2, kwp_per_m2, register}`; the key keeps its
original name.
