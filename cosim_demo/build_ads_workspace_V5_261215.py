# -*- coding: utf-8 -*-
r"""Phase 3.1 (V5): Build unified Whole-Spacecraft ADS 2027 GUI workspace
(`ADS_SpaceEMC_V5_wrk`) via upgraded `ads-workbench-mcp` (`v0.2.0`):
  1. MIL461F_LISN         : Standard 50 uH MIL-STD-461F LISN impedance check
  2. EMI_Filter_DCDC_DM_CM: 4-port symmetric DM/CM filter -> exports dcdc_emi_filter_V5_261215.s4p
  3. Filter_Stability_Zout: Middlebrook output impedance |Zout,diff(f)| check
  4. PDN_Optimized_Compute: V2 AI compute payload PDN impedance check
  5. Cosim_GNSS_L1_V2     : V2 slotted CFRP bay + 1575 MHz GNSS L1 patch + CM filter (.s3p)
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parent
ADS_WB_ROOT = Path(os.environ.get("ADS_WORKBENCH_ROOT", r"E:\ads-workbench-mcp"))
ADS_HOME = Path(os.environ.get("HPEESOF_DIR", r"D:\Program Files\Keysight\ADS2027"))
os.environ.setdefault("HPEESOF_DIR", str(ADS_HOME))

if str(ADS_WB_ROOT) not in sys.path:
    sys.path.insert(0, str(ADS_WB_ROOT))

from ads_workbench_mcp.server import (  # noqa: E402
    ads_build_workspace,
    ads_check_s4p_filter,
    ads_inspect_dataset,
    ads_launch_gui,
)


async def build_v5() -> dict:
    wrk_dir = DEMO_DIR / "ads_pdn" / "ADS_SpaceEMC_V5_wrk"
    s4p_out = DEMO_DIR / "dcdc_emi_filter_V5_261215.s4p"
    s3p_v2 = DEMO_DIR / "satellite_enclosure_patch_V2_261209.s3p"

    schematics = [
        {
            "kind": "lisn",
            "cell_name": "MIL461F_LISN",
            "sweep": {"mode": "log", "start": "10e3 Hz", "stop": "300e6 Hz", "dec": "80", "calc_z": "yes"},
        },
        {
            "kind": "emi_filter_4port",
            "cell_name": "EMI_Filter_DCDC_DM_CM",
            "export_s4p_path": str(s4p_out),
            "sweep": {"mode": "log", "start": "10e3 Hz", "stop": "300e6 Hz", "dec": "80", "calc_z": "no"},
        },
        {
            "kind": "middlebrook_stability",
            "cell_name": "Filter_Stability_Zout",
            "sweep": {"mode": "log", "start": "100 Hz", "stop": "10e6 Hz", "dec": "80", "calc_z": "yes"},
        },
        {
            "kind": "pdn",
            "cell_name": "PDN_Optimized_Compute",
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
            "kind": "em_cosim",
            "cell_name": "Cosim_GNSS_L1_V2",
            "s3p_file": s3p_v2.name,
            "include_cm_filter": True,
            "r_chassis": "50 Ohm",
            "sweep": {"mode": "linear", "start": "1200e6 Hz", "stop": "1950e6 Hz", "step": "25e6 Hz", "calc_z": "no"},
        },
    ]

    dds_specs = [
        {
            "name": "MIL461F_LISN.dds",
            "default_dataset": "MIL461F_LISN",
            "plots": [{"title": "MIL-STD-461F 50 uH LISN |Z(1,1)|", "traces": ["mag(Z(1,1))"], "log_x": True}],
        },
        {
            "name": "Cosim_GNSS_L1_V2.dds",
            "default_dataset": "Cosim_GNSS_L1_V2",
            "plots": [{"title": "Payload Bay GNSS L1 (.s3p + CMF) dB(S21)", "traces": ["dB(S(2,1))"]}],
        },
    ]

    build_res = await ads_build_workspace(
        workspace_dir=str(wrk_dir),
        lib_name="SpaceEMC_V5_lib",
        schematics=schematics,
        dds_specs=dds_specs,
        touchstone_files=[str(s3p_v2)],
        run_sim=True,
        overwrite=True,
    )

    assert build_res["directory_is_workspace"] is True
    for cname in ("MIL461F_LISN", "EMI_Filter_DCDC_DM_CM", "Filter_Stability_Zout", "PDN_Optimized_Compute", "Cosim_GNSS_L1_V2"):
        assert build_res["simulations"][cname]["ds_exists"] is True

    s4p_chk = ads_check_s4p_filter(str(s4p_out), max_scd21_db=-40.0)
    assert s4p_chk["passive"] is True
    assert s4p_chk["symmetry_pass"] is True

    mb_inspect = await ads_inspect_dataset(build_res["simulations"]["Filter_Stability_Zout"]["ds_path"])
    assert mb_inspect["metrics"]["Zout_diff_max_ohm"] < 6.405

    gnss_inspect = await ads_inspect_dataset(
        build_res["simulations"]["Cosim_GNSS_L1_V2"]["ds_path"],
        check_freqs_hz=[1.575e9],
    )
    gui_check = ads_launch_gui(str(wrk_dir), dry_run=True)

    # Export LISN and Middlebrook curves cleanly using ADS bundled Python for V5 figures
    curves_json = DEMO_DIR / "ads_pdn" / "ads_v5_curves_261215.json"
    export_code = f"""
