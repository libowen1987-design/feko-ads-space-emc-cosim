# -*- coding: utf-8 -*-
"""Build a GUI-openable Keysight ADS 2027 OpenAccess workspace (ADS_SpaceEMC_wrk)
containing 4 schematics + simulated datasets + pre-configured Data Displays:
  1. PDN_Baseline      (1-port PDN without local MLCC decoupling array)
  2. PDN_Optimized     (1-port PDN with 4-tier MLCC + low-ESL decoupling)
  3. CM_Filter         (2-port common-mode choke + Pi Y-cap EMI filter)
  4. Cosim_EM_Circuit  (2-port EM-Circuit cascade: CM_Filter + FEKO .s3p + 50 Ohm chassis load)

Must be executed with ADS 2027 Python:
  D:\\Program Files\\Keysight\\ADS2027\\tools\\python\\python.exe
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

import keysight.ads.de as de
from keysight.ads.de import db_uu
import keysight.ads.dds as dds

ADS_HOME = Path(os.environ.get("HPEESOF_DIR", r"C:\Program Files\Keysight\ADS2027"))
DEMO_DIR = Path(__file__).resolve().parent
WRK_DIR = DEMO_DIR / "ads_pdn" / "ADS_SpaceEMC_wrk"
LIB_NAME = "SpaceEMC_lib"
S3P_SRC = DEMO_DIR / "satellite_cavity_coupling_V1_261209.s3p"


def build_ads_env() -> Dict[str, str]:
    env = os.environ.copy()
    hpeesof_dir = str(ADS_HOME)
    simarch = "win32_64"
    env["HPEESOF_DIR"] = hpeesof_dir
    env["COMPL_DIR"] = hpeesof_dir
    env["SIMARCH"] = simarch
    env["TIBURON_HOME"] = str(ADS_HOME / "tiburonda")
    ads_paths = [
        str(ADS_HOME / "bin"),
        str(ADS_HOME / "tools" / "python"),
        str(ADS_HOME / "lib" / simarch),
        str(ADS_HOME / "circuit" / f"lib.{simarch}"),
    ]
    env["PATH"] = os.pathsep.join(ads_paths) + os.pathsep + env.get("PATH", "")
    return env


def set_param(inst: object, name: str, val: str) -> None:
    for p in inst.parameters:
        if p.name == name:
            p.value = val
            return
    raise KeyError(f"Parameter {name!r} not found on {inst.name}")


def pin_xy(inst: object, pin_id: int | str) -> Tuple[float, float]:
    for it in inst.inst_terms:
        tid = it.term_number if it.is_numbered else it.term_name
        if tid == pin_id:
            pt = it.inst_pins[0].snap_point
            return (float(pt.x), float(pt.y))
    raise KeyError(f"Pin {pin_id!r} not found on {inst.name}")


def add_gnd_at(des: object, xy: Tuple[float, float], name: str | None = None) -> object:
    return des.add_instance("ads_rflib:GROUND:symbol", xy, name=name)


def configure_sparam_log(sp: object, start: str = "10e3 Hz", stop: str = "2.5e9 Hz", dec: str = "80", calc_z: str = "no") -> None:
    set_param(sp, "SweepVar", '"freq"')
    set_param(sp, "Sort", "LOG START STOP DEC")
    set_param(sp, "Start", start)
    set_param(sp, "Stop", stop)
    set_param(sp, "Dec", dec)
    set_param(sp, "Step", "")
    set_param(sp, "CalcS", "yes")
    set_param(sp, "CalcY", "no")
    set_param(sp, "CalcZ", calc_z)


def configure_sparam_linear(sp: object, start: str, stop: str, step: str, calc_z: str = "no") -> None:
    set_param(sp, "SweepVar", '"freq"')
    set_param(sp, "Sort", "LINEAR START STEP")
    set_param(sp, "Start", start)
    set_param(sp, "Stop", stop)
    set_param(sp, "Step", step)
    set_param(sp, "CalcS", "yes")
    set_param(sp, "CalcY", "no")
    set_param(sp, "CalcZ", calc_z)


def build_pdn_schematic(cell_name: str, branches: List[Tuple[str, List[Tuple[str, str, str]]]]) -> Tuple[str, str]:
    """Build a 1-port parallel-RLC PDN schematic.

    branches: list of (label, [(elem_type 'R'|'L'|'C', inst_name, value_str), ...])
    Each branch is placed vertically in parallel between the top PDN bus (y=0.0) and GROUND.
    """
    lcv_str = f"{LIB_NAME}:{cell_name}:schematic"
    des = db_uu.create_schematic(lcv_str)

    # Term1 at (-2.0, 0.0) with pin 1 at (-2.0, 0.0), pin 2 at (-1.0, 0.0) -> rotate -90 so pin 1 is top (0), pin 2 is bottom (-1)
    term = des.add_instance("ads_simulation:Term:symbol", (-2.0, 0.0), name="Term1", angle=-90.0)
    set_param(term, "Num", "1")
    set_param(term, "Z", "50 Ohm")
    p_term_top = pin_xy(term, 1)
    p_term_gnd = pin_xy(term, 2)
    add_gnd_at(des, p_term_gnd, name="GND_Term1")

    bus_points = [p_term_top]
    x_step = 2.0
    for idx, (_label, elems) in enumerate(branches):
        bx = idx * x_step
        y_cur = -1.0
        first_top = None
        last_bot = None
        for etype, iname, val_str in elems:
            lcv_elem = f"ads_rflib:{etype}:symbol"
            # Rotate -90 deg: original pins (0,0)->(1,0) become (0,0)->(0,-1)
            inst = des.add_instance(lcv_elem, (bx, y_cur), name=iname, angle=-90.0)
            set_param(inst, etype, val_str)
            p1 = pin_xy(inst, 1)
            p2 = pin_xy(inst, 2)
            # Ensure top pin is at higher y
            top_pt = p1 if p1[1] >= p2[1] else p2
            bot_pt = p2 if p1[1] >= p2[1] else p1
            if first_top is None:
                first_top = top_pt
            else:
                if abs(last_bot[0] - top_pt[0]) > 1e-6 or abs(last_bot[1] - top_pt[1]) > 1e-6:
                    des.add_wire([last_bot, top_pt])
            last_bot = bot_pt
            y_cur -= 1.5
        # Wire branch top up to main PDN bus y = p_term_top[1]
        bus_pt = (first_top[0], p_term_top[1])
        des.add_wire([bus_pt, first_top])
        bus_points.append(bus_pt)
        add_gnd_at(des, last_bot, name=f"GND_B{idx+1}")

    # Continuous top PDN bus wire connecting Term1 to all parallel branches
    des.add_wire(bus_points)

    sp = des.add_instance("ads_simulation:S_Param:symbol", (0.0, 2.0), name="SP1")
    configure_sparam_log(sp, start="10e3 Hz", stop="2.5e9 Hz", dec="80", calc_z="yes")

    des.save_design()
    netlist = des.generate_netlist()
    return lcv_str, netlist


def build_cm_filter_schematic() -> Tuple[str, str]:
    """Build 2-port CM_Filter schematic: Term1 -- Cy1/Ry1/Ly1 -- (Lcm // Rcore // Cp) -- Cy2/Ry2/Ly2 -- Term2."""
    lcv_str = f"{LIB_NAME}:CM_Filter:schematic"
    des = db_uu.create_schematic(lcv_str)

    term1 = des.add_instance("ads_simulation:Term:symbol", (-4.0, 0.0), name="Term1", angle=-90.0)
    set_param(term1, "Num", "1")
    set_param(term1, "Z", "50 Ohm")
    p_in = pin_xy(term1, 1)
    add_gnd_at(des, pin_xy(term1, 2), name="GND_T1")

    def add_shunt_ycap(bx: float, tag: str) -> Tuple[float, float]:
        cy = des.add_instance("ads_rflib:C:symbol", (bx, -1.0), name=f"Cy{tag}", angle=-90.0)
        set_param(cy, "C", "2.2 nF")
        ry = des.add_instance("ads_rflib:R:symbol", (bx, -2.5), name=f"Ry{tag}", angle=-90.0)
        set_param(ry, "R", "0.15 Ohm")
        ly = des.add_instance("ads_rflib:L:symbol", (bx, -4.0), name=f"Ly{tag}", angle=-90.0)
        set_param(ly, "L", "0.45 nH")

        top_c = pin_xy(cy, 1)
        des.add_wire([(bx, p_in[1]), top_c])
        des.add_wire([pin_xy(cy, 2), pin_xy(ry, 1)])
        des.add_wire([pin_xy(ry, 2), pin_xy(ly, 1)])
        add_gnd_at(des, pin_xy(ly, 2), name=f"GND_Y{tag}")
        return (bx, p_in[1])

    node_in = add_shunt_ycap(-1.5, "1")

    # Series parallel CM choke (Lcm at y=0, Rcore at y=1.5, Cp at y=3.0)
    lcm = des.add_instance("ads_rflib:L:symbol", (1.0, 0.0), name="Lcm")
    set_param(lcm, "L", "2.2 uH")
    rcore = des.add_instance("ads_rflib:R:symbol", (1.0, 1.5), name="Rcore")
    set_param(rcore, "R", "1200 Ohm")
    cp = des.add_instance("ads_rflib:C:symbol", (1.0, 3.0), name="Cp")
    set_param(cp, "C", "0.6 pF")

    node_out = add_shunt_ycap(4.5, "2")

    # Connect left junctions and right junctions
    l_lcm, r_lcm = pin_xy(lcm, 1), pin_xy(lcm, 2)
    l_rc, r_rc = pin_xy(rcore, 1), pin_xy(rcore, 2)
    l_cp, r_cp = pin_xy(cp, 1), pin_xy(cp, 2)

    des.add_wire([p_in, node_in, l_lcm])
    des.add_wire([l_lcm, l_rc, l_cp])
    des.add_wire([r_lcm, r_rc, r_cp])
    des.add_wire([r_lcm, node_out])

    term2 = des.add_instance("ads_simulation:Term:symbol", (6.5, 0.0), name="Term2", angle=-90.0)
    set_param(term2, "Num", "2")
    set_param(term2, "Z", "50 Ohm")
    p_out = pin_xy(term2, 1)
    add_gnd_at(des, pin_xy(term2, 2), name="GND_T2")
    des.add_wire([node_out, p_out])

    sp = des.add_instance("ads_simulation:S_Param:symbol", (1.0, 5.0), name="SP1")
    configure_sparam_log(sp, start="10e3 Hz", stop="2.5e9 Hz", dec="80", calc_z="no")

    des.save_design()
    netlist = des.generate_netlist()
    return lcv_str, netlist


def build_cosim_em_circuit_schematic(s3p_rel_path: str) -> Tuple[str, str]:
    """Build unified EM-Circuit Co-Simulation schematic cascading CM_Filter + FEKO S3P + Chassis load."""
    lcv_str = f"{LIB_NAME}:Cosim_EM_Circuit:schematic"
    des = db_uu.create_schematic(lcv_str)

    # Port 1: Compute noise source (50 Ohm)
    term1 = des.add_instance("ads_simulation:Term:symbol", (-4.5, 0.0), name="Term1_ComputeNoise", angle=-90.0)
    set_param(term1, "Num", "1")
    set_param(term1, "Z", "50 Ohm")
    p_in = pin_xy(term1, 1)
    add_gnd_at(des, pin_xy(term1, 2), name="GND_T1")

    def add_shunt_ycap(bx: float, tag: str) -> Tuple[float, float]:
        cy = des.add_instance("ads_rflib:C:symbol", (bx, -1.0), name=f"Cy{tag}", angle=-90.0)
        set_param(cy, "C", "2.2 nF")
        ry = des.add_instance("ads_rflib:R:symbol", (bx, -2.5), name=f"Ry{tag}", angle=-90.0)
        set_param(ry, "R", "0.15 Ohm")
        ly = des.add_instance("ads_rflib:L:symbol", (bx, -4.0), name=f"Ly{tag}", angle=-90.0)
        set_param(ly, "L", "0.45 nH")
        des.add_wire([(bx, p_in[1]), pin_xy(cy, 1)])
        des.add_wire([pin_xy(cy, 2), pin_xy(ry, 1)])
        des.add_wire([pin_xy(ry, 2), pin_xy(ly, 1)])
        add_gnd_at(des, pin_xy(ly, 2), name=f"GND_Y{tag}")
        return (bx, p_in[1])

    node_y1 = add_shunt_ycap(-2.0, "1")
    lcm = des.add_instance("ads_rflib:L:symbol", (0.0, 0.0), name="Lcm")
    set_param(lcm, "L", "2.2 uH")
    rcore = des.add_instance("ads_rflib:R:symbol", (0.0, 1.5), name="Rcore")
    set_param(rcore, "R", "1200 Ohm")
    cp = des.add_instance("ads_rflib:C:symbol", (0.0, 3.0), name="Cp")
    set_param(cp, "C", "0.6 pF")
    node_y2 = add_shunt_ycap(3.0, "2")

    l_lcm, r_lcm = pin_xy(lcm, 1), pin_xy(lcm, 2)
    l_rc, r_rc = pin_xy(rcore, 1), pin_xy(rcore, 2)
    l_cp, r_cp = pin_xy(cp, 1), pin_xy(cp, 2)
    des.add_wire([p_in, node_y1, l_lcm])
    des.add_wire([l_lcm, l_rc, l_cp])
    des.add_wire([r_lcm, r_rc, r_cp])
    des.add_wire([r_lcm, node_y2])

    # FEKO 3-port EM block (ads_datacmps:S3P:symbol)
    # Pins: 1=(0,0), 2=(1,0), 3=(0.5,-0.5), 4=(1,-0.5) [Ref]
    s3p = des.add_instance("ads_datacmps:S3P:symbol", (5.5, 0.0), name="FEKO_Bay_S3P")
    set_param(s3p, "File", f'"{s3p_rel_path}"')
    set_param(s3p, "Type", '"touchstone"')

    s3p_p1 = pin_xy(s3p, 1)
    s3p_p2 = pin_xy(s3p, 2)
    s3p_p3 = pin_xy(s3p, 3)
    s3p_ref = pin_xy(s3p, 4)

    # Connect CM filter output -> FEKO S3P Port 1 (Compute Noise input)
    des.add_wire([node_y2, s3p_p1])
    # Ground S3P reference pin 4
    add_gnd_at(des, s3p_ref, name="GND_S3P_Ref")

    # Terminate S3P Port 2 (Chassis CM path) in 50 Ohm structural load to ground
    r_chassis = des.add_instance("ads_rflib:R:symbol", (8.0, -1.0), name="R_ChassisLoad", angle=-90.0)
    set_param(r_chassis, "R", "50 Ohm")
    r_ch_top = pin_xy(r_chassis, 1)
    r_ch_bot = pin_xy(r_chassis, 2)
    des.add_wire([s3p_p2, (r_ch_top[0], s3p_p2[1]), r_ch_top])
    add_gnd_at(des, r_ch_bot, name="GND_Chassis")

    # Connect S3P Port 3 (GNSS Rx front-end) -> Term2
    term2 = des.add_instance("ads_simulation:Term:symbol", (10.0, -1.5), name="Term2_GNSS_Rx", angle=-90.0)
    set_param(term2, "Num", "2")
    set_param(term2, "Z", "50 Ohm")
    p_rx = pin_xy(term2, 1)
    add_gnd_at(des, pin_xy(term2, 2), name="GND_Rx")
    des.add_wire([s3p_p3, (s3p_p3[0], p_rx[1]), p_rx])

    sp = des.add_instance("ads_simulation:S_Param:symbol", (4.5, 4.0), name="SP1")
    configure_sparam_linear(sp, start="500e6 Hz", stop="2000e6 Hz", step="25e6 Hz", calc_z="no")

    des.save_design()
    netlist = des.generate_netlist()
    return lcv_str, netlist


def run_hpeesofsim_in_data(data_dir: Path, net_name: str, env: Dict[str, str]) -> Path:
    hpeesofsim = ADS_HOME / "bin" / "hpeesofsim.exe"
    raw_name = f"{net_name}.raw"
    proc = subprocess.run(
        [str(hpeesofsim), "-r", raw_name, net_name],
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
        raise RuntimeError(
            f"hpeesofsim failed for {net_name} (rc={proc.returncode}).\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return data_dir / raw_name


def create_dds_displays(wrk_dir: Path) -> List[str]:
    """Create 3 pre-configured .dds Data Display files using keysight.ads.dds."""
    created: List[str] = []

    # 1. PDN_Comparison.dds
    dds_pdn = dds.new_dds_file(dataset="PDN_Baseline", path=str(wrk_dir))
    p0 = dds_pdn.pages[0]
    plot_pdn = p0.add_plot(
        location=dds.Rect(top_left=(0, 0), bottom_right=(8500, 4800)),
        traces=["mag(PDN_Baseline..Z(1,1))", "mag(PDN_Optimized..Z(1,1))"],
        title="PDN Impedance |Z(1,1)|: Baseline vs Optimized (Ohm)",
    )
    for ax in plot_pdn.axes:
        if ax.name in ("X Axis", "Bottom X Axis", "Y Axis"):
            ax.is_logarithmic = True
    dds_pdn.save(str(wrk_dir / "PDN_Comparison.dds"))
    dds_pdn.close()
    created.append(str(wrk_dir / "PDN_Comparison.dds"))

    # 2. CM_Filter.dds
    dds_cmf = dds.new_dds_file(dataset="CM_Filter", path=str(wrk_dir))
    p1 = dds_cmf.pages[0]
    plot_cmf = p1.add_plot(
        location=dds.Rect(top_left=(0, 0), bottom_right=(8500, 4800)),
        traces=["dB(S(2,1))", "dB(S(1,1))"],
        title="Common-Mode Filter Insertion Loss dB(S21) & Return Loss dB(S11)",
    )
    for ax in plot_cmf.axes:
        if ax.name in ("X Axis", "Bottom X Axis"):
            ax.is_logarithmic = True
    dds_cmf.save(str(wrk_dir / "CM_Filter.dds"))
    dds_cmf.close()
    created.append(str(wrk_dir / "CM_Filter.dds"))

    # 3. Cosim_EM_Circuit.dds
    dds_cosim = dds.new_dds_file(dataset="Cosim_EM_Circuit", path=str(wrk_dir))
    p2 = dds_cosim.pages[0]
    p2.add_plot(
        location=dds.Rect(top_left=(0, 0), bottom_right=(8500, 4800)),
        traces=["dB(S(2,1))", "dB(S(1,1))"],
        title="FEKO (.s3p) + ADS (CM Filter) Cascaded Coupling dB(S21)",
    )
    dds_cosim.save(str(wrk_dir / "Cosim_EM_Circuit.dds"))
    dds_cosim.close()
    created.append(str(wrk_dir / "Cosim_EM_Circuit.dds"))

    return created


def main() -> None:
    if WRK_DIR.exists():
        shutil.rmtree(WRK_DIR)
    WRK_DIR.parent.mkdir(parents=True, exist_ok=True)

    ws = de.create_workspace(str(WRK_DIR))
    ws.open()
    try:
        lib_dir = WRK_DIR / LIB_NAME
        de.create_new_library(LIB_NAME, str(lib_dir))
        ws.add_library(LIB_NAME, str(lib_dir), de.LibraryMode.NON_SHARED)

        data_dir = WRK_DIR / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        s3p_dst = data_dir / S3P_SRC.name
        # Ensure strict Touchstone v1 header (# Hz S RI R 50) without per-point skrf z0 comments
        s3p_text = S3P_SRC.read_text(encoding="utf-8")
        lines_clean = []
        for ln in s3p_text.splitlines():
            if ln.strip() == "# Hz S RI R":
                lines_clean.append("# Hz S RI R 50")
            elif ln.startswith("! Port Impedance "):
                continue
            else:
                lines_clean.append(ln)
        s3p_dst.write_text("\n".join(lines_clean) + "\n", encoding="utf-8")

        # Build all 4 schematics
        baseline_branches = [
            ("VRM", [("R", "R_vrm", "0.8 mOhm"), ("L", "L_vrm", "20.5 nH")]),
            ("Bulk", [("C", "C_bulk", "940 uF"), ("R", "R_bulk", "6.0 mOhm"), ("L", "L_bulk", "2.0 nH")]),
            ("OnDie", [("C", "C_die", "400 nF"), ("R", "R_die", "8.0 mOhm"), ("L", "L_die", "0.06 nH")]),
        ]
        optimized_branches = [
            ("VRM", [("R", "R_vrm", "0.5 mOhm"), ("L", "L_vrm", "5.0 nH")]),
            ("Bulk", [("C", "C_bulk", "1880 uF"), ("R", "R_bulk", "1.5 mOhm"), ("L", "L_bulk", "0.45 nH")]),
            ("Tier1", [("C", "C_t1", "792 uF"), ("R", "R_t1", "0.083 mOhm"), ("L", "L_t1", "0.0125 nH")]),
            ("Tier2", [("C", "C_t2", "64 uF"), ("R", "R_t2", "0.078 mOhm"), ("L", "L_t2", "0.0044 nH")]),
            ("Tier3", [("C", "C_t3", "12 uF"), ("R", "R_t3", "0.083 mOhm"), ("L", "L_t3", "0.0015 nH")]),
            ("Tier4", [("C", "C_t4", "1.6 uF"), ("R", "R_t4", "0.094 mOhm"), ("L", "L_t4", "0.00075 nH")]),
            ("OnDie", [("C", "C_die", "4 uF"), ("R", "R_die", "1.2 mOhm"), ("L", "L_die", "0.002 nH")]),
        ]

        cells_netlists: Dict[str, str] = {}
        for cname, branches in [("PDN_Baseline", baseline_branches), ("PDN_Optimized", optimized_branches)]:
            _, net = build_pdn_schematic(cname, branches)
            cells_netlists[cname] = net

        _, net_cmf = build_cm_filter_schematic()
        cells_netlists["CM_Filter"] = net_cmf

        # S3P file path relative to workspace data/ directory (or workspace root)
        _, net_cosim = build_cosim_em_circuit_schematic(S3P_SRC.name)
        cells_netlists["Cosim_EM_Circuit"] = net_cosim

    finally:
        ws.close()

    # Simulate all 4 schematic-generated netlists via hpeesofsim.exe inside WRK_DIR/data
    data_dir = WRK_DIR / "data"
    env = build_ads_env()
    sim_summary: Dict[str, Dict[str, object]] = {}
    for cname, net_txt in cells_netlists.items():
        # Set TopDesignName-consistent Dataset name via Options OutputPlan / -o or raw;
        # hpeesofsim writes <TopDesignCell>.ds automatically when TopDesignName="SpaceEMC_lib:<cell>:schematic"
        net_file = data_dir / f"{cname}_generated.net"
        net_file.write_text(net_txt, encoding="utf-8")
        raw_path = run_hpeesofsim_in_data(data_dir, net_file.name, env)
        ds_path = data_dir / f"{cname}.ds"
        sim_summary[cname] = {
            "netlist": str(net_file),
            "raw_exists": raw_path.exists(),
            "ds_path": str(ds_path),
            "ds_exists": ds_path.exists(),
            "ds_bytes": ds_path.stat().st_size if ds_path.exists() else 0,
        }

    dds_files = create_dds_displays(WRK_DIR)

    # Strict re-open verification
    is_wrk = bool(de.directory_is_workspace(str(WRK_DIR)))
    reopened_cells: Dict[str, int] = {}
    ws2 = de.open_workspace(str(WRK_DIR))
    try:
        for cname in ("PDN_Baseline", "PDN_Optimized", "CM_Filter", "Cosim_EM_Circuit"):
            des_ro = db_uu.open_design(f"{LIB_NAME}:{cname}:schematic", db_uu.DesignMode.READ_ONLY)
            reopened_cells[cname] = len(list(des_ro.instances))
    finally:
        de.close_workspace()

    dds_verified: Dict[str, bool] = {}
    for dds_p in dds_files:
        df = dds.open_dds_file(dds_p)
        try:
            df.recalculate_equations()
            dds_verified[Path(dds_p).name] = True
        finally:
            df.close()

    report = {
        "workspace_dir": str(WRK_DIR),
        "directory_is_workspace": is_wrk,
        "reopened_schematic_instance_counts": reopened_cells,
        "simulations": sim_summary,
        "dds_verified": dds_verified,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
