#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "pandas", "matplotlib"]
# ///
"""
DFA alpha1 analysis of a graded ramp test recorded with HRV Logger (Marco Altini).

Reads the HRV Logger Core Data SQLite bundle (DB.sqlite + sibling
-shm/-wal files), pulls raw RR intervals for one recording, computes DFA α1
in sliding 2-min windows, locates AeT / VT1 / MID / VT2 crossings, and writes
plots + a 5-zone HR table to an output directory.

Usage
-----
  analyze_ramp.py --list                      # JSON list of recordings
  analyze_ramp.py                             # analyze most recent recording
  analyze_ramp.py --recording 3 --out /tmp/x  # analyze specific recording
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt


# ---------- constants ----------------------------------------------------

DEFAULT_DB = Path.home() / "Downloads" / "DB.sqlite"
DEFAULT_OUT = Path.cwd() / "hrv_ramp_analysis"

WINDOW_SEC_DEFAULT = 120.0
STRIDE_SEC_DEFAULT = 60.0
PCT_THRESH_DEFAULT = 0.25
MIN_BEATS_PER_WIN = 60
MIN_BEATS_RECORDING = 300

DFA_SCALE_MIN = 4
DFA_SCALE_MAX = 16

AET_ALPHA = 1.00     # Z1/Z2 (aerobic threshold)
VT1_ALPHA = 0.75     # Z2/Z3 (1st ventilatory threshold)
MID_ALPHA = 0.60     # Z3/Z4
VT2_ALPHA = 0.50     # Z4/Z5 (2nd ventilatory threshold)

CORE_DATA_EPOCH_OFFSET = 978307200.0   # 2001-01-01 UTC -> unix


# ---------- load ----------------------------------------------------------

def list_recordings(db_path: Path) -> list[dict]:
    con = sqlite3.connect(db_path)
    try:
        recs = pd.read_sql_query(
            "SELECT Z_PK, ZDATE, ZNAME FROM ZRECORDING ORDER BY ZDATE", con,
        )
        counts = pd.read_sql_query(
            "SELECT Z3RECRRINTERVALS AS pk, COUNT(*) AS n, "
            "MIN(ZTIMESTAMP) AS t0, MAX(ZTIMESTAMP) AS t1 "
            "FROM ZRRINTERVAL GROUP BY Z3RECRRINTERVALS", con,
        )
    finally:
        con.close()

    counts = counts.set_index("pk")
    out = []
    for _, r in recs.iterrows():
        pk = int(r["Z_PK"])
        info = {
            "pk": pk,
            "name": r["ZNAME"] or "",
            "date_utc": pd.to_datetime(
                r["ZDATE"] + CORE_DATA_EPOCH_OFFSET, unit="s", utc=True,
            ).isoformat(),
            "n_beats": int(counts.loc[pk, "n"]) if pk in counts.index else 0,
            "duration_min": (
                float(counts.loc[pk, "t1"] - counts.loc[pk, "t0"]) / 60.0
                if pk in counts.index else 0.0
            ),
        }
        out.append(info)
    return out


def pick_recording(recs: list[dict]) -> int:
    """Auto-pick: most recent recording by date."""
    if not recs:
        raise SystemExit("No recordings found in the database.")
    return sorted(recs, key=lambda r: r["date_utc"])[-1]["pk"]


def load_recording(db_path: Path, pk: int):
    con = sqlite3.connect(db_path)
    try:
        rr = pd.read_sql_query(
            "SELECT ZTIMESTAMP AS t, ZVALUE AS rr_ms "
            "FROM ZRRINTERVAL WHERE Z3RECRRINTERVALS=? ORDER BY ZTIMESTAMP",
            con, params=(pk,),
        )
        ev = pd.read_sql_query(
            "SELECT ZTIMESTAMP AS t, ZNOTE AS note "
            "FROM ZEVENT WHERE Z3RECEVENTS=? ORDER BY ZTIMESTAMP",
            con, params=(pk,),
        )
    finally:
        con.close()

    if len(rr) < MIN_BEATS_RECORDING:
        raise SystemExit(
            f"Recording {pk} has only {len(rr)} RR intervals "
            f"(< {MIN_BEATS_RECORDING}); too short for DFA α1 analysis."
        )

    t0 = rr["t"].iloc[0]
    rr["t_rel"] = rr["t"] - t0
    ev["t_rel"] = ev["t"] - t0
    start_wall = pd.to_datetime(t0 + CORE_DATA_EPOCH_OFFSET, unit="s", utc=True)
    return rr, ev, start_wall


# ---------- artifact correction ------------------------------------------

def clean_rr(rr_ms: np.ndarray, pct_thresh: float) -> np.ndarray:
    """
    Drop physiologically impossible beats and iteratively drop beats that
    deviate more than `pct_thresh` from a local (5-beat) median. Mirrors
    the spirit of Altini's 'Workout' artifact correction: aggressive enough
    to salvage high-HR segments without nuking real variability.
    """
    x = np.asarray(rr_ms, dtype=float).copy()
    x[(x < 300) | (x > 2000)] = np.nan

    for _ in range(3):
        s = pd.Series(x)
        med = s.rolling(5, center=True, min_periods=3).median()
        dev = (s - med).abs() / med
        bad = dev > pct_thresh
        if not bad.any():
            break
        x[bad.values] = np.nan

    return x[~np.isnan(x)]


# ---------- DFA alpha1 ----------------------------------------------------

def dfa_alpha1(rr: np.ndarray,
               scale_min: int = DFA_SCALE_MIN,
               scale_max: int = DFA_SCALE_MAX) -> float:
    rr = np.asarray(rr, dtype=float)
    n_total = len(rr)
    if n_total < scale_max * 4:
        return np.nan

    y = np.cumsum(rr - rr.mean())
    scales = np.arange(scale_min, scale_max + 1)
    F = np.full(len(scales), np.nan)

    for i, n in enumerate(scales):
        nb = n_total // n
        if nb < 4:
            continue
        segs = y[: nb * n].reshape(nb, n)
        x = np.arange(n)
        x_mean = x.mean()
        x_var = ((x - x_mean) ** 2).sum()
        seg_mean = segs.mean(axis=1, keepdims=True)
        cov = ((segs - seg_mean) * (x - x_mean)).sum(axis=1) / x_var
        intercept = seg_mean.squeeze() - cov * x_mean
        trend = np.outer(cov, x) + intercept[:, None]
        resid = segs - trend
        F[i] = np.sqrt((resid ** 2).mean())

    mask = np.isfinite(F) & (F > 0)
    if mask.sum() < 4:
        return np.nan
    slope, _ = np.polyfit(np.log(scales[mask]), np.log(F[mask]), 1)
    return float(slope)


# ---------- sliding-window feature extraction ----------------------------

def rolling_features(rr_df: pd.DataFrame,
                     window_sec: float,
                     stride_sec: float,
                     pct_thresh: float) -> pd.DataFrame:
    """Sliding windows anchored to t_rel=0. Artifact correction is applied
    per-window so that a burst of bad beats doesn't drag a neighboring window."""
    t_end = rr_df["t_rel"].max()
    centers = np.arange(window_sec / 2, t_end - window_sec / 2 + 1, stride_sec)

    rows = []
    t_arr = rr_df["t_rel"].to_numpy()
    rr_arr = rr_df["rr_ms"].to_numpy()

    for c in centers:
        lo, hi = c - window_sec / 2, c + window_sec / 2
        mask = (t_arr >= lo) & (t_arr < hi)
        raw = rr_arr[mask]
        if raw.size < MIN_BEATS_PER_WIN:
            continue
        clean = clean_rr(raw, pct_thresh=pct_thresh)
        if clean.size < MIN_BEATS_PER_WIN:
            continue
        rows.append({
            "t_center": c,
            "t_min": c / 60.0,
            "hr_bpm": 60000.0 / clean.mean(),
            "alpha1": dfa_alpha1(clean),
            "n_beats": clean.size,
            "n_raw": raw.size,
        })
    return pd.DataFrame(rows)


