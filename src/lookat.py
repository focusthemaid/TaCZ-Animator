"""Screen-plane target and roll control for the Viewmodel camera."""

from .i18n import tr

from math import cos, sin, pi

import bpy
from mathutils import Matrix

from .bedrock import FormatError
from .rig import ensure_camera_control, rig_from_context, select_bone
from .viewmodel import VIEWMODEL, create_viewmodel_camera, viewmodel_camera

TARGET = "camera_eye"
LEGACY = "camera_lookat_rotation"
REFERENCE = "camera_lookat"
ROLL = "TaCZ · LookAt Roll"
TRACK = "TaCZ · LookAt Track"
ROLL_FACTOR = "tacz_eye_roll_factor"
ROLL_OUTPUT = "tacz_eye_roll_output"


def roll_output(rig, target, weight):
    """Scale the signed local twist before applying it to the camera."""
    if ROLL_FACTOR not in rig:
        rig[ROLL_FACTOR] = float(weight)
        rig.id_properties_ui(ROLL_FACTOR).update(min=0.0, max=1.0, default=0.4)
    output = next((obj for obj in rig.children if obj.get(ROLL_OUTPUT)), None)
    if output is None:
        output = bpy.data.objects.new("TaCZ · camera_eye roll", None)
        rig.users_collection[0].objects.link(output)
        output[ROLL_OUTPUT] = True
        output.parent = rig
        output.hide_select = output.hide_render = True
        output.empty_display_size = 0.001
        output.hide_set(True)
    output.rotation_mode = "XYZ"
    output.driver_remove("rotation_euler", 2)
    driver = output.driver_add("rotation_euler", 2).driver
    driver.type = "SCRIPTED"
    paths = {"factor": f'["{ROLL_FACTOR}"]'}
    if target.rotation_mode == "QUATERNION":
        path = target.path_from_id("rotation_quaternion")
        paths.update(qw=path + "[0]", qz=path + "[3]")
        expression = "2 * atan2(qz, qw) * factor"
    elif target.rotation_mode == "AXIS_ANGLE":
        path = target.path_from_id("rotation_axis_angle")
        paths.update(angle=path + "[0]", axis=path + "[3]")
        expression = "angle * axis * factor"
    else:
        paths["angle"] = target.path_from_id("rotation_euler") + "[2]"
        expression = "angle * factor"
    for name, path in paths.items():
        variable = driver.variables.new()
        variable.name = name
        variable.type = "SINGLE_PROP"
        variable.targets[0].id = rig
        variable.targets[0].data_path = path
    driver.expression = expression
    return output


def shape(context, reference):
    tag = "tacz_lookat_ring" if reference else "tacz_lookat_cursor"
    existing = next((obj for obj in bpy.data.objects if obj.get(tag)), None)
    if existing:
        return existing
    points, edges = [], []
    for quadrant in range(4):
        angle = quadrant * pi / 2
        if reference:
            outline = [(0.8 * cos(i * pi / 24), 0.8 * sin(i * pi / 24)) for i in range(2, 11)]
        else:
            outline = [(0.17, -0.02), (0.83, -0.075), (1, 0), (0.83, 0.075), (0.17, 0.02)]
        start = len(points)
        points.extend((x * cos(angle) - y * sin(angle), x * sin(angle) + y * cos(angle), 0)
                      for x, y in outline)
        edges.extend((i, i + 1) for i in range(start, len(points) - 1))
        if not reference:
            edges.append((len(points) - 1, start))
    if not reference:
        start = len(points)
        points.extend([(0, 1.15, 0), (0.07, 1.25, 0), (0, 1.48, 0), (-0.07, 1.25, 0)])
        edges.extend((start + i, start + (i + 1) % 4) for i in range(4))
    mesh = bpy.data.meshes.new(tag)
    mesh.from_pydata(points, edges, [])
    mesh.update()
    obj = bpy.data.objects.new(tag, mesh)
    obj[tag] = True
    obj.hide_render = True
    obj.hide_viewport = True
    context.scene.collection.objects.link(obj)
    return obj


