---
name: hrv-ramp-test
description: |
  **HRV Ramp Test Analyzer**: Computes personalized HR training zones from a graded treadmill or bike ramp test recorded with Marco Altini's HRV Logger iOS app. Loads the HRV Logger SQLite export, computes sliding-window DFA α1 from raw RR intervals, finds AeT / VT1 / VT2 crossings, and writes PNG plots plus a 5-zone HR table anchored to α1 thresholds (1.0 / 0.75 / 0.50).
  - MANDATORY TRIGGERS: HRV ramp test, DFA alpha1, DFA α1, VT1 VT2, ventilatory threshold from HRV, alpha1 zones, Zone 2 HR from HRV, HRV Logger SQLite, personalized HR zones, ramp test analysis, Altini ramp test
  - Also trigger when: user points to a `DB.sqlite` from HRV Logger and wants zone analysis; user mentions Altini DFA α1 and wants thresholds; user asks for a Seiler Zone 2 HR range derived from a recent test; user asks "what are my training zones" in the context of a chest-strap HRV recording.
---

# HRV Ramp Test Analyzer

Turn a graded ramp test recorded with HRV Logger into personalized HR training zones grounded in DFA α1. The output is a small directory containing two PNG plots, a markdown zone table, a CSV zone table, and the windowed feature time series — suitable for archiving per-test and tracking fitness changes over months.

## When You Receive This Skill

The user did a graded ramp test (treadmill incline ramp or bike power ramp) wearing a chest strap (typically Polar H10), recording RR intervals with HRV Logger (Marco Altini). They want their **AeT, VT1, and VT2** in HR terms, plus a 5-zone table for future training. HRV Logger does *not* store DFA α1 in its SQLite export — only SDNN/RMSSD/LF/HF — so this skill computes α1 from the raw RR intervals.

## Workflow

### 1. Locate the database

Default path: `~/Downloads/DB.sqlite`.

HRV Logger exports a **three-file bundle**: `DB.sqlite`, `DB.sqlite-shm`, `DB.sqlite-wal`. The `.wal` file usually contains the bulk of the recording data (SQLite WAL mode). **All three must be present** — if the user only copied `DB.sqlite` they'll see an empty or partial result. Instruct them to re-export via the Files app on iOS and copy all three siblings.

If the default path doesn't exist, ask where they put it.

### 2. List the recordings

```bash
uv run ${CLAUDE_PLUGIN_ROOT}/skills/hrv-ramp-test/scripts/analyze_ramp.py \
  --db <path-to-DB.sqlite> --list
```

The script prints a JSON list of all recordings (PK, name, UTC start time, beat count, duration in minutes). Show the user the list and confirm the auto-pick is correct. **The script auto-picks the most recent recording by date** when `--recording` is omitted; only prompt for a specific PK if the auto-pick clearly isn't the ramp test (e.g., duration under 10 min, or the user says "it was the 2nd one").

### 3. Run the analysis

```bash
uv run ${CLAUDE_PLUGIN_ROOT}/skills/hrv-ramp-test/scripts/analyze_ramp.py \
  --db <path-to-DB.sqlite> \
  --out ~/Documents/hrv_ramp_analysis/<YYYY-MM-DD>
```

Pick a dated output directory so successive tests don't overwrite each other. If the user didn't ask for a specific location, default to `~/Documents/hrv_ramp_analysis/<YYYY-MM-DD>/` using today's date.

The script writes a JSON summary to stdout containing `aet_hr`, `vt1_hr`, `mid_hr`, `vt2_hr`, their `_method` fields (`interpolated` / `extrapolated` / `not reached`), `hr_max`, `n_windows`, and the list of output files. **Parse the JSON to present results** — don't re-read the markdown file yet.

### 4. Summarize the thresholds inline

Report the four thresholds as a small table. Call out any whose method is `extrapolated` — that means the α1 value never actually crossed the target in the 2-min windowed series, and the HR was inferred from a linear fit on the ascending ramp:

> **VT2 method = extrapolated**: The α1=0.50 crossing was not cleanly observed in the 2-min sliding windows. This usually means the peak effort was too brief to produce a full sub-0.50 window, even though the real-time display (shorter effective window) may have shown dips below 0.50. The value reported is clamped to HRmax.

### 5. Show the 5-zone table

