"""Carve Nigeria's geographic validation holdout into data/chips/nigeria/index.parquet.

**Northern Nigeria, latitude 11.0N and above**, with a 10.8-11.0N buffer whose chips are
dropped from both splits. That band is Kano, Jigawa, Katsina, Borno and Yobe: a real
cluster (Kano alone is 12 chips), separated from the Abuja and Lagos training clusters by
far more than the +/-900 m chip jitter and the 2.24 km chip window could bridge. The buffer
makes the separation explicit rather than relying on the 0.1 degree grid.

**Why a latitude band rather than the Kano/Jigawa box this started as.** The box held 15
chips. With only 127 Nigerian chips in total, a val set that small cannot select a
checkpoint, and the whole point of this holdout is that it IS the monitor: the v8 corpus
keeps every base-AOI chip in train and puts NOTHING but Nigeria in val, so `val/mIoU`
measures Nigeria or it measures nothing. See scripts/nigeria_build_corpus.py.

Chosen from label geography before training, never from a score. Run before
nigeria_build_corpus.py. Idempotent.
"""
from pathlib import Path
import pandas as pd

VAL_LAT = 11.0
BUFFER_LAT = 10.8
MIN_VAL_CHIPS = 30
MIN_VAL_PV = 10

idx = Path("data/chips/nigeria/index.parquet")
d = pd.read_parquet(idx)

val = d.lat >= VAL_LAT
buf = d.lat.between(BUFFER_LAT, VAL_LAT, inclusive="left")
d["split"] = "train"
d.loc[val, "split"] = "val"
d = d[~buf].copy()          # the buffer belongs to neither split

n_val, n_val_pv = int(val.sum()), int((val & (d.pv_pixels > 0)).sum())
n_train = int((d.split == "train").sum())
print(f"nigeria holdout: lat >= {VAL_LAT}N (Kano/Jigawa/Katsina/Borno/Yobe), "
      f"buffer {BUFFER_LAT}-{VAL_LAT}N dropped")
print(f"  val   {n_val} chips ({n_val_pv} with PV)")
print(f"  train {n_train} chips")
print(f"  buffer dropped {int(buf.sum())}")

if n_val < MIN_VAL_CHIPS or n_val_pv < MIN_VAL_PV:
    raise SystemExit(
        f"val set is {n_val} chips / {n_val_pv} with PV, below {MIN_VAL_CHIPS}/{MIN_VAL_PV}. "
        "This holdout is the ONLY validation signal in the v8 corpus, so a set this small "
        "makes val/mIoU noise and early stopping arbitrary. Widen the band or abandon the "
        "retrain -- do NOT fall back to a mixed or random val set, which would put "
        "checkpoint selection back under France and Germany and make the run unable to "
        "detect its own effect on Nigeria.")
d.to_parquet(idx)
print(f"wrote {idx}")
