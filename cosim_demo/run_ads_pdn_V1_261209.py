# -*- coding: utf-8 -*-
"""Module B: Reuse local Keysight ADS 2027 (hpeesofsim.exe) to simulate:
  1. PDN Baseline (VRM + PCB plane + Bulk + On-die, without local MLCC decoupling array)
  2. PDN Optimized (Baseline + 4-tier MLCC decoupling array)
  3. Common-Mode EMI Filter (CM choke + Pi Y-cap network with parasitics)

All netlists use .net extension and invoke hpeesofsim.exe headless with the
verified ADS 2027 environment variables from C:\\Users\\bw\\ads_filter_lab\\README.md.
"""

from __future__ import annotations

import csv
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

ADS_HOME_DEFAULT = Path(os.environ.get("HPEESOF_DIR", r"C:\Program Files\Keysight\ADS2027"))
DEFAULT_DEMO_DIR = Path(__file__).resolve().parent


def build_ads_env(ads_home: Path = ADS_HOME_DEFAULT) -> Dict[str, str]:
    """Construct the subprocess environment required by ADS 2027 hpeesofsim.exe."""
    env = os.environ.copy()
    hpeesof_dir = str(ads_home)
    simarch = "win32_64"
    env["HPEESOF_DIR"] = hpeesof_dir
    env["COMPL_DIR"] = hpeesof_dir
    env["SIMARCH"] = simarch
    env["TIBURON_HOME"] = str(ads_home / "tiburonda")
    ads_paths = [
        str(ads_home / "bin"),
        str(ads_home / "tools" / "python"),
        str(ads_home / "lib" / simarch),
        str(ads_home / "circuit" / f"lib.{simarch}"),
    ]
    env["PATH"] = os.pathsep.join(ads_paths) + os.pathsep + env.get("PATH", "")
    return env


def _sweep_block() -> str:
    """Valid ADS 2027 multi-decade SweepPlan block (10 kHz to 2.5 GHz)."""
    return """SweepVar="freq" SweepPlan="SP1_stim" OutputPlan="SP1_Output"
SweepPlan: SP1_stim Start=10e3 Hz Stop=100e3 Hz Dec=80
SweepPlan: SP1_stim2 Start=100e3 Hz Stop=1e6 Hz Dec=80
SweepPlan: SP1_stim3 Start=1e6 Hz Stop=10e6 Hz Dec=80
SweepPlan: SP1_stim4 Start=10e6 Hz Stop=100e6 Hz Dec=80
SweepPlan: SP1_stim5 Start=100e6 Hz Stop=2.5e9 Hz Step=5e6 Hz
OutputPlan:SP1_Output Type="Output" UseEquationNestLevel=yes EquationNestLevel=2 \\
UseSavedEquationNestLevel=yes SavedEquationNestLevel=2"""


def write_pdn_baseline_netlist(net_path: Path) -> None:
    """1-port PDN Baseline netlist: VRM + PCB plane + Bulk (2x470uF) + On-die (400nF)."""
    content = """Options ResourceUsage=yes UseNutmegFormat=no ASCII_Rawfile=yes TopDesignName="PDN_lib:PDN_Baseline:schematic"
; VRM + PCB plane branch
R:R_vrm pdn n_vrm R=0.8 mOhm
L:L_vrm n_vrm 0 L=20.5 nH
; Bulk capacitor bank (2x 470 uF equivalent)
C:C_bulk pdn n_bulk1 C=940 uF
R:R_bulk n_bulk1 n_bulk2 R=6.0 mOhm
L:L_bulk n_bulk2 0 L=2.0 nH
; On-die capacitance
C:C_die pdn n_die1 C=400 nF
R:R_die n_die1 n_die2 R=8.0 mOhm
L:L_die n_die2 0 L=0.06 nH

Port:Term1 pdn 0 Num=1 Z=50 Ohm
S_Param:SP1 CalcS=yes CalcY=no CalcZ=yes GroupDelayAperture=1e-4 FreqConversion=no \\
FreqConversionPort=1 StatusLevel=2 CalcNoise=no SortNoise=0 BandwidthForNoise=1.0 Hz DevOpPtLevel=0 \\
SweepVar="freq" SweepPlan="SP1_stim" OutputPlan="SP1_Output"
SweepPlan: SP1_stim Start=10e3 Hz Stop=2.5e9 Hz Dec=80
OutputPlan:SP1_Output Type="Output" UseEquationNestLevel=yes EquationNestLevel=2 \\
UseSavedEquationNestLevel=yes SavedEquationNestLevel=2
"""
    net_path.write_text(content, encoding="utf-8")


