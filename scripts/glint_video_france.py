"""Render "Solar glints across France": every glint the France pose survey recorded,
October 2025 to October 2026, flashing on the map on its date.

A glint is a scene `glint.annotate_spikes` calls a spike on an installation's cached
series (data/glint/france_pose/series/), the same gate behind the survey's "glinted at
least once" count (1,801 of 6,337). Positions are each installation's survey point; the
background dots are all 6,337 installations (OSM-mapped, 1,000 m2 or more).

Output: an H.264 MP4 at 1080 x 1350 (4:5), encoded by `pixi exec ffmpeg`.

Usage:
  .pixi/envs/default/bin/python scripts/glint_video_france.py
"""

from __future__ import annotations

import glob
import logging
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import geopandas as gpd  # noqa: E402
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import typer  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from scipy.ndimage import gaussian_filter  # noqa: E402

from earthpv import glint  # noqa: E402

ROOT = Path("/home/tobi/earthpv_data/linkedin_glint_2026-11-20")
SURVEY = Path("data/glint/france_pose")
W, H, FPS = 1080, 1350, 30
BG, INK, MUTED, FAINT, GRID = "#0b0d12", "#ece8e1", "#9097a3", "#5b616c", "#262a33"
GOLD = "#ffcf64"
RAMP_DARK = ["#412a1f", "#783727", "#b63d26", "#ea5713", "#fe921a", "#ffcf64", "#fff8d6"]
N_FITTED = 1277  # docs/results/france.md, pose fitted
TAU_DAYS = 5.0
DAYS_PER_FRAME = 1.0
INTRO, OUTRO = 30, 165
MAP = (40, 205, 1000, 930)  # x, y, w, h in pixels from the top-left

plt.rcParams.update({"font.family": "Noto Sans", "text.color": INK, "axes.edgecolor": GRID,
                     "xtick.color": MUTED, "ytick.color": MUTED})


def px(x, y):
    return x / W, 1 - y / H


def spike_events() -> pd.DataFrame:
    cache = ROOT / "france_spikes.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    logging.getLogger("earthpv.glint").setLevel(logging.ERROR)
    rows = []
    for f in sorted(glob.glob(str(SURVEY / "series" / "*.parquet"))):
        s = pd.read_parquet(f)
        for pid, g in s.groupby("pid"):
            a = glint.annotate_spikes(g)
            rows += [(pid, t) for t in pd.to_datetime(a.loc[a.spike, "time"])]
    d = pd.DataFrame(rows, columns=["pid", "time"])
    d.to_parquet(cache)
    return d


