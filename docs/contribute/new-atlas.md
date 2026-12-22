---
title: Build an atlas on your PC
---

# Build an atlas for your country, on your own PC

<div class="atlas-start" data-new-atlas hidden markdown="0">
  <p class="atlas-start__lead"><strong data-new-atlas-country></strong> has no atlas yet. You could be the person who draws it.</p>
  <p class="atlas-start__note">The commands below are already filled in. The box comes from a world map, so check it before you start.</p>
  <p class="atlas-start__note">Would you rather ask for it? <a href="https://github.com/open-energy-transition/earthpv/issues/new?template=new-country.yml&amp;builder=I+am+asking+the+maintainers+to+build+it">Request this country</a>, and tell us there what you know about its solar.</p>
  <p class="atlas-start__note" data-new-atlas-china hidden><strong>Ask on Discord before you start.</strong> Open building footprints barely reach China, and this pipeline only images places where it knows there are buildings, so the steps below would find very little here yet.</p>
</div>

Every atlas on the [globe](../index.md) came out of this pipeline on one desktop computer with a
GTX 1060, and this page is the shortest path through it. The satellite imagery, the building footprints, the solar labels and
the trained model are all free, and you need no account for any of them. When you finish, your
country goes from a pencil line to ink on the globe, and your atlas tells the country something
it may never have measured.