Read `zone_table.md` from the output directory and render its table inline. The zones are:

| Zone | α1 band | What it is |
|---|---|---|
| Z1 – Recovery | > 1.0 | below AeT, no aerobic stimulus |
| Z2 – Aerobic base | 1.0 → 0.75 | true Seiler Z2 (fat-ox / mitochondrial) |
| Z3 – Tempo | 0.75 → 0.60 | moderate / "grey zone" |
| Z4 – Threshold | 0.60 → 0.50 | LT2 / VT2 approach |
| Z5 – VO2max | < 0.50 | above VT2 |

### 6. Point to the plots

Reference the two PNG files so the user can open them:

- `crossplot_hr_alpha1.png` — HR vs α1 scatter, color-coded by time, with VT1/VT2 reference lines. Use this to visually verify the crossings.
- `timeseries_hr_alpha1.png` — dual-axis HR + α1 over time, with HRV Logger event markers (diamond-button presses) as vertical lines.

### 7. Interpret the result

A few interpretive rules that apply every time:

- **If AeT > 145 bpm**: casual walks under ~140 bpm are below the aerobic threshold and provide no training stimulus. Recommend walking with enough hills/pace to sit in the Z2 band (AeT → VT1) for the user's target duration.
- **If VT2 is extrapolated and above observed HRmax**: the test didn't push hard enough at the top. Suggest a next test with a steeper ramp above HR 150 and a longer held peak.
- **If VT1 is unexpectedly high (≥90% HRmax)** for the user's age/training history: either the ramp stayed too long in sub-threshold stages (delayed α1 drop) or the user is genuinely very aerobically fit. Flag the observation and suggest a shorter-stage follow-up.
- **If a prior test was mentioned**: diff the thresholds and report which ones moved.

## Runtime requirements

- **`uv`** (`brew install uv` on macOS) — the script is a PEP 723 inline-dependencies script, so `uv run` auto-installs numpy/pandas/matplotlib on first use. No pip install dance, no venv management.
- **Python 3.11+** — uv will fetch a suitable interpreter if needed.

## HRV Logger schema reference

Core Data SQLite. Relevant tables:

- `ZRECORDING` — one row per recording (`Z_PK`, `ZDATE`, `ZNAME`). The script joins RR intervals via `ZRRINTERVAL.Z3RECRRINTERVALS = ZRECORDING.Z_PK`.
- `ZRRINTERVAL` — raw beat-to-beat intervals (`ZTIMESTAMP` in Core Data reference seconds, `ZVALUE` in ms).
- `ZEVENT` — diamond-button event markers (`ZNOTE` = user's typed label, `ZTIMESTAMP`).
- `ZFEATURE` — app-computed 2-min windows. Contains SDNN, RMSSD, PNN50, LF, HF, LFHF, AVNN. **Does not contain DFA α1** — that's why this skill computes α1 from raw RR. `ZOTHER` is the artifact count, not α1.

Timestamps use the Core Data epoch (seconds since 2001-01-01 UTC); add 978307200 to convert to unix time.

## Troubleshooting

- **`Database not found`** — user didn't copy the file, or copied it to a non-default location. Ask for the path.
- **Empty or tiny recording (< 300 beats)** — the `.wal` sibling was left behind on iOS. Ask the user to re-export all three `DB.sqlite*` files together.
- **`database is locked`** — HRV Logger is still running and holding the DB. Ask the user to force-quit the app and retry.
- **Auto-pick grabbed the wrong recording** — the user probably has a morning readiness reading newer than the ramp test. Re-run with `--recording <PK>` using the correct PK from the `--list` output.
- **VT1 and VT2 are identical** — the test was too short; α1 fell from >0.75 to <0.50 in fewer than two windows. Retry with a gentler ramp or longer stages so the descent is captured.

## Output files

| File | What it is |
|---|---|
| `zone_table.md` | Human-readable thresholds + zone table |
| `zone_table.csv` | Machine-readable zones (for importing to a training log) |
| `windowed_features.csv` | Per-window HR, α1, beat count — useful for custom plots or time-tracking |
| `crossplot_hr_alpha1.png` | HR vs α1 scatter with VT1/VT2 lines |
| `timeseries_hr_alpha1.png` | Dual-axis HR + α1 with event markers |
