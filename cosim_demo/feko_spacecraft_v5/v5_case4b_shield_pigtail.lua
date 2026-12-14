local model_name = "v5_case4b_shield_pigtail"
for _, ext in ipairs({".cfx", ".pre", ".cfm", ".fek", ".out", ".bof", ".mat", ".str"}) do
    local f = io.open(model_name .. ext, "rb")
    if f then f:close(); os.remove(model_name .. ext) end
end

local app = cf.Application.GetInstance()
local project = app:NewProject()
local contents = project.Contents
project.ModelAttributes.Unit = cf.Enums.ModelUnitEnum.Millimetres

local deck = contents.Geometry:AddRectangle(cf.Point(-150, 0, 0), 2900.0, 1000)
deck.Label = "Satellite_Mounting_Deck"

local function add_quad(label, p0, p1, p2, p3)
    local poly = contents.Geometry:AddPolygon({p0, p1, p2, p3})
    poly.Label = label
    return poly
end

-- Left-bay 300 x 250 x 120 mm slotted EUT DC-DC enclosure at x in [0, 300], y in [375, 625]
local z0 = 0.0
local z1 = z0 + 120.0
local ew_back  = add_quad("EUT_Wall_Back",  cf.Point(0, 375, z0),   cf.Point(0, 625, z0),   cf.Point(0, 625, z1),   cf.Point(0, 375, z1))
local ew_front = add_quad("EUT_Wall_Front", cf.Point(300, 375, z0), cf.Point(300, 625, z0), cf.Point(300, 625, z1), cf.Point(300, 375, z1))
local ew_left  = add_quad("EUT_Wall_Left",  cf.Point(0, 375, z0),   cf.Point(300, 375, z0), cf.Point(300, 375, z1), cf.Point(0, 375, z1))
local ew_right = add_quad("EUT_Wall_Right", cf.Point(0, 625, z0),   cf.Point(300, 625, z0), cf.Point(300, 625, z1), cf.Point(0, 625, z1))
local et_left  = contents.Geometry:AddRectangle(cf.Point(0, 375, z1), 75, 250);  et_left.Label = "EUT_Top_Left"
local et_right = contents.Geometry:AddRectangle(cf.Point(170, 375, z1), 130, 250); et_right.Label = "EUT_Top_Right"
local et_front = contents.Geometry:AddRectangle(cf.Point(75, 375, z1), 95, 118); et_front.Label = "EUT_Top_Front"
local et_back  = contents.Geometry:AddRectangle(cf.Point(75, 507, z1), 95, 118); et_back.Label = "EUT_Top_Back"


-- Right-bay 300 x 250 x 120 mm slotted AI compute payload bay at x in [2340, 2640], y in [375, 625]
local pw_back  = add_quad("Payload_Wall_Back",  cf.Point(2340, 375, 0), cf.Point(2340, 625, 0), cf.Point(2340, 625, 120), cf.Point(2340, 375, 120))
local pw_front = add_quad("Payload_Wall_Front", cf.Point(2640, 375, 0), cf.Point(2640, 625, 0), cf.Point(2640, 625, 120), cf.Point(2640, 375, 120))
local pw_left  = add_quad("Payload_Wall_Left",  cf.Point(2340, 375, 0), cf.Point(2640, 375, 0), cf.Point(2640, 375, 120), cf.Point(2340, 375, 120))
local pw_right = add_quad("Payload_Wall_Right", cf.Point(2340, 625, 0), cf.Point(2640, 625, 0), cf.Point(2640, 625, 120), cf.Point(2340, 625, 120))
local pt_left  = contents.Geometry:AddRectangle(cf.Point(2340, 375, 120), 75, 250);  pt_left.Label = "Payload_Top_Left"
local pt_right = contents.Geometry:AddRectangle(cf.Point(2510, 375, 120), 130, 250); pt_right.Label = "Payload_Top_Right"
local pt_front = contents.Geometry:AddRectangle(cf.Point(2415, 375, 120), 95, 118); pt_front.Label = "Payload_Top_Front"
local pt_back  = contents.Geometry:AddRectangle(cf.Point(2415, 507, 120), 95, 118); pt_back.Label = "Payload_Top_Back"


-- Vertical on-board VHF/UHF TT&C quarter-wave monopole whip antenna on spacecraft deck
local vhf_wire = contents.Geometry:AddLine(cf.Point(1320.0, 880.0, 0.0), cf.Point(1320.0, 880.0, 325.0))
vhf_wire.Label = "VHF_TTC_Antenna_Wire"

