# -*- coding: utf-8 -*-
r"""Stage 2 (V3): Build GUI-openable Keysight ADS 2027 OpenAccess workspace
(ADS_SpaceEMC_V3_wrk) for the David Weston Ch. 3.3 DC-DC EMC study:
  1. MIL461F_LISN         : 50 uH MIL-STD-461F LISN impedance verification (10 kHz - 300 MHz)
  2. EMI_Filter_DCDC_DM_CM: 4-port DM + CM EMI filter (with Mutual CM choke, parasitics,
                            Middlebrook Rd-Cd damping) -> exports dcdc_emi_filter_V3_261214.s4p
  3. Filter_Stability_Zout: Differential output impedance Zout(f) vs 6.4 Ohm Middlebrook margin

Run with:
  D:\Program Files\Keysight\ADS2027\tools\python\python.exe cosim_demo\build_ads_workspace_V3_261214.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

ADS_HOME = Path(os.environ.get("HPEESOF_DIR", r"D:\Program Files\Keysight\ADS2027"))
DEMO_DIR = Path(__file__).resolve().parent
ADS_WB_ROOT = Path(os.environ.get("ADS_WORKBENCH_ROOT", r"E:\ads-workbench-mcp"))

if str(ADS_WB_ROOT) not in sys.path:
    sys.path.insert(0, str(ADS_WB_ROOT))

import keysight.ads.de as de  # noqa: E402
from keysight.ads.de import db_uu  # noqa: E402
import keysight.ads.dds as dds  # noqa: E402
import keysight.ads.dataset as ds  # noqa: E402
from ads_workbench_mcp.ads_worker import (  # noqa: E402
    _add_gnd,
    _configure_sparam,
    _pin_xy,
    _set_param,
    build_ads_env,
    sanitize_touchstone_text,
)


def _wire_safe(des: Any, pts: List[Tuple[float, float]]) -> None:
    cleaned: List[Tuple[float, float]] = []
    for p in pts:
        if not cleaned or abs(p[0] - cleaned[-1][0]) > 1e-6 or abs(p[1] - cleaned[-1][1]) > 1e-6:
            cleaned.append(p)
    if len(cleaned) >= 2:
        des.add_wire(cleaned)


def _add_r(des: Any, xy: Tuple[float, float], name: str, val: str, angle: float = 0.0) -> Any:
    inst = des.add_instance("ads_rflib:R:symbol", xy, name=name, angle=angle)
    _set_param(inst, "R", val)
    return inst


def _add_l(des: Any, xy: Tuple[float, float], name: str, val: str, angle: float = 0.0) -> Any:
    inst = des.add_instance("ads_rflib:L:symbol", xy, name=name, angle=angle)
    _set_param(inst, "L", val)
    return inst


def _add_c(des: Any, xy: Tuple[float, float], name: str, val: str, angle: float = 0.0) -> Any:
    inst = des.add_instance("ads_rflib:C:symbol", xy, name=name, angle=angle)
    _set_param(inst, "C", val)
    return inst


def _add_term(des: Any, xy: Tuple[float, float], name: str, num: int, z: str = "50 Ohm", angle: float = -90.0) -> Any:
    inst = des.add_instance("ads_simulation:Term:symbol", xy, name=name, angle=angle)
    _set_param(inst, "Num", str(num))
    _set_param(inst, "Z", z)
    return inst


def _build_lisn_cell(lib_name: str, cell_name: str = "MIL461F_LISN") -> str:
    des = db_uu.create_schematic(f"{lib_name}:{cell_name}:schematic")
    # Port 1: EUT side; Port 2: DC bus supply side (with 50 uH choke + 8 uF bulk + 0.25 uF + 50 Ohm meas)
    t1 = _add_term(des, (-4.0, 0.0), "Term1_EUT", 1, "50 Ohm", angle=-90.0)
    p1 = _pin_xy(t1, 1)
    _add_gnd(des, _pin_xy(t1, 2), name="GND_T1")

    l_lisn = _add_l(des, (-0.5, 0.0), "L_lisn", "50 uH")
    r_ser = _add_r(des, (1.5, 0.0), "R_lisn_ser", "0.05 Ohm")
    c_p = _add_c(des, (-0.5, 1.5), "Cp_lisn", "4 pF")
    des.add_wire([p1, _pin_xy(l_lisn, 1), _pin_xy(c_p, 1)])
    des.add_wire([_pin_xy(l_lisn, 2), _pin_xy(r_ser, 1), _pin_xy(c_p, 2)])

    # Measuring branch: 0.25 uF + 20 mOhm + 5 nH + 50 Ohm to GND
    c_coup = _add_c(des, (-2.2, -1.2), "C_coup", "0.25 uF", angle=-90.0)
    l_coup = _add_l(des, (-2.2, -2.7), "L_coup", "5 nH", angle=-90.0)
    r_meas = _add_r(des, (-2.2, -4.2), "R_meas", "50.02 Ohm", angle=-90.0)
    des.add_wire([(-2.2, p1[1]), _pin_xy(c_coup, 1)])
    des.add_wire([_pin_xy(c_coup, 2), _pin_xy(l_coup, 1)])
    des.add_wire([_pin_xy(l_coup, 2), _pin_xy(r_meas, 1)])
    _add_gnd(des, _pin_xy(r_meas, 2), name="GND_Meas")

    # Supply bus shunt: 8 uF + 0.05 Ohm
    c_bus = _add_c(des, (3.2, -1.2), "C_bus", "8 uF", angle=-90.0)
    r_bus = _add_r(des, (3.2, -2.7), "R_bus", "0.05 Ohm", angle=-90.0)
    des.add_wire([_pin_xy(r_ser, 2), (3.2, p1[1]), _pin_xy(c_bus, 1)])
    des.add_wire([_pin_xy(c_bus, 2), _pin_xy(r_bus, 1)])
    _add_gnd(des, _pin_xy(r_bus, 2), name="GND_Bus")

    t2 = _add_term(des, (5.0, 0.0), "Term2_Bus", 2, "50 Ohm", angle=-90.0)
    des.add_wire([(3.2, p1[1]), _pin_xy(t2, 1)])
    _add_gnd(des, _pin_xy(t2, 2), name="GND_T2")

    sp = des.add_instance("ads_simulation:S_Param:symbol", (0.5, 3.5), name="SP1")
    _configure_sparam(sp, {"mode": "log", "start": "10e3 Hz", "stop": "300e6 Hz", "dec": "80", "calc_z": "yes"})
    des.save_design()
    return des.generate_netlist()


def _place_filter_core(
    des: Any,
    x_offset: float = 0.0,
) -> Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float], Tuple[float, float]]:
    """Place the 4-port DM + CM composite EMI filter and return (in_top, in_bot, out_top, out_bot)."""
    y_top = 2.0
    y_bot = -2.5

    # 1) LISN-side Cx1 = 4.7 uF + 15 mOhm + 1.5 nH across rails
    x_cx1 = x_offset - 3.5
    cx1 = _add_c(des, (x_cx1, 1.3), "Cx1", "4.7 uF", angle=-90.0)
    rx1 = _add_r(des, (x_cx1, -0.2), "Rx1", "0.015 Ohm", angle=-90.0)
    lx1 = _add_l(des, (x_cx1, -1.7), "Lx1", "1.5 nH", angle=-90.0)
    _wire_safe(des, [(x_cx1, y_top), _pin_xy(cx1, 1)])
    _wire_safe(des, [_pin_xy(cx1, 2), _pin_xy(rx1, 1)])
    _wire_safe(des, [_pin_xy(rx1, 2), _pin_xy(lx1, 1)])
    _wire_safe(des, [_pin_xy(lx1, 2), (x_cx1, y_bot)])

    # 2) Coupled Common-Mode Choke: Lcm1 = Lcm2 = 1.5 mH, k = 0.995, Rdc = 40 mOhm, Cw = 4 pF, Rcore = 2.5 kOhm
    x_cm = x_offset - 1.2
    lcm1 = _add_l(des, (x_cm, y_top), "Lcm1", "1.5 mH")
    rcm1 = _add_r(des, (x_cm + 1.6, y_top), "Rcm1", "0.04 Ohm")
    cw1 = _add_c(des, (x_cm, y_top + 1.4), "Cw1", "4 pF")
    rcore1 = _add_r(des, (x_cm, y_top + 2.6), "Rcore1", "2500 Ohm")
    _wire_safe(des, [(x_cx1, y_top), _pin_xy(lcm1, 1), _pin_xy(cw1, 1), _pin_xy(rcore1, 1)])
    _wire_safe(des, [_pin_xy(lcm1, 2), _pin_xy(rcm1, 1), _pin_xy(cw1, 2), _pin_xy(rcore1, 2)])

    lcm2 = _add_l(des, (x_cm, y_bot), "Lcm2", "1.5 mH")
    rcm2 = _add_r(des, (x_cm + 1.6, y_bot), "Rcm2", "0.04 Ohm")
    cw2 = _add_c(des, (x_cm, y_bot - 1.4), "Cw2", "4 pF")
    rcore2 = _add_r(des, (x_cm, y_bot - 2.6), "Rcore2", "2500 Ohm")
    _wire_safe(des, [(x_cx1, y_bot), _pin_xy(lcm2, 1), _pin_xy(cw2, 1), _pin_xy(rcore2, 1)])
    _wire_safe(des, [_pin_xy(lcm2, 2), _pin_xy(rcm2, 1), _pin_xy(cw2, 2), _pin_xy(rcore2, 2)])

    mut = des.add_instance("ads_rflib:Mutual:symbol", (x_cm + 0.5, -0.25), name="K_CM")
    _set_param(mut, "Inductor1", '"Lcm1"')
    _set_param(mut, "Inductor2", '"Lcm2"')
    _set_param(mut, "K", "0.995")

    # 3) Balanced Differential-Mode Chokes on BOTH rails (11 uH + 11 uH = 22 uH total, eliminating DM->CM imbalance)
    x_dm = x_offset + 2.2
    ldm1 = _add_l(des, (x_dm, y_top), "Ldm1", "11 uH")
    rdm1 = _add_r(des, (x_dm + 1.6, y_top), "Rdm1_dc", "0.015 Ohm")
    cp_dm1 = _add_c(des, (x_dm, y_top + 1.4), "Cp_dm1", "2 pF")
    rp_dm1 = _add_r(des, (x_dm, y_top + 2.6), "Rp_dm1", "1500 Ohm")
    _wire_safe(des, [_pin_xy(rcm1, 2), _pin_xy(ldm1, 1), _pin_xy(cp_dm1, 1), _pin_xy(rp_dm1, 1)])
    _wire_safe(des, [_pin_xy(ldm1, 2), _pin_xy(rdm1, 1), _pin_xy(cp_dm1, 2), _pin_xy(rp_dm1, 2)])

    ldm2 = _add_l(des, (x_dm, y_bot), "Ldm2", "11 uH")
    rdm2 = _add_r(des, (x_dm + 1.6, y_bot), "Rdm2_dc", "0.015 Ohm")
    cp_dm2 = _add_c(des, (x_dm, y_bot - 1.4), "Cp_dm2", "2 pF")
    rp_dm2 = _add_r(des, (x_dm, y_bot - 2.6), "Rp_dm2", "1500 Ohm")
    _wire_safe(des, [_pin_xy(rcm2, 2), _pin_xy(ldm2, 1), _pin_xy(cp_dm2, 1), _pin_xy(rp_dm2, 1)])
    _wire_safe(des, [_pin_xy(ldm2, 2), _pin_xy(rdm2, 1), _pin_xy(cp_dm2, 2), _pin_xy(rp_dm2, 2)])

    # 4) DC-DC side Cx2 (22 uF) + Middlebrook damping (100 uF + 1.2 Ohm) + Symmetric Cy1/Cy2 (22 nF)
    x_cx2 = x_offset + 5.2
    cx2 = _add_c(des, (x_cx2, 1.3), "Cx2", "22 uF", angle=-90.0)
    rx2 = _add_r(des, (x_cx2, -0.2), "Rx2", "0.008 Ohm", angle=-90.0)
    lx2 = _add_l(des, (x_cx2, -1.7), "Lx2", "1.5 nH", angle=-90.0)
    _wire_safe(des, [_pin_xy(rdm1, 2), (x_cx2, y_top), _pin_xy(cx2, 1)])
    _wire_safe(des, [_pin_xy(cx2, 2), _pin_xy(rx2, 1)])
    _wire_safe(des, [_pin_xy(rx2, 2), _pin_xy(lx2, 1)])
    _wire_safe(des, [_pin_xy(lx2, 2), (x_cx2, y_bot), _pin_xy(rdm2, 2)])

    x_damp = x_offset + 6.8
    cd = _add_c(des, (x_damp, 0.8), "Cd_damp", "100 uF", angle=-90.0)
    rd = _add_r(des, (x_damp, -1.0), "Rd_damp", "1.2 Ohm", angle=-90.0)
    _wire_safe(des, [(x_cx2, y_top), (x_damp, y_top), _pin_xy(cd, 1)])
    _wire_safe(des, [_pin_xy(cd, 2), _pin_xy(rd, 1)])
    _wire_safe(des, [_pin_xy(rd, 2), (x_damp, y_bot), (x_cx2, y_bot)])

    # Symmetric Y-caps (22 nF + 30 mOhm + 1.0 nH) to chassis ground
    x_cy = x_offset + 8.6
    cy1 = _add_c(des, (x_cy, y_top + 1.5), "Cy1", "22 nF", angle=-90.0)
    ry1 = _add_r(des, (x_cy, y_top + 3.0), "Ry1", "0.03 Ohm", angle=-90.0)
    ly1 = _add_l(des, (x_cy, y_top + 4.5), "Ly1", "1.0 nH", angle=-90.0)
    p_cy1_hi = _pin_xy(cy1, 1) if _pin_xy(cy1, 1)[1] > _pin_xy(cy1, 2)[1] else _pin_xy(cy1, 2)
    p_cy1_lo = _pin_xy(cy1, 2) if _pin_xy(cy1, 1)[1] > _pin_xy(cy1, 2)[1] else _pin_xy(cy1, 1)
    p_ry1_hi = _pin_xy(ry1, 1) if _pin_xy(ry1, 1)[1] > _pin_xy(ry1, 2)[1] else _pin_xy(ry1, 2)
    p_ry1_lo = _pin_xy(ry1, 2) if _pin_xy(ry1, 1)[1] > _pin_xy(ry1, 2)[1] else _pin_xy(ry1, 1)
    p_ly1_hi = _pin_xy(ly1, 1) if _pin_xy(ly1, 1)[1] > _pin_xy(ly1, 2)[1] else _pin_xy(ly1, 2)
    p_ly1_lo = _pin_xy(ly1, 2) if _pin_xy(ly1, 1)[1] > _pin_xy(ly1, 2)[1] else _pin_xy(ly1, 1)
    _wire_safe(des, [(x_damp, y_top), (x_cy, y_top), p_cy1_lo])
    _wire_safe(des, [p_cy1_hi, p_ry1_lo])
    _wire_safe(des, [p_ry1_hi, p_ly1_lo])
    _add_gnd(des, p_ly1_hi, name="GND_Cy1")

    cy2 = _add_c(des, (x_cy, y_bot - 0.5), "Cy2", "22 nF", angle=-90.0)
    ry2 = _add_r(des, (x_cy, y_bot - 2.0), "Ry2", "0.03 Ohm", angle=-90.0)
    ly2 = _add_l(des, (x_cy, y_bot - 3.5), "Ly2", "1.0 nH", angle=-90.0)
    _wire_safe(des, [(x_damp, y_bot), (x_cy, y_bot), _pin_xy(cy2, 1)])
    _wire_safe(des, [_pin_xy(cy2, 2), _pin_xy(ry2, 1)])
    _wire_safe(des, [_pin_xy(ry2, 2), _pin_xy(ly2, 1)])
    _add_gnd(des, _pin_xy(ly2, 2), name="GND_Cy2")

    return ((x_cx1, y_top), (x_cx1, y_bot), (x_cy, y_top), (x_cy, y_bot))


def _build_filter_s4p_cell(lib_name: str, cell_name: str = "EMI_Filter_DCDC_DM_CM") -> str:
    des = db_uu.create_schematic(f"{lib_name}:{cell_name}:schematic")
    in_top, in_bot, out_top, out_bot = _place_filter_core(des, x_offset=0.0)

    t1 = _add_term(des, (-5.5, 2.0), "Term1_LineIN", 1, "50 Ohm", angle=-90.0)
    t2 = _add_term(des, (-5.5, -2.5), "Term2_RetIN", 2, "50 Ohm", angle=-90.0)
    t3 = _add_term(des, (10.5, 2.0), "Term3_LineOUT", 3, "50 Ohm", angle=-90.0)
    t4 = _add_term(des, (10.5, -2.5), "Term4_RetOUT", 4, "50 Ohm", angle=-90.0)

    _wire_safe(des, [_pin_xy(t1, 1), in_top])
    _add_gnd(des, _pin_xy(t1, 2), name="GND_T1")
    _wire_safe(des, [_pin_xy(t2, 1), in_bot])
    _add_gnd(des, _pin_xy(t2, 2), name="GND_T2")
    _wire_safe(des, [out_top, _pin_xy(t3, 1)])
    _add_gnd(des, _pin_xy(t3, 2), name="GND_T3")
    _wire_safe(des, [out_bot, _pin_xy(t4, 1)])
    _add_gnd(des, _pin_xy(t4, 2), name="GND_T4")

    sp = des.add_instance("ads_simulation:S_Param:symbol", (2.0, 6.5), name="SP1")
    _configure_sparam(sp, {"mode": "log", "start": "10e3 Hz", "stop": "300e6 Hz", "dec": "80", "calc_z": "no"})
    des.save_design()
    return des.generate_netlist()


def _build_stability_cell(lib_name: str, cell_name: str = "Filter_Stability_Zout") -> str:
    """Measure output impedance matrix Z(1..2) looking into DC-DC side with LISN-side terminated in 50 uH LISN."""
    des = db_uu.create_schematic(f"{lib_name}:{cell_name}:schematic")
    in_top, in_bot, out_top, out_bot = _place_filter_core(des, x_offset=0.0)

    # Terminate LISN-side rails in simplified 50 uH // (0.25 uF + 50 Ohm) LISN to GND
    for tag, pt, y_sign in [("POS", in_top, 1.0), ("RET", in_bot, -1.0)]:
        r_load = _add_r(des, (-5.5, pt[1]), f"R_lisn_{tag}", "50 Ohm", angle=-90.0)
        l_ch = _add_l(des, (-7.0, pt[1]), f"L_lisn_{tag}", "50 uH", angle=-90.0)
        des.add_wire([pt, _pin_xy(r_load, 1), _pin_xy(l_ch, 1)])
        _add_gnd(des, _pin_xy(r_load, 2), name=f"GND_RL_{tag}")
        _add_gnd(des, _pin_xy(l_ch, 2), name=f"GND_LL_{tag}")

    t1 = _add_term(des, (10.5, 2.0), "Term1_DCDC_Pos", 1, "50 Ohm", angle=-90.0)
    t2 = _add_term(des, (10.5, -2.5), "Term2_DCDC_Ret", 2, "50 Ohm", angle=-90.0)
    des.add_wire([out_top, _pin_xy(t1, 1)])
    _add_gnd(des, _pin_xy(t1, 2), name="GND_T1")
    des.add_wire([out_bot, _pin_xy(t2, 1)])
    _add_gnd(des, _pin_xy(t2, 2), name="GND_T2")

    sp = des.add_instance("ads_simulation:S_Param:symbol", (2.0, 6.5), name="SP1")
    _configure_sparam(sp, {"mode": "log", "start": "100 Hz", "stop": "10e6 Hz", "dec": "80", "calc_z": "yes"})
    des.save_design()
    return des.generate_netlist()


def _export_s4p_from_ds(ds_path: Path, s4p_out: Path) -> Dict[str, float]:
    dset = ds.open(str(ds_path))
    df = dset["SP1.SP"].to_dataframe()
    if "freq" in df.index.names:
        freqs = np.asarray(df.index.get_level_values("freq"), dtype=float)
    else:
        freqs = np.asarray(df["freq"], dtype=float)

    n = len(freqs)
    s_mat = np.zeros((n, 4, 4), dtype=complex)
    for i in range(4):
        for j in range(4):
            s_mat[:, i, j] = np.asarray(df[f"S[{i+1},{j+1}]"], dtype=complex)

    # Write clean Touchstone v1 directly (# Hz S RI R 50) - guaranteed ADS/FEKO/skrf compatible
    lines = [
        "! ADS 2027 EMI_Filter_DCDC_DM_CM 4-port S-parameters",
        "! Ports: 1=Line_IN 2=Ret_IN 3=Line_OUT 4=Ret_OUT (Ref=50 Ohm)",
        "# Hz S RI R 50",
    ]
    for k in range(n):
        row_vals = [f"{freqs[k]:.9e}"]
        for i in range(4):
            for j in range(4):
                c = s_mat[k, i, j]
                row_vals.append(f"{c.real:.9e} {c.imag:.9e}")
            if i < 3:
                lines.append(" ".join(row_vals))
                row_vals = ["               "]
            else:
                lines.append(" ".join(row_vals))
    cleaned, _ = sanitize_touchstone_text("\n".join(lines) + "\n", z0_ohm=50.0)
    s4p_out.write_text(cleaned, encoding="utf-8")

    # Compute true mixed-mode DM and CM insertion loss (20*log10 |S_dd21|, |S_cc21|)
    s_dd21 = 0.5 * (s_mat[:, 2, 0] - s_mat[:, 2, 1] - s_mat[:, 3, 0] + s_mat[:, 3, 1])
    s_cc21 = 0.5 * (s_mat[:, 2, 0] + s_mat[:, 2, 1] + s_mat[:, 3, 0] + s_mat[:, 3, 1])

    def _il_at(f_hz: float, arr: np.ndarray) -> float:
        idx = int(np.argmin(np.abs(freqs - f_hz)))
        return float(-20.0 * np.log10(max(abs(arr[idx]), 1e-15)))

    return {
        "n_freqs": int(n),
        "f_min_hz": float(freqs[0]),
        "f_max_hz": float(freqs[-1]),
        "IL_DM_396kHz_dB": _il_at(396e3, s_dd21),
        "IL_DM_1p58MHz_dB": _il_at(1.58e6, s_dd21),
        "IL_CM_1p58MHz_dB": _il_at(1.58e6, s_cc21),
        "IL_CM_17p1MHz_dB": _il_at(17.1e6, s_cc21),
        "IL_CM_70MHz_dB": _il_at(70e6, s_cc21),
    }


def _check_stability_ds(ds_path: Path) -> Dict[str, float]:
    dset = ds.open(str(ds_path))
    df = dset["SP1.SP"].to_dataframe()
    if "freq" in df.index.names:
        freqs = np.asarray(df.index.get_level_values("freq"), dtype=float)
    else:
        freqs = np.asarray(df["freq"], dtype=float)
    z11 = np.asarray(df["Z[1,1]"], dtype=complex)
    z22 = np.asarray(df["Z[2,2]"], dtype=complex)
    z12 = np.asarray(df["Z[1,2]"], dtype=complex)
    z21 = np.asarray(df["Z[2,1]"], dtype=complex)
    z_diff = np.abs(z11 + z22 - z12 - z21)
    idx_max = int(np.argmax(z_diff))
    z_in_dcdc = (28.0 ** 2) / (0.85 * 72.0)  # ~12.81 Ohm
    z_limit = 0.5 * z_in_dcdc  # 6 dB margin ~ 6.41 Ohm
    return {
        "z_out_diff_max_ohm": float(z_diff[idx_max]),
        "z_out_diff_peak_freq_hz": float(freqs[idx_max]),
        "z_in_dcdc_ohm": float(z_in_dcdc),
        "middlebrook_limit_6dB_ohm": float(z_limit),
        "middlebrook_pass": bool(z_diff[idx_max] < z_limit),
    }


def main() -> None:
    wrk_dir = DEMO_DIR / "ads_pdn" / "ADS_SpaceEMC_V3_wrk"
    lib_name = "SpaceEMC_V3_lib"
    s4p_out = DEMO_DIR / "dcdc_emi_filter_V3_261214.s4p"

    if wrk_dir.exists():
        shutil.rmtree(wrk_dir)
    wrk_dir.parent.mkdir(parents=True, exist_ok=True)
    data_dir = wrk_dir / "data"

    ws = de.create_workspace(str(wrk_dir))
    ws.open()
    cells_netlists: Dict[str, str] = {}
    try:
        lib_dir = wrk_dir / lib_name
        de.create_new_library(lib_name, str(lib_dir))
        ws.add_library(lib_name, str(lib_dir), de.LibraryMode.NON_SHARED)
        data_dir.mkdir(parents=True, exist_ok=True)

        cells_netlists["MIL461F_LISN"] = _build_lisn_cell(lib_name, "MIL461F_LISN")
        cells_netlists["EMI_Filter_DCDC_DM_CM"] = _build_filter_s4p_cell(lib_name, "EMI_Filter_DCDC_DM_CM")
        cells_netlists["Filter_Stability_Zout"] = _build_stability_cell(lib_name, "Filter_Stability_Zout")
    finally:
        ws.close()

    hpeesofsim = ADS_HOME / "bin" / "hpeesofsim.exe"
    env = build_ads_env(ADS_HOME)
    sim_results: Dict[str, Any] = {}
    for cname, net_txt in cells_netlists.items():
        net_path = data_dir / f"{cname}_generated.net"
        net_path.write_text(net_txt, encoding="utf-8")
        raw_name = f"{net_path.name}.raw"
        proc = subprocess.run(
            [str(hpeesofsim), "-r", raw_name, net_path.name],
            cwd=str(data_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"hpeesofsim failed for {cname} (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}")
        ds_path = data_dir / f"{cname}.ds"
        sim_results[cname] = {
            "simulated": True,
            "netlist": str(net_path),
            "ds_path": str(ds_path),
            "ds_exists": ds_path.exists(),
            "ds_bytes": ds_path.stat().st_size if ds_path.exists() else 0,
        }

    filter_metrics = _export_s4p_from_ds(Path(sim_results["EMI_Filter_DCDC_DM_CM"]["ds_path"]), s4p_out)
    stab_metrics = _check_stability_ds(Path(sim_results["Filter_Stability_Zout"]["ds_path"]))

    # Export LISN and Stability curves to JSON for plotting
    d_lisn = ds.open(str(sim_results["MIL461F_LISN"]["ds_path"]))["SP1.SP"].to_dataframe()
    f_l = np.asarray(d_lisn.index.get_level_values("freq") if "freq" in d_lisn.index.names else d_lisn["freq"], dtype=float)
    d_st = ds.open(str(sim_results["Filter_Stability_Zout"]["ds_path"]))["SP1.SP"].to_dataframe()
    f_s = np.asarray(d_st.index.get_level_values("freq") if "freq" in d_st.index.names else d_st["freq"], dtype=float)
    z_diff = np.abs(
        np.asarray(d_st["Z[1,1]"], dtype=complex) + np.asarray(d_st["Z[2,2]"], dtype=complex)
        - np.asarray(d_st["Z[1,2]"], dtype=complex) - np.asarray(d_st["Z[2,1]"], dtype=complex)
    )
    (DEMO_DIR / "ads_pdn" / "ads_v3_curves_261214.json").write_text(
        json.dumps({
            "lisn": {"freq_hz": f_l.tolist(), "z11_ohm": np.abs(np.asarray(d_lisn["Z[1,1]"], dtype=complex)).tolist()},
            "stability": {"freq_hz": f_s.tolist(), "z_diff_ohm": z_diff.tolist()},
        }),
        encoding="utf-8",
    )

    # Build DDS files
    dds_specs = [
        ("MIL461F_LISN.dds", "MIL461F_LISN", "MIL-STD-461F 50 uH LISN Impedance |Z(1,1)|", ["mag(Z(1,1))"], True, False),
        ("EMI_Filter_DCDC_DM_CM.dds", "EMI_Filter_DCDC_DM_CM", "DM/CM EMI Filter S21/S31/S41 (dB)", ["dB(S(3,1))", "dB(S(4,1))", "dB(S(3,2))"], True, False),
        ("Filter_Stability_Zout.dds", "Filter_Stability_Zout", "Filter Differential Output Impedance |Zout_diff| vs Middlebrook", ["mag(Z(1,1)+Z(2,2)-Z(1,2)-Z(2,1))"], True, True),
    ]
    dds_verified: Dict[str, bool] = {}
    for dname, default_ds, title, traces, lx, ly in dds_specs:
        df = dds.new_dds_file(dataset=default_ds, path=str(wrk_dir))
        page = df.pages[0]
        plot = page.add_plot(location=dds.Rect(top_left=(0, 0), bottom_right=(9000, 5000)), traces=traces, title=title)
        if lx:
            for ax in plot.axes:
                if ax.name in ("X Axis", "Bottom X Axis"):
                    ax.is_logarithmic = True
        if ly:
            for ax in plot.axes:
                if ax.name == "Y Axis":
                    ax.is_logarithmic = True
        out_dds = wrk_dir / dname
        df.save(str(out_dds))
        df.close()

        df2 = dds.open_dds_file(str(out_dds))
        try:
            df2.recalculate_equations()
            dds_verified[dname] = True
        finally:
            df2.close()

    # 5-point gate verification
    is_wrk = bool(de.directory_is_workspace(str(wrk_dir)))
    reopened: Dict[str, int] = {}
    ws2 = de.open_workspace(str(wrk_dir))
    try:
        for cname in cells_netlists:
            des_ro = db_uu.open_design(f"{lib_name}:{cname}:schematic", db_uu.DesignMode.READ_ONLY)
            reopened[cname] = len(list(des_ro.instances))
    finally:
        de.close_workspace()

    summary = {
        "workspace_dir": str(wrk_dir),
        "directory_is_workspace": is_wrk,
        "reopened_schematic_instance_counts": reopened,
        "simulations": sim_results,
        "dds_verified": dds_verified,
        "s4p_path": str(s4p_out),
        "filter_metrics": filter_metrics,
        "middlebrook_stability": stab_metrics,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not (is_wrk and all(v["simulated"] and v["ds_bytes"] > 0 for v in sim_results.values()) and all(dds_verified.values()) and stab_metrics["middlebrook_pass"]):
        raise RuntimeError("ADS V3 5-point delivery gate or Middlebrook stability failed!")


if __name__ == "__main__":
    main()
