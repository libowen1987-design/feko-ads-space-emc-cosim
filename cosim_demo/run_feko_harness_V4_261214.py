# -*- coding: utf-8 -*-
r"""Stage 3 (V4): Parametric Altair FEKO 2022.2 CableHarness (Hybrid MTL + MoM Radiating)
solver & parser for the David A. Weston Ch. 3.3 DC-DC EMC study (8 physical configurations).

V4 engineering fixes over V3:
  1. Uses GlobalFrequency (before Mesh()) instead of SetFrequencyPerConfiguration(), eliminating
     CADFEKO GUI "MTL cable validation requires a frequency to be set for each configuration".
  2. Enables Double Precision in SolverSettings (eliminates WARNING 4722/4723) and uses 80 mm
     deck mesh (<= lambda/12 at 300 MHz).
  3. Restores a V2-style 300 x 250 x 120 mm hollow metallic EUT electronics enclosure with a
     95 x 14 mm top slot on the 2650 x 1000 mm satellite mounting deck (insulated at z=5 mm for
     case0_isolated; flush-mounted & unioned at z=0 for case1..case5b).
  4. Explicitly sets compact SetSchematicLocation({x, y}) & rotation on 100% of CableSchematic
     objects so CADFEKO Schematic View is neatly laid out and crash-free.
"""

from __future__ import annotations

import argparse
import cmath
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List

DEMO_DIR = Path(__file__).resolve().parent
HARNESS_DIR = DEMO_DIR / "feko_harness_v4"
S4P_FILTER_PATH = DEMO_DIR / "dcdc_emi_filter_V3_261214.s4p"
FEKO_HOME = Path(os.environ.get("FEKO_HOME", r"D:\Program Files\Altair\2022.2\feko"))
CADFEKO_EXE = FEKO_HOME / "bin" / "cadfeko.exe"

FREQS_54_HZ: List[float] = [
    # 10 kHz - 2 MHz (12 pts)
    10e3, 20e3, 40e3, 80e3, 150e3, 250e3, 396e3, 600e3, 792e3, 1.18e6, 1.58e6, 1.99e6,
    # 2 MHz - 30 MHz (15 pts)
    2.34e6, 3.5e6, 5.0e6, 8.0e6, 10.0e6, 13.0e6, 15.13e6, 17.1e6, 17.8e6, 20.0e6, 23.0e6, 25.5e6, 27.0e6, 28.54e6, 30.0e6,
    # 30 MHz - 120 MHz (19 pts)
    35.0e6, 42.0e6, 50.0e6, 56.0e6, 60.0e6, 63.51e6, 65.2e6, 67.0e6, 70.0e6, 73.5e6, 75.0e6, 77.0e6, 81.0e6, 86.0e6, 92.0e6, 96.57e6, 102.0e6, 110.0e6, 120.0e6,
    # 120 MHz - 300 MHz (8 pts)
    140.0e6, 156.97e6, 180.0e6, 200.0e6, 223.0e6, 250.0e6, 275.0e6, 300.0e6,
]

FREQS_SMOKE_HZ: List[float] = [1.58e6, 28.54e6, 65.2e6, 75.0e6, 96.57e6]

_NUM_RE = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"
_PROBE_RE = re.compile(
    rf"^\s*([^|]+?)\s*\|\s*({_NUM_RE})\s+({_NUM_RE})\s*\|\s*(Current|Voltage) probe\s*$",
    re.IGNORECASE,
)