# ---------- threshold detection ------------------------------------------

def crossing_hr(feat: pd.DataFrame, alpha_target: float):
    """
    First downward crossing of alpha1 through `alpha_target`, linearly
    interpolated on HR. If never crossed, extrapolate from the ascending
    ramp (HR >= 150) and mark the result 'extrapolated'.
    """
    a = feat["alpha1"].to_numpy()
    h = feat["hr_bpm"].to_numpy()
    for i in range(1, len(a)):
        if np.isnan(a[i - 1]) or np.isnan(a[i]):
            continue
        if a[i - 1] >= alpha_target and a[i] < alpha_target:
            frac = (a[i - 1] - alpha_target) / (a[i - 1] - a[i])
            return float(h[i - 1] + frac * (h[i] - h[i - 1])), "interpolated"

    if len(h) == 0:
        return None, "not reached"
    peak_idx = int(np.nanargmax(h))
    idx = np.arange(len(h))
    mask = (idx <= peak_idx) & (h >= 150) & np.isfinite(a)
    if mask.sum() >= 3:
        slope, intercept = np.polyfit(h[mask], a[mask], 1)
        if slope < 0:
            return float((alpha_target - intercept) / slope), "extrapolated"
    return None, "not reached"


# ---------- plots ---------------------------------------------------------

