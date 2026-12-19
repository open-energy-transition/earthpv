"""Build data/chips/combined_nigeria/index.parquet for the v8 localisation retrain.

Two things this exists to handle.

**merge_chip_index.py ALWAYS writes data/chips/combined/index.parquet.** That path is
another corpus, so it is backed up, the merge runs, the result is moved aside, and the
backup is restored. Doing this by hand is how that index gets silently clobbered.

**Validation is Nigeria ONLY.** Every base-AOI val row is moved into train, so the val
set is the northern-Nigeria holdout and nothing else. `val/mIoU` drives early stopping and
`save_top_k`, and with 127 Nigerian chips against 23,366 base ones a mixed val set would
make checkpoint selection ~99% France and Germany: the run could improve Nigeria, or wreck
it, and the training loop would select on neither. This is the whole reason the retrain is
worth running at all rather than being a v6 repeat.

**The repeat factor is computed, not guessed.** Nigeria cannot reach France's 17,059 chips,
so its share of the corpus is set deliberately: enough that the gradient sees Nigeria at
all, capped so the model cannot simply memorise a few hundred scenes. Oversampling is not
extra information and the cap is there to bound the memorisation, not to hide it.
"""
import shutil
import subprocess
import sys
from pathlib import Path
import pandas as pd

ROOT = Path(".")
COMBINED = ROOT / "data/chips/combined/index.parquet"
BACKUP = ROOT / "data/chips/combined/index_BACKUP_pre_nigeria_20260923.parquet"
OUT_DIR = ROOT / "data/chips/combined_nigeria"
BASE = ["germany", "punjab", "pakistan", "gujarat", "france"]
NG = ["nigeria", "nigeria_hard_neg"]
TARGET_SHARE = 0.22   # Nigerian train rows as a share of the whole train set
MAX_REPEAT = 8

def train_rows(aoi: str) -> int:
    p = ROOT / "data/chips" / aoi / "index.parquet"
    if not p.exists():
        sys.exit(f"missing {p}")
    d = pd.read_parquet(p)
    return int((d.split == "train").sum())

base_train = sum(train_rows(a) for a in BASE)
ng_train = sum(train_rows(a) for a in NG)
if ng_train == 0:
    sys.exit("no Nigerian train chips -- nothing to localise on")
# share = R*ng / (base + R*ng)  =>  R = share*base / (ng*(1-share))
repeat = round(TARGET_SHARE * base_train / (ng_train * (1 - TARGET_SHARE)))
repeat = max(1, min(MAX_REPEAT, repeat))
share = repeat * ng_train / (base_train + repeat * ng_train)
print(f"base train {base_train}, nigeria train {ng_train} "
      f"({', '.join(f'{a}={train_rows(a)}' for a in NG)})")
print(f"repeat x{repeat} -> Nigerian share of train {share:.1%} (target {TARGET_SHARE:.0%}, "
      f"cap x{MAX_REPEAT})")

if COMBINED.exists() and not BACKUP.exists():
    shutil.copy(COMBINED, BACKUP)
    print(f"backed up {COMBINED} -> {BACKUP.name}")

specs = BASE + [f"{a}:{repeat}" for a in NG]
subprocess.run([sys.executable, "scripts/merge_chip_index.py", *specs], check=True)

OUT_DIR.mkdir(parents=True, exist_ok=True)
shutil.move(COMBINED, OUT_DIR / "index.parquet")

# Nigeria-only validation: demote every base-AOI val row to train.
m = pd.read_parquet(OUT_DIR / "index.parquet")
demote = (m.split == "val") & (~m.aoi.isin(NG))
m.loc[demote, "split"] = "train"
m.to_parquet(OUT_DIR / "index.parquet")
print(f"demoted {int(demote.sum())} base-AOI val rows to train; "
      f"val is now {int((m.split == 'val').sum())} rows, "
      f"aoi={sorted(m.loc[m.split == 'val', 'aoi'].unique())}")
if BACKUP.exists():
    shutil.copy(BACKUP, COMBINED)
    print(f"restored {COMBINED} from the backup")

d = pd.read_parquet(OUT_DIR / "index.parquet")
print(f"\ncombined_nigeria: {len(d)} chips")
print(d.groupby("aoi").apply(
    lambda g: pd.Series({"chips": len(g),
                         "val": int((g.split == "val").sum()),
                         "with_pv": int((g.pv_pixels > 0).sum())}),
    include_groups=False).to_string())