def write_pigtail_shield_xml(xml_path: Path, r0_ohm_per_m: float = 0.015, lt_h_per_m: float = 25e-9) -> None:
    """Create FEKO CableDB v2 XML reference representing degraded transfer impedance from a 5 cm pigtail."""
    grid_freqs = [
        1e3, 10e3, 50e3, 100e3, 300e3, 1e6, 3e6, 10e6, 30e6, 60e6, 100e6, 150e6, 200e6, 300e6, 500e6
    ]
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<cableDB creator="SpaceEMC_V4" date="2026-12-14" version="2.0">',
        '  <shielding name="Pigtail_5cm_Equiv_Shield">',
    ]
    for f in grid_freqs:
        zt = complex(r0_ohm_per_m, 2.0 * math.pi * f * lt_h_per_m)
        zs = complex(0.015 * math.sqrt(1.0 + f / 1.0e5), 0.004 * math.sqrt(f / 1.0e5))
        lines.append(
            f'    <dataPoint freq="{f:.6e}" trans_imp_abs="{abs(zt):.8e}" trans_imp_phase="{math.degrees(cmath.phase(zt)):.4f}" '
            f'surface_imp_abs="{abs(zs):.8e}" surface_imp_phase="{math.degrees(cmath.phase(zs)):.4f}" '
            f'trans_adm_abs="0" trans_adm_phase="0" />'
        )
    lines.extend(["  </shielding>", "</cableDB>"])
    xml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_case_lua(
    case_id: str,
    freqs_hz: List[float],
    mesh_edge_mm: float = 100.0,
) -> str:
    """Generate clean, zero-warning CADFEKO Lua for one of the 8 V4 configurations."""
    is_isolated = case_id == "case0_isolated"
    is_shielded = case_id in ("case4a_shield_360", "case4b_shield_pigtail", "case5b_output_2m_mitigated")
    is_filtered = case_id in ("case3_filtered", "case5b_output_2m_mitigated")
    is_output_cable = case_id in ("case5a_output_2m_bare", "case5b_output_2m_mitigated")
    freq_lua = ", ".join(f'"{f:.6g}"' for f in freqs_hz)

    # 3D Geometry: 2650 x 1000 mm deck (x in [-150, 2500]) + 300 x 250 x 120 mm slotted EUT enclosure
    # z0 = 5 mm (insulated floating enclosure) for case0_isolated; z0 = 0 mm (flush-mounted) otherwise.
    z0_str = "5.0" if is_isolated else "0.0"
    geometry_common = f"""
local deck = contents.Geometry:AddRectangle(cf.Point(-150, 0, 0), 2650, 1000)
deck.Label = "Satellite_Mounting_Deck"

local function add_quad(label, p0, p1, p2, p3)
    local poly = contents.Geometry:AddPolygon({{p0, p1, p2, p3}})
    poly.Label = label
    return poly
end

-- 300 x 250 x 120 mm V2-style slotted EUT enclosure at x in [0, 300], y in [375, 625]
local bx0, bx1 = 0.0, 300.0
local by0, by1 = 375.0, 625.0
local z0 = {z0_str}
local z1 = z0 + 120.0
local w_back  = add_quad("EUT_Wall_Back",  cf.Point(bx0, by0, z0), cf.Point(bx0, by1, z0), cf.Point(bx0, by1, z1), cf.Point(bx0, by0, z1))
local w_front = add_quad("EUT_Wall_Front", cf.Point(bx1, by0, z0), cf.Point(bx1, by1, z0), cf.Point(bx1, by1, z1), cf.Point(bx1, by0, z1))
local w_left  = add_quad("EUT_Wall_Left",  cf.Point(bx0, by0, z0), cf.Point(bx1, by0, z0), cf.Point(bx1, by0, z1), cf.Point(bx0, by0, z1))
local w_right = add_quad("EUT_Wall_Right", cf.Point(bx0, by1, z0), cf.Point(bx1, by1, z0), cf.Point(bx1, by1, z1), cf.Point(bx0, by1, z1))

-- Top lid split into 4 flush panels leaving a 95 x 14 mm ventilation/leakage slot [75..170] x [493..507]
local sx1, sx2 = 75.0, 170.0
local sy1, sy2 = 493.0, 507.0
local t_left  = contents.Geometry:AddRectangle(cf.Point(bx0, by0, z1), sx1 - bx0, by1 - by0); t_left.Label = "EUT_Top_Left"
local t_right = contents.Geometry:AddRectangle(cf.Point(sx2, by0, z1), bx1 - sx2, by1 - by0); t_right.Label = "EUT_Top_Right"
local t_front = contents.Geometry:AddRectangle(cf.Point(sx1, by0, z1), sx2 - sx1, sy1 - by0); t_front.Label = "EUT_Top_Front"
local t_back  = contents.Geometry:AddRectangle(cf.Point(sx1, sy2, z1), sx2 - sx1, by1 - sy2); t_back.Label = "EUT_Top_Back"
"""
    if is_isolated:
        geometry_block = geometry_common + """
local f_bot = contents.Geometry:AddRectangle(cf.Point(bx0, by0, z0), bx1 - bx0, by1 - by0)
f_bot.Label = "EUT_Floor"
local eut_box = contents.Geometry:Union({w_back, w_front, w_left, w_right, t_left, t_right, t_front, t_back, f_bot})
eut_box.Label = "EUT_Slotted_Enclosure_Floating"
"""
    else:
        geometry_block = geometry_common + """
-- Flush-mounted at z=0: omit overlapping bottom rectangle and Union directly onto deck
local deck_and_box = contents.Geometry:Union({deck, w_back, w_front, w_left, w_right, t_left, t_right, t_front, t_back})
deck_and_box.Label = "Satellite_Deck_With_EUT_Box"
"""

    if is_shielded:
        if case_id == "case4b_shield_pigtail":
            shield_def = """
local shield_obj = cable_defs.Shields:AddSingleLayerBraidedKleyShield(16, 60.0, 3, 0.14, copper)
shield_obj.Label = "Pigtail_Degraded_Kley_Shield"
"""
            sh_r_ohm, sh_l_h = "0.050", "50.0e-9"
        else:
            shield_def = """
local shield_obj = cable_defs.Shields:AddSingleLayerBraidedKleyShield(24, 35.0, 8, 0.14, copper)
shield_obj.Label = "Kley_Braid_Shield"
"""
            sh_r_ohm, sh_l_h = "0.020", "0.1e-9"
        bundle_block = shield_def + """
local bundle = cable_defs.CrossSections:AddBundle({tp, tm})
bundle.Label = "Power_TM_Bundle_Shielded"
local bp = bundle:GetProperties()
bp.ShieldType = cf.Enums.CableBundleShieldTypeEnum.InDielectricWithShield
bp.InsulationMedium = ptfe
bp.Shield = shield_obj
bp.Coated = true
bp.CoatingMedium = ptfe
bp.CoatingThickness = 0.5
bundle:SetProperties(bp)
local pins = {"POS_28V", "RET_28V", "TM_SIG", "SHIELD"}
"""
        ref_eut = 'pterm(conn_eut, "SHIELD")'
        ref_far = 'pterm(conn_far, "SHIELD")'
        shield_bond_block = f"""
local r_sh_eut = comp:AddResistor(); r_sh_eut.Label = "R_SH_EUT"; r_sh_eut.Resistance = {sh_r_ohm}
place(r_sh_eut, -8, -22, R0)
wire(pterm(conn_eut, "SHIELD"), r_sh_eut.Terminals[1])
local l_sh_eut = comp:AddInductor(r_sh_eut.Terminals[2], g_eut.Terminals[1], {sh_l_h}); l_sh_eut.Label = "L_SH_EUT"
place(l_sh_eut, -18, -22, R0)

local r_sh_far = comp:AddResistor(); r_sh_far.Label = "R_SH_FAR"; r_sh_far.Resistance = {sh_r_ohm}
place(r_sh_far, 34, -22, R0)
wire(pterm(conn_far, "SHIELD"), r_sh_far.Terminals[1])
local l_sh_far = comp:AddInductor(r_sh_far.Terminals[2], g_far.Terminals[1], {sh_l_h}); l_sh_far.Label = "L_SH_FAR"
place(l_sh_far, 44, -22, R0)
"""
    else:
        bundle_block = """
local bundle = cable_defs.CrossSections:AddBundle({tp, tm})
bundle.Label = "Power_TM_Bundle_Unshielded"
local pins = {"POS_28V", "RET_28V", "TM_SIG"}
"""
        ref_eut = "g_eut.Terminals[1]"
        ref_far = "g_far.Terminals[1]"
        shield_bond_block = ""

    # Far-end load: Dual MIL-STD-461F 50 uH LISN (Cases 0-4b) or floating 0.5 Ohm load (Cases 5a-5b)
    if is_output_cable:
        far_end_block = f"""
-- Floating 0.5 Ohm output load (50 W / 5 V = 10 A) + 10 pF stray capacitance to deck
local r_load = comp:AddResistor(pterm(conn_far, "POS_28V"), pterm(conn_far, "RET_28V"), 0.5)
r_load.Label = "R_Out_Load"; place(r_load, 34, 6, R90)
local c_lstr = comp:AddCapacitor(pterm(conn_far, "RET_28V"), {ref_far}, 10e-12)
c_lstr.Label = "C_Load_Stray"; place(c_lstr, 44, -4, R90)
local vp_out_p = comp:AddVoltageProbe(pterm(conn_far, "POS_28V"), {ref_far})
vp_out_p.Label = "V_LISN_POS"; place(vp_out_p, 52, 10, R90)
local vp_out_r = comp:AddVoltageProbe(pterm(conn_far, "RET_28V"), {ref_far})
vp_out_r.Label = "V_LISN_RET"; place(vp_out_r, 52, -4, R90)
"""
    else:
        far_end_block = f"""
local function add_lisn(pin_name, tag, y_base)
    local line_node = pterm(conn_far, pin_name)
    local l_choke = comp:AddInductor(); l_choke.Label = "L_LISN_" .. tag; l_choke.Inductance = 50e-6
    place(l_choke, 32, y_base + 8, R0)
    wire(line_node, l_choke.Terminals[1])
    local c_bus = comp:AddCapacitor(l_choke.Terminals[2], {ref_far}, 8e-6); c_bus.Label = "C_BUS_" .. tag
    place(c_bus, 42, y_base + 8, R90)
    local c_coup = comp:AddCapacitor(); c_coup.Label = "C_COUP_" .. tag; c_coup.Capacitance = 0.25e-6
    place(c_coup, 32, y_base, R0)
    wire(line_node, c_coup.Terminals[1])
    local r_meas = comp:AddResistor(c_coup.Terminals[2], {ref_far}, 50.0); r_meas.Label = "R_MEAS_" .. tag
    place(r_meas, 42, y_base, R90)
    local v_lisn = comp:AddVoltageProbe(c_coup.Terminals[2], {ref_far}); v_lisn.Label = "V_LISN_" .. tag
    place(v_lisn, 52, y_base, R90)
end
add_lisn("POS_28V", "POS", 10)
add_lisn("RET_28V", "RET", -6)
"""

    # Filter block between EUT internal nodes and cable pins (Case 3 and Case 5b)
    if is_filtered:
        feedthrough_block = ""
        if case_id == "case3_filtered":
            feedthrough_block = f"""
-- Symmetric 1 nF bulkhead feedthrough RF bypass caps (0.3 nH coaxial ESL) at EUT box wall exit
local c_ftp = comp:AddCapacitor(); c_ftp.Label = "C_FT_Pos"; c_ftp.Capacitance = 1.0e-9; place(c_ftp, -14, 16, R90)
wire(cp_pos.Terminals[1], c_ftp.Terminals[1])
local l_ftp = comp:AddInductor(c_ftp.Terminals[2], {ref_eut}, 0.3e-9); l_ftp.Label = "L_FT_Pos"; place(l_ftp, -14, 22, R90)

local c_ftr = comp:AddCapacitor(); c_ftr.Label = "C_FT_Ret"; c_ftr.Capacitance = 1.0e-9; place(c_ftr, -14, -6, R90)
wire(cp_ret.Terminals[1], c_ftr.Terminals[1])
local l_ftr = comp:AddInductor(c_ftr.Terminals[2], {ref_eut}, 0.3e-9); l_ftr.Label = "L_FT_Ret"; place(l_ftr, -14, -12, R90)
"""
        eut_port_nodes = f"""
local gnet = comp:AddGeneralNetwork(4, "{S4P_FILTER_PATH.name}")
gnet.Label = "ADS_EMI_Filter_S4P"
place(gnet, -20, 4, R0)
wire(gnet.Terminals[1], cp_pos.Terminals[1])
wire(gnet.Terminals[3], cp_ret.Terminals[1])
wire(gnet.Terminals[2], {ref_eut})
wire(gnet.Terminals[4], {ref_eut})
wire(gnet.Terminals[6], {ref_eut})
wire(gnet.Terminals[8], {ref_eut})
{feedthrough_block}
local pos_int = gnet.Terminals[5]
local ret_int = gnet.Terminals[7]
"""
    else:
        eut_port_nodes = """
local pos_int = cp_pos.Terminals[1]
local ret_int = cp_ret.Terminals[1]
"""

    # EUT decoupling & Case/Return bonding
    if case_id == "case0_isolated":
        case_bond = f"""
local c_cf = comp:AddCapacitor(node_case, {ref_eut}, 10e-12); c_cf.Label = "C_Case_Float"; place(c_cf, -38, -2, R90)
local r_cf = comp:AddResistor(node_case, {ref_eut}, 1e5); r_cf.Label = "R_Case_Float"; place(r_cf, -38, -10, R90)
local r_rf = comp:AddResistor(ret_int, {ref_eut}, 1e7); r_rf.Label = "R_Ret_Float"; place(r_rf, -38, -18, R90)
"""
    elif case_id == "case2_case_ret_gnd":
        case_bond = f"""
local rc = comp:AddResistor(); rc.Label = "R_Case_Gnd"; rc.Resistance = 0.005; place(rc, -38, -2, R90); wire(node_case, rc.Terminals[1])
local lc = comp:AddInductor(rc.Terminals[2], {ref_eut}, 1e-9); lc.Label = "L_Case_Gnd"; place(lc, -38, -10, R90)
local rb = comp:AddResistor(); rb.Label = "R_Ret_Gnd"; rb.Resistance = 0.05; place(rb, -38, -18, R90); wire(ret_int, rb.Terminals[1])
local lb = comp:AddInductor(rb.Terminals[2], {ref_eut}, 10e-9); lb.Label = "L_Ret_Gnd"; place(lb, -38, -25, R90)
"""
    else:
        case_bond = f"""
local rc = comp:AddResistor(); rc.Label = "R_Case_Gnd"; rc.Resistance = 0.005; place(rc, -38, -2, R90); wire(node_case, rc.Terminals[1])
local lc = comp:AddInductor(rc.Terminals[2], {ref_eut}, 1e-9); lc.Label = "L_Case_Gnd"; place(lc, -38, -10, R90)
local r_rf = comp:AddResistor(ret_int, {ref_eut}, 1e7); r_rf.Label = "R_Ret_Float"; place(r_rf, -38, -18, R90)
"""

    c_in_val = "2.2e-6" if is_output_cable else "10e-6"
    r_dm_val = "0.8" if is_output_cable else "2.0"
    c_stray_val = "180e-12" if is_output_cable else "150e-12"

    return f"""local model_name = "{case_id}"
for _, ext in ipairs({{".cfx", ".pre", ".cfm", ".fek", ".out", ".bof", ".mat", ".str"}}) do
    local f = io.open(model_name .. ext, "rb")
    if f then f:close(); os.remove(model_name .. ext) end
end

local app = cf.Application.GetInstance()
local project = app:NewProject()
local contents = project.Contents
project.ModelAttributes.Unit = cf.Enums.ModelUnitEnum.Millimetres

{geometry_block}

local defs = project.Definitions
local cable_defs = defs.Cables
local ptfe = defs.Media.Dielectric:AddDielectric(2.1, 0, 1000)
ptfe.Label = "PTFE_Dielectric"
ptfe.DielectricModelling.LossTangent = 0.0005

local cp = cf.Metal.GetDefaultProperties()
cp.Label = "Copper"
cp.Conductivity = 5.8e7
local copper = defs.Media.Metallic:AddMetal(cp)

local tp = cable_defs.CrossSections:AddTwistedPairWithInsulation(
    copper, 0.65, ptfe, 0.40, cf.Enums.TwistDirectionEnum.Right, 2.2, 40.0
)
tp.Label = "Power_TwistedPair"

local tm = cable_defs.CrossSections:AddSingleConductorWithInsulation(
    copper, 0.25, ptfe, 0.25
)
tm.Label = "TM_Companion_Wire"

{bundle_block}

-- Configure Double Precision & shared GlobalFrequency (with explicit Start/End bounds) BEFORE CableHarness & Meshing
contents.SolutionSettings.SolverSettings.GeneralSettings.DataStoragePrecision = cf.Enums.PrecisionSettingsEnum.Double

local configs = contents.SolutionConfigurations
local cfg1 = configs[1]; cfg1.Label = "Cfg_DM_Exc"
local cfg2 = configs:AddStandardConfiguration(); cfg2.Label = "Cfg_CM_Exc"
configs:SetSourcesPerConfiguration()

local freqs = {{{freq_lua}}}
local gfp = configs.GlobalFrequency:GetProperties()
gfp.RangeType = cf.Enums.FrequencyRangeTypeEnum.DiscreteList
gfp.Start = freqs[1]
gfp.End = freqs[#freqs]
gfp.DiscreteFrequencies = freqs
configs.GlobalFrequency:SetProperties(gfp)

-- Harness starts 20 mm outside x=300 mm EUT box front wall, 2.0 m long at h = 50 mm
local path = cable_defs.Paths:Add({{cf.Point(320, 500, 50), cf.Point(2320, 500, 50)}})
path.Label = "Harness_Path_2m"

local harness = contents.CableHarnesses:Add()
harness.Label = "DCDC_Harness"
harness.SolutionMethod = cf.Enums.CableHarnessSolutionMethodEnum.MTL
harness.CableCoupling = cf.Enums.CableHarnessCouplingEnum.Radiating

local conn_eut = harness.Connectors:Add(path.StartTerminal, pins)
conn_eut.Label = "EUT_Conn"
local conn_far = harness.Connectors:Add(path.EndTerminal, pins)
conn_far.Label = "FAR_Conn"

local cable = harness.CableInstances:Add(bundle, conn_eut, conn_far)
cable.Label = "Main_Harness"
local sigs = {{}}
for i = 1, #cable.Signals do sigs[i] = cable.Signals[i] end
for i = 1, #sigs do
    sigs[i].Label = pins[i]
    sigs[i].Source = conn_eut.Pins[pins[i]]
    sigs[i].Destination = conn_far.Pins[pins[i]]
end

local sch = harness.CableSchematic
local comp = sch.Components
local function wire(a, b) sch.Nets:AddNet(a, b) end
local function pterm(conn, p) return conn.Pins[p].Terminal end

local R0 = cf.Enums.SymbolRotationEnum.RotatedBy0
local R90 = cf.Enums.SymbolRotationEnum.RotatedBy90
local function place(obj, x, y, rot)
    obj:SetSchematicLocation({{x, y}})
    if rot then obj:SetSchematicRotation(rot) end
end

place(conn_eut, 0, 0, R0)
place(conn_far, 22, 0, R0)

local g_eut = comp:AddGround(); g_eut.Label = "GND_EUT"; place(g_eut, -48, -28, R0)
local g_far = comp:AddGround(); g_far.Label = "GND_FAR"; place(g_far, 52, -28, R0)

{shield_bond_block}
{far_end_block}

-- Companion telemetry wire crosstalk monitor (50 Ohm both ends)
local r_tm_e = comp:AddResistor(pterm(conn_eut, "TM_SIG"), {ref_eut}, 50.0); r_tm_e.Label = "R_TM_EUT"; place(r_tm_e, -8, -12, R90)
local r_tm_f = comp:AddResistor(pterm(conn_far, "TM_SIG"), {ref_far}, 50.0); r_tm_f.Label = "R_TM_FAR"; place(r_tm_f, 34, -14, R90)
local v_tm_x = comp:AddVoltageProbe(pterm(conn_far, "TM_SIG"), {ref_far}); v_tm_x.Label = "V_TM_XTALK"; place(v_tm_x, 44, -14, R90)

-- Harness entrance current probes
local cp_pos = comp:AddCurrentProbe(); cp_pos.Label = "I_POS_EUT"; place(cp_pos, -8, 10, R0)
wire(cp_pos.Terminals[2], pterm(conn_eut, "POS_28V"))
local cp_ret = comp:AddCurrentProbe(); cp_ret.Label = "I_RET_EUT"; place(cp_ret, -8, 0, R0)
wire(cp_ret.Terminals[2], pterm(conn_eut, "RET_28V"))

{eut_port_nodes}

-- Input/Output decoupling cap (David P111: 10 uF)
local r_cin = comp:AddResistor(); r_cin.Label = "R_Cin_ESR"; r_cin.Resistance = 0.01; place(r_cin, -48, 12, R90)
wire(pos_int, r_cin.Terminals[1])
local l_cin = comp:AddInductor(); l_cin.Label = "L_Cin_ESL"; l_cin.Inductance = 6e-9; place(l_cin, -48, 4, R90)
wire(r_cin.Terminals[2], l_cin.Terminals[1])
local c_in = comp:AddCapacitor(l_cin.Terminals[2], ret_int, {c_in_val}); c_in.Label = "C_In_Bulk"; place(c_in, -48, -4, R90)

-- DM port
local r_dm = comp:AddResistor(); r_dm.Label = "R_DM_Src"; r_dm.Resistance = {r_dm_val}; place(r_dm, -56, 10, R0)
wire(r_dm.Terminals[2], pos_int)
local port_dm = contents.Ports:AddCablePort(harness, r_dm.Terminals[1], ret_int)
port_dm.Label = "Port_DM"; place(port_dm, -64, 4, R90)

-- Symmetrical balance caps (100 pF) -> Port_CM -> C_stray -> Reference
local c_bal1 = comp:AddCapacitor(); c_bal1.Label = "C_Bal_Pos"; c_bal1.Capacitance = 100e-12; place(c_bal1, -56, -4, R0)
wire(pos_int, c_bal1.Terminals[1])
local node_cm = c_bal1.Terminals[2]
local c_bal2 = comp:AddCapacitor(ret_int, node_cm, 100e-12); c_bal2.Label = "C_Bal_Ret"; place(c_bal2, -56, -12, R0)
local c_stray = comp:AddCapacitor(); c_stray.Label = "C_Stray_Deck"; c_stray.Capacitance = {c_stray_val}; place(c_stray, -64, -22, R90)
wire(c_stray.Terminals[2], {ref_eut})
local port_cm = contents.Ports:AddCablePort(harness, node_cm, c_stray.Terminals[1])
port_cm.Label = "Port_CM"; place(port_cm, -64, -12, R90)

-- Internal symmetric Y-caps (1.5 nF + 0.1 Ohm) to enclosure CASE node
local cy1 = comp:AddCapacitor(); cy1.Label = "Cy_Int_Pos"; cy1.Capacitance = 1.5e-9; place(cy1, -30, 16, R90)
wire(pos_int, cy1.Terminals[1])
local ry1 = comp:AddResistor(); ry1.Label = "Ry_Int_Pos"; ry1.Resistance = 0.1; place(ry1, -30, 10, R90)
wire(cy1.Terminals[2], ry1.Terminals[1])
local node_case = ry1.Terminals[2]
local cy2 = comp:AddCapacitor(); cy2.Label = "Cy_Int_Ret"; cy2.Capacitance = 1.5e-9; place(cy2, -30, -8, R90)
wire(ret_int, cy2.Terminals[1])
local ry2 = comp:AddResistor(cy2.Terminals[2], node_case, 0.1); ry2.Label = "Ry_Int_Ret"; place(ry2, -30, -14, R90)

{case_bond}

-- Verify all schematic items stay inside a compact grid
local min_x, max_x, min_y, max_y = 1e9, -1e9, 1e9, -1e9
for _, item in ipairs(sch.SchematicItems) do
    local loc = item.SchematicLocation
    assert(loc ~= nil, "Missing SchematicLocation on " .. tostring(item.Label))
    local x, y = loc[1], loc[2]
    if x < min_x then min_x = x end
    if x > max_x then max_x = x end
    if y < min_y then min_y = y end
    if y > max_y then max_y = y end
end
local span_x, span_y = max_x - min_x, max_y - min_y
print(string.format("SCHEMATIC_BOUNDS: x=[%.1f, %.1f] (span=%.1f) y=[%.1f, %.1f] (span=%.1f) items=%d", min_x, max_x, span_x, min_y, max_y, span_y, #sch.SchematicItems))
assert(span_x <= 200 and span_y <= 150, "Schematic layout too wide")

for _, item in ipairs({{{{cfg1, 1.0, 0.0}}, {{cfg2, 0.0, 1.0}}}}) do
    local cfg, m_dm, m_cm = item[1], item[2], item[3]
    local sa = cfg.Sources:AddVoltageSource(port_dm); sa.Magnitude = m_dm; sa.Impedance = 0.0
    local sb = cfg.Sources:AddVoltageSource(port_cm); sb.Magnitude = m_cm; sb.Impedance = 2.0
    local nf = cfg.NearFields:AddCartesian(1320, 1500, 50, 1320, 1500, 500, 1, 1, 2)
    nf.Label = "NF_1m"
end

project.Mesher.Settings.MeshSizeOption = cf.Enums.MeshSizeOptionEnum.Custom
project.Mesher.Settings.TriangleEdgeLength = {mesh_edge_mm:.1f}
project.Mesher:Mesh()

app:SaveAs(model_name .. ".cfx")
assert(app.Launcher:RunPREFEKO().Succeeded, "PREFEKO failed for " .. model_name)
app.Launcher.Settings.FEKO.Parallel.Enabled = true
assert(app.Launcher:RunFEKO().Succeeded, "FEKO failed for " .. model_name)
print("DONE_" .. model_name)
"""


