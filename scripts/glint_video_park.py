"""Render "A flash of sunlight": one solar park through every clear Sentinel-2 image of a
year, with the panel pose that would glint on each date and the park's brightness.

Reads the crops and annotated series written by `glint_video_fetch_park.py`. A scene is
shown when the glint survey's `annotate_spikes` calls it clear (one per day); it is a glint
when that function calls it a spike. The imagery is shown as delivered (fixed stretch, no
effects); only the side panels are drawn. `--zoom` crops the fetched grid around the
park outline (1.25 by default; 1 shows the whole fetched grid).

Output: an H.264 MP4 at 1080 x 1350 (4:5), encoded by `pixi exec ffmpeg`.

Usage:
  .pixi/envs/default/bin/python scripts/glint_video_park.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import typer  # noqa: E402

ROOT = Path("/home/tobi/earthpv_data/linkedin_glint_2026-11-20")
FRAMES = ROOT / "park_frames"
W, H, FPS = 1080, 1350, 30
BG, INK, MUTED, FAINT, GRID = "#0b0d12", "#ece8e1", "#9097a3", "#5b616c", "#262a33"
AMBER, GOLD, PALE = "#fe921a", "#ffcf64", "#fff8d6"
FIT_TILT, FIT_AZ, N_CONSISTENT = 12.9, 146.4, 17  # summary.csv, frp_05684
HOLD_PLAIN, HOLD_GLINT, XFADE = 6, 10, 3  # frames
INTRO, OUTRO = 36, 150

plt.rcParams.update({"font.family": "Noto Sans", "text.color": INK, "axes.edgecolor": GRID,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.labelcolor": MUTED})


def stretch(a: np.ndarray) -> np.ndarray:
    return np.clip(np.nan_to_num(a) / 0.30, 0, 1) ** (1 / 1.3)


def px(x, y):
    """Figure fraction from pixel coordinates measured from the top-left corner."""
    return x / W, 1 - y / H


def crop_window(grid: dict, zoom: float) -> tuple[int, int, int, int]:
    """Pixel window (x0, y0, w, h) of the fetched grid, `zoom` times closer, with the grid's
    aspect ratio, centred on the park outline and kept inside the grid."""
    gw, gh = grid["width"], grid["height"]
    w, h = round(gw / zoom), round(gh / zoom)
    pts = np.concatenate([np.array(r) for r in grid["outline"]])
    cx, cy = (pts.min(0) + pts.max(0)) / 2
    x0 = int(np.clip(round(cx - w / 2), 0, gw - w))
    y0 = int(np.clip(round(cy - h / 2), 0, gh - h))
    return x0, y0, w, h


def main(out: Path = ROOT / "earthpv_glint_park_provence.mp4", preview: bool = False,
         zoom: float = 1.25):
    grid = json.loads((FRAMES / "grid.json").read_text())
    s = pd.read_csv(FRAMES / "series_annotated.csv", dtype={"key": str})
    s["time"] = pd.to_datetime(s["time"])
    s = s[s.clear].copy()
    s = s.loc[~s.time.dt.date.duplicated()].reset_index(drop=True)
    base = s.loc[~s.spike, "a_B08"].median()
    s["ratio"] = s["a_B08"] / base
    cx0, cy0, cw, ch = crop_window(grid, zoom)
    imgs = [stretch(np.load(FRAMES / f"{k}.npy")[cy0:cy0 + ch, cx0:cx0 + cw]) for k in s.key]
    spikes = s[s.spike]
    best = int(spikes.ratio.idxmax())
    first_glint, last_glint = spikes.time.min(), spikes.time.max()

    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100, facecolor=BG)
    # Header.
    fig.text(*px(50, 58), "A flash of sunlight", fontsize=40, weight="bold", va="top")
    fig.text(*px(50, 128), "One solar park in Provence, France, in every clear Sentinel-2\n"
             "image from October 2025 to September 2026", fontsize=17, color=MUTED,
             va="top", linespacing=1.05)

    # Imagery.
    ih, iw = imgs[0].shape[:2]
    img_h = 760
    img_w = img_h * iw / ih
    ax_img = fig.add_axes([*px(50, 215 + img_h), img_w / W, img_h / H])
    im = ax_img.imshow(imgs[0], interpolation="nearest")
    for ring in grid["outline"]:
        xy = np.array(ring) - 0.5 - [cx0, cy0]
        ax_img.plot(xy[:, 0], xy[:, 1], lw=1.1, color=AMBER, alpha=0.85)
    ax_img.set_axis_off()
    ax_img.set_xlim(-0.5, iw - 0.5)
    ax_img.set_ylim(ih - 0.5, -0.5)
    ax_img.plot([5, 55], [ih - 4, ih - 4], color="white", lw=3, solid_capstyle="butt")
    ax_img.text(30, ih - 6.5, "500 m", color="white", ha="center", va="bottom", fontsize=13,
                weight="bold")

    # Right column: date and status.
    rx = 50 + img_w + 40
    date_t = fig.text(*px(rx, 222), "", fontsize=30, weight="bold", va="top")
    status_t = fig.text(*px(rx, 282), "", fontsize=19, weight="bold", va="top")
    fig.text(*px(rx, 345), "Panel tilt and facing that\nwould mirror the Sun into\n"
             "the satellite in this image", fontsize=14, color=MUTED, va="top",
             linespacing=1.0)
    result_ts = []

    # Polar inset: tilt as radius, azimuth clockwise from north.
    pw = W - 40 - rx
    ax_p = fig.add_axes([*px(rx + 8, 470 + pw), (pw - 16) / W, (pw - 16) / H],
                        projection="polar", facecolor=BG)
    ax_p.set_theta_zero_location("N")
    ax_p.set_theta_direction(-1)
    ax_p.set_rlim(0, 40)
    ax_p.set_rticks([10, 20, 30, 40])
    ax_p.set_yticklabels(["10°", "20°", "30°", "40°"], fontsize=10, color=FAINT)
    ax_p.set_rlabel_position(250)
    ax_p.set_xticks(np.radians([0, 90, 180, 270]))
    ax_p.set_xticklabels(["N", "E", "S", "W"], fontsize=12, color=MUTED)
    ax_p.grid(color=GRID, lw=0.8)
    ax_p.spines["polar"].set_color(GRID)
    ax_p.scatter([np.radians(FIT_AZ)], [FIT_TILT], s=330, facecolors="none",
                 edgecolors=AMBER, linewidths=2.0, zorder=3)
    trail = ax_p.scatter([], [], s=10, color=FAINT, zorder=2)
    trail_g = ax_p.scatter([], [], s=16, color=GOLD, alpha=0.55, zorder=2)
    now = ax_p.scatter([], [], s=70, color=PALE, edgecolors=GOLD, linewidths=1.5, zorder=4)
    ly = 470 + pw + 30
    ax_leg = fig.add_axes([0, 0, 1, 1], facecolor="none")
    ax_leg.set_xlim(0, W)
    ax_leg.set_ylim(H, 0)
    ax_leg.set_axis_off()
    ax_leg.scatter([rx + 9], [ly + 10], s=70, color=PALE, edgecolors=GOLD, linewidths=1.5)
    ax_leg.scatter([rx + 9], [ly + 42], s=150, facecolors="none", edgecolors=AMBER,
                   linewidths=2.0)
    fig.text(*px(rx + 28, ly), "pose that glints in this image", fontsize=13,
             color=MUTED, va="top")
    fig.text(*px(rx + 28, ly + 32), "this park's panels", fontsize=13, color=MUTED, va="top")

    # Brightness chart.
    ax_c = fig.add_axes([*px(112, 1232), (W - 75 - 112) / W, 190 / H], facecolor=BG)
    fig.text(*px(50, 1008), "Brightness of the panels, near-infrared, times their usual level",
             fontsize=14, color=MUTED, va="top")
    t0, t1 = pd.Timestamp("2025-10-01", tz="UTC"), pd.Timestamp("2026-10-01", tz="UTC")
    ax_c.set_xlim(t0, t1)
    ax_c.set_ylim(0, 7.4)
    ax_c.set_yticks([1, 3, 5, 7])
    ax_c.set_yticklabels(["1×", "3×", "5×", "7×"], fontsize=11)
    ax_c.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[10, 1, 4, 7]))
    ax_c.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax_c.tick_params(axis="x", labelsize=11, length=0, pad=6)
    ax_c.tick_params(axis="y", length=0)
    ax_c.grid(axis="y", color=GRID, lw=0.7)
    for side in ("top", "right", "left"):
        ax_c.spines[side].set_visible(False)
    ax_c.axhline(1, color=FAINT, lw=0.8, ls=(0, (3, 3)))
    line, = ax_c.plot([], [], color=FAINT, lw=1.0)
    pts = ax_c.scatter([], [], s=14, color=MUTED, zorder=3)
    pts_g = ax_c.scatter([], [], s=26, color=GOLD, zorder=4)
    cursor = ax_c.axvline(t0, color=INK, lw=0.8, alpha=0.5)

    fig.text(*px(50, 1282), "Contains modified Copernicus Sentinel data 2025–2026  ·  "
             "Outline © OpenStreetMap contributors", fontsize=12, color=FAINT, va="top")
    fig.text(*px(50, 1306), "EarthPV  ·  Open Energy Transition", fontsize=12, color=FAINT,
             va="top")

    def show_upto(i):
        d = s.iloc[: i + 1]
        th = np.radians(d.glint_az.to_numpy())
        r = d.glint_tilt.to_numpy()
        g = d.spike.to_numpy()
        trail.set_offsets(np.c_[th[~g], r[~g]] if (~g).any() else np.empty((0, 2)))
        trail_g.set_offsets(np.c_[th[g], r[g]] if g.any() else np.empty((0, 2)))
        now.set_offsets([[th[-1], r[-1]]])
        x = mdates.date2num(d.time)
        line.set_data(d.time, d.ratio)
        pts.set_offsets(np.c_[x[~g], d.ratio.to_numpy()[~g]] if (~g).any() else np.empty((0, 2)))
        pts_g.set_offsets(np.c_[x[g], d.ratio.to_numpy()[g]] if g.any() else np.empty((0, 2)))
        cursor.set_xdata([d.time.iloc[-1]] * 2)
        row = s.iloc[i]
        date_t.set_text(row.time.strftime("%-d %b %Y"))
        if row.spike:
            status_t.set_text(f"Glint: {row.ratio:.1f}× usual brightness")
            status_t.set_color(GOLD)
        else:
            status_t.set_text("No glint")
            status_t.set_color(FAINT)

    cmd = ["pixi", "exec", "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo",
           "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-preset", "slow",
           "-movflags", "+faststart", str(out)]
    enc = None if preview else subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n_written = 0

    def emit():
        nonlocal n_written
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba())[:, :, :3]
        if enc:
            enc.stdin.write(buf.tobytes())
        n_written += 1
        return buf

    if preview:
        for i in (10, int(spikes.index[5])):
            show_upto(i)
            im.set_data(imgs[i])
            plt.imsave(ROOT / f"preview_park_{i}.png", emit())
        return

    show_upto(0)
    im.set_data(imgs[0])
    for _ in range(INTRO):
        emit()
    for i in range(1, len(s)):
        show_upto(i)
        hold = HOLD_GLINT if s.spike.iloc[i] else HOLD_PLAIN
        for f in range(hold):
            a = min(1.0, (f + 1) / XFADE)
            im.set_data((1 - a) * imgs[i - 1] + a * imgs[i])
            emit()

    # Outro: back to the strongest glint, the result in the right column.
    date_t.set_text("")
    status_t.set_text("")
    for t in fig.texts:
        if t.get_text().startswith("Panel tilt and facing"):
            t.set_text("")
    span = f"{first_glint:%-d %b} – {last_glint:%-d %b %Y}"
    result_ts += [
        fig.text(*px(rx, 218), "The panels", fontsize=15, color=MUTED, va="top"),
        fig.text(*px(rx, 244), f"Tilt {FIT_TILT:.1f}°", fontsize=30, weight="bold",
                 color=GOLD, va="top"),
        fig.text(*px(rx, 292), f"Facing {FIT_AZ:.0f}° (SE)", fontsize=30, weight="bold",
                 color=GOLD, va="top"),
        fig.text(*px(rx, 350), f"{len(spikes)} clear images flash,\n{span}.\n"
                 f"{N_CONSISTENT} agree on one pose.", fontsize=14, color=INK, va="top",
                 linespacing=1.05),
    ]
    now.set_offsets(np.empty((0, 2)))
    cursor.set_alpha(0)
    last = imgs[-1]
    for f in range(OUTRO):
        a = min(1.0, (f + 1) / 12)
        im.set_data((1 - a) * last + a * imgs[best])
        emit()

    enc.stdin.close()
    enc.wait()
    print(f"{n_written} frames, {n_written / FPS:.1f} s -> {out}")


if __name__ == "__main__":
    typer.run(main)
