"""Edit rest pivots using visible handles without deforming the model."""

from .i18n import tr

import bpy

from .bedrock import HANDS, FormatError
from .pose_display import part_controls, refresh_display
from .rig import move_editor_pivots, restore_pose_locations, select_bone, validated_rig

PIVOT = "tacz_pivot_handle"
SETUP = "tacz_pivot_setup"
PIVOT_SHAPES = "tacz_pivot_previous_shapes"


def handles(rig):
    return [obj for obj in rig.children if obj.type == "EMPTY" and obj.get(PIVOT)]


def begin_setup(context, rig, selected_only):
    if rig.get(SETUP):
        raise FormatError(tr("Pivot setup already open."))
    _, specs = validated_rig(rig)
    selected = (context.selected_pose_bones or ()) if context.mode == "POSE" else ()
    names = {bone.name for bone in selected} if selected_only and selected else {
        spec["name"] for spec in specs
    }
    active = rig.data.bones.active
    names.intersection_update(spec["name"] for spec in specs)
    if not names:
        raise FormatError(tr("Select a model bone to adjust pivots."))
    active_name = active.name if active and active.name in names else next(
        spec["name"] for spec in specs if spec["name"] in names
    )
    if context.mode == "POSE":
        bpy.ops.object.mode_set(mode="OBJECT")
    rig[SETUP] = rig.data.pose_position
    rig[PIVOT_SHAPES] = rig.data.show_bone_custom_shapes
    rig.data.pose_position = "REST"
    rig.data.show_bone_custom_shapes = False
    for obj in context.selected_objects:
        obj.select_set(False)
    collection = next(collection for collection in rig.users_collection)
    for spec in specs:
        name = spec["name"]
        if name not in names:
            continue
        bone = rig.data.bones[name]
        obj = bpy.data.objects.new(f"Pivot · {name}", None)
        collection.objects.link(obj)
        obj.parent = rig
        obj.location = bone.head_local
        obj.empty_display_type = "SPHERE"
        obj.empty_display_size = 0.045
        obj.show_in_front = True
        obj.show_name = name in HANDS or len(names) <= 12
        obj.lock_rotation = (True, True, True)
        obj.lock_scale = (True, True, True)
        obj[PIVOT] = name
        if name == active_name:
            obj.select_set(True)
            context.view_layer.objects.active = obj


def center_selected_pivots(context, rig):
    if not rig.get(SETUP):
        raise FormatError(tr("Start pivot setup first."))
    context.view_layer.update()
    centers = part_controls(rig)
    selected = [obj for obj in context.selected_objects if obj.parent == rig and obj.get(PIVOT)]
    moved = 0
    for obj in selected:
        name = obj[PIVOT]
        if name not in centers:
            continue
        obj.location = centers[name][0]
        moved += 1
    if not moved:
        raise FormatError(tr("Select a marker on a part with a mesh."))
    return moved


def finish_setup(context, rig, apply):
    if not rig.get(SETUP):
        raise FormatError(tr("Start pivot setup first."))
    refs = handles(rig)
    active = context.object
    name = active.get(PIVOT, "root") if active else "root"
    moves = {obj[PIVOT]: obj.location.copy() for obj in refs}
    corrections = {}

    if apply:
        selected = tuple(context.selected_objects)
        for obj in selected:
            obj.select_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        try:
            corrections = move_editor_pivots(context, rig, moves, preserve_pose=rig[SETUP] == "POSE")
        except Exception:
            rig.select_set(False)
            for obj in selected:
                obj.select_set(True)
            context.view_layer.objects.active = active
            raise

    for obj in refs:
        bpy.data.objects.remove(obj, do_unlink=True)
    for obj in context.selected_objects:
        obj.select_set(False)
    rig.select_set(True)
    context.view_layer.objects.active = rig
    rig.data.pose_position = rig[SETUP]
    del rig[SETUP]
    if PIVOT_SHAPES in rig:
        rig.data.show_bone_custom_shapes = rig[PIVOT_SHAPES]
        del rig[PIVOT_SHAPES]
    bpy.ops.object.mode_set(mode="POSE")
    if apply:
        refresh_display(context, rig)
    select_bone(rig, name)
    restore_pose_locations(rig, corrections)
