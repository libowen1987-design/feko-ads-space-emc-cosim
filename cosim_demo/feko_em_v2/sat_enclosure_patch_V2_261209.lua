local spec = {
    bay_length_mm = 300.0,
    bay_width_mm = 250.0,
    bay_height_mm = 120.0,
    slot_center_x_mm = 122.5,
    slot_length_mm = 95.0,
    slot_width_mm = 14.0,
    harness_height_mm = 25.0,
    wall_thickness_mm = 1.5,
    patch_center_x_mm = 235.0,
    patch_length_mm = 85.7,
    patch_width_mm = 100.0,
    patch_height_mm = 6.0,
    mesh_edge_length_mm = 30.0,
    patch_mesh_edge_mm = 12.0,
    wire_radius_mm = 0.25,
    frequency_start_hz = 1200000000.0,
    frequency_stop_hz = 1950000000.0,
    wall_conductivity_s_per_m = 20000.0,
    patch_feed_offset_mm = 14.5,
    model_name = "sat_enclosure_patch_V2_261209",
    frequency_points = 31,
    solve = true,
}

-- Realistic slotted CFRP satellite compute bay + internal heatsink/harness
-- common-mode ports + exterior zenith-mounted GNSS L1 resonant patch antenna.
-- All geometric lengths in millimetres (mm); frequencies in Hz.

local app = cf.Application.GetInstance()
local project = app:NewProject()
local contents = project.Contents
project.ModelAttributes.Unit = cf.Enums.ModelUnitEnum.Millimetres

local filename = spec.model_name .. ".cfx"
local function check_clean_dir()
    for _, ext in ipairs({".cfx", ".pre", ".cfm", ".fek", ".out", ".bof"}) do
        local f = io.open(spec.model_name .. ext, "rb")
        if f then
            f:close()
            error("Use a fresh directory or model_name; existing file: " .. spec.model_name .. ext)
        end
    end
end
check_clean_dir()

-- Optional finite-conductivity CFRP metallic medium for enclosure faces
local cfrp_medium = nil
if spec.wall_conductivity_s_per_m > 0 then
    local props = cf.Metal.GetDefaultProperties()
    props.Label = "CFRP_Wall"
    props.Conductivity = spec.wall_conductivity_s_per_m
    props.RelativePermeability = 1.0
    cfrp_medium = project.Definitions.Media.Metallic:AddMetal(props)
end

-- Helper to create arbitrary planar rectangle via 4 corner points (since AddRectangle is XY-only)
local function add_quad(label, p0, p1, p2, p3)
    local poly = contents.Geometry:AddPolygon({p0, p1, p2, p3})
    poly.Label = label
    return poly
end

local Lx = spec.bay_length_mm
local Wy = spec.bay_width_mm
local Hz = spec.bay_height_mm

-- 1. Closed slotted enclosure (Floor, 4 side walls, and 4 top-deck panels around slot)
local floor = contents.Geometry:AddRectangle(cf.Point(0, 0, 0), Lx, Wy)
floor.Label = "Bay_Floor"

add_quad("Wall_X0", cf.Point(0, 0, 0), cf.Point(0, Wy, 0), cf.Point(0, Wy, Hz), cf.Point(0, 0, Hz))
add_quad("Wall_XL", cf.Point(Lx, 0, 0), cf.Point(Lx, Wy, 0), cf.Point(Lx, Wy, Hz), cf.Point(Lx, 0, Hz))
add_quad("Wall_Y0", cf.Point(0, 0, 0), cf.Point(Lx, 0, 0), cf.Point(Lx, 0, Hz), cf.Point(0, 0, Hz))
add_quad("Wall_YW", cf.Point(0, Wy, 0), cf.Point(Lx, Wy, 0), cf.Point(Lx, Wy, Hz), cf.Point(0, Wy, Hz))

