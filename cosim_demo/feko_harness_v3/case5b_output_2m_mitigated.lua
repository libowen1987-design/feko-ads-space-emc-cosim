local model_name = "case5b_output_2m_mitigated"
for _, ext in ipairs({".cfx", ".pre", ".cfm", ".fek", ".out", ".bof"}) do
    local f = io.open(model_name .. ext, "rb")
    if f then f:close(); os.remove(model_name .. ext) end
end

local app = cf.Application.GetInstance()
local project = app:NewProject()
local contents = project.Contents
project.ModelAttributes.Unit = cf.Enums.ModelUnitEnum.Millimetres

local plate = contents.Geometry:AddRectangle(cf.Point(0, 0, 0), 2400, 1000)
plate.Label = "Satellite_Mounting_Deck"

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


local shield_obj = cable_defs.Shields:AddSingleLayerBraidedKleyShield(24, 35.0, 8, 0.14, copper)
shield_obj.Label = "Kley_Braid_Shield"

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


local path = cable_defs.Paths:Add({cf.Point(200, 500, 50), cf.Point(2200, 500, 50)})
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
local sigs = {}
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

local g_eut = comp:AddGround(); g_eut.Label = "GND_EUT"
local g_far = comp:AddGround(); g_far.Label = "GND_FAR"


local r_sh_eut = comp:AddResistor(); r_sh_eut.Label = "R_SH_EUT"; r_sh_eut.Resistance = 0.020
wire(pterm(conn_eut, "SHIELD"), r_sh_eut.Terminals[1])
comp:AddInductor(r_sh_eut.Terminals[2], g_eut.Terminals[1], 0.1e-9).Label = "L_SH_EUT"
local r_sh_far = comp:AddResistor(); r_sh_far.Label = "R_SH_FAR"; r_sh_far.Resistance = 0.020
wire(pterm(conn_far, "SHIELD"), r_sh_far.Terminals[1])
comp:AddInductor(r_sh_far.Terminals[2], g_far.Terminals[1], 0.1e-9).Label = "L_SH_FAR"


-- Floating 0.5 Ohm output load (50 W / 5 V = 10 A) + 10 pF stray capacitance to deck
local r_load = comp:AddResistor(pterm(conn_far, "POS_28V"), pterm(conn_far, "RET_28V"), 0.5)
r_load.Label = "R_Out_Load"
comp:AddCapacitor(pterm(conn_far, "RET_28V"), pterm(conn_far, "SHIELD"), 10e-12).Label = "C_Load_Stray"
comp:AddVoltageProbe(pterm(conn_far, "POS_28V"), pterm(conn_far, "SHIELD")).Label = "V_LISN_POS"
comp:AddVoltageProbe(pterm(conn_far, "RET_28V"), pterm(conn_far, "SHIELD")).Label = "V_LISN_RET"


-- Companion telemetry wire crosstalk monitor (50 Ohm both ends)
comp:AddResistor(pterm(conn_eut, "TM_SIG"), pterm(conn_eut, "SHIELD"), 50.0).Label = "R_TM_EUT"
comp:AddResistor(pterm(conn_far, "TM_SIG"), pterm(conn_far, "SHIELD"), 50.0).Label = "R_TM_FAR"
comp:AddVoltageProbe(pterm(conn_far, "TM_SIG"), pterm(conn_far, "SHIELD")).Label = "V_TM_XTALK"

-- Harness entrance current probes
local cp_pos = comp:AddCurrentProbe(); cp_pos.Label = "I_POS_EUT"
wire(cp_pos.Terminals[2], pterm(conn_eut, "POS_28V"))
local cp_ret = comp:AddCurrentProbe(); cp_ret.Label = "I_RET_EUT"
wire(cp_ret.Terminals[2], pterm(conn_eut, "RET_28V"))


local gnet = comp:AddGeneralNetwork(4, "dcdc_emi_filter_V3_261214.s4p")
gnet.Label = "ADS_EMI_Filter_S4P"
wire(gnet.Terminals[1], cp_pos.Terminals[1])
wire(gnet.Terminals[3], cp_ret.Terminals[1])
wire(gnet.Terminals[2], pterm(conn_eut, "SHIELD"))
wire(gnet.Terminals[4], pterm(conn_eut, "SHIELD"))
wire(gnet.Terminals[6], pterm(conn_eut, "SHIELD"))
wire(gnet.Terminals[8], pterm(conn_eut, "SHIELD"))
local pos_int = gnet.Terminals[5]
local ret_int = gnet.Terminals[7]


-- Input/Output decoupling cap (David P111: 10 uF)
local r_cin = comp:AddResistor(); r_cin.Label = "R_Cin_ESR"; r_cin.Resistance = 0.01
wire(pos_int, r_cin.Terminals[1])
local l_cin = comp:AddInductor(); l_cin.Label = "L_Cin_ESL"; l_cin.Inductance = 6e-9
wire(r_cin.Terminals[2], l_cin.Terminals[1])
comp:AddCapacitor(l_cin.Terminals[2], ret_int, 2.2e-6).Label = "C_In_Bulk"

