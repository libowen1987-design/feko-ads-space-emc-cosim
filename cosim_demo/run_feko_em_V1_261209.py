# -*- coding: utf-8 -*-
"""Module A: Reuse local feko-mcp + Altair FEKO 2022.2 to extract a real 3-port
satellite compute-bay EM coupling network and export Touchstone .s3p.

Ports (Z0 = 50 Ohm):
  - Port 1 (Port1_ComputeNoise): Compute board power / high-speed CM source probe
  - Port 2 (Port2_ChassisCM): CFRP / radiator structural CM coupling path probe
  - Port 3 (Port3_GNSS_Rx): Sensitive GNSS L1 / TT&C receiver front-end probe
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
import skrf as rf

FEKO_MCP_ROOT = Path(os.environ.get("FEKO_MCP_ROOT", "feko-mcp"))
FEKO_HOME_DEFAULT = Path(os.environ.get("FEKO_HOME", r"C:\Program Files\Altair\2022.2\feko"))
DEFAULT_DEMO_DIR = Path(__file__).resolve().parent

if FEKO_MCP_ROOT.exists() and str(FEKO_MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(FEKO_MCP_ROOT))
os.environ.setdefault("FEKO_HOME", str(FEKO_HOME_DEFAULT))

import feko_mcp.server as fms  # noqa: E402


def run_feko_em_extraction(
    demo_dir: Path | str = DEFAULT_DEMO_DIR,
    force_rerun: bool = False,
) -> Dict[str, object]:
    """Generate CADFEKO Lua via feko-mcp, solve with FEKO 2022.2, parse .out, and write .s3p."""
    demo_dir = Path(demo_dir)
    feko_dir = demo_dir / "feko_em"
    csv_dir = feko_dir / "csv_export"
    feko_dir.mkdir(parents=True, exist_ok=True)
    csv_dir.mkdir(parents=True, exist_ok=True)

    model_name = "sat_bay_3port_V1_261209"
    lua_path = feko_dir / f"{model_name}.lua"
    out_path = feko_dir / f"{model_name}.out"
    s3p_path = demo_dir / "satellite_cavity_coupling_V1_261209.s3p"

    env_info = fms.validate_environment()
    if not env_info.get("valid"):
        raise RuntimeError(f"FEKO environment invalid: {env_info}")

    feko_home = Path(env_info["feko_home"])
    cadfeko_exe = feko_home / "bin" / "cadfeko.exe"
    if not cadfeko_exe.exists():
        raise FileNotFoundError(f"cadfeko.exe not found at {cadfeko_exe}")

    # Compact satellite payload bay geometry:
    # - PEC chassis/ground deck: 0.30 m x 0.25 m at z = 0.0 m
    # - Vertical PEC shielding baffle (polygon, offset 6 mm above deck): x = 0.16 m
    # - 3 vertical wire probes (60 mm tall, offset 8 mm above deck, wire ports at Middle)
    geometry_elements = [
        {
            "type": "rectangle",
            "label": "ChassisDeck",
            "corner_x": 0.0,
            "corner_y": 0.0,
            "corner_z": 0.0,
            "width": 0.30,
            "depth": 0.25,
        },
        {
            "type": "polygon",
            "label": "ShieldBaffle",
            "points": [
                [0.16, 0.02, 0.006],
                [0.16, 0.23, 0.006],
                [0.16, 0.23, 0.110],
                [0.16, 0.02, 0.110],
            ],
        },
        {
            "type": "line",
            "label": "Probe_ComputeNoise",
            "x1": 0.05,
            "y1": 0.125,
            "z1": 0.008,
            "x2": 0.05,
            "y2": 0.125,
            "z2": 0.068,
        },
        {
            "type": "line",
            "label": "Probe_ChassisCM",
            "x1": 0.13,
            "y1": 0.220,
            "z1": 0.008,
            "x2": 0.13,
            "y2": 0.220,
            "z2": 0.068,
        },
        {
            "type": "line",
            "label": "Probe_GNSS_Rx",
            "x1": 0.26,
            "y1": 0.125,
            "z1": 0.008,
            "x2": 0.26,
            "y2": 0.125,
            "z2": 0.068,
        },
    ]

    ports = [
        {
            "type": "wire",
            "label": "Port1_ComputeNoise",
            "wire_label": "Probe_ComputeNoise",
            "location": "Middle",
            "magnitude": 1.0,
            "phase": 0.0,
        },
        {
            "type": "wire",
            "label": "Port2_ChassisCM",
            "wire_label": "Probe_ChassisCM",
            "location": "Middle",
        },
        {
            "type": "wire",
            "label": "Port3_GNSS_Rx",
            "wire_label": "Probe_GNSS_Rx",
            "location": "Middle",
        },
    ]

    # 500 MHz to 2000 MHz, step 25 MHz -> 61 discrete points (includes 1575.0 MHz exactly)
    lua_script = fms.generate_model_script(
        model_name=model_name,
        frequency_start="5e8",
        frequency_stop="2e9",
        frequency_step="2.5e7",
        mesh_edge_length="0.035",
        wire_radius="0.001",
        solver="MoM",
        parallel_enabled=True,
        far_field_3d=False,
        s_parameters=True,
        surface_currents=False,
        geometry_elements=geometry_elements,
        ports=ports,
    )
    lua_path.write_text(lua_script, encoding="utf-8")

    if force_rerun or not out_path.exists():
        # Clean prior solver outputs if re-running
        for ext in (".cfx", ".pre", ".cfm", ".fek", ".out", ".bof", ".mat"):
            cand = feko_dir / f"{model_name}{ext}"
            if cand.exists():
                cand.unlink()

        cmd = [str(cadfeko_exe), "--non-interactive", "--run-script", str(lua_path)]
        proc = subprocess.run(
            cmd,
            cwd=str(feko_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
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

    # export_results_csv refuses to overwrite existing CSVs; clear csv_dir cleanly before exporting
    if csv_dir.exists():
        shutil.rmtree(csv_dir)
    csv_dir.mkdir(parents=True, exist_ok=True)
    export_info = fms.export_results_csv(str(out_path), str(csv_dir))

    sp_csv = csv_dir / "s_parameters.csv"
    if not sp_csv.exists():
        raise FileNotFoundError(f"s_parameters.csv missing after export: {export_info}")

    # Build 3x3 complex S-parameter tensor grouped by frequency (filter Configuration == 'SParameter1')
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
            re_val = float(row["S_Re"])
            im_val = float(row["S_Im"])
            if freq_hz not in by_freq:
                by_freq[freq_hz] = np.zeros((3, 3), dtype=complex)
            # Touchstone S[load-1, src-1] = b_load / a_src
            by_freq[freq_hz][load - 1, src - 1] = complex(re_val, im_val)

    freqs_sorted = np.array(sorted(by_freq.keys()), dtype=float)
    s_matrix = np.stack([by_freq[f] for f in freqs_sorted], axis=0)

    freq_obj = rf.Frequency.from_f(freqs_sorted, unit="Hz")
    ntwk = rf.Network(frequency=freq_obj, s=s_matrix, z0=50.0, name="satellite_cavity_coupling")
    ntwk.comments = (
        "Altair FEKO 2022.2 MoM 3-port S-parameters generated via feko-mcp\n"
        "Port 1: Compute Board Noise Probe | Port 2: Chassis/Radiator CM Probe | Port 3: GNSS Rx Probe"
    )
    ntwk.write_touchstone(str(s3p_path), write_z0=False)

    # Physical & sanity verification
    ntwk_reloaded = rf.Network(str(s3p_path))
    passive = bool(ntwk_reloaded.is_passive())
    reciprocal = bool(ntwk_reloaded.is_reciprocal())
    idx_1575 = int(np.argmin(np.abs(freqs_sorted - 1.575e9)))
    f_1575 = float(freqs_sorted[idx_1575])
    s_1575 = ntwk_reloaded.s[idx_1575]

    def _db(val: complex) -> float:
        return float(20.0 * np.log10(max(abs(val), 1e-15)))

    def _rel(p: Path) -> str:
        try:
            return p.relative_to(demo_dir).as_posix()
        except ValueError:
            return p.name

    summary = {
        "feko_version": parsed.get("version"),
        "runtime_seconds": parsed.get("runtime_seconds"),
        "peak_memory_mb": parsed.get("peak_memory_mb"),
        "completed": bool(parsed.get("completed")),
        "errors": parsed.get("errors", []),
        "warnings_count": len(parsed.get("warnings", [])),
        "n_frequencies": int(len(freqs_sorted)),
        "freq_min_hz": float(freqs_sorted[0]),
        "freq_max_hz": float(freqs_sorted[-1]),
        "s3p_path": _rel(s3p_path),
        "out_path": _rel(out_path),
        "is_passive": passive,
        "is_reciprocal": reciprocal,
        "f_check_hz": f_1575,
        "S11_dB_at_1575MHz": _db(s_1575[0, 0]),
        "S21_dB_at_1575MHz": _db(s_1575[1, 0]),
        "S32_dB_at_1575MHz": _db(s_1575[2, 1]),
        "S31_dB_at_1575MHz": _db(s_1575[2, 0]),
        "S33_dB_at_1575MHz": _db(s_1575[2, 2]),
    }
    return summary


if __name__ == "__main__":
    res = run_feko_em_extraction(force_rerun=False)
    print(json.dumps(res, indent=2, ensure_ascii=False))