local sx1 = spec.slot_center_x_mm - spec.slot_length_mm / 2.0
local sx2 = spec.slot_center_x_mm + spec.slot_length_mm / 2.0
local sy1 = Wy / 2.0 - spec.slot_width_mm / 2.0
local sy2 = Wy / 2.0 + spec.slot_width_mm / 2.0

-- Top deck split into 4 flush regions leaving rectangular thermal/harness slot [sx1..sx2] x [sy1..sy2]
local top_left = contents.Geometry:AddRectangle(cf.Point(0, 0, Hz), sx1, Wy)
top_left.Label = "TopDeck_Left"
local top_right = contents.Geometry:AddRectangle(cf.Point(sx2, 0, Hz), Lx - sx2, Wy)
top_right.Label = "TopDeck_Right"
local top_front = contents.Geometry:AddRectangle(cf.Point(sx1, 0, Hz), sx2 - sx1, sy1)
top_front.Label = "TopDeck_Front"
local top_back = contents.Geometry:AddRectangle(cf.Point(sx1, sy2, Hz), sx2 - sx1, Wy - sy2)
top_back.Label = "TopDeck_Back"

-- 2. Internal AI compute PCB / heatsink + common-mode strap (Port 1) + power harness (Port 2)
local hs_x1 = 25.0
local hs_x2 = 125.0
local hs_y1 = Wy / 2.0 - 70.0
local hs_y2 = Wy / 2.0 + 70.0
local z_hs = spec.harness_height_mm

local heatsink = contents.Geometry:AddRectangle(cf.Point(hs_x1, hs_y1, z_hs), hs_x2 - hs_x1, hs_y2 - hs_y1)
heatsink.Label = "Compute_Heatsink"

local p1_x = 45.0
local p1_y = Wy / 2.0
local strap_p1 = contents.Geometry:AddLine(cf.Point(p1_x, p1_y, 0), cf.Point(p1_x, p1_y, z_hs))
strap_p1.Label = "Feed_ComputeCM"

local h_end_x = Lx - 25.0
local harness_h = contents.Geometry:AddLine(cf.Point(hs_x2, p1_y, z_hs), cf.Point(h_end_x, p1_y, z_hs))
harness_h.Label = "Harness_Run"
local strap_p2 = contents.Geometry:AddLine(cf.Point(h_end_x, p1_y, z_hs), cf.Point(h_end_x, p1_y, 0))
strap_p2.Label = "Feed_HarnessBond"

-- 3. Exterior zenith-mounted resonant GNSS L1 microstrip patch antenna (Port 3)
local px_c = spec.patch_center_x_mm
local py_c = Wy / 2.0
local pz = Hz + spec.patch_height_mm
local patch = contents.Geometry:AddRectangle(
    cf.Point(px_c - spec.patch_length_mm / 2.0, py_c - spec.patch_width_mm / 2.0, pz),
    spec.patch_length_mm, spec.patch_width_mm)
patch.Label = "GNSS_L1_Patch"

local p3_x = px_c + spec.patch_feed_offset_mm
local probe_p3 = contents.Geometry:AddLine(cf.Point(p3_x, py_c, Hz), cf.Point(p3_x, py_c, pz))
probe_p3.Label = "Feed_GNSS_Patch"

-- Union all parts so currents and boundary continuity are strictly enforced
local model = contents.Geometry:Union()
model.Label = "Spacecraft_Bay_Model"

-- Assign finite CFRP conductivity to enclosure faces (excluding internal heatsink & exterior copper patch)
-- and set fine local mesh on the exterior GNSS patch face.
for i = 1, #model.Faces do
    local face = model.Faces[i]
    local bb = face.BoundingBox
    local c = bb.Centre
    local fp = face:GetProperties()
    if math.abs(c.Z - pz) < 0.5 then
        -- Exterior copper GNSS patch face: keep PEC and apply fine local mesh
        fp.LocalMeshSizeEnabled = true
        fp.LocalMeshSize = spec.patch_mesh_edge_mm
        face:SetProperties(fp)
    elseif math.abs(c.Z - z_hs) < 0.5 and bb.Width < Lx - 10.0 then
        -- Internal aluminum heatsink plate: keep PEC
    elseif cfrp_medium ~= nil then
        fp.Medium = cfrp_medium
        fp.Thickness = spec.wall_thickness_mm
        face:SetProperties(fp)
    end
