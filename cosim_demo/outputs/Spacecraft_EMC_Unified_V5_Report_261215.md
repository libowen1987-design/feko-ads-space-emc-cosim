# 整星级双舱 EMC 场路协同统一验证报告（V5 · 工具链与整星闭环）

## 1. 架构与工具链闭环
- **电路域（`ads-workbench-mcp v0.2.0` + ADS 2027）**：构建统一工程 [ADS_SpaceEMC_V5_wrk](../ads_pdn/ADS_SpaceEMC_V5_wrk)（含 `MIL461F_LISN`、`EMI_Filter_DCDC_DM_CM` 导出对称无源 [dcdc_emi_filter_V5_261215.s4p](../dcdc_emi_filter_V5_261215.s4p)、`Filter_Stability_Zout`、`PDN_Optimized_Compute` 与 `Cosim_GNSS_L1_V2`）。
- **全波场与线束域（`feko-mcp v0.4.0` + FEKO 2022.2）**：构建同一套 `2900×1000 mm` 卫星结构底板 + 左端 `300×250×120 mm` DC-DC 开缝机箱 + 右端 `300×250×120 mm` AI 算力载荷开缝舱 + `2.0 m` 跨舱多芯线束 + **星上 325 mm 测控鞭状天线（`Port_VHF_TTC`, 50 Ω）**，零 `.pre` 错误且 `CableSchematic` 紧凑排版。

## 2. 整星自兼容与合规验收结果
- **单机跷跷板 → 整星 RE102 恶化（Case 2 vs Case 1）**：CE102 下降 **`36.9 dB`**，55–85 MHz RE102 上升 **`+25.2 dB`**（$I_{CM}$ 上升 **`+19.7 dB`**）→ **PASS**。
- **单机返回线错接对整星测控天线打爆效应**：65.2 MHz 测控天线耦合功率从 `-84.1 dBm` 跳升至 `-56.0 dBm`（55–85 MHz 最大跳升 **`+25.2 dB`**），导致测控接收机底噪抬升 **`68.6 dB`**（UHF 225 MHz 达 **`47.9 dB`**）→ **复现整星去敏故障 (PASS)**。
- **ADS V5 对称滤波 + 1 nF 穿墙馈通（Case 3，保持返回线浮地）**：CE102 最小裕量 **`+4.35 dB`**，RE102 最小裕量 **`+18.38 dB`**；UHF 测控频段干扰压制 **`68.8 dB`**，测控底噪抬升压低至 **`0.0613 dB`**（`≤ 1.0 dB` 门限）→ **PASS**。
- **跨舱线束 360° Kley 屏蔽 vs 5 cm 猪尾巴（Case 4a vs 4b）**：4a 降 RE102 **`36.6 dB`**；4b 使 RE102 中位劣化 **`+26.7 dB`**、测控端口耦合功率中位劣化 **`+24.2 dB`** → **PASS**。
- **高频算力载荷舱 → GNSS L1（1575 MHz，承接 V2）**：原无局部去耦与共模滤波时带内底噪抬升 **`1.64 dB`**（FAIL）；优化 PDN + 共模滤波后压低至 **`1.79e-09 dB`**（PASS `≤ 1.0 dB`）→ **PASS**。
