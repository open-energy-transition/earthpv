#!/usr/bin/env bash
# Glint pull for the France loop (README.md): passes until a pass adds nothing or the loop's
# deadline. 8 workers x 60 per chunk since 2026-11-25 21:50 (4 x 30 starved to ~1 target/min).
cd /run/media/tobi/aidisc/earthpv || exit 1
S=data/glint/france_loop_pose/series
N=$(.pixi/envs/default/bin/python -c "import pandas as pd; print(len(pd.read_parquet('data/glint/france_loop_pose/targets.parquet')))")
for pass in $(seq 1 40); do
  [ "$(date +%s)" -ge "$(date -d '2026-11-28 15:00' +%s)" ] && { echo "deadline"; break; }
  before=$(find $S -name '*.parquet' 2>/dev/null | wc -l)
  echo "$(date -Is) PASS $pass start ($before of $N series)"
  timeout 21600 .pixi/envs/default/bin/python scripts/glint_pose_survey.py pull --name france_loop \
      --start 2023-10-01 --end 2024-09-30 --chunk-size 60 --max-workers 8
  rc=$?
  after=$(find $S -name '*.parquet' | wc -l)
  echo "$(date -Is) PASS $pass end rc=$rc ($after series, +$((after - before)))"
  [ "$after" -ge "$N" ] && break
  [ "$after" -eq "$before" ] && { echo "no progress; 30 min pause"; sleep 1800; }
done
echo "$(date -Is) GLINT_PULL_DONE"