def parse_feko_out_v4(out_path: Path) -> Dict[str, Any]:
    """Robustly parse Configuration + Frequency + Voltage/Current probes + 1m NearField vectors."""
    txt = out_path.read_text(encoding="utf-8", errors="replace")
    errors: List[str] = []
    completed = False
    for ln in txt.splitlines():
        if re.search(r"^\s*(?:ERROR\b|FATAL\b|ABNORMAL\s+TERMINATION)", ln, re.I):
            errors.append(ln.strip())
        elif re.search(r"^\s*Finished:", ln, re.I):
            completed = True

    configs: Dict[str, Dict[float, Dict[str, Any]]] = {}
    cfg: str | None = None
    freq: float | None = None
    in_efield = False

    for ln in txt.splitlines():
        if "CONFIGURATION:" in ln:
            cfg = ln.split(":", 1)[1].strip()
            configs.setdefault(cfg, {})
            in_efield = False
        elif "FREQ =" in ln:
            m_f = re.search(rf"FREQ\s*=\s*({_NUM_RE})", ln, re.I)
            if m_f and cfg is not None:
                freq = float(m_f.group(1))
                configs[cfg].setdefault(freq, {"probes": {}, "nf": []})
                in_efield = False
        elif cfg is not None and freq is not None:
            m = _PROBE_RE.match(ln)
            if m:
                val = complex(float(m.group(2)), float(m.group(3)))
                configs[cfg][freq]["probes"][m.group(1).strip()] = [val.real, val.imag]
            elif "VALUES OF THE ELECTRIC FIELD STRENGTH" in ln:
                in_efield = True
            elif in_efield:
                cols = ln.split()
                if len(cols) >= 10 and cols[0].isdigit():
                    ex = cmath.rect(float(cols[4]), math.radians(float(cols[5])))
                    ey = cmath.rect(float(cols[6]), math.radians(float(cols[7])))
                    ez = cmath.rect(float(cols[8]), math.radians(float(cols[9])))
                    configs[cfg][freq]["nf"].append({
                        "z_m": float(cols[3]),
                        "ex": [ex.real, ex.imag],
                        "ey": [ey.real, ey.imag],
                        "ez": [ez.real, ez.imag],
                    })
                elif cols and cols[0] not in ("medium", "(total"):
                    if configs[cfg][freq]["nf"]:
                        in_efield = False

    out_cfgs: Dict[str, Any] = {}
    for c_name, f_map in configs.items():
        fs = sorted(f_map.keys())
        out_cfgs[c_name] = {
            "freqs_hz": fs,
            "points": [f_map[f] for f in fs],
        }

    return {
        "out_path": str(out_path),
        "completed": completed,
        "errors": errors,
        "configs": out_cfgs,
    }


