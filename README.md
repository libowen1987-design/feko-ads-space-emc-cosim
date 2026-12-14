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

---

## 六、V3 重制版：David A. Weston 第 3.3 节 DC-DC 真实线束场路协同仿真（`261214`）

面向 David A. Weston《电磁兼容原理与应用》第 3.3 节（MIL-STD-461F CE102/RE102），升级采用 **Altair FEKO 2022.2 原生 `CableHarness`（Hybrid `MTL + Radiating`，`2400×1000 mm` 金属安装舱板 + `2.0 m` 多芯双绞电源与 `TM_SIG` 遥测伴行线束）+ Keysight ADS 2027 复合 EMI 滤波器（`ADS_SpaceEMC_V3_wrk`）**，完成 8 工况 × 54 频点（10 kHz–300 MHz）全波场路闭环验证：

- **核心脚本与模型**：
  - ADS 工作空间构建：[`cosim_demo/build_ads_workspace_V3_261214.py`](cosim_demo/build_ads_workspace_V3_261214.py) → [`ADS_SpaceEMC_V3_wrk`](cosim_demo/ads_pdn/ADS_SpaceEMC_V3_wrk) & [`dcdc_emi_filter_V3_261214.s4p`](cosim_demo/dcdc_emi_filter_V3_261214.s4p)
  - FEKO `CableHarness` 求解与解析：[`cosim_demo/run_feko_harness_V3_261214.py`](cosim_demo/run_feko_harness_V3_261214.py) → `cosim_demo/feko_harness_v3/*.cfx` & `feko_v3_parsed_results_261214.json`
  - 场路总控与报告：[`cosim_demo/space_dcdc_emc_cosim_V3_261214.py`](cosim_demo/space_dcdc_emc_cosim_V3_261214.py) → [`David_DCDC_CableHarness_V3_Report_261214.md`](cosim_demo/outputs/David_DCDC_CableHarness_V3_Report_261214.md)
- **关键实测验证指标（5 项物理门禁全部 PASS）**：
  - **CE/RE 跷跷板效应（Case 2 vs Case 1）**：外壳+输入返回线同接底架后，CE102 峰值下降 **`37.0 dB`**（0.792 MHz `102.9 → 55.9 dBμV`），但破坏双线对称并触发 2 m 线束 $\lambda/2$ 谐振，55–85 MHz RE102 飙升 **`+34.0 dB`**（65.2 MHz `38.2 → 70.5 dBμV/m`），同期线束 $I_{\text{CM}}$ 上升 **`+27.7 dB`**。
  - **对称复合滤波打破跷跷板（Case 3，保持返回线浮地）**：嵌入 ADS 对称双臂 `Ldm (11+11 μH) + Kley/Mutual Lcm (1.5 mH) + 对称 Cy (22 nF) + Middlebrook 阻尼`（$|Z_{\text{out}}|_{\max} = 1.824\ \Omega < 6.405\ \Omega$），全频段 CE102 最小裕量 **`+4.80 dB`**、RE102 最小裕量 **`+1.10 dB`**。
  - **编织屏蔽与 2 m 输出线谐振（Case 4a/4b & 5a/5b）**：Kley 360° 屏蔽相对裸线降低 RE102 **`37.6 dB`**，劣化编织+5 cm 猪尾巴中位劣化 **`+23.5 dB`**；2# 变换器 2 m 输出裸线复现 $\lambda/4$（`53.1 dBμV/m`）与 $3\lambda/4$（`49.3 dBμV/m`）谐振峰并在加滤波+屏蔽后全面压低。