def plot_crossplot(feat: pd.DataFrame, vt1_hr, vt2_hr, path: Path):
    fig, ax = plt.subplots(figsize=(8, 6))
    sc = ax.scatter(feat["hr_bpm"], feat["alpha1"],
                    c=feat["t_min"], cmap="viridis", s=60,
                    edgecolor="k", linewidth=0.4, zorder=3)
    ax.plot(feat["hr_bpm"], feat["alpha1"], color="gray",
            alpha=0.35, lw=0.8, zorder=2)

    ax.axhline(VT1_ALPHA, color="tab:orange", ls="--", lw=1.2,
               label=f"VT1 (α1={VT1_ALPHA})")
    ax.axhline(VT2_ALPHA, color="tab:red", ls="--", lw=1.2,
               label=f"VT2 (α1={VT2_ALPHA})")
    if vt1_hr is not None:
        ax.axvline(vt1_hr, color="tab:orange", ls=":", lw=1.0)
        ax.text(vt1_hr, ax.get_ylim()[1] * 0.95, f" VT1 ≈ {vt1_hr:.0f} bpm",
                color="tab:orange", va="top")
    if vt2_hr is not None:
        ax.axvline(vt2_hr, color="tab:red", ls=":", lw=1.0)
        ax.text(vt2_hr, ax.get_ylim()[1] * 0.85, f" VT2 ≈ {vt2_hr:.0f} bpm",
                color="tab:red", va="top")

    plt.colorbar(sc, ax=ax, label="time into recording (min)")
    ax.set_xlabel("Heart rate (bpm)")
    ax.set_ylabel("DFA α1")
    ax.set_title("Ramp test: HR vs DFA α1")
    ax.grid(alpha=0.3)
    ax.legend(loc="lower left")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_timeseries(feat: pd.DataFrame, ev: pd.DataFrame, path: Path):
    fig, ax1 = plt.subplots(figsize=(10, 5))
    ax1.plot(feat["t_min"], feat["hr_bpm"], color="tab:red",
             marker="o", lw=1.4, label="HR (bpm)")
    ax1.set_xlabel("Time into recording (min)")
    ax1.set_ylabel("HR (bpm)", color="tab:red")
    ax1.tick_params(axis="y", labelcolor="tab:red")
    ax1.grid(alpha=0.3)

    ax2 = ax1.twinx()
    ax2.plot(feat["t_min"], feat["alpha1"], color="tab:blue",
             marker="s", lw=1.4, label="DFA α1")
    ax2.axhline(VT1_ALPHA, color="tab:orange", ls="--", lw=1.0)
    ax2.axhline(VT2_ALPHA, color="tab:purple", ls="--", lw=1.0)
    ax2.set_ylabel("DFA α1", color="tab:blue")
    ax2.tick_params(axis="y", labelcolor="tab:blue")

    for _, row in ev.iterrows():
        t_min = row["t_rel"] / 60.0
        ax1.axvline(t_min, color="k", ls=":", alpha=0.5, lw=0.8)
        ax1.text(t_min, ax1.get_ylim()[1], f" {row['note']}",
                 rotation=90, va="top", ha="left",
                 fontsize=7, color="k", alpha=0.7)

    ax1.set_title("Ramp test time series (HR + DFA α1)")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


