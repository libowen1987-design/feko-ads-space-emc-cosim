# -*- coding: utf-8 -*-
"""Build ADS_SpaceEMC_V2_wrk embedding the V2 FEKO .s3p (slotted CFRP enclosure +
1575 MHz resonant GNSS patch) using ADS 2027's bundled Python API.

Run with:
  <HPEESOF_DIR>\\tools\\python\\python.exe cosim_demo\\build_ads_workspace_V2_261209.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ADS_HOME = Path(os.environ.get("HPEESOF_DIR", r"C:\Program Files\Keysight\ADS2027"))
DEMO_DIR = Path(__file__).resolve().parent
ADS_WB_ROOT = Path(os.environ.get("ADS_WORKBENCH_ROOT", r"E:\ads-workbench-mcp"))

if str(ADS_WB_ROOT) not in sys.path:
    sys.path.insert(0, str(ADS_WB_ROOT))

from ads_workbench_mcp.ads_worker import run_build_workspace, run_inspect_dataset  # noqa: E402


def main() -> None:
    wrk_dir = DEMO_DIR / "ads_pdn" / "ADS_SpaceEMC_V2_wrk"
    s3p_v2 = DEMO_DIR / "satellite_enclosure_patch_V2_261209.s3p"

    req = {
        "ads_home": str(ADS_HOME),
        "workspace_dir": str(wrk_dir),
        "lib_name": "SpaceEMC_V2_lib",
        "touchstone_files": [str(s3p_v2)],
        "schematics": [
            {
                "kind": "pdn",
                "cell_name": "PDN_Baseline",
                "branches": [
                    {"name": "VRM", "elements": [{"type": "R", "name": "R_vrm", "value": "0.8 mOhm"}, {"type": "L", "name": "L_vrm", "value": "20.5 nH"}]},
                    {"name": "Bulk", "elements": [{"type": "C", "name": "C_bulk", "value": "940 uF"}, {"type": "R", "name": "R_bulk", "value": "6.0 mOhm"}, {"type": "L", "name": "L_bulk", "value": "2.0 nH"}]},
                    {"name": "OnDie", "elements": [{"type": "C", "name": "C_die", "value": "400 nF"}, {"type": "R", "name": "R_die", "value": "8.0 mOhm"}, {"type": "L", "name": "L_die", "value": "0.06 nH"}]},
                ],
                "sweep": {"mode": "log", "start": "10e3 Hz", "stop": "2.5e9 Hz", "dec": "80", "calc_z": "yes"},
            },
            {
                "kind": "pdn",
                "cell_name": "PDN_Optimized",
                "branches": [
                    {"name": "VRM", "elements": [{"type": "R", "name": "R_vrm", "value": "0.5 mOhm"}, {"type": "L", "name": "L_vrm", "value": "5.0 nH"}]},
                    {"name": "Bulk", "elements": [{"type": "C", "name": "C_bulk", "value": "1880 uF"}, {"type": "R", "name": "R_bulk", "value": "1.5 mOhm"}, {"type": "L", "name": "L_bulk", "value": "0.45 nH"}]},
                    {"name": "Tier1", "elements": [{"type": "C", "name": "C_t1", "value": "792 uF"}, {"type": "R", "name": "R_t1", "value": "0.083 mOhm"}, {"type": "L", "name": "L_t1", "value": "0.0125 nH"}]},
                    {"name": "Tier2", "elements": [{"type": "C", "name": "C_t2", "value": "64 uF"}, {"type": "R", "name": "R_t2", "value": "0.078 mOhm"}, {"type": "L", "name": "L_t2", "value": "0.0044 nH"}]},
                    {"name": "Tier3", "elements": [{"type": "C", "name": "C_t3", "value": "12 uF"}, {"type": "R", "name": "R_t3", "value": "0.083 mOhm"}, {"type": "L", "name": "L_t3", "value": "0.0015 nH"}]},
                    {"name": "Tier4", "elements": [{"type": "C", "name": "C_t4", "value": "1.6 uF"}, {"type": "R", "name": "R_t4", "value": "0.094 mOhm"}, {"type": "L", "name": "L_t4", "value": "0.00075 nH"}]},
                    {"name": "OnDie", "elements": [{"type": "C", "name": "C_die", "value": "4 uF"}, {"type": "R", "name": "R_die", "value": "1.2 mOhm"}, {"type": "L", "name": "L_die", "value": "0.002 nH"}]},
                ],
                "sweep": {"mode": "log", "start": "10e3 Hz", "stop": "2.5e9 Hz", "dec": "80", "calc_z": "yes"},
            },
            {
                "kind": "pi_filter",
                "cell_name": "CM_Filter",
                "sweep": {"mode": "log", "start": "10e3 Hz", "stop": "2.5e9 Hz", "dec": "80", "calc_z": "no"},
            },
            {
                "kind": "em_cosim",
                "cell_name": "Cosim_EM_Circuit",
                "s3p_file": s3p_v2.name,
                "include_cm_filter": True,
                "r_chassis": "50 Ohm",
                "sweep": {"mode": "linear", "start": "1200e6 Hz", "stop": "1950e6 Hz", "step": "25e6 Hz", "calc_z": "no"},
            },
        ],
        "dds_specs": [
            {
                "name": "PDN_Comparison.dds",
                "default_dataset": "PDN_Baseline",
                "plots": [{"title": "PDN Impedance |Z(1,1)|: Baseline vs Optimized", "traces": ["mag(PDN_Baseline..Z(1,1))", "mag(PDN_Optimized..Z(1,1))"], "log_x": True, "log_y": True}],
            },
            {
                "name": "Cosim_EM_Circuit.dds",
                "default_dataset": "Cosim_EM_Circuit",
                "plots": [{"title": "V2 FEKO Enclosure/Patch (.s3p) + ADS CM Filter dB(S21) & dB(S22)", "traces": ["dB(S(2,1))", "dB(S(2,2))"]}],
            },
        ],
        "run_sim": True,
        "overwrite": True,
    }
    res = run_build_workspace(req)
    ds_probe = run_inspect_dataset({
        "ds_path": res["simulations"]["Cosim_EM_Circuit"]["ds_path"],
        "check_freqs_hz": [1.575e9],
    })
    res["cosim_ds_probe_1575MHz"] = ds_probe["metrics"]["freq_probes"][0]
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