**Tell us which country you are starting** on [Discord](https://discord.gg/T5zh6N24Hv) or in a
[new country issue](https://github.com/open-energy-transition/earthpv/issues/new?template=new-country.yml&builder=I+am+building+it+myself+on+my+own+PC+%28so+nobody+else+starts+the+same+country%29),
so that two people do not spend the same week on it. Discord is also the fastest place to get
unstuck. If you would rather someone else built it, [request the country](https://github.com/open-energy-transition/earthpv/issues/new?template=new-country.yml&builder=I+am+asking+the+maintainers+to+build+it) instead.

## What it takes

| You need | How much | Good to know |
| --- | --- | --- |
| **A graphics card helps** | An NVIDIA card with 6 GB is enough; an AMD card works too | Without one, detection runs on the processor, about three times slower and still far quicker than the download. See [No NVIDIA card?](#no-nvidia-card) |
| **Free disk space** | About 15 GB per 1,000 cells, plus one building file of 3 to 10 GB | India's building file alone is 64 GB, the United States' 21 GB. An external drive is fine. |
| **A steady connection** | About 300 MB per cell | This sets how long your run takes. Everything else waits on it. |
| **Linux** | The commands use `systemd-run` | Other systems have not been tested. |
| **A little of your own judgement** | A few hours, spread out | Two steps need a person looking at imagery. No script or agent can do them for you. |

Only cells with buildings are imaged, so a country is usually far smaller than its map suggests.
The cell counts are real, and so are the detection times on a GTX 1060, except India's. Download
times and the other disk figures are worked out from about 1.1 cells a minute on a 6 MB/s home
connection and about 11 MB per cell, and detection without a graphics card from 9 seconds a cell
on a six-core desktop processor:

| Country | Cells imaged | Imagery download | Detection | Detection without a graphics card | Disk for imagery |
| --- | --- | --- | --- | --- | --- |
| Namibia | 459 | about 7 hours | 25 minutes | about 70 minutes | 6 GB |
| Egypt | 946 | about 15 hours | 46 minutes | about 2.5 hours | 12 GB |
| Poland | 3,948 | about 2.5 days | 2 hours | about 10 hours | 45 GB |
| Spain | 5,712 | about 3.5 days | 4 hours | about 14 hours | 62 GB |
| India | 29,171 | weeks | a day or more | about 3 days | over 300 GB |

The download is the long part everywhere, so a processor is enough to detect the solar of any
country you have the patience to download.

Every long step can be stopped and restarted, and it carries on where it left off.

The United States and China are too large for one PC, so on the globe each state or province is
its own atlas.

## No NVIDIA card?

Only two steps use a graphics card: detection (step 5) and retraining the model on your own
country's labels. Everything else, the imagery included, runs on the processor anyway.

**On the processor.** Detection with the released model runs on any 64-bit Linux PC. On a
six-core desktop processor it took 9 seconds a cell, against 3 on a GTX 1060, and it found the
same solar: on ten test cells not one pixel came out differently at the threshold the atlas
uses. Install the CPU-only environment, a download of a few hundred MB rather than `ml`'s
several GB, and use its name wherever a command on this page says `-e ml`:

```bash
pixi install -e ml-cpu
pixi run -e ml-cpu gpu-check     # says it will run on the CPU
pixi run -e ml-cpu earthpv infer --aoi YOUR_AOI \
    --checkpoint data/models/release/earthpv_segmentation_v28.ckpt
```

Detection uses every core and about 1.5 GB of memory. What a processor cannot do is retrain:
a localized model learns from about 25,000 image chips over a few dozen passes, which takes the
GTX 1060 most of a day and a processor weeks. A first atlas does not need it (see
[Make it better than a first pass](#make-it-better-than-a-first-pass)), and the mapping that
makes a retrain worth doing needs no graphics card at all. When your country's leads are mapped,
ask on [Discord](https://discord.gg/T5zh6N24Hv) and someone with a card can retrain it.

**On an AMD card.** PyTorch's ROCm build presents an AMD card to programs the same way as an
NVIDIA one, so EarthPV uses it with no change. Install the ROCm environment instead of `ml`:

```bash
sudo usermod -aG render,video "$USER"    # once, then log out and back in
pixi install -e ml-rocm                  # 4.5 GB: PyTorch brings ROCm's libraries along
pixi run -e ml-rocm gpu-check            # should print your card's name
```

The card needs the `amdgpu` driver, which recent Linux kernels include; ROCm's own libraries
come with PyTorch. ROCm 6.3
[supports](https://rocm.docs.amd.com/projects/install-on-linux/en/docs-6.3.0/reference/system-requirements.html)
the Radeon RX 7900 cards, several Radeon PRO cards and AMD's Instinct accelerators. Other
RX 6000 and RX 7000 cards usually work when ROCm is told to treat them as their supported
relatives: run `export HSA_OVERRIDE_GFX_VERSION=10.3.0` for an RX 6000 card, or `11.0.0` for an
RX 7000 card, before the commands. Older cards (RX 400, RX 500, RX Vega) are not supported by
ROCm 6, so use the processor. The maintainers have not run EarthPV on an AMD card yet: tell us
on Discord how it went.

**Other graphics cards.** EarthPV does not use Intel or Apple graphics, so with an Intel card
use `ml-cpu`. The environments are built for Linux on x86-64, so a Mac cannot install them.

## 1. Get the code

Install [pixi](https://pixi.sh) and the [GitHub CLI](https://cli.github.com), then:

```bash
gh repo fork open-energy-transition/earthpv --clone --remote
cd earthpv
git switch -c atlas/YOUR_AOI

pixi install                # the data pipeline
pixi install -e ml          # PyTorch, a large download
pixi run -e ml gpu-check    # should print your card's name
pixi run fetch-model        # the released detection model (ResNet-50), 139 MB
```

Without an NVIDIA card, install `ml-cpu` or `ml-rocm` in place of `ml`, as
[No NVIDIA card?](#no-nvidia-card) explains, and use that name wherever a command says `-e ml`.

## 2. Check the country

This asks each open data source whether it covers your country. It only reads, and takes a couple
of minutes.

```bash
pixi run python scripts/new_region.py check \
    --bbox=YOUR_BBOX --iso3 YOUR_ISO3 --name "YOUR_COUNTRY" --skip-osm
```

The box runs `west,south,east,north`. Look at the line about Sentinel-2 scenes: if it finds little
under 40% cloud, the default months are your country's wet season. Pick drier ones with
`--window 2025-11-01:2026-03-15` and try again.

Then add the country to the configuration:

```bash
pixi run python scripts/new_region.py add \
    --aoi YOUR_AOI --bbox=YOUR_BBOX --iso3 YOUR_ISO3 \
    --division "YOUR_COUNTRY" --subtype country
```

If you picked other months, add them to the country's new block in `configs/aoi.yaml`, for example
`compose_window: ["2025-11-01", "2026-03-15"]`.

## 3. Download what is already mapped

```bash
pixi run python scripts/overpass_labels_chunked.py \
    --bbox=YOUR_BBOX --iso3 YOUR_ISO3 --name YOUR_AOI
pixi run python scripts/drop_solar_thermal.py --aoi YOUR_AOI
```

Solar water heaters and mirror fields carry the same OpenStreetMap tag as panels, so the second
command takes them out.

## 4. Build the imagery

This is the long one. It runs in the background and survives closing the terminal. Before the
imagery it downloads the country's building footprints once. First make sure your long jobs
outlive your login:

```bash
loginctl enable-linger "$USER"

systemd-run --user --collect --unit=earthpv-compose-YOUR_AOI \
    -p WorkingDirectory="$PWD" bash scripts/compose_loop.sh YOUR_AOI 0 1000

grep LOOP: data/compose_YOUR_AOI.log | tail     # cells done so far
```

If the computer restarts, the job does not start again by itself. Run the same `systemd-run`
command again: it skips the cells that are already done.

The `1000` means imaging only cells with at least 1,000 buildings. Use a lower number in a country
of small villages.

## 5. Find the solar

Once the imagery is done, detect the arrays and turn the outlines into a ranked list of mapping
leads. This is the first thing you get to look at.

```bash
pixi run -e ml earthpv infer --aoi YOUR_AOI \
    --checkpoint data/models/release/earthpv_segmentation_v28.ckpt

pixi run earthpv postprocess --aoi YOUR_AOI --threshold 0.3 --building-buffer-m 500 --stream-buildings
pixi run python scripts/drop_solar_thermal.py --aoi YOUR_AOI --candidates
pixi run earthpv export --aoi YOUR_AOI --exclude-mapped --min-distance-m 100
pixi run earthpv calibrate-candidates --aoi YOUR_AOI --recall-reference none
```

## 6. Judge the very large outlines

A very large outline counts only after a person has judged it to be solar. This step opens a page
with three Sentinel-2 pictures of each, the imagery the model saw, and you press 1, 2 or 3. You can
stop at any time: anything you have not judged simply stays out of the total.

```bash
pixi run blob-review draw --aoi YOUR_AOI --labels data/labels/YOUR_AOI_overpass_solar.parquet
# open data/oversize_review/index.html, judge, export the verdicts
pixi run blob-review apply --aoi YOUR_AOI --reviewer "Your name" \
    --verdicts YOUR_AOI_blob_verdicts.csv
```

The outlines from 1 ha up to 10 ha, on roofs and on the ground, are reviewed in JOSM instead,
mapping the real ones into OpenStreetMap, from where they count. These already count at the
share their size usually turns out real, so it is optional, and any part of it helps:

```bash
pixi run large-review draw --aoi YOUR_AOI --labels data/labels/YOUR_AOI_overpass_solar.parquet
# open data/large_review/YOUR_AOI/YOUR_AOI_large_review.osm in JOSM, map, mark, save
pixi run large-review apply --aoi YOUR_AOI --reviewer "Your name" \
    --josm data/large_review/YOUR_AOI/YOUR_AOI_large_review.osm
```

[Check large installations](review.md) explains both reviews.

## 7. Draw the atlas

```bash
pixi run python scripts/screen_osm_ground_perimeters.py --aoi YOUR_AOI \
    --labels data/labels/YOUR_AOI_overpass_solar.parquet \
    --prob-dir data/predictions/YOUR_AOI/prob --min-area-m2 50000 --threshold 0.3 \
    --out results/YOUR_AOI_osm_ground_screen/screen_full.csv \
    --png-dir results/YOUR_AOI_osm_ground_screen

pixi run earthpv density --aoi YOUR_AOI --districts --threshold 0.3
pixi run earthpv check-density --aoi YOUR_AOI

pixi run python scripts/prepare_national_osm_solar.py --aoi YOUR_AOI \
    --labels data/labels/YOUR_AOI_overpass_solar.parquet \
    --keep-detected-screen results/YOUR_AOI_osm_ground_screen/screen_full.csv
pixi run python scripts/solar_thermal_plants.py --aoi YOUR_AOI \
    --osm-solar data/labels/YOUR_AOI_national_osm_solar.parquet

pixi run earthpv atlas --aoi YOUR_AOI --include-offgrid-osm \
    --osm-solar data/labels/YOUR_AOI_national_osm_solar.parquet \
    --out results/YOUR_AOI_pv_evidence_atlas.html
```

Open `results/YOUR_AOI_pv_evidence_atlas.html` in your browser. That is your country's solar map.

`check-density` reports regions that look implausible. It is telling you where to look, and in a
country with no small-rooftop estimate some warnings are expected. It then ends in `FAIL`, so run
the commands after it on their own rather than chaining them with `&&`.

## 8. Put it on the globe

Copy the atlas into the site, add one line to `ATLASES` in `scripts/build_atlas_pages.py`, and
open a pull request:

```bash
cp results/YOUR_AOI_pv_evidence_atlas.html docs/assets/interactive/
# add ("atlas-YOUR_AOI", "YOUR_COUNTRY", "YOUR_AOI_pv_evidence_atlas.html", None), to ATLASES
pixi run python scripts/build_atlas_pages.py --nav   # writes the pages, inks the globe
# paste the printed Countries block into mkdocs.yml, then:
pixi run -e docs mkdocs build --strict
gh pr create --fill
```

Say in the pull request what the atlas does **not** know yet. A first atlas is a floor: it sees
arrays of about 400 m<sup>2</sup> and up, and it says so on the page. The longer checklist, and how
to publish the per-cell data tables, is in
[Contribute your country atlas back](../reproduce.md#contribute-your-country-atlas-back).

## Make it better than a first pass

The released model has never seen your country. The published atlases each retrain it on their own
country's labels, then keep whichever model scores better on a part of the country held back for
the test, which took most of a day on the same card. A retrain needs a graphics card, NVIDIA or
AMD; without one, the mapping below is still yours to do, and someone with a card can run the
retrain. Mapping is what makes it possible:

1. [Map the leads](leads.md) from step 5 in OpenStreetMap. They count at the next rebuild, and they
   become training examples.
2. [Map a calibration area](calibration-areas.md) completely. That is what lets the atlas estimate the small
   rooftop systems it cannot see directly.
3. [Retrain on your own labels](../reproduce.md#step-5-retrain-in-domain) and draw the atlas again.

## Let a coding agent run it

Most of this is long, resumable and well documented, which suits an agent. EarthPV recommends
[OpenCode](https://opencode.ai/) with **Mistral 5 Nano** (`mistral/mistral-5-nano`).
`CLAUDE.md` in the repository is its brief. For a remote GPU host, SSH, tmux, htop, nvtop,
bmon and sshfs, see [Agentic development environment](../development-environment.md). Start
one in the repository folder and give it the country:

> Read CLAUDE.md and docs/contribute/new-atlas.md. Build a segmentation-only evidence atlas for
> YOUR_COUNTRY (key YOUR_AOI, ISO3 YOUR_ISO3, box YOUR_BBOX), following that page step by step. Run
> long stages as detached systemd units and report what each one produced. Stop before anything
> that needs a person to look at imagery and tell me what you need.

Keep the judgement for yourself: **only a person can judge the very large outlines, declare a
mapped area complete, or sign off a number.** Those are the steps where evidence enters the atlas.
