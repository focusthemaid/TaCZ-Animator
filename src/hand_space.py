"""Change parenting for the hands in Blender and leave TaCZ geometry intact."""

from .i18n import tr

import bpy

from .bedrock import HANDS, FormatError
from .rig import DETACHED_HANDS, checked_trs, detached_hands, validated_rig


def _set_parents(rig, parents, rest):
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        for name, parent in parents.items():
            bone = rig.data.edit_bones[name]
            bone.use_connect = False
            bone.parent = rig.data.edit_bones[parent] if parent else None
            bone.matrix = rest[name]
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def release_hands(context, rig, names):
    validated_rig(rig)
    targets = [name for name in HANDS if name in names and name in rig.data.bones]
    if not targets:
        raise FormatError(tr("Selected arm bones missing from model."))
    parents = {name: rig.data.bones[name].parent.name for name in targets if rig.data.bones[name].parent}
    if not parents:
        return 0

    context.view_layer.update()
    rest = {name: rig.data.bones[name].matrix_local.copy() for name in parents}
    original_pose = {}
    if rig.data.pose_position == "POSE":
        evaluated = rig.evaluated_get(context.evaluated_depsgraph_get())
        for name in parents:
            pose = evaluated.pose.bones[name]
            parent = pose.parent
            if pose.constraints:
                # A world-space Child Of still applies after unparenting and must
                # receive the same input pose, rather than its own evaluated output.
                world_before = parent.matrix @ parent.bone.matrix_local.inverted() @ rest[name] @ pose.matrix_basis
            else:
                world_before = pose.matrix
            basis = rest[name].inverted() @ world_before
            checked_trs(name, basis)
            original_pose[name] = basis

    if context.mode == "POSE":
        bpy.ops.object.mode_set(mode="OBJECT")
    for obj in context.selected_objects:
        obj.select_set(False)
    rig.select_set(True)
    context.view_layer.objects.active = rig
    try:
        _set_parents(rig, dict.fromkeys(parents), rest)
    except Exception:
        _set_parents(rig, parents, rest)
        raise
    finally:
        bpy.ops.object.mode_set(mode="POSE")
    released = detached_hands(rig) | parents.keys()
    rig[DETACHED_HANDS] = ",".join(name for name in HANDS if name in released)
    for name, basis in original_pose.items():
        rig.pose.bones[name].matrix_basis = basis
    return len(parents)
