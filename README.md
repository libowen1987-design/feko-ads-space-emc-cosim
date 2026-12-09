# FEKO + ADS 2027 + scikit-rf 太空算力载荷场路联合仿真验证环境

> 基于真实商业求解器（**Altair FEKO 2022.2 MoM** + **Keysight ADS 2027 `hpeesofsim`**）与开源网络级联引擎（**`scikit-rf`**），面向卫星高密度算力载荷的 **供电网络完整性（PDN/PI）** 与 **紧凑舱体共模耦合导致 GNSS L1 接收机去敏（Self-Compatibility）** 场路协同仿真闭环。

---

## 一、场路协同架构

```text
[模块 A: feko-mcp + Altair FEKO MoM]
  卫星紧凑算力舱体 3 端口 3D 模型 (Port1 算力噪声源 / Port2 舱体共模路径 / Port3 GNSS接收前端)
        │  CADFEKO Lua -> runfeko MoM (500–2000 MHz, 61 pts) -> parse_out_file -> skrf
        ▼
  标准 Touchstone: cosim_demo/satellite_cavity_coupling_V1_261209.s3p

[模块 B: Keysight ADS 2027 hpeesofsim + ads-workbench-mcp]
  ├─ pdn_baseline_V1_261209.net   ──► 无局部去耦 PDN 阻抗 Z_base(f)
  ├─ pdn_optimized_V1_261209.net  ──► 低感 VRM + Polymer Bulk + 4级 MLCC 阵列 Z_opt(f)
  ├─ cm_filter_V1_261209.net      ──► 含寄生参数的共模滤波器 S21_CMF(f)
  └─ build_ads_workspace_V1_261209.py ──► 生成可在 ADS 2027 GUI 直接打开的 OpenAccess 原理图工作空间

[模块 C: scikit-rf Circuit 级联 + 时频去敏分析]
  高 di/dt 突发推理电流 I_load(t) × Z_PDN(f) ──► 母线跌落 ΔV_bus(t)
        │  DM-to-CM 转换 (-12 dB) + CMF 滤波 ──► .s3p 端口级联 (Port2 端接 50 Ω 舱体负载)
        ▼
  端口 3 (GNSS L1: 1575.42 ± 10 MHz) 干扰 PSD 与带内底噪抬升 ΔP_noise (对比 1.0 dB 自兼容门限)
```

---

## 二、目录结构与模型版本（V1 原型 vs V2 物理升级版）

| 维度 | V1（软件链路原型） | V2（物理级 FEKO 模型升级版 · 推荐） |
|---|---|---|
| **FEKO 3D 模型** | 开放 PEC 底板 + 隔板 + 3 根 60 mm 悬浮短偶极子 | **`300×250×120 mm` 开缝 CFRP 封闭舱体（`σ=20,000 S/m`, 顶部 `95×14 mm` 热控/线束缝隙）** |
| **Port 1 / Port 2** | 悬浮短线探针 | **Port 1：算力散热器 ↔ 舱底板共模馈电带；Port 2：穿舱电源线束远端搭铁回路** |
| **Port 3（GNSS Rx）** | 失配短偶极子（`\|S33\| = -0.55 dB`） | **舱体外顶面 1575 MHz 谐振 GNSS L1 微带贴片天线（`85.7×100×6 mm`, `\|S33\| = -6.90 dB`）** |
| **FEKO `.s3p` & 配方** | [`satellite_cavity_coupling_V1_261209.s3p`](cosim_demo/satellite_cavity_coupling_V1_261209.s3p) | [`satellite_enclosure_patch_V2_261209.s3p`](cosim_demo/satellite_enclosure_patch_V2_261209.s3p)（复用 `feko-mcp` 新增的 `generate_spacecraft_emc_enclosure_script`） |
| **核心脚本** | `run_feko_em_V1_261209.py` / `space_compute_emc_cosim_V1_261209.py` / `build_ads_workspace_V1_261209.py` | [`run_feko_em_V2_261209.py`](cosim_demo/run_feko_em_V2_261209.py) / [`space_compute_emc_cosim_V2_261209.py`](cosim_demo/space_compute_emc_cosim_V2_261209.py) / [`build_ads_workspace_V2_261209.py`](cosim_demo/build_ads_workspace_V2_261209.py) |

---