local spacecraft_body = contents.Geometry:Union({deck, ew_back, ew_front, ew_left, ew_right, et_left, et_right, et_front, et_back, pw_back, pw_front, pw_left, pw_right, pt_left, pt_right, pt_front, pt_back, vhf_wire})
spacecraft_body.Label = "Spacecraft_Deck_And_Bays"

local w_ttc = nil
for i = 1, #spacecraft_body.Wires do
    local w = spacecraft_body.Wires[i]
    local c = w.BoundingBox.Centre
    if math.abs(c.X - 1320.0) < 1.0 and math.abs(c.Y - 880.0) < 1.0 and math.abs(c.Z - 162.50) < 1.0 then
        w_ttc = w
        break
    end
end
assert(w_ttc ~= nil, "Failed to locate VHF/UHF TT&C antenna wire after Union")
local w_props = w_ttc:GetProperties()
w_props.LocalMeshSizeEnabled = true
w_props.LocalMeshSize = 25.0
w_props.LocalWireRadiusEnabled = true
w_props.LocalWireRadius = 2.0
w_ttc:SetProperties(w_props)

local port_ttc = contents.Ports:AddWirePort(w_ttc)
port_ttc.Location = cf.Enums.WirePortLocationEnum.Start
port_ttc.Label = "Port_VHF_TTC"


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


local shield_obj = cable_defs.Shields:AddSingleLayerBraidedKleyShield(16, 60.0, 3, 0.14, copper)
shield_obj.Label = "Pigtail_Degraded_Kley_Shield"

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


-- Configure precision and GlobalFrequency BEFORE creating CableHarness or meshing
contents.SolutionSettings.SolverSettings.GeneralSettings.DataStoragePrecision = cf.Enums.PrecisionSettingsEnum.Double

local configs = contents.SolutionConfigurations
local cfg1 = configs[1]; cfg1.Label = "Cfg_DM_Exc"
local cfg2 = configs:AddStandardConfiguration(); cfg2.Label = "Cfg_CM_Exc"
configs:SetSourcesPerConfiguration()

local frequency = contents.SolutionConfigurations.GlobalFrequency
local fp = frequency:GetProperties()
fp.RangeType = cf.Enums.FrequencyRangeTypeEnum.DiscreteList
fp.Start = "10000"
fp.End = "3e+08"
fp.DiscreteFrequencies = {"10000", "20000", "40000", "80000", "150000", "250000", "396000", "600000", "792000", "1.18e+06", "1.58e+06", "1.99e+06", "2.34e+06", "3.5e+06", "5e+06", "8e+06", "1e+07", "1.3e+07", "1.513e+07", "1.71e+07", "1.78e+07", "2e+07", "2.3e+07", "2.55e+07", "2.7e+07", "2.854e+07", "3e+07", "3.5e+07", "4.2e+07", "5e+07", "5.6e+07", "6e+07", "6.351e+07", "6.52e+07", "6.7e+07", "7e+07", "7.35e+07", "7.5e+07", "7.7e+07", "8.1e+07", "8.6e+07", "9.2e+07", "9.657e+07", "1.02e+08", "1.1e+08", "1.2e+08", "1.4e+08", "1.5697e+08", "1.8e+08", "2e+08", "2.23e+08", "2.5e+08", "2.75e+08", "3e+08"}
frequency:SetProperties(fp)

-- 2.0 m harness suspended at h = 50 mm between left DC-DC bay and right load/payload bay
local path = cable_defs.Paths:Add({cf.Point(320, 500, 50), cf.Point(2320, 500, 50)})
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

local R0 = cf.Enums.SymbolRotationEnum.RotatedBy0
local R90 = cf.Enums.SymbolRotationEnum.RotatedBy90
local function place(obj, x, y, rot)
    obj:SetSchematicLocation({x, y})
    if rot then obj:SetSchematicRotation(rot) end
end

place(conn_eut, 0, 0, R0)
place(conn_far, 22, 0, R0)

local g_eut = comp:AddGround(); g_eut.Label = "GND_EUT"; place(g_eut, -48, -28, R0)
local g_far = comp:AddGround(); g_far.Label = "GND_FAR"; place(g_far, 52, -28, R0)