import json, numpy as np, keysight.ads.dataset as ds
d_lisn = ds.open(r"{build_res['simulations']['MIL461F_LISN']['ds_path']}")["SP1.SP"].to_dataframe()
f_l = np.asarray(d_lisn.index.get_level_values("freq") if "freq" in d_lisn.index.names else d_lisn["freq"], dtype=float)
z_l = np.abs(np.asarray(d_lisn["Z[1,1]"], dtype=complex))

d_st = ds.open(r"{build_res['simulations']['Filter_Stability_Zout']['ds_path']}")["SP1.SP"].to_dataframe()
f_s = np.asarray(d_st.index.get_level_values("freq") if "freq" in d_st.index.names else d_st["freq"], dtype=float)
z_d = np.abs(np.asarray(d_st["Z[1,1]"], dtype=complex) + np.asarray(d_st["Z[2,2]"], dtype=complex) - np.asarray(d_st["Z[1,2]"], dtype=complex) - np.asarray(d_st["Z[2,1]"], dtype=complex))

d_pdn = ds.open(r"{build_res['simulations']['PDN_Optimized_Compute']['ds_path']}")["SP1.SP"].to_dataframe()
f_p = np.asarray(d_pdn.index.get_level_values("freq") if "freq" in d_pdn.index.names else d_pdn["freq"], dtype=float)
z_p = np.abs(np.asarray(d_pdn["Z[1,1]"], dtype=complex))

out = {{
    "lisn": {{"freq_hz": f_l.tolist(), "z11_ohm": z_l.tolist()}},
    "stability": {{"freq_hz": f_s.tolist(), "z_diff_ohm": z_d.tolist()}},
    "pdn_opt": {{"freq_hz": f_p.tolist(), "z11_ohm": z_p.tolist()}},
}}
open(r"{curves_json}", "w", encoding="utf-8").write(json.dumps(out, indent=2))
"""
    ads_py = ADS_HOME / "tools" / "python" / "python.exe"
    subprocess.run([str(ads_py), "-c", export_code], check=True)

    summary = {
        "build": build_res,
        "s4p_check": s4p_chk,
        "middlebrook_inspect": mb_inspect["metrics"],
        "gnss_cosim_inspect": gnss_inspect["metrics"],
        "gui_dry_run": gui_check,
        "curves_json": str(curves_json),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    asyncio.run(build_v5())