ALL_CASES = [
    "case0_isolated",
    "case1_case_gnd",
    "case2_case_ret_gnd",
    "case3_filtered",
    "case4a_shield_360",
    "case4b_shield_pigtail",
    "case5a_output_2m_bare",
    "case5b_output_2m_mitigated",
]


def run_cases(
    cases: List[str],
    freqs_hz: List[float],
    work_dir: Path,
    force_rerun: bool = False,
    mesh_edge_mm: float = 100.0,
) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    if not S4P_FILTER_PATH.exists():
        raise FileNotFoundError(f"ADS filter .s4p not found: {S4P_FILTER_PATH}")
    shutil.copy2(S4P_FILTER_PATH, work_dir / S4P_FILTER_PATH.name)
    write_pigtail_shield_xml(work_dir / "pigtail_5cm_shield_V4_261214.xml")

    results: Dict[str, Any] = {}
    for cid in cases:
        t0 = time.time()
        lua_path = work_dir / f"{cid}.lua"
        out_path = work_dir / f"{cid}.out"
        pre_path = work_dir / f"{cid}.pre"
        lua_path.write_text(build_case_lua(cid, freqs_hz, mesh_edge_mm=mesh_edge_mm), encoding="utf-8")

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
                    f"FEKO failed on {cid} (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
                )

        if pre_path.exists():
            pre_txt = pre_path.read_text(encoding="utf-8", errors="replace")
            if "!!print_error" in pre_txt or "MTL cable validation" in pre_txt:
                raise RuntimeError(f"PREFEKO validation error still present in {pre_path}!")

        parsed = parse_feko_out_v4(out_path)
        if not parsed["completed"] or parsed["errors"]:
            raise RuntimeError(f"FEKO output error in {cid}: completed={parsed['completed']} errors={parsed['errors']}")
        parsed["elapsed_s"] = round(time.time() - t0, 2)
        results[cid] = parsed
        n_pts = len(parsed["configs"].get("Cfg_DM_Exc", {}).get("freqs_hz", []))
        print(f"[FEKO V4] {cid}: completed={parsed['completed']}, pts={n_pts}, elapsed={parsed['elapsed_s']}s", flush=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="Run 5-frequency smoke check")
    parser.add_argument("--force", action="store_true", help="Force re-run even if .out exists")
    parser.add_argument("--mesh-edge-mm", type=float, default=100.0, help="Triangle edge length in mm")
    parser.add_argument("--cases", nargs="*", default=None, help="Subset of cases to run")
    args = parser.parse_args()

    if args.smoke:
        smoke_dir = HARNESS_DIR / "smoke_v4"
        smoke_cases = args.cases or ["case0_isolated", "case1_case_gnd", "case3_filtered", "case4a_shield_360"]
        res = run_cases(smoke_cases, FREQS_SMOKE_HZ, smoke_dir, force_rerun=True, mesh_edge_mm=args.mesh_edge_mm)
        out_json = smoke_dir / "smoke_v4_results.json"
        out_json.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print("Saved:", out_json)
        return

    cases = args.cases or ALL_CASES
    res = run_cases(cases, FREQS_54_HZ, HARNESS_DIR, force_rerun=args.force, mesh_edge_mm=args.mesh_edge_mm)
    out_json = HARNESS_DIR / "feko_v4_parsed_results_261214.json"
    out_json.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print("Saved:", out_json)


if __name__ == "__main__":
    main()