def write_pdn_optimized_netlist(net_path: Path) -> None:
    """1-port PDN Optimized netlist: Low-inductance VRM + Bulk + 4-tier MLCC + package/on-die array."""
    content = """Options ResourceUsage=yes UseNutmegFormat=no ASCII_Rawfile=yes TopDesignName="PDN_lib:PDN_Optimized:schematic"
; Low-inductance multiphase VRM + solid power plane (R=0.5 mOhm, L=5.0 nH)
R:R_vrm pdn n_vrm R=0.5 mOhm
L:L_vrm n_vrm 0 L=5.0 nH
; High-density polymer bulk bank (4x 470 uF low-ESR polymer, total 1880 uF, ESR=1.5 mOhm, ESL=0.45 nH)
C:C_bulk pdn n_bulk1 C=1880 uF
R:R_bulk n_bulk1 n_bulk2 R=1.5 mOhm
L:L_bulk n_bulk2 0 L=0.45 nH
; Tier 1 MLCC: 36x 22 uF (ESR=3 mOhm/36, ESL=0.45 nH/36)
C:C_t1 pdn n_t1a C=792 uF
R:R_t1 n_t1a n_t1b R=0.083 mOhm
L:L_t1 n_t1b 0 L=0.0125 nH
; Tier 2 MLCC: 64x 1 uF (ESR=5 mOhm/64, ESL=0.28 nH/64)
C:C_t2 pdn n_t2a C=64 uF
R:R_t2 n_t2a n_t2b R=0.078 mOhm
L:L_t2 n_t2b 0 L=0.0044 nH
; Tier 3 MLCC: 120x 100 nF (ESR=10 mOhm/120, ESL=0.18 nH/120)
C:C_t3 pdn n_t3a C=12 uF
R:R_t3 n_t3a n_t3b R=0.083 mOhm
L:L_t3 n_t3b 0 L=0.0015 nH
; Tier 4 MLCC: 160x 10 nF (ESR=15 mOhm/160, ESL=0.12 nH/160)
C:C_t4 pdn n_t4a C=1.6 uF
R:R_t4 n_t4a n_t4b R=0.094 mOhm
L:L_t4 n_t4b 0 L=0.00075 nH
; Enhanced On-die + Package MIM decoupling (4 uF, ESR=1.2 mOhm, ESL=0.002 nH)
C:C_die pdn n_die1 C=4 uF
R:R_die n_die1 n_die2 R=1.2 mOhm
L:L_die n_die2 0 L=0.002 nH

Port:Term1 pdn 0 Num=1 Z=50 Ohm
S_Param:SP1 CalcS=yes CalcY=no CalcZ=yes GroupDelayAperture=1e-4 FreqConversion=no \\
FreqConversionPort=1 StatusLevel=2 CalcNoise=no SortNoise=0 BandwidthForNoise=1.0 Hz DevOpPtLevel=0 \\
SweepVar="freq" SweepPlan="SP1_stim" OutputPlan="SP1_Output"
SweepPlan: SP1_stim Start=10e3 Hz Stop=2.5e9 Hz Dec=80
OutputPlan:SP1_Output Type="Output" UseEquationNestLevel=yes EquationNestLevel=2 \\
UseSavedEquationNestLevel=yes SavedEquationNestLevel=2
"""
    net_path.write_text(content, encoding="utf-8")


