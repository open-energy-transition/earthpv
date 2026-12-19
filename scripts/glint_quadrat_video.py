"""Time-lapse video of a year of Sentinel-2 scenes over a calibration quadrat.

Two panels per frame: true colour (B04 B03 B02, one fixed stretch for the whole year so
nothing flickers but the scene) and the glint detector's view of the same date (the
weakest-band robust z of the local high-pass residual, scripts/glint_quadrat_analyze.py),
with mapped PV outlined and that date's spikes circled. The header names the date, the
satellite, the window's clear fraction, the sun position and the specular normal: the one
panel orientation that would throw the sun into the sensor that day.

Needs `glint_quadrat_analyze.py prep` to have run for the cube (maps.npz, scenes.csv).

Usage:
  .pixi/envs/default/bin/python scripts/glint_quadrat_video.py \
      --quadrat lahore_calib_6p61km2 --tag y2026 --ffmpeg /path/to/ffmpeg --out video.mp4
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from earthpv.config import DATA_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CUBE_ROOT = DATA_DIR / "glint" / "quadrat_year"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
NAMES = {"lahore_calib_6p61km2": "Lahore DHA Phase 5 calibration area",
         "sundar_calib_4p34km2": "Sundar Industrial Estate calibration area"}


def to_rgb(z, lo, hi, gamma=0.75):
    x = np.clip((z - lo) / (hi - lo), 0, 1)
    return (255 * x ** gamma).astype(np.uint8)


def zcolor(z):
    """Diverging map for the weakest-band z: blue below 0, white at 0, orange to red up
    to the spike threshold and beyond."""
    z = np.nan_to_num(z, nan=0.0)
    out = np.zeros(z.shape + (3,), np.float32)
    neg = np.clip(-z / 4, 0, 1)
    pos = np.clip(z / 6, 0, 1)
    base = np.array([0.93, 0.93, 0.92])
    cold = np.array([0.20, 0.35, 0.65])
    hot = np.array([0.80, 0.15, 0.05])
    out[:] = base
    out = out * (1 - neg[..., None]) + cold * neg[..., None]
    out = out * (1 - pos[..., None]) + hot * pos[..., None]
    return (255 * out).astype(np.uint8)


def outline_mask(pv_frac, inside):
    from scipy import ndimage
    m = pv_frac > 0.15
    edge = m & ~ndimage.binary_erosion(m)
    b = inside & ~ndimage.binary_erosion(inside)
    return edge, b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quadrat", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--ffmpeg", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--fps", type=float, default=3.0)
    ap.add_argument("--min-clear", type=float, default=0.5)
    ap.add_argument("--plain", action="store_true", help="true colour only, no detector panel")
    ap.add_argument("--crop", default=None, help="row0,row1,col0,col1 in 10 m pixels")
    ap.add_argument("--title", default=None)
    args = ap.parse_args()

    qdir = CUBE_ROOT / args.quadrat / args.tag
    grid = json.loads((qdir / "grid.json").read_text())
    sc = pd.read_csv(qdir / "analysis" / "scenes.csv")
    maps = np.load(qdir / "analysis" / "maps.npz")
    zmin, spk, usable = maps["zmin"].astype(np.float32), maps["spk"], maps["usable"]
    pvf, inside, cls = maps["pv_frac"], maps["inside"], maps["cls"]
    pv_px = np.char.startswith(cls, "pv_")
    edge, bnd = outline_mask(pvf, inside)
    r0, r1, c0, c1 = 0, zmin.shape[1], 0, zmin.shape[2]
    if args.crop:
        r0, r1, c0, c1 = map(int, args.crop.split(","))
    sl = (slice(r0, r1), slice(c0, c1))
    zmin, spk, usable = zmin[:, r0:r1, c0:c1], spk[:, r0:r1, c0:c1], usable[:, r0:r1, c0:c1]
    pvf, inside, pv_px, edge, bnd = (a[sl] for a in (pvf, inside, pv_px, edge, bnd))
    T, H, W = zmin.shape
    # PV outlines as vectors in panel pixel coordinates (crop views only)
    rings = []
    if args.crop:
        pv = gpd.read_parquet(ROOT / "data" / "labels" / f"{args.quadrat}_overpass_solar.parquet").to_crs(grid["epsg"])
        x0 = grid["x0"] + c0 * 10
        y1 = grid["y1"] - r0 * 10
        for g in pv.geometry:
            for poly in getattr(g, "geoms", [g]):
                if poly.geom_type != "Polygon":
                    continue
                xy = np.asarray(poly.exterior.coords)
                px_ = (xy[:, 0] - x0) / 10 * args.scale
                py_ = (y1 - xy[:, 1]) / 10 * args.scale
                if px_.max() < 0 or py_.max() < 0 or px_.min() > W * args.scale or py_.min() > H * args.scale:
                    continue
                rings.append(list(zip(px_, py_)))
    s = args.scale

    # one stretch for the year, from the clear-scene median
    rgbs = []
    for t, r in sc.iterrows():
        z = np.load(qdir / "scenes" / f"{r.item_id}.npz")
        rgbs.append(np.stack([(z[b].astype(np.float32) - r.boa_offset) / 1e4
                              for b in ("B04", "B03", "B02")], -1))
    rgbs = np.stack(rgbs)
    good = sc.scene_clear.values >= 0.8
    med = np.nanmedian(rgbs[good], axis=0)
    lo = np.nanpercentile(med, 0.5, axis=(0, 1))
    hi = np.nanpercentile(med, 98.5, axis=(0, 1))

    f_title = ImageFont.truetype(FONT_B, 22)
    f_txt = ImageFont.truetype(FONT, 17)
    f_small = ImageFont.truetype(FONT, 14)
    pw, ph = W * s, H * s
    gap = 12
    head = 92
    foot = 34
    width = pw if args.plain else 2 * pw + gap
    width += width % 2
    height = head + ph + foot
    height += height % 2

    cmd = [args.ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{width}x{height}", "-r", str(args.fps), "-i", "-",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "slow",
           "-movflags", "+faststart", args.out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = 0
    for t, r in sc.iterrows():
        if r.scene_clear < args.min_clear:
            continue
        img = Image.new("RGB", (width, height), (250, 250, 248))
        d = ImageDraw.Draw(img)
        rgb = np.stack([to_rgb(rgbs[t][r0:r1, c0:c1, k], lo[k], hi[k]) for k in range(3)], -1)
        rgb[bnd] = (255, 255, 255)
        left = Image.fromarray(rgb).resize((pw, ph), Image.NEAREST)
        img.paste(left, (0, head))
        for ring in rings:
            d.line([(x, y + head) for x, y in ring], fill=(255, 120, 200), width=1)
        date = pd.Timestamp(r.datetime).strftime("%Y-%m-%d")
        sat = str(r.platform).replace("Sentinel-", "S")
        sun_el = 90 - r.sun_zen
        d.text((10, 8), f"{args.title or NAMES.get(args.quadrat, args.quadrat)}   {date}   {sat}",
               font=f_title, fill=(20, 20, 20))
        d.text((10, 38), f"sun elevation {sun_el:.0f}°, azimuth {r.sun_az:.0f}°   "
                         f"view zenith {r.view_zen:.1f}°   clear {100 * r.scene_clear:.0f}%",
               font=f_txt, fill=(60, 60, 60))
        d.text((10, 62), f"a panel glints today if it faces azimuth {r.spec_az:.0f}° "
                         f"at tilt {r.spec_tilt:.0f}°", font=f_txt, fill=(60, 60, 60))
        if not args.plain:
            zc = zcolor(zmin[t])
            zc[~usable[t]] = (200, 200, 200)
            if not args.crop:
                pass
            zc[bnd] = (0, 0, 0)
            right = Image.fromarray(zc).resize((pw, ph), Image.NEAREST)
            img.paste(right, (pw + gap, head))
            for ring in rings:
                d.line([(x + pw + gap, y + head) for x, y in ring], fill=(60, 60, 60), width=1)
            from scipy import ndimage as ndi
            lab, nlab = ndi.label(spk[t], structure=np.ones((3, 3)))
            n_pv = int((spk[t] & pv_px).sum())
            n_other = int(spk[t].sum()) - n_pv
            for k, slc in enumerate(ndi.find_objects(lab)):
                comp = lab[slc] == k + 1
                yy, xx = np.nonzero(comp)
                y = yy.mean() + slc[0].start
                x = xx.mean() + slc[1].start
                on_pv = bool((pv_px[slc] & comp).any())
                col = (230, 0, 160) if on_pv else (0, 140, 255)
                rad = max(4 * s, 12) + 0.5 * s * max(np.ptp(yy), np.ptp(xx))
                for ox in (0, pw + gap):
                    cx, cy = ox + (x + 0.5) * s, head + (y + 0.5) * s
                    d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=col, width=2)
            d.text((pw + gap + 10, height - foot + 8),
                   f"glint-detector view (red = all bands ≥ 5σ above usual)   spike pixels: "
                   f"{n_pv} on mapped PV, {n_other} not",
                   font=f_small, fill=(40, 40, 40))
        d.text((10, height - foot + 8),
               "Sentinel-2 L2A true colour, 10 m pixels; white line = calibration area"
               + ("; pink = mapped PV (OSM)" if rings else ""),
               font=f_small, fill=(40, 40, 40))
        proc.stdin.write(np.asarray(img).tobytes())
        n += 1
    proc.stdin.close()
    proc.wait()
    print(f"{args.out}: {n} frames, {width}x{height}")


if __name__ == "__main__":
    main()
