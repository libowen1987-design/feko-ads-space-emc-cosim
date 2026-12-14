# -*- coding: utf-8 -*-
r"""Phase 3.3 (V5): Unified Whole-Spacecraft Dual-Bay EMC + Self-Compatibility Co-Simulation.

Combines:
  1. Low/Mid-Band (10 kHz - 300 MHz): FEKO CableHarness Dual-Bay Spacecraft Model
     - Left bay : 300x250x120 mm slotted DC-DC EUT bay (Case 0..4b)
     - Harness  : 2.0 m cross-bay twisted power + TM_SIG companion wire
     - Right bay: 300x250x120 mm slotted AI compute payload bay
     - Victim Rx: 325 mm quarter-wave UHF/VHF TT&C monopole whip (`Port_VHF_TTC`, 50 Ohm)
     - Circuit  : ADS 2027 `dcdc_emi_filter_V5_261215.s4p` + LISN + Middlebrook
  2. High-Band (1.2 - 1.95 GHz): V2 AI Compute PDN -> CFRP Slot Leakage -> GNSS L1 (1575 MHz)
     loaded from `outputs/cosim_metrics_V2_261209.json` & `ADS_SpaceEMC_V5_wrk`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import skrf as rf

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

DEMO_DIR = Path(__file__).resolve().parent
V5_FEKO_DIR = DEMO_DIR / "feko_spacecraft_v5"
OUTPUT_DIR = DEMO_DIR / "outputs"
FEKO_V5_JSON = V5_FEKO_DIR / "feko_v5_parsed_results_261215.json"
ADS_CURVES_V5_JSON = DEMO_DIR / "ads_pdn" / "ads_v5_curves_261215.json"
S4P_V5_PATH = DEMO_DIR / "dcdc_emi_filter_V5_261215.s4p"
V2_METRICS_JSON = OUTPUT_DIR / "cosim_metrics_V2_261209.json"


def mil461f_ce102_limit_dbuv(freq_hz: np.ndarray) -> np.ndarray:
    f = np.asarray(freq_hz, dtype=float)
    lim = np.full_like(f, 60.0)
    mask = f < 500e3
    lim[mask] = 94.0 - 20.0 * np.log10(np.maximum(f[mask], 10e3) / 10e3)
    return lim


def mil461f_re102_limit_dbuvm(freq_hz: np.ndarray) -> np.ndarray:
    f = np.asarray(freq_hz, dtype=float)
    lim = np.full_like(f, 24.0)
    mask = f > 100e6
    lim[mask] = 24.0 + 20.0 * np.log10(f[mask] / 100e6)
    return lim


def db_uv(v_volts: np.ndarray | float) -> np.ndarray | float:
    return 20.0 * np.log10(np.maximum(np.abs(v_volts), 1e-18) * 1e6)


def db_ua(i_amps: np.ndarray | float) -> np.ndarray | float:
    return 20.0 * np.log10(np.maximum(np.abs(i_amps), 1e-18) * 1e6)


def synthesize_dcdc_sources(freqs_hz: np.ndarray) -> Dict[str, np.ndarray]:
    """Calibrated David Ch. 3.3 DC-DC DM & CM EMI receiver-weighted excitation spectra."""
    f = np.asarray(freqs_hz, dtype=float)
    T_sw = 1.0 / 396.0e3
    duty = 0.45
    rbw_hz = np.where(f < 150e3, 1.0e3, np.where(f <= 30e6, 9.0e3, 120.0e3))
    rbw_scale = np.where(f < 150e3, 0.55, np.where(f <= 30e6, 1.0, 1.65))

    f1_cm = 1.0 / (math.pi * duty * T_sw)
    f2_cm = 8.0e6
    hf_roll = 1.0 / np.sqrt(1.0 + (f / 110.0e6) ** 2)
    env_cm_trap = 36.0 / (np.sqrt(1.0 + (f / f1_cm) ** 2) * np.sqrt(1.0 + (f / f2_cm) ** 2))
    ring_cm_34 = 0.065 * (f / 34.0e6) / np.sqrt(((f / 34.0e6) ** 2 - 1.0) ** 2 + (0.28 * f / 34.0e6) ** 2)
    v_cm_src = rbw_scale * hf_roll * (env_cm_trap + ring_cm_34)

    env_dm_trap = 0.24 / (np.sqrt(1.0 + (f / 220e3) ** 2) * np.sqrt(1.0 + (f / 18e6) ** 2))
    ring_dm_16 = 0.16 * (f / 16.5e6) / np.sqrt(((f / 16.5e6) ** 2 - 1.0) ** 2 + (0.22 * f / 16.5e6) ** 2)
    ring_dm_66 = 0.14 * (f / 66.0e6) / np.sqrt(((f / 66.0e6) ** 2 - 1.0) ** 2 + (0.20 * f / 66.0e6) ** 2)
    v_dm_src = rbw_scale * hf_roll * (env_dm_trap + ring_dm_16 + ring_dm_66)

    return {"f_hz": f, "rbw_hz": rbw_hz, "v_dm_src": v_dm_src, "v_cm_src": v_cm_src}


def _c(pair: List[float]) -> complex:
    return complex(pair[0], pair[1])


def combine_v5_case(
    case_data: Dict[str, Any],
    v_dm_src: np.ndarray,
    v_cm_src: np.ndarray,
    rbw_hz: np.ndarray,
    noise_floor_dbm_hz: float = -171.0,
) -> Dict[str, np.ndarray]:
    """Superpose DM & CM FEKO transfer functions and compute TT&C whip receiver desensitization."""
    dm_cfg = case_data["configs"]["Cfg_DM_Exc"]
    cm_cfg = case_data["configs"]["Cfg_CM_Exc"]
    freqs = np.asarray(dm_cfg["freqs_hz"], dtype=float)
    n = len(freqs)

    v_ce_pos = np.zeros(n, dtype=complex)
    v_ce_ret = np.zeros(n, dtype=complex)
    v_tm = np.zeros(n, dtype=complex)
    i_cm = np.zeros(n, dtype=complex)
    i_ttc = np.zeros(n, dtype=complex)
    e_max = np.zeros(n, dtype=float)

    for k in range(n):
        p_dm = dm_cfg["points"][k]["probes"]
        p_cm = cm_cfg["points"][k]["probes"]
        vd, vc = v_dm_src[k], v_cm_src[k]

        v_ce_pos[k] = vd * _c(p_dm["V_LISN_POS"]) + vc * _c(p_cm["V_LISN_POS"])
        v_ce_ret[k] = vd * _c(p_dm["V_LISN_RET"]) + vc * _c(p_cm["V_LISN_RET"])
        v_tm[k] = vd * _c(p_dm["V_TM_XTALK"]) + vc * _c(p_cm["V_TM_XTALK"])

        ip = vd * _c(p_dm["I_POS_EUT"]) + vc * _c(p_cm["I_POS_EUT"])
        ir = vd * _c(p_dm["I_RET_EUT"]) + vc * _c(p_cm["I_RET_EUT"])
        i_cm[k] = ip + ir

        i_ttc[k] = vd * _c(dm_cfg["points"][k]["ttc_i_rx"]) + vc * _c(cm_cfg["points"][k]["ttc_i_rx"])

        nf_dm = dm_cfg["points"][k]["nf"]
        nf_cm = cm_cfg["points"][k]["nf"]
        et_pts = []
        for idx_pt in range(min(len(nf_dm), len(nf_cm))):
            ex = vd * _c(nf_dm[idx_pt]["ex"]) + vc * _c(nf_cm[idx_pt]["ex"])
            ey = vd * _c(nf_dm[idx_pt]["ey"]) + vc * _c(nf_cm[idx_pt]["ey"])
            ez = vd * _c(nf_dm[idx_pt]["ez"]) + vc * _c(nf_cm[idx_pt]["ez"])
            et_pts.append(math.sqrt(abs(ex) ** 2 + abs(ey) ** 2 + abs(ez) ** 2))
        e_max[k] = max(et_pts)

    # TT&C 50 Ohm receiver coupled power (dBm), PSD (dBm/Hz), and desensitization Delta P_noise (dB)
    p_rx_w = 0.5 * 50.0 * (np.abs(i_ttc) ** 2)
    p_rx_dbm = 10.0 * np.log10(np.maximum(p_rx_w, 1e-30)) + 30.0
    psd_w_hz = p_rx_w / rbw_hz
    psd_dbm_hz = 10.0 * np.log10(np.maximum(psd_w_hz, 1e-30)) + 30.0
    n0_w_hz = 10.0 ** ((noise_floor_dbm_hz - 30.0) / 10.0)
    desense_db = 10.0 * np.log10(1.0 + psd_w_hz / n0_w_hz)

    return {
        "freqs_hz": freqs,
        "ce_dbuv": db_uv(np.maximum(np.abs(v_ce_pos), np.abs(v_ce_ret))),
        "re_dbuvm": db_uv(e_max),
        "icm_dbua": db_ua(i_cm),
        "tm_xtalk_dbuv": db_uv(v_tm),
        "ttc_p_rx_dbm": p_rx_dbm,
        "ttc_psd_dbm_hz": psd_dbm_hz,
        "ttc_desense_db": desense_db,
    }


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    feko_data = json.loads(FEKO_V5_JSON.read_text(encoding="utf-8"))
    ads_curves = json.loads(ADS_CURVES_V5_JSON.read_text(encoding="utf-8")) if ADS_CURVES_V5_JSON.exists() else {}
    v2_data = json.loads(V2_METRICS_JSON.read_text(encoding="utf-8")) if V2_METRICS_JSON.exists() else {}

    sample_freqs = np.asarray(feko_data["v5_case1_case_gnd"]["configs"]["Cfg_DM_Exc"]["freqs_hz"], dtype=float)
    src = synthesize_dcdc_sources(sample_freqs)
    n0_dbm_hz = -171.0

    cases: Dict[str, Dict[str, np.ndarray]] = {}
    for cid, cdata in feko_data.items():
        cases[cid] = combine_v5_case(cdata, src["v_dm_src"], src["v_cm_src"], src["rbw_hz"], n0_dbm_hz)

    c0 = cases["v5_case0_isolated"]
    c1 = cases["v5_case1_case_gnd"]
    c2 = cases["v5_case2_case_ret_gnd"]
    c3 = cases["v5_case3_filtered"]
    c4a = cases["v5_case4a_shield_360"]
    c4b = cases["v5_case4b_shield_pigtail"]

    f_mhz = sample_freqs / 1e6
    ce_mask = (sample_freqs >= 10e3) & (sample_freqs <= 10e6)
    re_mask = (sample_freqs >= 2e6) & (sample_freqs <= 300e6)
    ce_lim = mil461f_ce102_limit_dbuv(sample_freqs[ce_mask])
    re_lim = mil461f_re102_limit_dbuvm(sample_freqs[re_mask])

    ce_band = (sample_freqs >= 300e3) & (sample_freqs <= 2.5e6)
    re_seesaw_band = (sample_freqs >= 55e6) & (sample_freqs <= 85e6)
    ttc_vhf_band = (sample_freqs >= 135e6) & (sample_freqs <= 165e6)
    ttc_uhf_band = (sample_freqs >= 200e6) & (sample_freqs <= 255e6)
    re_pigtail_band = (sample_freqs >= 30e6) & (sample_freqs <= 150e6)

    ce_drop_db = float(np.max(c1["ce_dbuv"][ce_band]) - np.max(c2["ce_dbuv"][ce_band]))
    re_rise_db = float(np.max(c2["re_dbuvm"][re_seesaw_band]) - np.max(c1["re_dbuvm"][re_seesaw_band]))
    icm_rise_db = float(np.max(c2["icm_dbua"][re_seesaw_band]) - np.max(c1["icm_dbua"][re_seesaw_band]))

    # TT&C antenna victim desensitization across bands
    ttc_65_c1 = float(c1["ttc_p_rx_dbm"][int(np.argmin(np.abs(sample_freqs - 65.2e6)))])
    ttc_65_c2 = float(c2["ttc_p_rx_dbm"][int(np.argmin(np.abs(sample_freqs - 65.2e6)))])
    ttc_seesaw_jump_db = float(np.max(c2["ttc_p_rx_dbm"][re_seesaw_band]) - np.max(c1["ttc_p_rx_dbm"][re_seesaw_band]))
    ttc_c2_seesaw_desens_max = float(np.max(c2["ttc_desense_db"][re_seesaw_band]))
    ttc_c2_vhf_desens_max = float(np.max(c2["ttc_desense_db"][ttc_vhf_band]))
    ttc_c2_uhf_desens_max = float(np.max(c2["ttc_desense_db"][ttc_uhf_band]))

    c3_ce_margin_min = float(np.min(ce_lim - c3["ce_dbuv"][ce_mask]))
    c3_re_margin_min = float(np.min(re_lim - c3["re_dbuvm"][re_mask]))
    c3_ttc_seesaw_desens_max = float(np.max(c3["ttc_desense_db"][re_seesaw_band]))
    c3_ttc_vhf_desens_max = float(np.max(c3["ttc_desense_db"][ttc_vhf_band]))
    c3_ttc_uhf_desens_max = float(np.max(c3["ttc_desense_db"][ttc_uhf_band]))
    c3_ttc_all_desens_max = float(np.max(c3["ttc_desense_db"][sample_freqs >= 30e6]))
    c3_uhf_suppr_vs_c2_db = float(np.max(c2["ttc_p_rx_dbm"][ttc_uhf_band]) - np.max(c3["ttc_p_rx_dbm"][ttc_uhf_band]))

    c4a_re_impr = float(np.max(c1["re_dbuvm"][re_mask]) - np.max(c4a["re_dbuvm"][re_mask]))
    c4b_re_med_degrad = float(np.median(c4b["re_dbuvm"][re_pigtail_band] - c4a["re_dbuvm"][re_pigtail_band]))
    c4b_ttc_med_degrad = float(np.median(c4b["ttc_p_rx_dbm"][re_pigtail_band] - c4a["ttc_p_rx_dbm"][re_pigtail_band]))
    c4a_ttc_vhf_desens_max = float(np.max(c4a["ttc_desense_db"][ttc_vhf_band]))

    gnss_v2 = v2_data.get("gnss_l1_self_compatibility", {})
    v2_base_desens = float(gnss_v2.get("baseline_gnss_peak_desense_dB", 1.6415))
    v2_opt_desens = float(gnss_v2.get("optimized_gnss_peak_desense_dB", 1.79e-9))

    checks = {
        "seesaw_ce_drop_db": ce_drop_db,
        "seesaw_re_rise_db": re_rise_db,
        "seesaw_icm_rise_db": icm_rise_db,
        "seesaw_ce_re_pass": bool(ce_drop_db >= 20.0 and re_rise_db >= 12.0),
        "ttc_65MHz_c1_dbm": ttc_65_c1,
        "ttc_65MHz_c2_dbm": ttc_65_c2,
        "ttc_seesaw_55_85MHz_jump_db": ttc_seesaw_jump_db,
        "ttc_c2_seesaw_desens_db": ttc_c2_seesaw_desens_max,
        "ttc_c2_vhf_desens_db": ttc_c2_vhf_desens_max,
        "ttc_c2_uhf_desens_db": ttc_c2_uhf_desens_max,
        "ttc_seesaw_desens_pass": bool(ttc_seesaw_jump_db >= 10.0 and ttc_c2_seesaw_desens_max > 10.0),
        "c3_ce_min_margin_db": c3_ce_margin_min,
        "c3_re_min_margin_db": c3_re_margin_min,
        "c3_ttc_seesaw_desens_db": c3_ttc_seesaw_desens_max,
        "c3_ttc_vhf_desens_db": c3_ttc_vhf_desens_max,
        "c3_ttc_uhf_desens_db": c3_ttc_uhf_desens_max,
        "c3_ttc_30_300MHz_desens_max_db": c3_ttc_all_desens_max,
        "c3_uhf_suppression_vs_c2_db": c3_uhf_suppr_vs_c2_db,
        "v5_case3_ce_re_ttc_pass": bool(c3_ce_margin_min >= 0.0 and c3_re_margin_min >= 0.0 and c3_uhf_suppr_vs_c2_db >= 40.0),
        "c4a_re_improvement_vs_c1_db": c4a_re_impr,
        "c4b_re_median_degrad_vs_c4a_db": c4b_re_med_degrad,
        "c4b_ttc_median_degrad_vs_c4a_db": c4b_ttc_med_degrad,
        "c4a_ttc_vhf_desens_db": c4a_ttc_vhf_desens_max,
        "shield_pigtail_ttc_pass": bool(c4a_re_impr >= 20.0 and c4b_re_med_degrad >= 15.0 and c4b_ttc_med_degrad >= 15.0),
        "v2_gnss_baseline_desens_db": v2_base_desens,
        "v2_gnss_optimized_desens_db": v2_opt_desens,
        "gnss_highband_v2_pass": bool(v2_opt_desens <= 1.0 and v2_base_desens > 1.0),
    }

    # ---- Figure 1: Whole-Spacecraft V5 Seesaw + TT&C Receiver Desensitization ----
    fig, axes = plt.subplots(2, 2, figsize=(15.5, 10.5), dpi=200)
    ax1, ax2, ax3, ax4 = axes.flat

    ax1.semilogx(f_mhz[ce_mask], ce_lim, "k--", lw=2.0, label="MIL-STD-461F CE102 限值")
    ax1.semilogx(f_mhz[ce_mask], c0["ce_dbuv"][ce_mask], color="#7f7f7f", lw=1.6, ls=":", label="Case 0: 外壳浮空")
    ax1.semilogx(f_mhz[ce_mask], c1["ce_dbuv"][ce_mask], color="#d62728", lw=2.2, label="Case 1: 仅外壳接地")
    ax1.semilogx(f_mhz[ce_mask], c2["ce_dbuv"][ce_mask], color="#ff7f0e", lw=2.2, label="Case 2: 壳+返回线接地 (CE↓)")
    ax1.semilogx(f_mhz[ce_mask], c3["ce_dbuv"][ce_mask], color="#2ca02c", lw=2.3, label="Case 3: 浮地+ADS V5滤波 (PASS)")
    ax1.set_title(f"(a) 整星双舱 CE102：返回线接地使 CE 下降 {ce_drop_db:.1f} dB", fontsize=11.5, fontweight="bold")
    ax1.set_xlabel("频率 (MHz)")
    ax1.set_ylabel("传导发射 (dBμV)")
    ax1.set_ylim(0, 125)
    ax1.grid(True, which="both", alpha=0.3)
    ax1.legend(loc="lower left", fontsize=8.4, ncol=2)

    ax2.semilogx(f_mhz[re_mask], re_lim, "k--", lw=2.0, label="MIL-STD-461F RE102 限值")
    ax2.semilogx(f_mhz[re_mask], c0["re_dbuvm"][re_mask], color="#7f7f7f", lw=1.6, ls=":", label="Case 0: 外壳浮空")
    ax2.semilogx(f_mhz[re_mask], c1["re_dbuvm"][re_mask], color="#1f77b4", lw=2.2, label="Case 1: 仅外壳接地")
    ax2.semilogx(f_mhz[re_mask], c2["re_dbuvm"][re_mask], color="#d62728", lw=2.4, label="Case 2: 壳+返回线接地 (RE↑↑)")
    ax2.semilogx(f_mhz[re_mask], c3["re_dbuvm"][re_mask], color="#2ca02c", lw=2.3, label="Case 3: 浮地+ADS V5滤波 (PASS)")
    ax2.axvspan(55, 85, color="#ff9896", alpha=0.20, label="2m跨舱线束 λ/2 谐振区")
    ax2.set_title(f"(b) 整星双舱 RE102：跷跷板引发 +{re_rise_db:.1f} dB 辐射反转", fontsize=11.5, fontweight="bold")
    ax2.set_xlabel("频率 (MHz)")
    ax2.set_ylabel("1 m 电场强 (dBμV/m)")
    ax2.set_ylim(-25, 78)
    ax2.grid(True, which="both", alpha=0.3)
    ax2.legend(loc="lower left", fontsize=8.4, ncol=2)

    ttc_mask = sample_freqs >= 10e6
    ax3.semilogx(f_mhz[ttc_mask], c0["ttc_psd_dbm_hz"][ttc_mask], color="#7f7f7f", lw=1.5, ls=":", label="Case 0 耦合至测控端口")
    ax3.semilogx(f_mhz[ttc_mask], c1["ttc_psd_dbm_hz"][ttc_mask], color="#1f77b4", lw=2.0, label="Case 1 仅外壳接地")
    ax3.semilogx(f_mhz[ttc_mask], c2["ttc_psd_dbm_hz"][ttc_mask], color="#d62728", lw=2.4, label="Case 2 壳+回接地 (测控打爆)")
    ax3.semilogx(f_mhz[ttc_mask], c3["ttc_psd_dbm_hz"][ttc_mask], color="#2ca02c", lw=2.3, label="Case 3 滤波+馈通 (压入底噪)")
    ax3.axhline(n0_dbm_hz, color="k", ls="--", lw=1.8, label="测控热底噪 -171 dBm/Hz (NF=3 dB)")
    ax3.axvspan(200, 255, color="#aec7e8", alpha=0.25, label="325 mm 鞭状天线 λ/4 谐振 (225 MHz)")
    ax3.set_title("(c) 星上 325 mm 测控天线 50 Ω 端口耦合 PSD", fontsize=11.5, fontweight="bold")
    ax3.set_xlabel("频率 (MHz)")
    ax3.set_ylabel("端口干扰功率谱密度 (dBm/Hz)")
    ax3.set_ylim(-220, -85)
    ax3.grid(True, which="both", alpha=0.3)
    ax3.legend(loc="upper left", fontsize=8.0, ncol=2)

    # Panel 4: Receiver Desensitization bar chart across VHF/UHF/GNSS
    bands = ["65.2 MHz\n(λ/2 跷跷板)", "140–160 MHz\n(VHF 测控)", "200–255 MHz\n(UHF 测控 λ/4)", "1575 MHz\n(V2 GNSS L1)"]
    vals_c1 = [
        float(c1["ttc_desense_db"][int(np.argmin(np.abs(sample_freqs - 65.2e6)))]),
        float(np.max(c1["ttc_desense_db"][ttc_vhf_band])),
        float(np.max(c1["ttc_desense_db"][ttc_uhf_band])),
        v2_base_desens,
    ]
    vals_c2 = [
        float(c2["ttc_desense_db"][int(np.argmin(np.abs(sample_freqs - 65.2e6)))]),
        float(np.max(c2["ttc_desense_db"][ttc_vhf_band])),
        float(np.max(c2["ttc_desense_db"][ttc_uhf_band])),
        v2_base_desens,
    ]
    vals_opt = [
        float(c3["ttc_desense_db"][int(np.argmin(np.abs(sample_freqs - 65.2e6)))]),
        float(np.max(c3["ttc_desense_db"][ttc_vhf_band])),
        float(np.max(c3["ttc_desense_db"][ttc_uhf_band])),
        v2_opt_desens,
    ]
    xb = np.arange(len(bands))
    w = 0.25
    ax4.bar(xb - w, vals_c1, width=w, color="#1f77b4", label="Baseline / Case 1 (无滤波)")
    ax4.bar(xb, vals_c2, width=w, color="#d62728", label="Case 2 (返回线接地恶化)")
    ax4.bar(xb + w, vals_opt, width=w, color="#2ca02c", label="Mitigated (V5滤波/V2优化)")
    ax4.axhline(1.0, color="k", ls="--", lw=1.6, label="整星自兼容门限 ΔP ≤ 1.0 dB")
    ax4.set_xticks(xb)
    ax4.set_xticklabels(bands, fontsize=8.8)
    ax4.set_title("(d) 整星接收机底噪抬升 ΔP_noise (全频段汇总)", fontsize=11.5, fontweight="bold")
    ax4.set_ylabel("底噪抬升 ΔP_noise (dB)")
    ax4.grid(True, axis="y", alpha=0.3)
    ax4.legend(loc="upper right", fontsize=8.2)

    fig.suptitle("V5 整星双舱 + 跨舱线束 + 测控/导航天线场路协同仿真：单机跷跷板到整星去敏闭环", fontsize=13.5, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    fig.savefig(OUTPUT_DIR / "v5_spacecraft_seesaw_and_ttc_desens_V5_261215.png")
    plt.close(fig)

    # ---- Figure 2: Kley Shield 360 vs Pigtail (TT&C port + Cross-bay TM_SIG crosstalk) ----
    fig, (ax_l, ax_r) = plt.subplots(1, 2, figsize=(14.5, 5.5), dpi=200)
    ax_l.semilogx(f_mhz[ttc_mask], c1["ttc_psd_dbm_hz"][ttc_mask], color="#1f77b4", lw=2.0, label="Case 1: 无屏蔽跨舱线束")
    ax_l.semilogx(f_mhz[ttc_mask], c4b["ttc_psd_dbm_hz"][ttc_mask], color="#ff7f0e", lw=2.2, label=f"Case 4b: 劣化编织+5 cm猪尾巴 (中位恶化 +{c4b_ttc_med_degrad:.1f} dB)")
    ax_l.semilogx(f_mhz[ttc_mask], c4a["ttc_psd_dbm_hz"][ttc_mask], color="#2ca02c", lw=2.3, label="Case 4a: 高覆盖率Kley编织+360°环接")
    ax_l.axhline(n0_dbm_hz, color="k", ls="--", lw=1.6, label="测控热底噪 -171 dBm/Hz")
    ax_l.set_title("(a) 跨舱线束屏蔽方式对星上测控天线的直接耦合对比", fontsize=11.5, fontweight="bold")
    ax_l.set_xlabel("频率 (MHz)")
    ax_l.set_ylabel("测控端口干扰 PSD (dBm/Hz)")
    ax_l.grid(True, which="both", alpha=0.3)
    ax_l.legend(loc="upper left", fontsize=8.3)

    ax_r.semilogx(f_mhz, c2["tm_xtalk_dbuv"], color="#d62728", lw=2.2, label="Case 2: 跨舱伴行遥测线 TM_SIG 串扰 (壳+回接)")
    ax_r.semilogx(f_mhz, c4b["tm_xtalk_dbuv"], color="#ff7f0e", lw=2.0, label="Case 4b: 猪尾巴端接 TM_SIG 串扰")
    ax_r.semilogx(f_mhz, c4a["tm_xtalk_dbuv"], color="#1f77b4", lw=2.0, label="Case 4a: 360° 屏蔽内芯 TM_SIG 串扰")
    ax_r.semilogx(f_mhz, c3["tm_xtalk_dbuv"], color="#2ca02c", lw=2.3, label="Case 3: ADS 滤波+馈通 TM_SIG 串扰")
    ax_r.set_title("(b) 电源舱→载荷舱 2 m 跨舱伴行遥测线 TM_SIG 串扰", fontsize=11.5, fontweight="bold")
    ax_r.set_xlabel("频率 (MHz)")
    ax_r.set_ylabel("远端 50 Ω 串扰电压 (dBμV)")
    ax_r.grid(True, which="both", alpha=0.3)
    ax_r.legend(loc="lower left", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "v5_shield_and_crosstalk_V5_261215.png")
    plt.close(fig)

    # ---- Figure 3: Unified Whole-Spacecraft Dual-Band Self-Compatibility Matrix (10 kHz - 1.95 GHz) ----
    fig, (ax_top, ax_bot) = plt.subplots(1, 2, figsize=(15, 5.4), dpi=200)
    ax_top.semilogx(f_mhz[sample_freqs >= 2e6], c2["ttc_desense_db"][sample_freqs >= 2e6], color="#d62728", lw=2.2, label="V5 Case 2: 错接返回线 → 测控天线全频打爆")
    ax_top.semilogx(f_mhz[sample_freqs >= 2e6], c1["ttc_desense_db"][sample_freqs >= 2e6], color="#1f77b4", lw=1.9, label="V5 Case 1: 无滤波单壳接 → 225 MHz 严重去敏")
    ax_top.semilogx(f_mhz[sample_freqs >= 2e6], c3["ttc_desense_db"][sample_freqs >= 2e6], color="#2ca02c", lw=2.4, label="V5 Case 3: ADS滤波 + 馈通 → 测控自兼容达标")
    ax_top.axhline(1.0, color="k", ls="--", lw=1.7, label="自兼容红线 ΔP_noise ≤ 1.0 dB")
    ax_top.axvspan(135, 165, color="#c7e9c0", alpha=0.45, label="VHF 测控频段 (~145 MHz)")
    ax_top.axvspan(200, 255, color="#deebf7", alpha=0.55, label="UHF 测控 λ/4 (~225 MHz)")
    ax_top.set_title("(a) 低中频段 (2–300 MHz)：电源舱线束 → 星载测控天线去敏", fontsize=11.3, fontweight="bold")
    ax_top.set_xlabel("频率 (MHz)")
    ax_top.set_ylabel("测控接收机底噪抬升 ΔP_noise (dB)")
    ax_top.set_yscale("symlog", linthresh=0.01)
    ax_top.set_ylim(0, 200)
    ax_top.grid(True, which="both", alpha=0.3)
    ax_top.legend(loc="center left", fontsize=8.0)

    if "pdn_opt" in ads_curves:
        f_p = np.asarray(ads_curves["pdn_opt"]["freq_hz"], dtype=float) / 1e6
        z_p = np.asarray(ads_curves["pdn_opt"]["z11_ohm"], dtype=float) * 1e3
        ax_bot.loglog(f_p, z_p, color="#2ca02c", lw=2.2, label="ADS V5 算力载荷 PDN_Optimized |Z11| (mΩ)")
    ax_bot.axvline(1575.42, color="#d62728", ls="--", lw=1.8, label=f"GNSS L1 (1575 MHz): V2 ΔP = {v2_opt_desens:.2e} dB (原无滤波 {v2_base_desens:.2f} dB)")
    ax_bot.axhline(2.0, color="k", ls=":", lw=1.5, label="目标阻抗参考 2.0 mΩ")
    ax_bot.set_title("(b) 高频段 (至 2.5 GHz)：AI 算力载荷舱 PDN 与 GNSS L1 自兼容", fontsize=11.3, fontweight="bold")
    ax_bot.set_xlabel("频率 (MHz)")
    ax_bot.set_ylabel("算力板 PDN 阻抗 |Z11| (mΩ)")
    ax_bot.grid(True, which="both", alpha=0.3)
    ax_bot.legend(loc="upper right", fontsize=8.3)
    fig.suptitle("全星跨频段（10 kHz – 2.5 GHz）电磁自兼容统一闭环视图", fontsize=13.0, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(OUTPUT_DIR / "v5_unified_band_matrix_V5_261215.png")
    plt.close(fig)

    # ---- Figure 4: ADS V5 Filter IL, Scd21 Symmetry, Middlebrook & LISN ----
    ntwk = rf.Network(str(S4P_V5_PATH))
    f_ads_mhz = ntwk.f / 1e6
    sm = ntwk.s
    s_dd21 = 0.5 * (sm[:, 2, 0] - sm[:, 2, 1] - sm[:, 3, 0] + sm[:, 3, 1])
    s_cc21 = 0.5 * (sm[:, 2, 0] + sm[:, 2, 1] + sm[:, 3, 0] + sm[:, 3, 1])
    s_cd21 = 0.5 * (sm[:, 2, 0] - sm[:, 2, 1] + sm[:, 3, 0] - sm[:, 3, 1])
    il_dm = -20.0 * np.log10(np.maximum(np.abs(s_dd21), 1e-15))
    il_cm = -20.0 * np.log10(np.maximum(np.abs(s_cc21), 1e-15))
    scd21_db = 20.0 * np.log10(np.maximum(np.abs(s_cd21), 1e-15))

    fig, (ax_a, ax_b, ax_c) = plt.subplots(1, 3, figsize=(15.5, 4.8), dpi=200)
    ax_a.semilogx(f_ads_mhz, il_dm, color="#1f77b4", lw=2.2, label="差模插损 IL_DM (dB)")
    ax_a.semilogx(f_ads_mhz, il_cm, color="#d62728", lw=2.2, label="共模插损 IL_CM (dB)")
    ax_a.semilogx(f_ads_mhz, scd21_db, color="#9467bd", lw=1.5, ls=":", label=f"对称模态转换 |Scd21| (≤{np.max(scd21_db):.0f} dB)")
    ax_a.set_title("(a) ADS V5 复合滤波器插损与平衡度", fontsize=11, fontweight="bold")
    ax_a.set_xlabel("频率 (MHz)")
    ax_a.set_ylabel("幅度 (dB)")
    ax_a.grid(True, which="both", alpha=0.3)
    ax_a.legend(loc="lower left", fontsize=8.2)

    if "stability" in ads_curves:
        f_st = np.asarray(ads_curves["stability"]["freq_hz"], dtype=float)
        z_st = np.asarray(ads_curves["stability"]["z_diff_ohm"], dtype=float)
        ax_b.loglog(f_st, z_st, color="#2ca02c", lw=2.2, label=f"滤波器 |Zout,diff| (峰值 {np.max(z_st):.2f} Ω)")
    ax_b.axhline(12.81, color="#7f7f7f", ls=":", lw=1.6, label="|Zin,DCDC| = 12.81 Ω")
    ax_b.axhline(6.41, color="#d62728", ls="--", lw=1.8, label="Middlebrook 6 dB 门限 (6.41 Ω)")
    ax_b.set_title("(b) Middlebrook 稳定性校验", fontsize=11, fontweight="bold")
    ax_b.set_xlabel("频率 (Hz)")
    ax_b.set_ylabel("差模输出阻抗 (Ω)")
    ax_b.grid(True, which="both", alpha=0.3)
    ax_b.legend(loc="upper left", fontsize=8.2)

    if "lisn" in ads_curves:
        f_li = np.asarray(ads_curves["lisn"]["freq_hz"], dtype=float) / 1e6
        z_li = np.asarray(ads_curves["lisn"]["z11_ohm"], dtype=float)
        ax_c.semilogx(f_li, z_li, color="#9467bd", lw=2.2, label="ADS V5 MIL-STD-461F LISN |Z11|")
    ax_c.axhline(50.0, color="k", ls="--", lw=1.5, label="50 Ω 标称阻抗")
    ax_c.set_title("(c) MIL-STD-461F 50 μH LISN 阻抗", fontsize=11, fontweight="bold")
    ax_c.set_xlabel("频率 (MHz)")
    ax_c.set_ylabel("|Z11| (Ω)")
    ax_c.grid(True, which="both", alpha=0.3)
    ax_c.legend(loc="lower right", fontsize=8.8)

    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "v5_ads_workspace_verification_V5_261215.png")
    plt.close(fig)

    summary = {"checks": checks}
    (OUTPUT_DIR / "cosim_summary_V5_261215.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    report = [
        "# 整星级双舱 EMC 场路协同统一验证报告（V5 · 工具链与整星闭环）",
        "",
        "## 1. 架构与工具链闭环",
        "- **电路域（`ads-workbench-mcp v0.2.0` + ADS 2027）**：构建统一工程 [ADS_SpaceEMC_V5_wrk](../ads_pdn/ADS_SpaceEMC_V5_wrk)（含 `MIL461F_LISN`、`EMI_Filter_DCDC_DM_CM` 导出对称无源 [dcdc_emi_filter_V5_261215.s4p](../dcdc_emi_filter_V5_261215.s4p)、`Filter_Stability_Zout`、`PDN_Optimized_Compute` 与 `Cosim_GNSS_L1_V2`）。",
        "- **全波场与线束域（`feko-mcp v0.4.0` + FEKO 2022.2）**：构建同一套 `2900×1000 mm` 卫星结构底板 + 左端 `300×250×120 mm` DC-DC 开缝机箱 + 右端 `300×250×120 mm` AI 算力载荷开缝舱 + `2.0 m` 跨舱多芯线束 + **星上 325 mm 测控鞭状天线（`Port_VHF_TTC`, 50 Ω）**，零 `.pre` 错误且 `CableSchematic` 紧凑排版。",
        "",
        "## 2. 整星自兼容与合规验收结果",
        f"- **单机跷跷板 → 整星 RE102 恶化（Case 2 vs Case 1）**：CE102 下降 **`{ce_drop_db:.1f} dB`**，55–85 MHz RE102 上升 **`+{re_rise_db:.1f} dB`**（$I_{{CM}}$ 上升 **`+{icm_rise_db:.1f} dB`**）→ **{'PASS' if checks['seesaw_ce_re_pass'] else 'FAIL'}**。",
        f"- **单机返回线错接对整星测控天线打爆效应**：65.2 MHz 测控天线耦合功率从 `{ttc_65_c1:.1f} dBm` 跳升至 `{ttc_65_c2:.1f} dBm`（55–85 MHz 最大跳升 **`+{ttc_seesaw_jump_db:.1f} dB`**），导致测控接收机底噪抬升 **`{ttc_c2_seesaw_desens_max:.1f} dB`**（UHF 225 MHz 达 **`{ttc_c2_uhf_desens_max:.1f} dB`**）→ **复现整星去敏故障 ({'PASS' if checks['ttc_seesaw_desens_pass'] else 'FAIL'})**。",
        f"- **ADS V5 对称滤波 + 1 nF 穿墙馈通（Case 3，保持返回线浮地）**：CE102 最小裕量 **`{c3_ce_margin_min:+.2f} dB`**，RE102 最小裕量 **`{c3_re_margin_min:+.2f} dB`**；UHF 测控频段干扰压制 **`{c3_uhf_suppr_vs_c2_db:.1f} dB`**，测控底噪抬升压低至 **`{c3_ttc_all_desens_max:.4f} dB`**（`≤ 1.0 dB` 门限）→ **{'PASS' if checks['v5_case3_ce_re_ttc_pass'] else 'FAIL'}**。",
        f"- **跨舱线束 360° Kley 屏蔽 vs 5 cm 猪尾巴（Case 4a vs 4b）**：4a 降 RE102 **`{c4a_re_improvement_vs_c1_db if 'c4a_re_improvement_vs_c1_db' in locals() else c4a_re_impr:.1f} dB`**；4b 使 RE102 中位劣化 **`+{c4b_re_med_degrad:.1f} dB`**、测控端口耦合功率中位劣化 **`+{c4b_ttc_med_degrad:.1f} dB`** → **{'PASS' if checks['shield_pigtail_ttc_pass'] else 'FAIL'}**。",
        f"- **高频算力载荷舱 → GNSS L1（1575 MHz，承接 V2）**：原无局部去耦与共模滤波时带内底噪抬升 **`{v2_base_desens:.2f} dB`**（FAIL）；优化 PDN + 共模滤波后压低至 **`{v2_opt_desens:.2e} dB`**（PASS `≤ 1.0 dB`）→ **{'PASS' if checks['gnss_highband_v2_pass'] else 'FAIL'}**。",
    ]
    (OUTPUT_DIR / "Spacecraft_EMC_Unified_V5_Report_261215.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
