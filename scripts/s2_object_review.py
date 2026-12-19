"""A Sentinel-2-only review page for any small set of model outlines, and the tally of its export.

Shared by `scripts/roof_ignore.py audit` (unlabelled roof blobs in a country's training chips)
and `scripts/added_detections.py` (what one model finds over whole cells that another does
not). Each outline gets the blob review's three Sentinel-2 panels (`oversize_review._s2_panels`:
true colour around it, its native 10 m pixels, false colour), and the page is the shared review
page (`build_review_page.write_page`) with free-imagery links only. Owner rule, 2026-11-20: a
verdict EarthPV uses rests on Sentinel-2 or on OSM mapping, never on Google, Bing, Esri or
Mapbox imagery, so no other imagery is shown or linked.

`draw` also writes contact sheets (sheet_<n>.jpg, six outlines a sheet, the three panels in a
row) for reading the sample without a browser. The page's export is
`code,imagery_date,verdict,note`; `tally` counts it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

SHEET_ROWS = 6
SHEET_PANEL = 300
CONTEXT_M, DETAIL_M = 1000.0, 500.0  # an array of a few hundred to a few thousand m2


def draw(aoi: str, objects: gpd.GeoDataFrame, out_dir: Path, title: str, guide: str,
         store: str, export_name: str, context_m: float = CONTEXT_M,
         detail_m: float = DETAIL_M) -> Path | None:
    """Render `objects` (EPSG:4326, a `code` column, optional `label` shown under each) and
    write `<out_dir>/index.html`, crops/ and sheet_<n>.jpg. Returns the page, or None when
    nothing could be rendered. The context panels show at least `context_m` of ground, the
    detail panel `detail_m` (the blob review's 1,500 m and 1,280 m suit parks; a roof needs
    closer)."""
    from PIL import Image, ImageDraw, ImageFont

    from build_review_page import COPERNICUS, LINKS_FREE, write_page
    from oversize_review import S2_ONLY, _epoch, _s2_panels

    from earthpv.config import Settings
    from earthpv.density import _grid_origin

    s = Settings.load()
    cfg = s.aois[aoi]
    origin = _grid_origin(aoi, cfg, s)
    epoch = _epoch(aoi, cfg)
    comp = REPO / "data" / "composites" / aoi / "composites"
    crops = Path(out_dir) / "crops"
    crops.mkdir(parents=True, exist_ok=True)
    items, rows = [], []
    for r in objects.itertuples():
        files = [crops / f"{r.code}_{n}.jpg" for n in ("s2", "pixels", "false")]
        try:
            panels, rep, _, _ = _s2_panels(r.geometry, comp, origin, epoch, context_m, detail_m)
        except Exception as e:  # noqa: BLE001 -- one outline must not stop the page
            print(f"  {r.code}: not rendered: {e}", flush=True)
            continue
        for im, f in zip(panels, files):
            im.save(f, "JPEG", quality=86)
        label = getattr(r, "label", "") or ""
        w, so, e, n = r.geometry.bounds
        items.append({
            "code": r.code,
            "panels": [{"src": f"crops/{f.name}", "cap": ""} for f in files],
            "date": f"{S2_ONLY}, {epoch}",
            "date_label": f"{label} · Sentinel-2, {epoch}" if label else f"Sentinel-2, {epoch}",
            "lon": round(rep.x, 6), "lat": round(rep.y, 6),
            "bbox": [round(w - 0.002, 6), round(so - 0.002, 6), round(e + 0.002, 6),
                     round(n + 0.002, 6)],
        })
        rows.append((r.code, label, [im.resize((SHEET_PANEL, SHEET_PANEL)) for im in panels]))
    if not items:
        return None
    page = write_page(Path(out_dir) / "index.html", store, items, guide=guide,
                      title=f"{title}, Sentinel-2 only", store=store, export_name=export_name,
                      bright_roof=True, credits=[COPERNICUS], links=LINKS_FREE)
    font = ImageFont.load_default(size=16)
    for k in range(0, len(rows), SHEET_ROWS):
        chunk = rows[k:k + SHEET_ROWS]
        sheet = Image.new("RGB", (3 * SHEET_PANEL, len(chunk) * (SHEET_PANEL + 22)), (0, 0, 0))
        d = ImageDraw.Draw(sheet)
        for i, (code, label, ims) in enumerate(chunk):
            y = i * (SHEET_PANEL + 22)
            d.text((4, y + 2), f"{code}  {label}".replace("²", "2"), fill=(255, 255, 255),
                   font=font)
            for j, im in enumerate(ims):
                sheet.paste(im, (j * SHEET_PANEL, y + 22))
        sheet.save(Path(out_dir) / f"sheet_{k // SHEET_ROWS + 1}.jpg", "JPEG", quality=85)
    return page


def tally(export: Path) -> dict:
    """Counts of a page export: PV, not PV (bright roofs counted with it), unsure, blank."""
    v = pd.read_csv(export)
    verdict = v["verdict"].fillna("").astype(str)
    out = {"pv": int((verdict == "pv").sum()),
           "not_pv": int(verdict.isin(["no_pv", "bright_roof"]).sum()),
           "bright_roof": int((verdict == "bright_roof").sum()),
           "unsure": int((verdict == "unsure").sum()),
           "blank": int((verdict == "").sum()), "total": len(v)}
    judged = out["pv"] + out["not_pv"]
    out["pv_share_of_judged"] = round(out["pv"] / judged, 3) if judged else None
    if "imagery_date" in v.columns:
        from oversize_review import S2_ONLY

        out["sentinel2_only"] = bool(v["imagery_date"].fillna("").astype(str)
                                     .str.startswith(S2_ONLY).all())
    return out