# ---------- zone table ----------------------------------------------------

def zone_table(aet, vt1, mid, vt2) -> pd.DataFrame:
    rows = [
        ("Z1 – Recovery",      f"< {round(aet)}",
         "α1 > 1.0 · sub-AeT · too easy for an aerobic stimulus"),
        ("Z2 – Aerobic base",  f"{round(aet)}–{round(vt1)}",
         "α1 ≈ 1.0→0.75 · true Seiler Z2 · fat-ox, mitochondrial"),
        ("Z3 – Tempo",         f"{round(vt1)}–{round(mid)}",
         "α1 ≈ 0.75→0.60 · moderate / 'grey zone'"),
        ("Z4 – Threshold",     f"{round(mid)}–{round(vt2)}",
         "α1 ≈ 0.60→0.50 · LT2 / VT2 approach"),
        ("Z5 – VO2max",        f"> {round(vt2)}",
         "α1 < 0.50 · above VT2, maximal aerobic / anaerobic"),
    ]
    return pd.DataFrame(rows, columns=["zone", "hr_bpm", "description"])


def write_zone_outputs(out_dir: Path, start_wall, aet, vt1, mid, vt2,
                       hrmax, feat, methods):
    zt = zone_table(aet, vt1, mid, vt2)
    zt.to_csv(out_dir / "zone_table.csv", index=False)

    def fmt(hr, method):
        if hr is None:
            return "not reached"
        tag = "" if method == "interpolated" else " _(extrapolated; outside observed HR)_"
        return f"{hr:.0f} bpm{tag}"

    md = [
        "# Personalized HR Zones — Graded Ramp Test",
        "",
        f"- **Date of test**: {start_wall:%Y-%m-%d %H:%M} UTC",
        f"- **HRmax observed (window-avg)**: {hrmax:.0f} bpm",
        f"- **AeT (α1 = 1.00)**: {fmt(aet, methods['aet'])}",
        f"- **VT1 (α1 = 0.75)**: {fmt(vt1, methods['vt1'])}",
        f"- **MID (α1 = 0.60)**: {fmt(mid, methods['mid'])}",
        f"- **VT2 (α1 = 0.50)**: {fmt(vt2, methods['vt2'])}",
        "",
        "## Zones",
        "",
        "| Zone | HR (bpm) | Notes |",
        "|---|---|---|",
    ]
    for _, r in zt.iterrows():
        md.append(f"| {r['zone']} | {r['hr_bpm']} | {r['description']} |")
    md += [
        "",
        "## Computation notes",
        "",
        f"- Sliding 2-min windows, 1-min stride ({len(feat)} points).",
        "- Artifact correction: physiological gate (300–2000 ms) plus "
        "iterative 5-beat median filter at 25% tolerance (applied per window).",
        "- DFA α1 computed over scales 4–16 beats, linear detrend per box.",
        "- VT1/VT2 HR found by linear interpolation of the first window "
        "where α1 crosses the threshold downward.",
    ]
    (out_dir / "zone_table.md").write_text("\n".join(md))


# ---------- CLI ----------------------------------------------------------

