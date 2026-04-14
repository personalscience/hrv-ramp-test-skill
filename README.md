# HRV Ramp Test Skill

A Claude Code skill that turns a graded treadmill or bike ramp test recorded with [Marco Altini's HRV Logger](https://www.hrv-logger.com/) app into personalized HR training zones grounded in **DFA α1**.

It reads the HRV Logger SQLite export, computes sliding-window DFA α1 from raw RR intervals (HRV Logger does not store α1 itself), finds the AeT, VT1, and VT2 crossings, and writes:

- `zone_table.md` / `.csv` — personalized 5-zone HR table
- `crossplot_hr_alpha1.png` — HR vs α1 scatter with VT1/VT2 reference lines
- `timeseries_hr_alpha1.png` — dual-axis HR + α1 over time, with event markers
- `windowed_features.csv` — per-window HR and α1 for archiving

## Why DFA α1?

Ventilatory thresholds (AeT / VT1 / VT2) are traditionally measured in a lab with gas exchange. Altini and colleagues have shown that [DFA α1](https://www.marcoaltini.com/blog/heart-rate-variability-and-training-intensity-distribution-a-dfa-alpha-1-based-approach) computed from RR intervals tracks these thresholds well enough for N-of-1 training-zone work:

| DFA α1 | Physiological meaning |
|---|---|
| **1.0** | Aerobic threshold (AeT) — Z1/Z2 boundary |
| **0.75** | 1st ventilatory threshold (VT1) — Z2/Z3 boundary |
| **0.50** | 2nd ventilatory threshold (VT2) — Z4/Z5 boundary |

The resulting **Zone 2 = AeT → VT1** window is the "true" Seiler Z2: enough intensity to stimulate mitochondrial adaptation without pushing into the tempo zone.

## Requirements

- macOS or Linux
- [`uv`](https://github.com/astral-sh/uv) — `brew install uv`
- An HRV Logger SQLite export on disk (see below)

The analysis script is a PEP 723 inline-deps script, so `uv run` auto-installs numpy, pandas, and matplotlib on first use. No pip, no venv.

## Exporting from HRV Logger

In the HRV Logger app: Settings → Export DB → pick a destination. You get **three files**: `DB.sqlite`, `DB.sqlite-shm`, and `DB.sqlite-wal`. **All three must be copied together** — SQLite WAL mode stores the bulk of recent writes in the `.wal` sibling.

Default location expected by the skill: `~/Downloads/DB.sqlite`.

## Install

```bash
bash ~/dev/skills/hrv-ramp-test/install.sh
```

The installer copies the skill into `~/.claude/skills/hrv-ramp-test/` and checks for `uv`. No Python packages are installed at install-time; `uv run` fetches them on first analysis.

## Use

Once installed, open Claude Code and say something like:

- "Analyze my HRV ramp test"
- "Compute my DFA α1 zones from this morning's ramp test"
- "What are my personalized HR training zones from the latest HRV Logger recording?"

Claude will locate `~/Downloads/DB.sqlite`, auto-pick the most recent recording (override with `--recording <PK>` via `--list`), run the analysis, and summarize the thresholds and zones.

## Direct usage

You can also run the script without invoking Claude:

```bash
# list all recordings in the DB
uv run ~/.claude/skills/hrv-ramp-test/skills/hrv-ramp-test/scripts/analyze_ramp.py \
  --db ~/Downloads/DB.sqlite --list

# analyze most recent
uv run ~/.claude/skills/hrv-ramp-test/skills/hrv-ramp-test/scripts/analyze_ramp.py \
  --db ~/Downloads/DB.sqlite \
  --out ~/Documents/hrv_ramp_analysis/today

# analyze a specific recording
uv run ~/.claude/skills/hrv-ramp-test/skills/hrv-ramp-test/scripts/analyze_ramp.py \
  --recording 3 --out /tmp/x
```

The script prints a JSON summary on stdout and writes five files to the output directory.

## License

MIT