-- DM port
local r_dm = comp:AddResistor(); r_dm.Label = "R_DM_Src"; r_dm.Resistance = 0.8
wire(r_dm.Terminals[2], pos_int)
local port_dm = contents.Ports:AddCablePort(harness, r_dm.Terminals[1], ret_int)
port_dm.Label = "Port_DM"

-- Symmetrical balance caps (100 pF) -> Port_CM -> C_stray -> Reference
local c_bal1 = comp:AddCapacitor(); c_bal1.Label = "C_Bal_Pos"; c_bal1.Capacitance = 100e-12
wire(pos_int, c_bal1.Terminals[1])
local node_cm = c_bal1.Terminals[2]
comp:AddCapacitor(ret_int, node_cm, 100e-12).Label = "C_Bal_Ret"
local c_stray = comp:AddCapacitor(); c_stray.Label = "C_Stray_Deck"; c_stray.Capacitance = 180e-12
wire(c_stray.Terminals[2], pterm(conn_eut, "SHIELD"))
local port_cm = contents.Ports:AddCablePort(harness, node_cm, c_stray.Terminals[1])
port_cm.Label = "Port_CM"

-- Internal symmetric Y-caps (1.5 nF + 0.1 Ohm) to enclosure CASE node
local cy1 = comp:AddCapacitor(); cy1.Label = "Cy_Int_Pos"; cy1.Capacitance = 1.5e-9
wire(pos_int, cy1.Terminals[1])
local ry1 = comp:AddResistor(); ry1.Label = "Ry_Int_Pos"; ry1.Resistance = 0.1
wire(cy1.Terminals[2], ry1.Terminals[1])
local node_case = ry1.Terminals[2]
local cy2 = comp:AddCapacitor(); cy2.Label = "Cy_Int_Ret"; cy2.Capacitance = 1.5e-9
wire(ret_int, cy2.Terminals[1])
comp:AddResistor(cy2.Terminals[2], node_case, 0.1).Label = "Ry_Int_Ret"


local rc = comp:AddResistor(); rc.Label = "R_Case_Gnd"; rc.Resistance = 0.005; wire(node_case, rc.Terminals[1])
comp:AddInductor(rc.Terminals[2], pterm(conn_eut, "SHIELD"), 1e-9).Label = "L_Case_Gnd"
comp:AddResistor(ret_int, pterm(conn_eut, "SHIELD"), 1e7).Label = "R_Ret_Float"


project.Mesher.Settings.MeshSizeOption = cf.Enums.MeshSizeOptionEnum.Custom
project.Mesher.Settings.TriangleEdgeLength = 160.0
project.Mesher:Mesh()

local configs = contents.SolutionConfigurations
local cfg1 = configs[1]; cfg1.Label = "Cfg_DM_Exc"
local cfg2 = configs:AddStandardConfiguration(); cfg2.Label = "Cfg_CM_Exc"
configs:SetSourcesPerConfiguration()
configs:SetFrequencyPerConfiguration()

local freqs = {"10000", "20000", "40000", "80000", "150000", "250000", "396000", "600000", "792000", "1.18e+06", "1.58e+06", "1.99e+06", "2.34e+06", "3.5e+06", "5e+06", "8e+06", "1e+07", "1.3e+07", "1.513e+07", "1.71e+07", "1.78e+07", "2e+07", "2.3e+07", "2.55e+07", "2.7e+07", "2.854e+07", "3e+07", "3.5e+07", "4.2e+07", "5e+07", "5.6e+07", "6e+07", "6.351e+07", "6.52e+07", "6.7e+07", "7e+07", "7.35e+07", "7.5e+07", "7.7e+07", "8.1e+07", "8.6e+07", "9.2e+07", "9.657e+07", "1.02e+08", "1.1e+08", "1.2e+08", "1.4e+08", "1.5697e+08", "1.8e+08", "2e+08", "2.23e+08", "2.5e+08", "2.75e+08", "3e+08"}
for _, item in ipairs({{cfg1, 1.0, 0.0}, {cfg2, 0.0, 1.0}}) do
    local cfg, m_dm, m_cm = item[1], item[2], item[3]
    local fp = cfg.Frequency:GetProperties()
    fp.RangeType = cf.Enums.FrequencyRangeTypeEnum.DiscreteList
    fp.DiscreteFrequencies = freqs
    cfg.Frequency:SetProperties(fp)
    local sa = cfg.Sources:AddVoltageSource(port_dm); sa.Magnitude = m_dm; sa.Impedance = 0.0
    local sb = cfg.Sources:AddVoltageSource(port_cm); sb.Magnitude = m_cm; sb.Impedance = 2.0
    local nf = cfg.NearFields:AddCartesian(1200, 1500, 50, 1200, 1500, 500, 1, 1, 2)
    nf.Label = "NF_1m"
end

app:SaveAs(model_name .. ".cfx")
assert(app.Launcher:RunPREFEKO().Succeeded, "PREFEKO failed for " .. model_name)
app.Launcher.Settings.FEKO.Parallel.Enabled = true
assert(app.Launcher:RunFEKO().Succeeded, "FEKO failed for " .. model_name)
print("DONE_" .. model_name)