## 三、V2 关键仿真结果（1.0 V 核心轨 · 25 A 突发推理 · GNSS L1）

| 评估维度 | Baseline（无局部去耦 + 无共模滤波） | Optimized（分级 MLCC 阵列 + 共模滤波） | 工程门限 / 结论 |
|---|---|---|---|
| **PDN 全频段峰值阻抗**（ADS 2027） | `912.3 mΩ`（`1575 MHz` 处 `575.6 mΩ`） | `5.58 mΩ`（`1575 MHz` 处 `3.51 mΩ`） | 目标阻抗 `2.0 mΩ` |
| **瞬态母线最大跌落**（`t_r ≈ 25 ns`） | `1421.2 mV`（**FAIL**） | **`33.7 mV`**（**PASS**） | `±50 mV`（`±5%`） |
| **FEKO V2 舱体-贴片耦合**（`1575 MHz`） | `\|S33\| = -6.90 dB`，`\|S21\| = -25.90 dB`，`\|S32\| = -43.96 dB`，`\|S31\| = -59.15 dB` | 同上（无源 3 端口 MoM；并观测到 `~1450 MHz` 舱体/缝隙耦合峰） | ADS `Cosim_EM_Circuit \|S21\| = -111.49 dB` |
| **GNSS L1 端口 3 干扰 PSD** | 均值 `-178.37 dBm/Hz`（峰值 `-175.35 dBm/Hz`） | 均值 `-268.97 dBm/Hz`（综合抑制 `~90.6 dB`） | 热底噪 `-171.98 dBm/Hz`（`NF=2 dB`） |
| **带内底噪抬升 `ΔP_noise`** | 均值 `0.89 dB` / 峰值 **`1.64 dB`**（**FAIL**） | 均值 `8.67e-10 dB` / 峰值 `1.79e-9 dB`（**PASS**） | `≤ 1.0 dB` |

![V2 PDN 阻抗与开缝 CFRP 舱体-谐振贴片耦合特性](cosim_demo/outputs/pdn_impedance_comparison_V2_261209.png)
![V2 突发推理负载电流与母线电压跌落](cosim_demo/outputs/bus_voltage_droop_V2_261209.png)
![V2 GNSS L1 接收机干扰功率谱与底噪抬升](cosim_demo/outputs/receiver_desensitization_V2_261209.png)

---

## 四、本地复现步骤

### 1. 依赖要求
- Python `>= 3.10`：`scikit-rf >= 1.0`、`numpy`、`scipy`、`matplotlib`
- （可选重跑全波/电路求解器）Altair FEKO + [`feko-mcp`](https://github.com/libowen1987-design/feko-mcp)，Keysight ADS 2027 + [`ads-workbench-mcp`](https://github.com/libowen1987-design/ads-workbench-mcp)

### 2. 直接基于仓库已有 `.s3p` 与 `.net` 重现分析与出图
```powershell
$env:FEKO_MCP_ROOT = "C:\path\to\feko-mcp"
$env:FEKO_HOME     = "C:\Program Files\Altair\2022.2\feko"
$env:HPEESOF_DIR   = "C:\Program Files\Keysight\ADS2027"
$env:PYTHONPATH    = "$env:FEKO_MCP_ROOT;.\cosim_demo"

# 1) 重新运行 ADS 2027 电路仿真（PDN + CM Filter）
python cosim_demo\run_ads_pdn_V1_261209.py

# 2) 运行 scikit-rf 场路级联与去敏评估（复用已求解 FEKO .s3p 或设 run_solvers=True 重跑 FEKO）
python cosim_demo\space_compute_emc_cosim_V1_261209.py

# 3) （可选）生成可在 ADS 2027 GUI 中直接打开的 OpenAccess 原理图工作空间
& "$env:HPEESOF_DIR\tools\python\python.exe" cosim_demo\build_ads_workspace_V1_261209.py
```

---

## 五、关联仓库
- [`ads-workbench-mcp`](https://github.com/libowen1987-design/ads-workbench-mcp) — Keysight ADS 2027 伴生扩展 MCP（OpenAccess 工作空间构建、Touchstone 清洗、`hpeesofsim` 与 `.dds` 校验）
- [`feko-mcp`](https://github.com/libowen1987-design/feko-mcp) — Altair FEKO 参数化建模与后处理 MCP