![V3 CE/RE 跷跷板效应与 ADS 复合滤波对比](cosim_demo/outputs/v3_seesaw_ce_re_comparison_V3_261214.png)
![V3 Kley 编织屏蔽与 2# 变换器 2m 输出线谐振](cosim_demo/outputs/v3_shield_and_output_cable_V3_261214.png)

---

## 七、V4 清洁重构版：3D 开缝机箱回归 + 零报错 `.cfx` + 紧凑可读 `CableSchematic`（`261214`）

在完整保留 V3 成果与 ADS 2027 滤波器工作空间的前提下，针对 CADFEKO GUI 体检与人工查看需求升级 V4 版（[`cosim_demo/feko_harness_v4/`](cosim_demo/feko_harness_v4)）：

- **四大工程修复**：
  1. **彻底消除 `MTL cable validation requires a frequency to be set for each configuration`**：将含显式 `Start`/`End` 边界的 `GlobalFrequency` 置于 `CableHarness` 创建与剖分之前，全部 8 个 `.cfx` 重载与 `RunPREFEKO()` 均零错误、零 `!!print_error`；
  2. **消除低频精度与网格告警**：启用 `DataStoragePrecision = Double`（消除 `WARNING 4722/4723`）并采用 `100 mm` 底板网格（满足 300 MHz $\le \lambda/10$）；
  3. **恢复 V2 风格 3D 电子设备开缝机箱**：在 `2650×1000 mm` 安装板左端构建 `300×250×120 mm`（顶面含 `95×14 mm` 缝隙）金属机箱（Case 0 绝缘悬空 `5 mm`，Case 1–5b 共形 `Union` 压紧接底板），2 m 线束自箱壁外 20 mm 处悬空 50 mm 引出；
  4. **紧凑可人工审阅 `CableSchematic`**：为 100% 原理图元件/端口/探针/连接器指定二维坐标与旋转角，布局跨度约 `116 × 46`。
- **关键实测验证指标（5 项物理门禁全部 PASS）**：
  - **CE/RE 跷跷板（Case 2 vs Case 1）**：CE102 下降 **`36.9 dB`**，55–85 MHz RE102 上升 **`+24.4 dB`**（$I_{\text{CM}}$ 上升 **`+18.7 dB`**）；
  - **ADS 复合滤波 + `1 nF + 0.3 nH` 穿墙馈通旁路（Case 3，保持返回线浮地）**：彻底压制 3D 机箱导致的 `223 MHz` 共模散射残留，全频段 CE102 最小裕量 **`+4.35 dB`**、RE102 最小裕量 **`+18.31 dB`**；
  - **Kley 屏蔽与 2# 输出线（Case 4a/4b & 5a/5b）**：360° 屏蔽改善 RE102 **`38.0 dB`**，猪尾巴中位劣化 **`+26.3 dB`**；2# 输出线 $\lambda/4$（`53.9 dBμV/m`）与 $3\lambda/4$（`38.5 dBμV/m`）谐振峰被全面压入限值以下。
- **核心入口**：[`run_feko_harness_V4_261214.py`](cosim_demo/run_feko_harness_V4_261214.py) / [`space_dcdc_emc_cosim_V4_261214.py`](cosim_demo/space_dcdc_emc_cosim_V4_261214.py) / [`David_DCDC_CableHarness_V4_Report_261214.md`](cosim_demo/outputs/David_DCDC_CableHarness_V4_Report_261214.md)

![V4 CE/RE 跷跷板效应与 ADS 复合滤波对比](cosim_demo/outputs/v4_seesaw_ce_re_comparison_V4_261214.png)
![V4 Kley 编织屏蔽与 2# 变换器 2m 输出线谐振](cosim_demo/outputs/v4_shield_and_output_cable_V4_261214.png)

---

## 八、V5 整星级闭环：双舱等效结构 + 跨舱线束 + 测控/导航天线统一自兼容（`261215`）

基于本项目中沉淀反哺升级的两套开源 MCP 工具链（[`ads-workbench-mcp v0.2.0`](https://github.com/libowen1987-design/ads-workbench-mcp) 与 [`feko-mcp v0.4.0`](https://github.com/libowen1987-design/feko-mcp)），将 **V2（AI 算力载荷舱高频 PDN → 缝隙泄漏 → GNSS L1 去敏）** 与 **V4（David DC-DC 真实线束 → CE102/RE102 跷跷板）** 融合为统一的 **双舱整星级场路协同闭环**：

- **全星物理架构**：
  - **结构与线束域（FEKO `dcdc_ce_re_harness` 配方）**：`2900×1000 mm` 卫星安装舱板、左端 `300×250×120 mm` DC-DC 电源舱 + 右端 `300×250×120 mm` V2 算力载荷开缝舱、`2.0 m` 跨舱双绞电源 + `TM_SIG` 伴行遥测线束、星上 **`325 mm` 垂直 UHF/VHF 测控鞭状单极子天线**（`Port_VHF_TTC`, 50 Ω 接收端接）；
  - **电路与滤波器域（ADS `ADS_SpaceEMC_V5_wrk`）**：由 `ads-workbench-mcp` 一键构建 `MIL461F_LISN`、`EMI_Filter_DCDC_DM_CM`（导出对称无源 [dcdc_emi_filter_V5_261215.s4p](cosim_demo/dcdc_emi_filter_V5_261215.s4p)，`|Scd21| ≤ -246 dB`）、`Filter_Stability_Zout`、`PDN_Optimized_Compute` 与 `Cosim_GNSS_L1_V2`。
- **核心整星级实测验收指标（5 项跨频段门禁全部 PASS）**：
  - **单机接地跷跷板直接打爆整星测控接收机**：Case 2 返回线错接使 CE102 下降 **`36.9 dB`** 的同时，65.2 MHz 测控天线耦合功率跳升至 `-56.0 dBm`（55–85 MHz 跳升 **`+25.2 dB`**），导致星上测控接收机底噪抬升 **`68.6 dB`**（UHF 225 MHz 达 **`47.9 dB`**）。
  - **V5 滤波+穿墙馈通同时过单机与整星门禁（Case 3）**：CE102 裕量 **`+4.35 dB`**、RE102 裕量 **`+18.38 dB`**，UHF 测控干扰抑制 **`68.8 dB`**，全频段测控底噪抬升压低至 **`0.061 dB`**（远低于 `≤ 1.0 dB` 门限）。
  - **跨舱线束屏蔽与高频 GNSS L1 统一闭环**：360° Kley 屏蔽相对 5 cm 猪尾巴改善测控端口干扰 **`+24.2 dB`**（中位），并无缝集成 V2 高频算力舱 GNSS L1（`1575 MHz`）自兼容（`1.64 dB` → `1.79e-9 dB`）。
- **核心入口**：[`build_ads_workspace_V5_261215.py`](cosim_demo/build_ads_workspace_V5_261215.py) / [`run_feko_spacecraft_V5_261215.py`](cosim_demo/run_feko_spacecraft_V5_261215.py) / [`spacecraft_emc_cosim_V5_261215.py`](cosim_demo/spacecraft_emc_cosim_V5_261215.py) / [`Spacecraft_EMC_Unified_V5_Report_261215.md`](cosim_demo/outputs/Spacecraft_EMC_Unified_V5_Report_261215.md)

![V5 整星双舱跷跷板与测控天线去敏闭环](cosim_demo/outputs/v5_spacecraft_seesaw_and_ttc_desens_V5_261215.png)
![V5 全星跨频段自兼容统一视图](cosim_demo/outputs/v5_unified_band_matrix_V5_261215.png)