def main(out: Path = ROOT / "earthpv_glint_france_year.mp4", preview: bool = False):
    summary = pd.read_csv(SURVEY / "summary.csv")
    pts = gpd.GeoDataFrame(summary[["pid"]], geometry=gpd.points_from_xy(summary.lon, summary.lat),
                           crs=4326).to_crs(2154)
    ev = spike_events().merge(summary[["pid"]].reset_index(names="idx"), on="pid")
    ev["day"] = (pd.to_datetime(ev.time).dt.tz_convert(None) - pd.Timestamp("2025-10-01")) \
        / pd.Timedelta(days=1)
    n_events, n_inst = len(ev), ev.pid.nunique()

    adm = gpd.read_file("data/geoboundaries/gb_FRA_ADM1.geojson").to_crs(4326)
    rp = adm.representative_point()
    adm = adm[(rp.x > -6) & (rp.x < 10) & (rp.y > 41) & (rp.y < 52)].to_crs(2154)
    land = adm.dissolve().simplify(400)
    regions = adm.simplify(400)

    # Map extent in Lambert-93, matched to the map box's aspect.
    minx, miny, maxx, maxy = land.total_bounds
    mx, my, mw, mh = MAP
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    span = max((maxx - minx) / mw, (maxy - miny) / mh) * 1.02
    ext = (cx - span * mw / 2, cx + span * mw / 2, cy - span * mh / 2, cy + span * mh / 2)
    gx = ((pts.geometry.x - ext[0]) / span).to_numpy().astype(int)
    gy = ((ext[3] - pts.geometry.y) / span).to_numpy().astype(int)

    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100, facecolor=BG)
    fig.text(*px(50, 58), "Solar glints across France", fontsize=40, weight="bold", va="top")
    fig.text(*px(50, 128), f"Every flash: one of {len(summary):,} solar installations mapped in\n"
             "OpenStreetMap reflecting sunlight into Sentinel-2", fontsize=17, color=MUTED,
             va="top", linespacing=1.05)
    ax = fig.add_axes([*px(mx, my + mh), mw / W, mh / H], facecolor=BG)
    ax.set_xlim(ext[0], ext[1])
    ax.set_ylim(ext[2], ext[3])
    ax.set_axis_off()
    regions.boundary.plot(ax=ax, color=GRID, lw=0.6)
    land.boundary.plot(ax=ax, color="#3a404c", lw=1.0)
    ax.scatter(pts.geometry.x, pts.geometry.y, s=1.6, color="#454b58", lw=0)
    cmap = LinearSegmentedColormap.from_list("ember", RAMP_DARK)
    glow_im = ax.imshow(np.zeros((mh, mw, 4)), extent=ext, origin="upper", zorder=5,
                        interpolation="bilinear")

    date_t = fig.text(*px(62, 222), "", fontsize=30, weight="bold", va="top", zorder=10)
    count_t = fig.text(*px(62, 280), "", fontsize=16, color=MUTED, va="top", linespacing=1.1)

    # Weekly glints chart.
    ax_c = fig.add_axes([*px(112, 1238), (W - 75 - 112) / W, 80 / H], facecolor=BG)
    fig.text(*px(50, 1128), "Glints per week", fontsize=14, color=MUTED, va="top")
    week = (ev.day // 7).astype(int)
    weekly = week.value_counts().sort_index()
    weeks = np.arange(0, int(ev.day.max() // 7) + 1)
    wvals = weekly.reindex(weeks, fill_value=0).to_numpy()
    wdates = pd.Timestamp("2025-10-01") + pd.to_timedelta(weeks * 7 + 3.5, unit="D")
    ax_c.set_xlim(pd.Timestamp("2025-10-01"), pd.Timestamp("2026-10-03"))
    ax_c.set_ylim(0, wvals.max() * 1.08)
    ymax = int(np.floor(wvals.max() / 100) * 100)
    ax_c.set_yticks([0, ymax])
    ax_c.tick_params(axis="y", labelsize=11, length=0)
    ax_c.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[10, 1, 4, 7]))
    ax_c.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax_c.tick_params(axis="x", labelsize=11, length=0, pad=6)
    ax_c.grid(axis="y", color=GRID, lw=0.7)
    for side in ("top", "right", "left"):
        ax_c.spines[side].set_visible(False)
    bars = ax_c.bar(wdates, np.zeros_like(wvals), width=6, color=GOLD, lw=0)
    cursor = ax_c.axvline(pd.Timestamp("2025-10-01"), color=INK, lw=0.8, alpha=0.5)

    fig.text(*px(50, 1290), "Contains modified Copernicus Sentinel data 2025–2026  ·  "
             "© OpenStreetMap contributors  ·  geoBoundaries", fontsize=12, color=FAINT,
             va="top")
    fig.text(*px(50, 1314), "EarthPV  ·  Open Energy Transition", fontsize=12, color=FAINT,
             va="top")

    idx = ev["idx"].to_numpy()
    days = ev["day"].to_numpy()
    ex, ey = gx[idx], gy[idx]
    inside = (ex >= 0) & (ex < mw) & (ey >= 0) & (ey < mh)

    def glow(t: float, steady: np.ndarray | None = None) -> np.ndarray:
        canvas = np.zeros((mh, mw), dtype="float32")
        if steady is None:
            age = t - days
            live = inside & (age >= 0) & (age < 6 * TAU_DAYS)
            np.add.at(canvas, (ey[live], ex[live]), np.exp(-age[live] / TAU_DAYS))
        else:
            np.add.at(canvas, (ey[steady], ex[steady]), 0.22)
        v = gaussian_filter(canvas, 6.0) * 60 + gaussian_filter(canvas, 1.6) * 9 \
            + gaussian_filter(canvas, 0.7) * 2.5
        v = 1 - np.exp(-v)
        rgba = cmap(v)
        rgba[..., 3] = np.clip(v * 1.6, 0, 1)
        return rgba

    def set_time(t: float):
        glow_im.set_data(glow(t))
        date = pd.Timestamp("2025-10-01") + pd.Timedelta(days=t)
        date_t.set_text(date.strftime("%-d %b %Y"))
        seen = days <= t
        count_t.set_text(f"{seen.sum():,} glints\nfrom {ev.pid[seen].nunique():,} installations")
        for b, wk, val in zip(bars, weeks, wvals):
            frac = np.clip((t - wk * 7) / 7, 0, 1)
            b.set_height(val * frac)
        cursor.set_xdata([date] * 2)

    cmd = ["pixi", "exec", "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo",
           "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-preset", "slow",
           "-movflags", "+faststart", str(out)]
    enc = None if preview else subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = 0

    def emit():
        nonlocal n
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba())[:, :, :3]
        if enc:
            enc.stdin.write(buf.tobytes())
        n += 1
        return buf

    t_end = float(np.ceil(days.max())) + 1
    if preview:
        for t in (70.0, 262.0):
            set_time(t)
            plt.imsave(ROOT / f"preview_france_{int(t)}.png", emit())
        t = t_end
    else:
        set_time(0.0)
        for _ in range(INTRO):
            emit()
        t = 0.0
        while t <= t_end:
            set_time(t)
            emit()
            t += DAYS_PER_FRAME

    # Outro: every installation that glinted, steady, with the totals.
    first = ~ev.duplicated("pid").to_numpy()
    last_glow = glow(t_end)
    final = glow(0, steady=first & inside)
    date_t.set_text("Oct 2025 – Oct 2026")
    count_t.set_text(f"{n_events:,} glints\nfrom {n_inst:,} installations")
    outro = [
        fig.text(*px(55, 1002), f"{N_FITTED:,} panel tilts and", fontsize=20,
                 weight="bold", color=GOLD, va="top"),
        fig.text(*px(55, 1034), "orientations fitted", fontsize=20, weight="bold",
                 color=GOLD, va="top"),
        fig.text(*px(55, 1072), "Installations of 1,000 m² or more", fontsize=13,
                 color=MUTED, va="top"),
    ]
    for o in outro:
        o.set_alpha(0)
    for b, val in zip(bars, wvals):
        b.set_height(val)
    cursor.set_alpha(0)
    for f in range(OUTRO):
        a = min(1.0, (f + 1) / 20)
        glow_im.set_data((1 - a) * last_glow + a * final)
        for o in outro:
            o.set_alpha(a)
        buf = emit()
        if preview and f == OUTRO - 1:
            plt.imsave(ROOT / "preview_france_outro.png", buf)
        if preview and f > 25:
            break
    if preview:
        glow_im.set_data(final)
        for o in outro:
            o.set_alpha(1)
        plt.imsave(ROOT / "preview_france_outro.png", emit())
        return
    enc.stdin.close()
    enc.wait()
    print(f"{n} frames, {n / FPS:.1f} s -> {out}")


if __name__ == "__main__":
    typer.run(main)
