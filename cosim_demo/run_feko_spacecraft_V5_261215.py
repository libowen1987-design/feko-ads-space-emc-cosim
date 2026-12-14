# -*- coding: utf-8 -*-
r"""Phase 3.2 (V5): Whole-Spacecraft Dual-Bay + Real CableHarness + VHF/UHF TT&C Monopole
solver & parser driven directly by upgraded `feko-mcp` (`v0.4.0`).

Each model contains:
  - Left bay : 300 x 250 x 120 mm slotted DC-DC EUT enclosure (floating for case0, bonded for case1+)
  - Right bay: 300 x 250 x 120 mm slotted AI compute payload bay
  - Deck     : 2900 x 1000 mm conducting spacecraft mounting plate
  - Harness  : 2.0 m twisted-pair 28 V power + TM_SIG companion telemetry wire (h = 50 mm)
  - Victim Rx: Vertical 325 mm quarter-wave UHF/VHF TT&C monopole whip on deck with 50 Ohm
               `Port_VHF_TTC` extracting exact complex induced receiver current at every frequency
  - Filter   : Embeds `dcdc_emi_filter_V5_261215.s4p` built by `ads-workbench-mcp`
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

DEMO_DIR = Path(__file__).resolve().parent
V5_DIR = DEMO_DIR / "feko_spacecraft_v5"
S4P_FILTER_PATH = DEMO_DIR / "dcdc_emi_filter_V5_261215.s4p"
FEKO_MCP_ROOT = Path(os.environ.get("FEKO_MCP_ROOT", r"E:\feko-mcp"))
FEKO_HOME = Path(os.environ.get("FEKO_HOME", r"D:\Program Files\Altair\2022.2\feko"))
CADFEKO_EXE = FEKO_HOME / "bin" / "cadfeko.exe"

if str(FEKO_MCP_ROOT) not in sys.path:
    sys.path.insert(0, str(FEKO_MCP_ROOT))

from feko_mcp.dcdc_harness import DEFAULT_54_FREQS_HZ  # noqa: E402
from feko_mcp.postprocessing import ResultParser  # noqa: E402
from feko_mcp.server import check_pre_file, generate_dcdc_harness_script  # noqa: E402

FREQS_SMOKE_HZ: List[float] = [1.58e6, 28.54e6, 65.2e6, 75.0e6, 223.0e6]

V5_CASES = [
    ("v5_case0_isolated", "case0_isolated"),
    ("v5_case1_case_gnd", "case1_case_gnd"),
    ("v5_case2_case_ret_gnd", "case2_case_ret_gnd"),
    ("v5_case3_filtered", "case3_filtered"),
    ("v5_case4a_shield_360", "case4a_shield_360"),
    ("v5_case4b_shield_pigtail", "case4b_shield_pigtail"),
]


def package_parsed_output(out_path: Path) -> Dict[str, Any]:
    """Convert feko-mcp ResultParser output into V5 JSON schema keyed by config & frequency."""
    parser = ResultParser()
    po = parser.parse_out(out_path)
    configs: Dict[str, Dict[float, Dict[str, Any]]] = {}

    def _slot(cfg: str | None, f: float) -> Dict[str, Any]:
        c = cfg or "StandardConfiguration1"
        configs.setdefault(c, {}).setdefault(f, {"probes": {}, "nf": [], "ttc_i_rx": [0.0, 0.0]})
        return configs[c][f]

    for vp in po.voltage_probes:
        _slot(vp.configuration, vp.frequency)["probes"][vp.name] = [vp.voltage.real, vp.voltage.imag]

    for cp in po.current_probes:
        _slot(cp.configuration, cp.frequency)["probes"][cp.name] = [cp.current.real, cp.current.imag]

    for pc in po.port_currents:
        if pc.get("port_name") == "Port_VHF_TTC":
            _slot(pc.get("configuration"), float(pc["freq"]))["ttc_i_rx"] = [float(pc["re_i"]), float(pc["im_i"])]

    for nf in po.near_fields:
        if nf.e_field_x and nf.e_field_y and nf.e_field_z:
            slot = _slot(nf.configuration, nf.frequency)
            for idx_pt in range(len(nf.z)):
                slot["nf"].append({
                    "z_m": float(nf.z[idx_pt]),
                    "ex": [nf.e_field_x[idx_pt].real, nf.e_field_x[idx_pt].imag],
                    "ey": [nf.e_field_y[idx_pt].real, nf.e_field_y[idx_pt].imag],
                    "ez": [nf.e_field_z[idx_pt].real, nf.e_field_z[idx_pt].imag],
                })

    out_cfgs: Dict[str, Any] = {}
    for cname, fmap in configs.items():
        fs = sorted(fmap.keys())
        out_cfgs[cname] = {"freqs_hz": fs, "points": [fmap[f] for f in fs]}

    return {
        "out_path": str(out_path),
        "completed": po.completed,
        "errors": po.error_messages,
        "configs": out_cfgs,
    }


def run_v5_cases(
    cases: List[tuple[str, str]],
    freqs_hz: List[float],
    work_dir: Path,
    force_rerun: bool = False,
    mesh_edge_mm: float = 110.0,
) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    if not S4P_FILTER_PATH.exists():
        raise FileNotFoundError(f"V5 ADS .s4p not found: {S4P_FILTER_PATH}. Run build_ads_workspace_V5_261215.py first.")
    shutil.copy2(S4P_FILTER_PATH, work_dir / S4P_FILTER_PATH.name)

    results: Dict[str, Any] = {}
    for model_name, case_mode in cases:
        t0 = time.time()
        lua_path = work_dir / f"{model_name}.lua"
        pre_path = work_dir / f"{model_name}.pre"
        out_path = work_dir / f"{model_name}.out"

        lua_txt = generate_dcdc_harness_script(
            model_name=model_name,
            case_mode=case_mode,
            freqs_hz=freqs_hz,
            s4p_filter_filename=S4P_FILTER_PATH.name,
            mesh_edge_mm=mesh_edge_mm,
            double_precision=True,
            include_eut_box=True,
            include_feedthrough_caps=True,
            include_payload_bay=True,
            include_vhf_antenna=True,
            vhf_antenna_length_mm=325.0,
            solve=True,
        )
        lua_path.write_text(lua_txt, encoding="utf-8")

        if force_rerun or not out_path.exists():
            proc = subprocess.run(
                [str(CADFEKO_EXE), "--non-interactive", "--run-script", str(lua_path)],
                cwd=str(work_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=900,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"FEKO failed on {model_name} (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
                )

        if pre_path.exists():
            pre_chk = check_pre_file(str(pre_path))
            if not pre_chk["valid"]:
                raise RuntimeError(f"PREFEKO validation error in {pre_path}: {pre_chk['errors']}")

        parsed = package_parsed_output(out_path)
        if not parsed["completed"] or parsed["errors"]:
            raise RuntimeError(f"FEKO error in {model_name}: {parsed['errors']}")
        parsed["elapsed_s"] = round(time.time() - t0, 2)
        results[model_name] = parsed
        n_pts = len(parsed["configs"].get("Cfg_DM_Exc", {}).get("freqs_hz", []))
        print(f"[FEKO V5] {model_name}: completed={parsed['completed']}, pts={n_pts}, elapsed={parsed['elapsed_s']}s", flush=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="Run 5-frequency smoke check on Case 1, Case 2, Case 3")
    parser.add_argument("--force", action="store_true", help="Force re-run even if .out exists")
    parser.add_argument("--mesh-edge-mm", type=float, default=110.0)
    args = parser.parse_args()

    if args.smoke:
        smoke_dir = V5_DIR / "smoke_v5"
        smoke_cases = [c for c in V5_CASES if c[0] in ("v5_case1_case_gnd", "v5_case2_case_ret_gnd", "v5_case3_filtered")]
        res = run_v5_cases(smoke_cases, FREQS_SMOKE_HZ, smoke_dir, force_rerun=True, mesh_edge_mm=args.mesh_edge_mm)
        out_json = smoke_dir / "smoke_v5_results.json"
        out_json.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print("Saved:", out_json)
        return

    res = run_v5_cases(V5_CASES, DEFAULT_54_FREQS_HZ, V5_DIR, force_rerun=args.force, mesh_edge_mm=args.mesh_edge_mm)
    out_json = V5_DIR / "feko_v5_parsed_results_261215.json"
    out_json.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print("Saved:", out_json)


if __name__ == "__main__":
    main()