def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--db", type=Path, default=DEFAULT_DB,
                   help=f"Path to HRV Logger DB.sqlite (default: {DEFAULT_DB})")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT,
                   help=f"Output directory (default: {DEFAULT_OUT})")
    p.add_argument("--recording", type=int, default=None,
                   help="ZRECORDING.Z_PK to analyze (default: most recent)")
    p.add_argument("--list", action="store_true",
                   help="Print JSON list of recordings and exit")
    p.add_argument("--window", type=float, default=WINDOW_SEC_DEFAULT,
                   help=f"Window length in seconds (default: {WINDOW_SEC_DEFAULT})")
    p.add_argument("--stride", type=float, default=STRIDE_SEC_DEFAULT,
                   help=f"Window stride in seconds (default: {STRIDE_SEC_DEFAULT})")
    p.add_argument("--pct-thresh", type=float, default=PCT_THRESH_DEFAULT,
                   help=f"Artifact filter tolerance (default: {PCT_THRESH_DEFAULT})")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    if not args.db.exists():
        raise SystemExit(
            f"Database not found: {args.db}\n"
            "Export the HRV Logger DB via Files app and drop it "
            "(along with DB.sqlite-shm and DB.sqlite-wal) into that location."
        )

    if args.list:
        print(json.dumps(list_recordings(args.db), indent=2))
        return 0

    pk = args.recording
    if pk is None:
        pk = pick_recording(list_recordings(args.db))

    args.out.mkdir(parents=True, exist_ok=True)

    rr_df, ev_df, start_wall = load_recording(args.db, pk)
    print(f"Recording PK={pk}: {len(rr_df)} RR intervals · {len(ev_df)} events · "
          f"{rr_df['t_rel'].max()/60:.1f} min · start {start_wall}",
          file=sys.stderr)

    feat = rolling_features(rr_df, args.window, args.stride, args.pct_thresh)
    feat.to_csv(args.out / "windowed_features.csv", index=False)
    print(f"Features: {len(feat)} windows · "
          f"HR {feat['hr_bpm'].min():.0f}-{feat['hr_bpm'].max():.0f} bpm · "
          f"α1 {feat['alpha1'].min():.2f}-{feat['alpha1'].max():.2f}",
          file=sys.stderr)

    aet_hr, aet_method = crossing_hr(feat, AET_ALPHA)
    vt1_hr, vt1_method = crossing_hr(feat, VT1_ALPHA)
    mid_hr, mid_method = crossing_hr(feat, MID_ALPHA)
    vt2_hr, vt2_method = crossing_hr(feat, VT2_ALPHA)
    hrmax = float(feat["hr_bpm"].max())

    # clamp VT2/MID to <= HRmax so zone edges don't exceed observed physiology
    vt2_use = min(vt2_hr, hrmax) if vt2_hr is not None else hrmax
    if mid_hr is not None:
        mid_use = min(mid_hr, vt2_use - 1)
    else:
        mid_use = (vt1_hr + vt2_use) / 2 if vt1_hr is not None else vt2_use

    plot_crossplot(feat, vt1_hr, vt2_hr, args.out / "crossplot_hr_alpha1.png")
    plot_timeseries(feat, ev_df, args.out / "timeseries_hr_alpha1.png")
    write_zone_outputs(
        args.out, start_wall, aet_hr, vt1_hr, mid_use, vt2_use, hrmax, feat,
        methods={"aet": aet_method, "vt1": vt1_method,
                 "mid": mid_method, "vt2": vt2_method},
    )

    # machine-readable summary on stdout so the caller can parse it
    summary = {
        "recording_pk": pk,
        "start_utc": start_wall.isoformat(),
        "duration_min": float(rr_df["t_rel"].max() / 60),
        "n_windows": len(feat),
        "hr_max": hrmax,
        "aet_hr": aet_hr, "aet_method": aet_method,
        "vt1_hr": vt1_hr, "vt1_method": vt1_method,
        "mid_hr": mid_use, "mid_method": mid_method,
        "vt2_hr": vt2_use, "vt2_method": vt2_method,
        "out_dir": str(args.out),
        "files": sorted(str(p.name) for p in args.out.iterdir()),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