local r_sh_eut = comp:AddResistor(); r_sh_eut.Label = "R_SH_EUT"; r_sh_eut.Resistance = 0.050
place(r_sh_eut, -8, -22, R0)
wire(pterm(conn_eut, "SHIELD"), r_sh_eut.Terminals[1])
local l_sh_eut = comp:AddInductor(r_sh_eut.Terminals[2], g_eut.Terminals[1], 50.0e-9); l_sh_eut.Label = "L_SH_EUT"
place(l_sh_eut, -18, -22, R0)

local r_sh_far = comp:AddResistor(); r_sh_far.Label = "R_SH_FAR"; r_sh_far.Resistance = 0.050
place(r_sh_far, 34, -22, R0)
wire(pterm(conn_far, "SHIELD"), r_sh_far.Terminals[1])
local l_sh_far = comp:AddInductor(r_sh_far.Terminals[2], g_far.Terminals[1], 50.0e-9); l_sh_far.Label = "L_SH_FAR"
place(l_sh_far, 44, -22, R0)


local function add_lisn(pin_name, tag, y_base)
    local line_node = pterm(conn_far, pin_name)
    local l_choke = comp:AddInductor(); l_choke.Label = "L_LISN_" .. tag; l_choke.Inductance = 50e-6
    place(l_choke, 32, y_base + 8, R0)
    wire(line_node, l_choke.Terminals[1])
    local c_bus = comp:AddCapacitor(l_choke.Terminals[2], pterm(conn_far, "SHIELD"), 8e-6); c_bus.Label = "C_BUS_" .. tag
    place(c_bus, 42, y_base + 8, R90)
    local c_coup = comp:AddCapacitor(); c_coup.Label = "C_COUP_" .. tag; c_coup.Capacitance = 0.25e-6
    place(c_coup, 32, y_base, R0)
    wire(line_node, c_coup.Terminals[1])
    local r_meas = comp:AddResistor(c_coup.Terminals[2], pterm(conn_far, "SHIELD"), 50.0); r_meas.Label = "R_MEAS_" .. tag
    place(r_meas, 42, y_base, R90)
    local v_lisn = comp:AddVoltageProbe(c_coup.Terminals[2], pterm(conn_far, "SHIELD")); v_lisn.Label = "V_LISN_" .. tag
    place(v_lisn, 52, y_base, R90)
end
add_lisn("POS_28V", "POS", 10)
add_lisn("RET_28V", "RET", -6)


local r_tm_e = comp:AddResistor(pterm(conn_eut, "TM_SIG"), pterm(conn_eut, "SHIELD"), 50.0); r_tm_e.Label = "R_TM_EUT"; place(r_tm_e, -8, -12, R90)
local r_tm_f = comp:AddResistor(pterm(conn_far, "TM_SIG"), pterm(conn_far, "SHIELD"), 50.0); r_tm_f.Label = "R_TM_FAR"; place(r_tm_f, 34, -14, R90)
local v_tm_x = comp:AddVoltageProbe(pterm(conn_far, "TM_SIG"), pterm(conn_far, "SHIELD")); v_tm_x.Label = "V_TM_XTALK"; place(v_tm_x, 44, -14, R90)

local cp_pos = comp:AddCurrentProbe(); cp_pos.Label = "I_POS_EUT"; place(cp_pos, -8, 10, R0)
wire(cp_pos.Terminals[2], pterm(conn_eut, "POS_28V"))
local cp_ret = comp:AddCurrentProbe(); cp_ret.Label = "I_RET_EUT"; place(cp_ret, -8, 0, R0)
wire(cp_ret.Terminals[2], pterm(conn_eut, "RET_28V"))


local pos_int = cp_pos.Terminals[1]
local ret_int = cp_ret.Terminals[1]


local r_cin = comp:AddResistor(); r_cin.Label = "R_Cin_ESR"; r_cin.Resistance = 0.01; place(r_cin, -48, 12, R90)
wire(pos_int, r_cin.Terminals[1])
local l_cin = comp:AddInductor(); l_cin.Label = "L_Cin_ESL"; l_cin.Inductance = 6e-9; place(l_cin, -48, 4, R90)
wire(r_cin.Terminals[2], l_cin.Terminals[1])
local c_in = comp:AddCapacitor(l_cin.Terminals[2], ret_int, 10e-6); c_in.Label = "C_In_Bulk"; place(c_in, -48, -4, R90)

