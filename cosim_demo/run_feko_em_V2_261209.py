# -*- coding: utf-8 -*-
"""Module A (V2): Reuse feko-mcp's spacecraft_emc_enclosure recipe + Altair FEKO 2022.2
to solve a physically realistic 3-port satellite compute bay + GNSS L1 patch model:
  - Enclosure: 300 x 250 x 120 mm closed CFRP bay (sigma=20,000 S/m, 1.5 mm) with 95 x 14 mm top slot
  - Port 1 (Port1_ComputeCM): Common-mode strap between compute heatsink/PCB ground and bay floor
  - Port 2 (Port2_HarnessBond): Far-end power harness bonding return to chassis floor
  - Port 3 (Port3_GNSS_Patch): Exterior zenith-mounted resonant GNSS L1 microstrip patch (1575 MHz)
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict

import numpy as np
import skrf as rf

FEKO_MCP_ROOT = Path(os.environ.get("FEKO_MCP_ROOT", r"E:\feko-mcp"))
FEKO_HOME_DEFAULT = Path(os.environ.get("FEKO_HOME", r"C:\Program Files\Altair\2022.2\feko"))
DEFAULT_DEMO_DIR = Path(__file__).resolve().parent

if FEKO_MCP_ROOT.exists() and str(FEKO_MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(FEKO_MCP_ROOT))
os.environ.setdefault("FEKO_HOME", str(FEKO_HOME_DEFAULT))

import feko_mcp.server as fms  # noqa: E402


def run_feko_em_v2(
    demo_dir: Path | str = DEFAULT_DEMO_DIR,
    force_rerun: bool = False,
    patch_length_mm: float = 85.7,
    patch_feed_offset_mm: float = 14.5,
) -> Dict[str, object]:
    """Generate CADFEKO Lua via feko-mcp, solve with FEKO 2022.2 MoM, parse .out, and export .s3p."""
    demo_dir = Path(demo_dir)
    feko_dir = demo_dir / "feko_em_v2"
    csv_dir = feko_dir / "csv_export"
    feko_dir.mkdir(parents=True, exist_ok=True)
    csv_dir.mkdir(parents=True, exist_ok=True)

    model_name = "sat_enclosure_patch_V2_261209"
    lua_path = feko_dir / f"{model_name}.lua"
    out_path = feko_dir / f"{model_name}.out"
    s3p_path = demo_dir / "satellite_enclosure_patch_V2_261209.s3p"

    env_info = fms.validate_environment()
    if not env_info.get("valid"):
        raise RuntimeError(f"FEKO environment invalid: {env_info}")

    feko_home = Path(env_info["feko_home"])
    cadfeko_exe = feko_home / "bin" / "cadfeko.exe"
    if not cadfeko_exe.exists():
        raise FileNotFoundError(f"cadfeko.exe not found at {cadfeko_exe}")

    lua_script = fms.generate_spacecraft_emc_enclosure_script(
        model_name=model_name,
        bay_length_mm=300.0,
        bay_width_mm=250.0,
        bay_height_mm=120.0,
        slot_center_x_mm=122.5,
        slot_length_mm=95.0,
        slot_width_mm=14.0,
        harness_height_mm=25.0,
        wall_conductivity_s_per_m=20000.0,
        wall_thickness_mm=1.5,
        patch_center_x_mm=235.0,
        patch_length_mm=patch_length_mm,
        patch_width_mm=100.0,
        patch_height_mm=6.0,
        patch_feed_offset_mm=patch_feed_offset_mm,
        mesh_edge_length_mm=30.0,
        patch_mesh_edge_mm=12.0,
        wire_radius_mm=0.25,
        frequency_start_hz=1.2e9,
        frequency_stop_hz=1.95e9,
        frequency_points=31,
        solve=True,
    )
    lua_path.write_text(lua_script, encoding="utf-8")

    if force_rerun or not out_path.exists():
        for ext in (".cfx", ".pre", ".cfm", ".fek", ".out", ".bof", ".mat", ".str"):
            cand = feko_dir / f"{model_name}{ext}"
            if cand.exists():
                cand.unlink()

        proc = subprocess.run(
            [str(cadfeko_exe), "--non-interactive", "--run-script", str(lua_path)],
            cwd=str(feko_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"CADFEKO/FEKO exited with {proc.returncode}.\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )

    if not out_path.exists():
        raise FileNotFoundError(f"Expected FEKO output file not created: {out_path}")

    parsed = fms.parse_out_file(str(out_path))
    if not parsed.get("completed") or parsed.get("errors"):
        raise RuntimeError(f"FEKO solver did not complete cleanly: {parsed}")

    if csv_dir.exists():
        shutil.rmtree(csv_dir)
    csv_dir.mkdir(parents=True, exist_ok=True)
    fms.export_results_csv(str(out_path), str(csv_dir))
    sp_csv = csv_dir / "s_parameters.csv"

    by_freq: Dict[float, np.ndarray] = {}
    with sp_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            cfg = (row.get("Configuration") or "").strip()
            if cfg and cfg != "SParameter1":
                continue
            freq_hz = float(row["Frequency[Hz]"])
            src = int(row["SourcePort"])
            load = int(row["LoadPort"])
            if freq_hz not in by_freq:
                by_freq[freq_hz] = np.zeros((3, 3), dtype=complex)
            by_freq[freq_hz][load - 1, src - 1] = complex(float(row["S_Re"]), float(row["S_Im"]))

    freqs_sorted = np.array(sorted(by_freq.keys()), dtype=float)
    s_matrix = np.stack([by_freq[f] for f in freqs_sorted], axis=0)

    ntwk = rf.Network(
        frequency=rf.Frequency.from_f(freqs_sorted, unit="Hz"),
        s=s_matrix,
        z0=50.0,
        name="satellite_enclosure_patch_v2",
    )
    ntwk.comments = (
        "Altair FEKO 2022.2 MoM 3-port slotted CFRP compute-bay + resonant GNSS patch\n"
        "Port 1: Compute Heatsink CM Strap | Port 2: Harness Chassis Bond | Port 3: Exterior GNSS L1 Patch"
    )
    ntwk.write_touchstone(str(s3p_path), write_z0=False)

    reloaded = rf.Network(str(s3p_path))
    s33_db = 20.0 * np.log10(np.maximum(np.abs(reloaded.s[:, 2, 2]), 1e-15))
    idx_res = int(np.argmin(s33_db))
    idx_1575 = int(np.argmin(np.abs(freqs_sorted - 1.575e9)))
    s_1575 = reloaded.s[idx_1575]

    def _db(val: complex) -> float:
        return float(20.0 * np.log10(max(abs(val), 1e-15)))

    def _rel(p: Path) -> str:
        try:
            return p.relative_to(demo_dir).as_posix()
        except ValueError:
            return p.name

    return {
        "completed": bool(parsed.get("completed")),
        "errors": parsed.get("errors", []),
        "peak_memory_mb": parsed.get("peak_memory_mb"),
        "n_frequencies": int(len(freqs_sorted)),
        "freq_min_hz": float(freqs_sorted[0]),
        "freq_max_hz": float(freqs_sorted[-1]),
        "patch_length_mm": patch_length_mm,
        "patch_feed_offset_mm": patch_feed_offset_mm,
        "s3p_path": _rel(s3p_path),
        "out_path": _rel(out_path),
        "is_passive": bool(reloaded.is_passive()),
        "max_reciprocity_diff": float(np.max(np.abs(reloaded.s - np.transpose(reloaded.s, (0, 2, 1))))),
        "patch_resonance_freq_hz": float(freqs_sorted[idx_res]),
        "patch_min_S33_dB": float(s33_db[idx_res]),
        "f_check_hz": float(freqs_sorted[idx_1575]),
        "S11_dB_at_1575MHz": _db(s_1575[0, 0]),
        "S22_dB_at_1575MHz": _db(s_1575[1, 1]),
        "S33_dB_at_1575MHz": _db(s_1575[2, 2]),
        "S21_dB_at_1575MHz": _db(s_1575[1, 0]),
        "S32_dB_at_1575MHz": _db(s_1575[2, 1]),
        "S31_dB_at_1575MHz": _db(s_1575[2, 0]),
    }


if __name__ == "__main__":
    res = run_feko_em_v2(force_rerun=True)
    print(json.dumps(res, indent=2, ensure_ascii=False))