def setup(context, rig):
    old = rig.data.bones.get(LEGACY)
    if old and old.get("tacz_lookat_helper") and TARGET not in rig.data.bones:
        from .pack_export import rig_actions
        from bpy_extras.anim_utils import action_get_channelbag_for_slot
        paths = []
        prefix = rig.pose.bones[LEGACY].path_from_id()
        for _, action, slot in rig_actions(rig):
            bag = action_get_channelbag_for_slot(action, slot)
            for curve in bag.fcurves:
                if curve.data_path.startswith(prefix + "."):
                    paths.append((curve, curve.data_path[len(prefix):]))
        old.name = TARGET
        for curve, suffix in paths:
            curve.data_path = rig.pose.bones[TARGET].path_from_id() + suffix
    for name in (TARGET, REFERENCE):
        bone = rig.data.bones.get(name)
        if bone and not bone.get("tacz_lookat_helper"):
            raise FormatError(tr("A model bone already uses {0}.").format(name))
    if context.mode == "POSE":
        bpy.ops.object.mode_set(mode="OBJECT")
    for obj in context.selected_objects:
        obj.select_set(False)
    rig.select_set(True)
    context.view_layer.objects.active = rig
    rests = ensure_camera_control(context, rig)
    camera = viewmodel_camera(rig)
    if camera is None or camera.constraints.get(VIEWMODEL) is None:
        camera = create_viewmodel_camera(context, rig, rests, reset=True)
    plane = camera.matrix_basis.normalized() @ Matrix.Translation((0, 0, -1.875))
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        for name in (TARGET, REFERENCE):
            bone = rig.data.edit_bones.get(name)
            if bone is None:
                bone = rig.data.edit_bones.new(name)
                bone.length = 0.16
                bone.use_deform = False
                bone["tacz_lookat_helper"] = True
            bone.matrix = plane
    finally:
        bpy.ops.object.mode_set(mode="POSE")
    group = rig.data.collections.get("LookAt") or rig.data.collections.new("LookAt")
    group.is_visible = True
    for name in (TARGET, REFERENCE):
        pose = rig.pose.bones[name]
        group.assign(pose.bone)
        pose.custom_shape = shape(context, name == REFERENCE)
        pose.use_custom_shape_bone_size = False
        pose.custom_shape_scale_xyz = (0.15625,) * 3
        pose.custom_shape_wire_width = 1.5
        pose.bone.color.palette = "THEME04" if name == TARGET else "THEME09"
    target = rig.pose.bones[TARGET]
    target.lock_location = (False, False, True)
    target.lock_rotation = (True, True, False)
    target.lock_scale = (True, True, True)
    reference = rig.pose.bones[REFERENCE]
    reference.bone.hide_select = True
    if not reference.constraints.get(TRACK):
        follow = reference.constraints.new("COPY_LOCATION")
        follow.name = TRACK
        follow.target = rig
        follow.subtarget = TARGET
    reference.constraints[TRACK].subtarget = TARGET
    constraints = camera.constraints
    for name, kind, weight in ((ROLL, "COPY_ROTATION", 0.4), (TRACK, "DAMPED_TRACK", 0.5)):
        constraint = constraints.get(name)
        if constraint is None:
            constraint = constraints.new(kind)
            constraint.name = name
            constraint.influence = weight
        constraint.target = rig
        constraint.subtarget = TARGET
        if name == ROLL:
            constraint.target = roll_output(rig, target, constraint.influence)
            constraint.subtarget = ""
            constraint.influence = 1.0
            constraint.target_space = constraint.owner_space = "LOCAL"
            constraint.use_x = constraint.use_y = constraint.use_z = True
            constraint.mix_mode = "AFTER"
        else:
            constraint.track_axis = "TRACK_NEGATIVE_Z"
    # Roll must be last, around the final optical axis, even for an off-centre target.
    constraints.move(constraints.find(TRACK), len(constraints) - 1)
    constraints.move(constraints.find(VIEWMODEL), len(constraints) - 1)
    constraints.move(constraints.find(ROLL), len(constraints) - 1)
    select_bone(rig, TARGET)
    context.view_layer.update()


class TACZ_OT_lookat(bpy.types.Operator):
    bl_idname = "tacz.lookat"
    bl_label = "Add camera_eye"
    bl_description = "Create or restore camera aim and roll controls"
    bl_options = {"UNDO"}

    def execute(self, context):
        rig = rig_from_context(context)
        if not rig or context.mode not in {"OBJECT", "POSE"} or rig.get("tacz_pivot_setup"):
            return {"CANCELLED"}
        try:
            setup(context, rig)
        except (RuntimeError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


def draw_lookat(box, rig):
    camera = viewmodel_camera(rig)
    if LEGACY in rig.data.bones and rig.data.bones[LEGACY].get("tacz_lookat_helper"):
        box.operator("tacz.lookat", text=tr("Upgrade to camera_eye"), icon="FILE_REFRESH")
        return
    if not camera or TARGET not in rig.pose.bones or not all(camera.constraints.get(k) for k in (TRACK, ROLL)):
        box.operator("tacz.lookat", icon="CON_TRACKTO")
        return
    if ROLL_FACTOR not in rig or not camera.constraints[ROLL].target:
        box.operator("tacz.lookat", text=tr("Fix camera_eye roll"), icon="FILE_REFRESH")
        return
    row = box.row(align=True)
    row.operator("tacz.select_control", text=tr("Select camera_eye"), icon="CON_TRACKTO").control = TARGET
    row.operator("tacz.lookat", text="", icon="FILE_REFRESH")
    row = box.row(align=True)
    row.prop(camera.constraints[TRACK], "influence", text=tr("Look"), slider=True)
    row.prop(rig, f'["{ROLL_FACTOR}"]', text=tr("Roll"), slider=True)