def write_cm_filter_netlist(net_path: Path) -> None:
    """2-port Common-Mode Choke + Pi Y-cap EMI filter netlist with RF parasitics."""
    content = """Options ResourceUsage=yes UseNutmegFormat=no ASCII_Rawfile=yes TopDesignName="PDN_lib:CM_Filter:schematic"
; Input Y-cap branch (2.2 nF with ESL=0.45 nH, ESR=0.15 Ohm)
C:Cy1 in n_y1a C=2.2 nF
R:Ry1 n_y1a n_y1b R=0.15 Ohm
L:Ly1 n_y1b 0 L=0.45 nH

; Common-mode choke series branch (2.2 uH // R_core=1200 Ohm // C_p=0.6 pF)
L:Lcm in out L=2.2 uH
R:Rcore in out R=1200 Ohm
C:Cp in out C=0.6 pF

; Output Y-cap branch (2.2 nF with ESL=0.45 nH, ESR=0.15 Ohm)
C:Cy2 out n_y2a C=2.2 nF
R:Ry2 n_y2a n_y2b R=0.15 Ohm
L:Ly2 n_y2b 0 L=0.45 nH

Port:Term1 in 0 Num=1 Z=50 Ohm
Port:Term2 out 0 Num=2 Z=50 Ohm
S_Param:SP1 CalcS=yes CalcY=no CalcZ=no GroupDelayAperture=1e-4 FreqConversion=no \\
FreqConversionPort=1 StatusLevel=2 CalcNoise=no SortNoise=0 BandwidthForNoise=1.0 Hz DevOpPtLevel=0 \\
SweepVar="freq" SweepPlan="SP1_stim" OutputPlan="SP1_Output"
SweepPlan: SP1_stim Start=10e3 Hz Stop=2.5e9 Hz Dec=80
OutputPlan:SP1_Output Type="Output" UseEquationNestLevel=yes EquationNestLevel=2 \\
UseSavedEquationNestLevel=yes SavedEquationNestLevel=2
"""
    net_path.write_text(content, encoding="utf-8")


def parse_ads_raw(raw_path: Path) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
    """Parse Keysight ADS MDS ASCII .raw output file into frequency and complex arrays."""
    lines = raw_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    i = 0
    nvars = None
    varnames: List[str] = []
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("No. Variables:"):
            nvars = int(ln.split(":")[1])
        elif ln.startswith("Variables:"):
            varnames.append(ln.split(":")[1].split()[1])
            j = i + 1
            while nvars is not None and len(varnames) < nvars:
                varnames.append(lines[j].split()[1])
                j += 1
            i = j
            continue
        elif ln.startswith("Values:"):
            i += 1
            break
        i += 1

    if not varnames:
        raise RuntimeError(f"Failed to parse variables from ADS raw file: {raw_path}")

    pts: List[Dict[str, complex]] = []
    cur: Dict[str, complex] = {}
    while i < len(lines):
        ln = lines[i].strip()
        if ln:
            first = ln.split()
            if len(first) >= 2 and re.match(r"^\d+$", first[0]):
                if cur:
                    pts.append(cur)
                cur = {}
                r, im = first[1].split(",")
                cur[varnames[0]] = complex(float(r), float(im))
                for k in range(1, len(varnames)):
                    i += 1
                    r, im = lines[i].strip().split(",")
                    cur[varnames[k]] = complex(float(r), float(im))
        i += 1
    if cur:
        pts.append(cur)

    freqs = np.array([p["freq"].real for p in pts], dtype=float)
    data = {
        name: np.array([p[name] for p in pts], dtype=complex)
        for name in varnames
        if name != "freq"
    }
    return freqs, data


def _analytical_parallel_rlc(freqs: np.ndarray, branches: List[Tuple[float, float, float]]) -> np.ndarray:
    """Analytical parallel RLC impedance Z(f) for cross-checking ADS 2027 results.
    Each branch is (R_ohm, L_H, C_F); use C=None for RL-only branch.
    """
    w = 2.0 * np.pi * freqs
    y_total = np.zeros_like(freqs, dtype=complex)
    for r_val, l_val, c_val in branches:
        z_b = r_val + 1j * w * l_val
        if c_val is not None:
            z_b = z_b + 1.0 / (1j * w * c_val)
        y_total += 1.0 / z_b
    return 1.0 / y_total


