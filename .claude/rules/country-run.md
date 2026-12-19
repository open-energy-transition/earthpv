---
paths:
  - "scripts/run_country_*.sh"
  - "scripts/run_vn_in_queue.sh"
  - "scripts/country_queue_status.sh"
  - "scripts/gpu_priority.py"
  - "scripts/downloads.sh"
  - "scripts/run_baseline_compose.sh"
  - "scripts/drop_solar_thermal.py"
  - "scripts/solar_thermal_plants.py"
  - "scripts/pick_val_region.py"
  - "scripts/mark_val_buffer.py"
  - "data/*_pipeline.log"
  - "data/*_pipeline_markers/**"
  - "data/country_queue_markers/**"
---

# Country runs

Before running, changing or debugging these scripts, markers or logs, load the `country-run`
skill (`.claude/skills/country-run/SKILL.md`, with `countries.md` beside it): it holds the
queue and `run_country_compute.sh` machinery, the disk and GPU guards, the thermal filter,
partial density updates and the per-country rerun notes.