local r_dm = comp:AddResistor(); r_dm.Label = "R_DM_Src"; r_dm.Resistance = 2.0; place(r_dm, -56, 10, R0)
wire(r_dm.Terminals[2], pos_int)
local port_dm = contents.Ports:AddCablePort(harness, r_dm.Terminals[1], ret_int)
port_dm.Label = "Port_DM"; place(port_dm, -64, 4, R90)

local c_bal1 = comp:AddCapacitor(); c_bal1.Label = "C_Bal_Pos"; c_bal1.Capacitance = 100e-12; place(c_bal1, -56, -4, R0)
wire(pos_int, c_bal1.Terminals[1])
local node_cm = c_bal1.Terminals[2]
local c_bal2 = comp:AddCapacitor(ret_int, node_cm, 100e-12); c_bal2.Label = "C_Bal_Ret"; place(c_bal2, -56, -12, R0)
local c_stray = comp:AddCapacitor(); c_stray.Label = "C_Stray_Deck"; c_stray.Capacitance = 150e-12; place(c_stray, -64, -22, R90)
wire(c_stray.Terminals[2], pterm(conn_eut, "SHIELD"))
local port_cm = contents.Ports:AddCablePort(harness, node_cm, c_stray.Terminals[1])
port_cm.Label = "Port_CM"; place(port_cm, -64, -12, R90)

local cy1 = comp:AddCapacitor(); cy1.Label = "Cy_Int_Pos"; cy1.Capacitance = 1.5e-9; place(cy1, -30, 16, R90)
wire(pos_int, cy1.Terminals[1])
local ry1 = comp:AddResistor(); ry1.Label = "Ry_Int_Pos"; ry1.Resistance = 0.1; place(ry1, -30, 10, R90)
wire(cy1.Terminals[2], ry1.Terminals[1])
local node_case = ry1.Terminals[2]
local cy2 = comp:AddCapacitor(); cy2.Label = "Cy_Int_Ret"; cy2.Capacitance = 1.5e-9; place(cy2, -30, -8, R90)
wire(ret_int, cy2.Terminals[1])
local ry2 = comp:AddResistor(cy2.Terminals[2], node_case, 0.1); ry2.Label = "Ry_Int_Ret"; place(ry2, -30, -14, R90)


local rc = comp:AddResistor(); rc.Label = "R_Case_Gnd"; rc.Resistance = 0.005; place(rc, -38, -2, R90); wire(node_case, rc.Terminals[1])
local lc = comp:AddInductor(rc.Terminals[2], pterm(conn_eut, "SHIELD"), 1e-9); lc.Label = "L_Case_Gnd"; place(lc, -38, -10, R90)
local r_rf = comp:AddResistor(ret_int, pterm(conn_eut, "SHIELD"), 1e7); r_rf.Label = "R_Ret_Float"; place(r_rf, -38, -18, R90)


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
assert((max_x - min_x) <= 200 and (max_y - min_y) <= 150, "Schematic layout span exceeded")

for _, item in ipairs({{cfg1, 1.0, 0.0}, {cfg2, 0.0, 1.0}}) do
    local cfg, m_dm, m_cm = item[1], item[2], item[3]
    local sa = cfg.Sources:AddVoltageSource(port_dm); sa.Magnitude = m_dm; sa.Impedance = 0.0
    local sb = cfg.Sources:AddVoltageSource(port_cm); sb.Magnitude = m_cm; sb.Impedance = 2.0
    local sc = cfg.Sources:AddVoltageSource(port_ttc); sc.Magnitude = 0.0; sc.Impedance = 50.0
    local nf = cfg.NearFields:AddCartesian(1320, 1500, 50, 1320, 1500, 500, 1, 1, 2)
    nf.Label = "NF_1m"
end

project.Mesher.Settings.MeshSizeOption = cf.Enums.MeshSizeOptionEnum.Custom
project.Mesher.Settings.TriangleEdgeLength = 110.0
project.Mesher.Settings.WireSegmentLength = 25.0
project.Mesher.Settings.WireRadius = 2.0
project.Mesher:Mesh()

app:SaveAs(model_name .. ".cfx")

assert(app.Launcher:RunPREFEKO().Succeeded, "PREFEKO failed for " .. model_name)
app.Launcher.Settings.FEKO.Parallel.Enabled = true
assert(app.Launcher:RunFEKO().Succeeded, "FEKO failed for " .. model_name)
print("DONE_" .. model_name)