def run_ads_pdn_suite(
    demo_dir: Path | str = DEFAULT_DEMO_DIR,
    ads_home: Path = ADS_HOME_DEFAULT,
) -> Dict[str, object]:
    """Generate netlists, run hpeesofsim.exe, parse .raw, cross-check, and save CSVs."""
    demo_dir = Path(demo_dir)
    ads_dir = demo_dir / "ads_pdn"
    ads_dir.mkdir(parents=True, exist_ok=True)

    hpeesofsim = ads_home / "bin" / "hpeesofsim.exe"
    if not hpeesofsim.exists():
        raise FileNotFoundError(f"hpeesofsim.exe not found at {hpeesofsim}")

    env = build_ads_env(ads_home)

    jobs = [
        ("pdn_baseline_V1_261209", write_pdn_baseline_netlist),
        ("pdn_optimized_V1_261209", write_pdn_optimized_netlist),
        ("cm_filter_V1_261209", write_cm_filter_netlist),
    ]

    parsed_results: Dict[str, Tuple[np.ndarray, Dict[str, np.ndarray]]] = {}
    ads_version_line = ""

    for stem, writer in jobs:
        net_path = ads_dir / f"{stem}.net"
        raw_path = ads_dir / f"{stem}.net.raw"
        writer(net_path)

        proc = subprocess.run(
            [str(hpeesofsim), "-r", raw_path.name, net_path.name],
            cwd=str(ads_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"hpeesofsim failed for {net_path.name} (rc={proc.returncode}).\n"
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        if not raw_path.exists():
            raise FileNotFoundError(f"ADS raw output missing: {raw_path}")

        if not ads_version_line:
            for ln in proc.stdout.splitlines():
                if "HPEESOFSIM" in ln.upper() or "ADS" in ln.upper() or "VERSION" in ln.upper():
                    ads_version_line = ln.strip()
                    break

        freqs, data = parse_ads_raw(raw_path)
        parsed_results[stem] = (freqs, data)

        # Save clean CSV copy
        csv_path = ads_dir / f"{stem}_results.csv"
        cols = list(data.keys())
        with csv_path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            header = ["freq_Hz"]
            for c in cols:
                header.extend([f"{c}_re", f"{c}_im", f"{c}_mag"])
            w.writerow(header)
            for idx in range(len(freqs)):
                row = [f"{freqs[idx]:.10g}"]
                for c in cols:
                    val = data[c][idx]
                    row.extend([f"{val.real:.10g}", f"{val.imag:.10g}", f"{abs(val):.10g}"])
                w.writerow(row)

    # Analytical cross-check for Baseline and Optimized PDN Z[1,1]
    f_base, d_base = parsed_results["pdn_baseline_V1_261209"]
    z_base_ads = d_base["Z[1,1]"]
    z_base_ana = _analytical_parallel_rlc(
        f_base,
        [
            (0.8e-3, 20.5e-9, None),
            (6.0e-3, 2.0e-9, 940e-6),
            (8.0e-3, 0.06e-9, 400e-9),
        ],
    )
    rel_err_base = float(np.max(np.abs(z_base_ads - z_base_ana) / np.maximum(np.abs(z_base_ana), 1e-12)))

    f_opt, d_opt = parsed_results["pdn_optimized_V1_261209"]
    z_opt_ads = d_opt["Z[1,1]"]
    z_opt_ana = _analytical_parallel_rlc(
        f_opt,
        [
            (0.5e-3, 5.0e-9, None),
            (1.5e-3, 0.45e-9, 1880e-6),
            (0.083e-3, 0.0125e-9, 792e-6),
            (0.078e-3, 0.0044e-9, 64e-6),
            (0.083e-3, 0.0015e-9, 12e-6),
            (0.094e-3, 0.00075e-9, 1.6e-6),
            (1.2e-3, 0.002e-9, 4e-6),
        ],
    )
    rel_err_opt = float(np.max(np.abs(z_opt_ads - z_opt_ana) / np.maximum(np.abs(z_opt_ana), 1e-12)))

    f_cmf, d_cmf = parsed_results["cm_filter_V1_261209"]
    s21_cmf = d_cmf["S[2,1]"]
    idx_1575 = int(np.argmin(np.abs(f_cmf - 1.575e9)))
    cmf_s21_1575_db = float(20.0 * np.log10(max(abs(s21_cmf[idx_1575]), 1e-15)))

    summary = {
        "ads_version": ads_version_line or "Keysight ADS 2027 hpeesofsim",
        "ads_dir": "ads_pdn",
        "n_freq_points": int(len(f_base)),
        "freq_min_hz": float(f_base[0]),
        "freq_max_hz": float(f_base[-1]),
        "baseline_max_Z_ohm": float(np.max(np.abs(z_base_ads))),
        "baseline_max_Z_freq_hz": float(f_base[int(np.argmax(np.abs(z_base_ads)))]),
        "optimized_max_Z_ohm": float(np.max(np.abs(z_opt_ads))),
        "optimized_max_Z_freq_hz": float(f_opt[int(np.argmax(np.abs(z_opt_ads)))]),
        "analytical_rel_err_baseline": rel_err_base,
        "analytical_rel_err_optimized": rel_err_opt,
        "cmf_S21_dB_at_1575MHz": cmf_s21_1575_db,
    }
    return summary


if __name__ == "__main__":
    res = run_ads_pdn_suite()
    print(json.dumps(res, indent=2, ensure_ascii=False))
