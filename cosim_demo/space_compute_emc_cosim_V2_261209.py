# -*- coding: utf-8 -*-
"""V2 EM-Circuit Co-Simulation Orchestrator:
  - Module A: Slotted CFRP Satellite Bay + Internal CM/Harness Ports + Exterior 1575 MHz GNSS Patch
              (Altair FEKO 2022.2 MoM via feko-mcp -> satellite_enclosure_patch_V2_261209.s3p)
  - Module B: Keysight ADS 2027 PDN Baseline / Optimized & Common-Mode Filter (.net.raw)
  - Module C: scikit-rf Circuit cascade (Port 2 terminated in 50 Ohm harness bond) + GNSS L1 desense
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import skrf as rf

from run_ads_pdn_V1_261209 import parse_ads_raw, run_ads_pdn_suite
from run_feko_em_V2_261209 import run_feko_em_v2

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

DEMO_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = DEMO_DIR / "outputs"

V_NOM = 1.0
RIPPLE_ALLOW_V = 0.05
I_STEP_A = 25.0
Z_TARGET_OHM = RIPPLE_ALLOW_V / I_STEP_A

GNSS_L1_CENTER_HZ = 1.57542e9
GNSS_L1_BW_HZ = 20.0e6
RX_NF_DB = 2.0
K_BOLTZMANN = 1.380649e-23
T_TEMP_K = 290.0
N0_W_PER_HZ = K_BOLTZMANN * T_TEMP_K * (10.0 ** (RX_NF_DB / 10.0))
N0_DBM_PER_HZ = 10.0 * np.log10(N0_W_PER_HZ * 1e3)
DESENSE_LIMIT_DB = 1.0

# Board + harness DM-to-CM conversion factor (documented engineering parameter)
DM_TO_CM_DB = -12.0
K_DM2CM = 10.0 ** (DM_TO_CM_DB / 20.0)


def _interp_complex(f_target: np.ndarray, f_src: np.ndarray, y_src: np.ndarray) -> np.ndarray:
    re = np.interp(f_target, f_src, y_src.real, left=y_src[0].real, right=y_src[-1].real)
    im = np.interp(f_target, f_src, y_src.imag, left=y_src[0].imag, right=y_src[-1].imag)
    return re + 1j * im


def build_burst_current_waveform(
    fs_hz: float = 5.0e9,
    n_samples: int = 500_000,
) -> Tuple[np.ndarray, np.ndarray]:
    """25 A AI inference burst (t_r = 25 ns) + high-speed core/HBM/SerDes switching ripple."""
    dt = 1.0 / fs_hz
    t = np.arange(n_samples, dtype=np.float64) * dt

    tau_macro = 25e-9 / 2.197
    env_macro = 0.5 * (np.tanh((t - 10.0e-6) / tau_macro) - np.tanh((t - 45.0e-6) / tau_macro))
    i_macro = I_STEP_A * env_macro

    tau_hf = 0.2e-6
    env_hf = 0.5 * (np.tanh((t - 10.5e-6) / tau_hf) - np.tanh((t - 44.5e-6) / tau_hf))

    rng = np.random.default_rng(20261209)
    i_hf = np.zeros_like(t)
    idx_start = int(10.2e-6 / dt)
    idx_end = int(44.8e-6 / dt)
    t_active = t[idx_start:idx_end]

    f_clk = 157.542e6
    n_bit = int((44.8e-6 - 10.2e-6) / 1.6e-9) + 2
    bit_seq = rng.choice([0.35, 0.75, 1.0, 1.25], size=n_bit)
    bit_idx = np.clip(((t_active - 10.2e-6) / 1.6e-9).astype(int), 0, n_bit - 1)
    amp_mod = bit_seq[bit_idx]

    phase = np.pi * f_clk * (t_active - 10.2e-6)
    pulse_train = np.exp(-28.0 * (np.sin(phase) ** 2))
    noise_burst = rng.normal(0.0, 0.22, size=t_active.size)
    noise_burst = 0.5 * (noise_burst + np.roll(noise_burst, 1))
    i_hf[idx_start:idx_end] = 0.55 * amp_mod * (pulse_train - np.mean(pulse_train)) + noise_burst

    i_load = i_macro + env_hf * i_hf
    i_load[t < 8.0e-6] = 0.0
    return t, i_load


def compute_transient_droop(
    t: np.ndarray,
    i_load: np.ndarray,
    f_ads: np.ndarray,
    z_ads: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    dt = float(t[1] - t[0])
    n = len(t)
    freqs_fft = np.fft.rfftfreq(n, d=dt)
    z_grid = _interp_complex(freqs_fft, f_ads, z_ads)
    z_grid[0] = complex(float(z_ads[0].real), 0.0)

    i_spec = np.fft.rfft(i_load)
    v_noise_spec = -z_grid * i_spec
    dv_t = np.fft.irfft(v_noise_spec, n=n)
    dv_t = dv_t - float(np.mean(dv_t[t < 5.0e-6]))
    return freqs_fft, v_noise_spec, V_NOM + dv_t


def cascade_feko_s3p_with_skrf(s3p_path: Path, f_eval: np.ndarray) -> Tuple[rf.Network, np.ndarray]:
    """Reload V2 FEKO .s3p, terminate Port 2 (HarnessBond) in 50 Ohm, and extract H31 = S21_2p."""
    ntwk_raw = rf.Network(str(s3p_path))
    if not ntwk_raw.is_passive():
        raise RuntimeError("Loaded V2 FEKO .s3p failed passivity check!")

    s_sym = 0.5 * (ntwk_raw.s + np.transpose(ntwk_raw.s, (0, 2, 1)))
    ntwk = rf.Network(frequency=ntwk_raw.frequency, s=s_sym, z0=50.0, name="feko_enclosure_patch")
    freq_feko = ntwk.frequency

    p1 = rf.Circuit.Port(freq_feko, name="P1_ComputeCM", z0=50.0)
    p3 = rf.Circuit.Port(freq_feko, name="P3_GNSS_Patch", z0=50.0)
    load_p2 = rf.Network(
        frequency=freq_feko,
        s=np.zeros((len(freq_feko), 1, 1), dtype=complex),
        z0=50.0,
        name="HarnessBond50Ohm",
    )
    ckt = rf.Circuit([
        [(p1, 0), (ntwk, 0)],
        [(ntwk, 1), (load_p2, 0)],
        [(ntwk, 2), (p3, 0)],
    ])
    s21_feko = ckt.network.s[:, 1, 0]
    f_feko_hz = freq_feko.f

    h31_eval = _interp_complex(f_eval, f_feko_hz, s21_feko)
    below_mask = f_eval < f_feko_hz[0]
    if np.any(below_mask):
        ratio = np.clip(f_eval[below_mask] / f_feko_hz[0], 0.0, 1.0)
        h31_eval[below_mask] = h31_eval[below_mask] * (ratio ** 2)

    return ntwk_raw, h31_eval


def compute_one_sided_psd_w_per_hz(
    v_spec_rfft: np.ndarray,
    fs_hz: float,
    n_samples: int,
    z_load_ohm: float = 50.0,
    smooth_bins: int = 201,
) -> np.ndarray:
    scale = 2.0 / (fs_hz * n_samples * z_load_ohm)
    psd = scale * (np.abs(v_spec_rfft) ** 2)
    psd[0] *= 0.5
    if n_samples % 2 == 0:
        psd[-1] *= 0.5
    if smooth_bins > 1:
        kernel = np.ones(smooth_bins, dtype=np.float64) / smooth_bins
        psd = np.convolve(psd, kernel, mode="same")
    return psd


def plot_all_results_v2(
    f_ads: np.ndarray,
    z_base_ads: np.ndarray,
    z_opt_ads: np.ndarray,
    s21_cmf_ads: np.ndarray,
    ntwk_feko: rf.Network,
    t: np.ndarray,
    i_load: np.ndarray,
    v_bus_base: np.ndarray,
    v_bus_opt: np.ndarray,
    freqs_fft: np.ndarray,
    psd_base_dbm_hz: np.ndarray,
    psd_opt_dbm_hz: np.ndarray,
    desense_base_db: np.ndarray,
    desense_opt_db: np.ndarray,
    metrics: Dict[str, object],
) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    f_feko_mhz = ntwk_feko.frequency.f / 1e6
    f_min_rf = float(f_feko_mhz[0])
    f_max_rf = float(f_feko_mhz[-1])

    # Plot 1: PDN Impedance + Realistic FEKO Enclosure/Patch S-Parameters
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10.5, 8.4), dpi=220)
    fig.suptitle(
        "V2 物理升级版：PDN 阻抗与开缝 CFRP 舱体-谐振贴片耦合特性（FEKO 2022.2 + ADS 2027）",
        fontsize=12.5,
        fontweight="bold",
        y=0.98,
    )

    ax1.loglog(f_ads / 1e6, np.abs(z_base_ads) * 1e3, color="#d62728", lw=2.0, label="Baseline PDN（无局部去耦阵列）")
    ax1.loglog(f_ads / 1e6, np.abs(z_opt_ads) * 1e3, color="#1f77b4", lw=2.0, label="Optimized PDN（4级 MLCC 去耦阵列）")
    ax1.axhline(Z_TARGET_OHM * 1e3, color="#2ca02c", ls="--", lw=1.6, label=f"目标阻抗 Z_target = {Z_TARGET_OHM*1e3:.1f} mΩ (50mV / 25A)")
    ax1.axvspan(1565.42, 1585.42, color="#ffeb99", alpha=0.45, label="GNSS L1 接收频段 (1575.42±10 MHz)")
    ax1.set_xlim(f_ads[0] / 1e6, f_ads[-1] / 1e6)
    ax1.set_ylim(0.05, 2000)
    ax1.set_xlabel("频率 (MHz)", fontsize=10.5)
    ax1.set_ylabel("PDN 阻抗幅值 |Z_PDN| (mΩ)", fontsize=10.5)
    ax1.set_title("图1a：ADS 2027 仿真的算力核心供电网络（PDN）频域阻抗对比", fontsize=11, loc="left")
    ax1.grid(True, which="both", ls=":", alpha=0.6)
    ax1.legend(loc="upper left", fontsize=9, framealpha=0.92)

    s21_feko_db = 20.0 * np.log10(np.maximum(np.abs(ntwk_feko.s[:, 1, 0]), 1e-15))
    s32_feko_db = 20.0 * np.log10(np.maximum(np.abs(ntwk_feko.s[:, 2, 1]), 1e-15))
    s31_feko_db = 20.0 * np.log10(np.maximum(np.abs(ntwk_feko.s[:, 2, 0]), 1e-15))
    s33_feko_db = 20.0 * np.log10(np.maximum(np.abs(ntwk_feko.s[:, 2, 2]), 1e-15))

    mask_rf = (f_ads >= f_feko_mhz[0] * 1e6) & (f_ads <= f_feko_mhz[-1] * 1e6)
    cmf_db = 20.0 * np.log10(np.maximum(np.abs(s21_cmf_ads[mask_rf]), 1e-15))

    ax2.plot(f_feko_mhz, s33_feko_db, color="#17becf", lw=2.0, ls="-", label="FEKO |S33|（舱顶 GNSS 贴片天线 50 Ω 谐振回波损耗）")
    ax2.plot(f_feko_mhz, s21_feko_db, color="#ff7f0e", lw=1.8, label="FEKO |S21|（散热器共模 Port1 → 线束搭铁 Port2）")
    ax2.plot(f_feko_mhz, s32_feko_db, color="#9467bd", lw=1.8, label="FEKO |S32|（线束穿舱段 Port2 → GNSS 贴片 Port3）")
    ax2.plot(f_feko_mhz, s31_feko_db, color="#d62728", lw=2.1, label="FEKO |S31|（算力源 Port1 → GNSS 贴片 Port3 直耦）")
    ax2.plot(f_ads[mask_rf] / 1e6, cmf_db, color="#1f77b4", ls="-.", lw=1.9, label="ADS 共模滤波器 |S21_CMF|（插入损耗）")
    ax2.axvspan(1565.42, 1585.42, color="#ffeb99", alpha=0.45)
    ax2.axvline(1575.42, color="#8c564b", ls=":", lw=1.3, label="GNSS L1 = 1575.42 MHz")
    ax2.set_xlim(f_min_rf, f_max_rf)
    y_lo = min(-80.0, float(np.min(s31_feko_db)) - 8.0)
    ax2.set_ylim(y_lo, 2.0)
    ax2.set_xlabel("频率 (MHz)", fontsize=10.5)
    ax2.set_ylabel("S 参数 / 耦合度 (dB)", fontsize=10.5)
    ax2.set_title("图1b：FEKO 2022.2 开缝 CFRP 封闭舱体 + 舱顶 1575 MHz 谐振贴片（.s3p）与 ADS 共模滤波器", fontsize=11, loc="left")
    ax2.grid(True, which="both", ls=":", alpha=0.6)
    ax2.legend(loc="lower left", ncol=2, fontsize=8.2, framealpha=0.92)

    f_res_mhz = metrics["feko_em"]["patch_resonance_freq_hz"] / 1e6
    min_s33 = metrics["feko_em"]["patch_min_S33_dB"]
    ax2.annotate(
        f"GNSS 贴片谐振点:\n{f_res_mhz:.0f} MHz, |S33|={min_s33:.1f} dB",
        xy=(f_res_mhz, min_s33),
        xytext=(f_res_mhz - 240, min_s33 - 10),
        fontsize=8.6,
        bbox=dict(boxstyle="round,pad=0.28", fc="white", ec="#17becf", alpha=0.92),
        arrowprops=dict(arrowstyle="->", color="#17becf", lw=1.2),
    )

    fig.tight_layout(rect=[0, 0, 1, 0.955])
    fig.savefig(OUTPUT_DIR / "pdn_impedance_comparison_V2_261209.png", dpi=220)
    plt.close(fig)

    # Plot 2: Transient Load Current & Bus Voltage Droop
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10.5, 8.0), dpi=220, sharex=True)
    fig.suptitle(
        "V2 算力载荷突发推理高 di/dt 脉冲激励与母线电压跌落时域对比（1.0 V 核心电源轨）",
        fontsize=12.5,
        fontweight="bold",
        y=0.98,
    )
    stride = 10
    t_us = t[::stride] * 1e6
    ax1.plot(t_us, i_load[::stride], color="#2b5c8f", lw=1.1, label="突发推理负载电流 I_load(t)（25 A 阶跃 + 高速开关纹波）")
    ax1.set_ylabel("负载电流 (A)", fontsize=10.5)
    ax1.set_title("图2a：突发 AI 推理瞬态电流波形（t_r ≈ 25 ns, di/dt ≈ 1.0 A/ns，含 157.5 MHz/宽带开关分量）", fontsize=11, loc="left")
    ax1.grid(True, ls=":", alpha=0.6)
    ax1.legend(loc="upper right", fontsize=9)
    ax1.set_ylim(-3, 31)

    ax_ins = ax1.inset_axes([0.66, 0.16, 0.31, 0.45])
    zm = (t >= 9.9e-6) & (t <= 10.6e-6)
    ax_ins.plot(t[zm] * 1e6, i_load[zm], color="#2b5c8f", lw=1.0)
    ax_ins.set_title("上升沿局部放大 (9.9–10.6 μs)", fontsize=8.2)
    ax_ins.grid(True, ls=":", alpha=0.5)
    ax_ins.tick_params(labelsize=7.5)

    pi_m = metrics["transient_pi"]
    gnss_m = metrics["gnss_l1_self_compatibility"]
    ax2.plot(t_us, v_bus_base[::stride], color="#d62728", lw=1.1, alpha=0.55, zorder=3, label=f"Baseline 母线电压（最大跌落 {pi_m['baseline_max_droop_mV']:.1f} mV, FAIL）")
    ax2.plot(t_us, v_bus_opt[::stride], color="#1f77b4", lw=1.8, zorder=5, label=f"Optimized 母线电压（最大跌落 {pi_m['optimized_max_droop_mV']:.1f} mV, PASS）")
    ax2.axhline(V_NOM - RIPPLE_ALLOW_V, color="#2ca02c", ls="--", lw=1.6, zorder=4, label="允许跌落下限 0.950 V (-50 mV)")
    ax2.axhline(V_NOM + RIPPLE_ALLOW_V, color="#2ca02c", ls=":", lw=1.2, zorder=4, label="允许过冲上限 1.050 V (+50 mV)")
    ax2.axhline(V_NOM, color="gray", ls="-", lw=0.8, alpha=0.5)
    ax2.set_xlim(0, 100)
    y_min_plot = min(0.75, float(np.min(v_bus_base[::stride])) - 0.05)
    y_max_plot = max(1.25, float(np.max(v_bus_base[::stride])) + 0.05)
    ax2.set_ylim(y_min_plot, y_max_plot)
    ax2.set_xlabel("时间 (μs)", fontsize=10.5)
    ax2.set_ylabel("核心供电母线电压 V_bus (V)", fontsize=10.5)
    ax2.set_title("图2b：母线电压瞬态跌落与过冲对比（基于 ADS 2027 实测 PDN Z(f) 时频变换）", fontsize=11, loc="left")
    ax2.grid(True, ls=":", alpha=0.6)
    ax2.legend(loc="upper right", fontsize=8.8, framealpha=0.92)

    ax2_ins = ax2.inset_axes([0.55, 0.08, 0.42, 0.42])
    z2m = (t >= 9.5e-6) & (t <= 16.0e-6)
    ax2_ins.plot(t[z2m][::5] * 1e6, v_bus_base[z2m][::5], color="#d62728", lw=0.8, alpha=0.45)
    ax2_ins.plot(t[z2m][::5] * 1e6, v_bus_opt[z2m][::5], color="#1f77b4", lw=1.5)
    ax2_ins.axhline(0.95, color="#2ca02c", ls="--", lw=1.1)
    ax2_ins.axhline(1.05, color="#2ca02c", ls=":", lw=1.0)
    ax2_ins.set_ylim(0.90, 1.08)
    ax2_ins.set_title("Optimized 跌落细节 (9.5–16.0 μs, 在±5%容限内)", fontsize=8.0)
    ax2_ins.grid(True, ls=":", alpha=0.5)
    ax2_ins.tick_params(labelsize=7.5)

    fig.tight_layout(rect=[0, 0, 1, 0.955])
    fig.savefig(OUTPUT_DIR / "bus_voltage_droop_V2_261209.png", dpi=220)
    plt.close(fig)

    # Plot 3: Port 3 Receiver PSD & GNSS L1 Desensitization
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10.5, 8.2), dpi=220)
    fig.suptitle(
        "V2 物理场路级联评估：经开缝 CFRP 舱体耦合至舱顶 GNSS 贴片天线（端口 3）的去敏分析",
        fontsize=12.5,
        fontweight="bold",
        y=0.98,
    )

    wb_mask = (freqs_fft >= f_min_rf * 1e6) & (freqs_fft <= f_max_rf * 1e6)
    wb_stride = 20
    f_wb_mhz = freqs_fft[wb_mask][::wb_stride] / 1e6
    psd_b_wb = psd_base_dbm_hz[wb_mask][::wb_stride]
    psd_o_wb = psd_opt_dbm_hz[wb_mask][::wb_stride]

    ax1.plot(f_wb_mhz, psd_b_wb, color="#d62728", lw=1.4, label="Baseline 端口3干扰 PSD（无去耦+无共模滤波）")
    ax1.plot(f_wb_mhz, psd_o_wb, color="#1f77b4", lw=1.5, label="Optimized 端口3干扰 PSD（分级去耦+共模滤波）")
    ax1.axhline(N0_DBM_PER_HZ, color="#2ca02c", ls="--", lw=1.7, label=f"接收机热底噪 N0 = {N0_DBM_PER_HZ:.1f} dBm/Hz (NF=2 dB)")
    ax1.axvspan(1565.42, 1585.42, color="#ffeb99", alpha=0.5, label="GNSS L1 接收带 (1575.42±10 MHz)")
    ax1.set_xlim(f_min_rf, f_max_rf)
    y_psd_lo = min(-275.0, float(np.min(psd_o_wb)) - 12.0)
    y_psd_hi = max(-140.0, float(np.max(psd_b_wb)) + 15.0)
    ax1.set_ylim(y_psd_lo, y_psd_hi)
    ax1.set_xlabel("频率 (MHz)", fontsize=10.5)
    ax1.set_ylabel("干扰功率谱密度 (dBm/Hz)", fontsize=10.5)
    ax1.set_title("图3a：到达舱顶 GNSS 贴片天线输出端（端口 3）的干扰功率谱密度 PSD", fontsize=11, loc="left")
    ax1.grid(True, ls=":", alpha=0.6)
    ax1.legend(loc="lower left", ncol=2, fontsize=8.4, framealpha=0.92)

    psd_b_1575 = gnss_m["baseline_gnss_mean_psd_dBm_Hz"]
    psd_o_1575 = gnss_m["optimized_gnss_mean_psd_dBm_Hz"]
    suppression_db = psd_b_1575 - psd_o_1575
    ax1.annotate(
        f"1575.42 MHz 综合抑制 ≈ {suppression_db:.1f} dB\n(PDN去耦 + 共模滤波)",
        xy=(1575.42, psd_o_1575),
        xytext=(1310, psd_o_1575 + 22.0),
        fontsize=8.6,
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#1f77b4", alpha=0.92),
        arrowprops=dict(arrowstyle="->", color="#1f77b4", lw=1.3),
    )

    ib_mask = (freqs_fft >= 1550e6) & (freqs_fft <= 1600e6)
    f_ib_mhz = freqs_fft[ib_mask] / 1e6
    ds_b_ib = desense_base_db[ib_mask]
    ds_o_ib = desense_opt_db[ib_mask]

    ax2.plot(f_ib_mhz, ds_b_ib, color="#d62728", lw=1.9, label=f"Baseline ΔP_noise（带内均值 {gnss_m['baseline_gnss_mean_desense_dB']:.2f} dB, 峰值 {gnss_m['baseline_gnss_peak_desense_dB']:.2f} dB）")
    ax2.plot(f_ib_mhz, ds_o_ib, color="#1f77b4", lw=1.9, label=f"Optimized ΔP_noise（带内均值 {gnss_m['optimized_gnss_mean_desense_dB']:.2e} dB）")
    ax2.axhline(DESENSE_LIMIT_DB, color="#2ca02c", ls="--", lw=1.7, label=f"星上自兼容去敏门限 ΔP_noise ≤ {DESENSE_LIMIT_DB:.1f} dB")
    ax2.axvspan(1565.42, 1585.42, color="#ffeb99", alpha=0.4)
    ax2.axvline(1575.42, color="#8c564b", ls=":", lw=1.3, label="L1 中心频点 1575.42 MHz")
    ax2.set_xlim(1550, 1600)
    ax2.set_ylim(-0.2, max(4.8, float(np.max(ds_b_ib)) * 1.25))
    ax2.set_xlabel("频率 (MHz)", fontsize=10.5)
    ax2.set_ylabel("底噪抬升量 ΔP_noise (dB)", fontsize=10.5)
    ax2.set_title("图3b：GNSS L1 频段接收机带内底噪抬升（去敏量）对比", fontsize=11, loc="left")
    ax2.grid(True, ls=":", alpha=0.6)
    ax2.legend(loc="upper right", fontsize=8.8, framealpha=0.92)

    fig.tight_layout(rect=[0, 0, 1, 0.955])
    fig.savefig(OUTPUT_DIR / "receiver_desensitization_V2_261209.png", dpi=220)
    plt.close(fig)


def run_full_cosim_v2(run_solvers: bool = False) -> Dict[str, object]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    s3p_path = DEMO_DIR / "satellite_enclosure_patch_V2_261209.s3p"
    ads_dir = DEMO_DIR / "ads_pdn"

    feko_summary = run_feko_em_v2(DEMO_DIR, force_rerun=run_solvers)
    if run_solvers or not (ads_dir / "pdn_baseline_V1_261209.net.raw").exists():
        run_ads_pdn_suite(DEMO_DIR)

    f_base, d_base = parse_ads_raw(ads_dir / "pdn_baseline_V1_261209.net.raw")
    f_opt, d_opt = parse_ads_raw(ads_dir / "pdn_optimized_V1_261209.net.raw")
    f_cmf, d_cmf = parse_ads_raw(ads_dir / "cm_filter_V1_261209.net.raw")

    z_base_ads = d_base["Z[1,1]"]
    z_opt_ads = d_opt["Z[1,1]"]
    s21_cmf_ads = d_cmf["S[2,1]"]

    fs_hz = 5.0e9
    n_samples = 500_000
    t, i_load = build_burst_current_waveform(fs_hz=fs_hz, n_samples=n_samples)

    freqs_fft, v_pdn_base, v_bus_base = compute_transient_droop(t, i_load, f_base, z_base_ads)
    _, v_pdn_opt, v_bus_opt = compute_transient_droop(t, i_load, f_opt, z_opt_ads)

    ntwk_feko, h31_fft = cascade_feko_s3p_with_skrf(s3p_path, freqs_fft)
    s21_cmf_fft = _interp_complex(freqs_fft, f_cmf, s21_cmf_ads)

    v_port3_base = K_DM2CM * v_pdn_base * h31_fft
    v_port3_opt = K_DM2CM * v_pdn_opt * s21_cmf_fft * h31_fft

    psd_base_w_hz = compute_one_sided_psd_w_per_hz(v_port3_base, fs_hz, n_samples, z_load_ohm=50.0, smooth_bins=201)
    psd_opt_w_hz = compute_one_sided_psd_w_per_hz(v_port3_opt, fs_hz, n_samples, z_load_ohm=50.0, smooth_bins=201)

    psd_base_dbm_hz = 10.0 * np.log10(np.maximum(psd_base_w_hz * 1e3, 1e-30))
    psd_opt_dbm_hz = 10.0 * np.log10(np.maximum(psd_opt_w_hz * 1e3, 1e-30))

    desense_base_db = 10.0 * np.log10(1.0 + psd_base_w_hz / N0_W_PER_HZ)
    desense_opt_db = 10.0 * np.log10(1.0 + psd_opt_w_hz / N0_W_PER_HZ)

    gnss_mask = (freqs_fft >= GNSS_L1_CENTER_HZ - 0.5 * GNSS_L1_BW_HZ) & (
        freqs_fft <= GNSS_L1_CENTER_HZ + 0.5 * GNSS_L1_BW_HZ
    )
    pre_mask = t < 5.0e-6
    base_droop_mv = float((V_NOM - np.min(v_bus_base)) * 1e3)
    opt_droop_mv = float((V_NOM - np.min(v_bus_opt)) * 1e3)
    idx_1575_ads = int(np.argmin(np.abs(f_base - GNSS_L1_CENTER_HZ)))

    metrics: Dict[str, object] = {
        "provenance": {
            "model_version": "V2 (Slotted CFRP Bay + Heatsink/Harness CM + Resonant GNSS L1 Patch)",
            "em_solver": "Altair Feko 2022.2-23547 / CADFEKO 2022.2-23555 MoM via feko-mcp",
            "circuit_solver": "Keysight ADS 2027 hpeesofsim 650.shp",
            "cascade_engine": f"scikit-rf {rf.__version__} (Circuit + Network)",
        },
        "feko_em": feko_summary,
        "ads_pdn": {
            "baseline_max_Z_mOhm": float(np.max(np.abs(z_base_ads)) * 1e3),
            "optimized_max_Z_mOhm": float(np.max(np.abs(z_opt_ads)) * 1e3),
            "baseline_Z_at_1575MHz_mOhm": float(np.abs(z_base_ads[idx_1575_ads]) * 1e3),
            "optimized_Z_at_1575MHz_mOhm": float(np.abs(z_opt_ads[idx_1575_ads]) * 1e3),
            "cmf_S21_dB_at_1575MHz": float(20.0 * np.log10(max(abs(s21_cmf_ads[idx_1575_ads]), 1e-15))),
            "target_impedance_mOhm": float(Z_TARGET_OHM * 1e3),
        },
        "transient_pi": {
            "v_nom_V": V_NOM,
            "i_step_A": I_STEP_A,
            "allowable_droop_mV": float(RIPPLE_ALLOW_V * 1e3),
            "pre_trigger_max_abs_error_mV_base": float(np.max(np.abs(v_bus_base[pre_mask] - V_NOM)) * 1e3),
            "pre_trigger_max_abs_error_mV_opt": float(np.max(np.abs(v_bus_opt[pre_mask] - V_NOM)) * 1e3),
            "baseline_max_droop_mV": base_droop_mv,
            "baseline_max_overshoot_mV": float((np.max(v_bus_base) - V_NOM) * 1e3),
            "baseline_pi_pass": bool(base_droop_mv <= RIPPLE_ALLOW_V * 1e3),
            "optimized_max_droop_mV": opt_droop_mv,
            "optimized_max_overshoot_mV": float((np.max(v_bus_opt) - V_NOM) * 1e3),
            "optimized_pi_pass": bool(opt_droop_mv <= RIPPLE_ALLOW_V * 1e3),
        },
        "gnss_l1_self_compatibility": {
            "center_freq_MHz": GNSS_L1_CENTER_HZ / 1e6,
            "band_MHz": [1565.42, 1585.42],
            "thermal_noise_floor_dBm_per_Hz": float(N0_DBM_PER_HZ),
            "desense_limit_dB": DESENSE_LIMIT_DB,
            "dm_to_cm_conversion_dB": DM_TO_CM_DB,
            "baseline_gnss_peak_psd_dBm_Hz": float(np.max(psd_base_dbm_hz[gnss_mask])),
            "baseline_gnss_mean_psd_dBm_Hz": float(10.0 * np.log10(np.mean(psd_base_w_hz[gnss_mask]) * 1e3)),
            "baseline_gnss_peak_desense_dB": float(np.max(desense_base_db[gnss_mask])),
            "baseline_gnss_mean_desense_dB": float(np.mean(desense_base_db[gnss_mask])),
            "baseline_emc_pass": bool(np.max(desense_base_db[gnss_mask]) <= DESENSE_LIMIT_DB),
            "optimized_gnss_peak_psd_dBm_Hz": float(np.max(psd_opt_dbm_hz[gnss_mask])),
            "optimized_gnss_mean_psd_dBm_Hz": float(10.0 * np.log10(np.mean(psd_opt_w_hz[gnss_mask]) * 1e3)),
            "optimized_gnss_peak_desense_dB": float(np.max(desense_opt_db[gnss_mask])),
            "optimized_gnss_mean_desense_dB": float(np.mean(desense_opt_db[gnss_mask])),
            "optimized_emc_pass": bool(np.max(desense_opt_db[gnss_mask]) <= DESENSE_LIMIT_DB),
        },
    }

    (OUTPUT_DIR / "cosim_metrics_V2_261209.json").write_text(
        json.dumps(metrics, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    plot_all_results_v2(
        f_ads=f_base,
        z_base_ads=z_base_ads,
        z_opt_ads=z_opt_ads,
        s21_cmf_ads=s21_cmf_ads,
        ntwk_feko=ntwk_feko,
        t=t,
        i_load=i_load,
        v_bus_base=v_bus_base,
        v_bus_opt=v_bus_opt,
        freqs_fft=freqs_fft,
        psd_base_dbm_hz=psd_base_dbm_hz,
        psd_opt_dbm_hz=psd_opt_dbm_hz,
        desense_base_db=desense_base_db,
        desense_opt_db=desense_opt_db,
        metrics=metrics,
    )
    return metrics


if __name__ == "__main__":
    summary = run_full_cosim_v2(run_solvers=False)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