end

-- Dynamically locate the 3 feed wires by BoundingBox midpoint (immune to Union wire ordering)
local function find_wire_near(tx, ty, tz, tol)
    for i = 1, #model.Wires do
        local w = model.Wires[i]
        local c = w.BoundingBox.Centre
        if math.abs(c.X - tx) < tol and math.abs(c.Y - ty) < tol and math.abs(c.Z - tz) < tol then
            return w
        end
    end
    error(string.format("Union wire not found near (%.2f, %.2f, %.2f)", tx, ty, tz))
end

local w_p1 = find_wire_near(p1_x, p1_y, z_hs / 2.0, 1.0)
local w_p2 = find_wire_near(h_end_x, p1_y, z_hs / 2.0, 1.0)
local w_p3 = find_wire_near(p3_x, py_c, Hz + spec.patch_height_mm / 2.0, 1.0)

local function set_wire_local_mesh(w, seg_len, rad)
    local wp = w:GetProperties()
    wp.LocalMeshSizeEnabled = true
    wp.LocalMeshSize = seg_len
    wp.LocalWireRadiusEnabled = true
    wp.LocalWireRadius = rad
    w:SetProperties(wp)
end
set_wire_local_mesh(w_p1, math.min(5.0, z_hs / 3.0), spec.wire_radius_mm)
set_wire_local_mesh(w_p2, math.min(5.0, z_hs / 3.0), spec.wire_radius_mm)
set_wire_local_mesh(w_p3, math.max(1.5, spec.patch_height_mm / 3.0), math.min(spec.wire_radius_mm, 0.25))

local port1 = contents.Ports:AddWirePort(w_p1)
port1.Location = cf.Enums.WirePortLocationEnum.Middle
port1.Label = "Port1_ComputeCM"

local port2 = contents.Ports:AddWirePort(w_p2)
port2.Location = cf.Enums.WirePortLocationEnum.Middle
port2.Label = "Port2_HarnessBond"

local port3 = contents.Ports:AddWirePort(w_p3)
port3.Location = cf.Enums.WirePortLocationEnum.Middle
port3.Label = "Port3_GNSS_Patch"

-- Global mesh settings
local meshSettings = project.Mesher.Settings
meshSettings.MeshSizeOption = cf.Enums.MeshSizeOptionEnum.Custom
meshSettings.TriangleEdgeLength = spec.mesh_edge_length_mm
meshSettings.WireSegmentLength = math.min(12.0, spec.mesh_edge_length_mm)
meshSettings.WireRadius = spec.wire_radius_mm
project.Mesher:Mesh()

-- Parallel MoM + multiport S-parameter sweep
app.Launcher.Settings.FEKO.Parallel.Enabled = true
local frequency = contents.SolutionConfigurations.GlobalFrequency
local fp = frequency:GetProperties()
if spec.frequency_points == 1 then
    fp.RangeType = cf.Enums.FrequencyRangeTypeEnum.Single
    fp.Start = tostring(spec.frequency_start_hz)
else
    fp.RangeType = cf.Enums.FrequencyRangeTypeEnum.LinearSpacedDiscrete
    fp.Start = tostring(spec.frequency_start_hz)
    fp.End = tostring(spec.frequency_stop_hz)
    fp.NumberOfDiscreteValues = tostring(spec.frequency_points)
end
frequency:SetProperties(fp)

local spConfig = contents.SolutionConfigurations:AddMultiportSParameter({port1, port2, port3})
spConfig.Label = "SParameter1"

app:SaveAs(filename)
local launcher = app.Launcher
launcher:RunPREFEKO()
if spec.solve then
    local result = launcher:RunFEKO()
    assert(result.Succeeded, "FEKO solver failed. Check the generated .out file.")
end
