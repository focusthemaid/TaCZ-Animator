"""Import and rig polygonal OBJ parts, and export their original mesh."""

from .i18n import tr

import re
from pathlib import Path

import bpy
from mathutils import Matrix

from .bedrock import CAMERA, HANDS, IDLE_VIEW, FormatError
from .rig import build_rig, place_editor_controls, rest_matrices, select_bone, to_bedrock
from .viewmodel import create_viewmodel_camera

OBJ_SOURCE = "tacz_obj_source"
MODEL_BONE = "tacz_model_bone"
AXES = tuple(
    (identifier, label, "") for identifier, label in (
        ("X", "+X"), ("Y", "+Y"), ("Z", "+Z"), ("NEGATIVE_X", "−X"),
        ("NEGATIVE_Y", "−Y"), ("NEGATIVE_Z", "−Z"),
    )
)


def bounds(vertices):
    return (
        [min(vertex[i] for vertex in vertices) for i in range(3)],
        [max(vertex[i] for vertex in vertices) for i in range(3)],
    )


def unique_bone(name, used):
    stem = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")[:49] or "part"
    candidate = stem
    suffix = 2
    while candidate in used:
        candidate = f"{stem}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def restore_mode(context, active, selected, mode):
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for item in context.selected_objects:
        item.select_set(False)
    for item in selected:
        item.select_set(True)
    context.view_layer.objects.active = active
    if mode == "POSE":
        bpy.ops.object.mode_set(mode="POSE")


def import_obj(context, path, forward, up, scale, loose, slim):
    if context.mode not in {"OBJECT", "POSE"}:
        raise FormatError(tr("Exit Edit Mode to import OBJ."))
    if forward.removeprefix("NEGATIVE_") == up.removeprefix("NEGATIVE_"):
        raise FormatError(tr("Forward and Up must use different axes."))
    path = Path(path)
    if path.suffix.lower() != ".obj" or not path.is_file():
        raise FormatError(tr("Select an existing .obj file."))

    pools = ("objects", "meshes", "curves", "collections", "armatures", "materials", "images", "cameras")
    previous = {key: set(getattr(bpy.data, key)) for key in pools}
    old_mode, active, selected = context.mode, context.view_layer.objects.active, tuple(context.selected_objects)
    context.window.cursor_set("WAIT")
    try:
        if context.mode == "POSE":
            bpy.ops.object.mode_set(mode="OBJECT")
        response = bpy.ops.wm.obj_import(
            filepath=str(path), forward_axis=forward, up_axis=up,
            global_scale=scale, use_split_objects=True, use_split_groups=True,
            validate_meshes=True,
        )
        if "FINISHED" not in response:
            raise FormatError(tr("Blender could not read OBJ."))
        imported = set(bpy.data.objects) - previous["objects"]
        objects = [obj for obj in imported if obj.type == "MESH" and obj.data.polygons]
        if not objects:
            raise FormatError(tr("OBJ contains no polygon parts."))
        if loose:
            for obj in context.selected_objects:
                obj.select_set(False)
            for obj in objects:
                obj.select_set(True)
            context.view_layer.objects.active = objects[0]
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.mesh.separate(type="LOOSE")
            bpy.ops.object.mode_set(mode="OBJECT")
            imported = set(bpy.data.objects) - previous["objects"]
            objects = [obj for obj in imported if obj.type == "MESH" and obj.data.polygons]
        if len(objects) > 250:
            raise FormatError(tr("Over 250 parts. Disable loose parts or combine OBJ groups."))

        objects.sort(key=lambda obj: obj.name.casefold())
        context.view_layer.update()
        used = {"root", CAMERA, IDLE_VIEW, *HANDS}
        specs, parts, matrices = [], {}, {}
        extrema = []
        for obj in objects:
            name = unique_bone(obj.name, used)
            world = obj.matrix_world.copy()
            lo, hi = bounds([to_bedrock(world @ vert.co) for vert in obj.data.vertices])
            center = [(a + b) / 2 for a, b in zip(lo, hi)]
            size = [b - a for a, b in zip(lo, hi)]
            specs.append({"name": name, "parent": "root", "pivot": center, "cubes": [
                {"origin": lo, "size": size, "uv": [0, 0]},
            ]})
            extrema.extend((lo, hi))
            parts[name], matrices[name] = obj, world

        lo, hi = bounds(extrema)
        center_x = (lo[0] + hi[0]) / 2
        span = [b - a for a, b in zip(lo, hi)]
        if max(span) < 0.0001:
            raise FormatError(tr("OBJ too small. Increase import scale."))
        root = {"name": "root", "pivot": [center_x, lo[1] + span[1] / 3, lo[2] + span[2] * 0.75]}
        identifier = unique_bone(path.stem, set())
        extent = max(1.0, max(span) / 16 * 1.5)
        data = {"format_version": "1.12.0", "minecraft:geometry": [{
            "description": {
                "identifier": f"geometry.{identifier}", "texture_width": 64, "texture_height": 64,
                "visible_bounds_width": extent, "visible_bounds_height": extent,
                "visible_bounds_offset": [(a + b) / 32 for a, b in zip(lo, hi)],
            },
            "bones": [root, *specs],
        }]}
        rig = build_rig(context, data, path.stem, slim=slim, preview_model=False)
        rig[OBJ_SOURCE] = True
        rig["tacz_obj_forward"] = forward
        rig["tacz_obj_up"] = up
        rig["tacz_obj_scale"] = scale
        target_collection = rig.users_collection[0]
        for name, obj in parts.items():
            obj.data.transform(matrices[name])
            if matrices[name].to_3x3().determinant() < 0:
                obj.data.flip_normals()
            obj.data.update()
            target_collection.objects.link(obj)
            for collection in tuple(obj.users_collection):
                if collection != target_collection:
                    collection.objects.unlink(obj)
            obj.parent = rig
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_basis = Matrix.Identity(4)
            obj["tacz_mesh"] = "obj"
            obj[MODEL_BONE] = name
            group = obj.vertex_groups.new(name=name)
            group.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
            modifier = obj.modifiers.new("TaCZ", "ARMATURE")
            modifier.object = rig
            obj.hide_select = True

        for obj in imported - set(objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for material in set(bpy.data.materials) - previous["materials"]:
            if material.node_tree:
                for node in material.node_tree.nodes:
                    if node.type == "TEX_IMAGE" and node.image and not node.image.packed_file:
                        try:
                            if all(node.image.size):
                                node.image.pack()
                        except RuntimeError:
                            pass
        place_editor_controls(context, rig)
        create_viewmodel_camera(context, rig, rest_matrices(data["minecraft:geometry"][0]["bones"]))
        select_bone(rig, "root")
        return rig
    except Exception:
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        new_ids = set().union(*(set(getattr(bpy.data, key)) - previous[key] for key in pools))
        bpy.data.batch_remove(ids=new_ids)
        restore_mode(context, active, selected, old_mode)
        raise
    finally:
        context.window.cursor_set("DEFAULT")


def export_obj(context, rig, filepath):
    objects = [obj for obj in rig.children if obj.type == "MESH" and obj.get("tacz_mesh") in {
        "obj", "model", "variant",
    }]
    if not objects:
        raise FormatError(tr("No rig meshes for OBJ export."))
    mode, active, selected = context.mode, context.view_layer.objects.active, tuple(context.selected_objects)
    old_visibility = {obj: (obj.hide_get(), obj.hide_select) for obj in objects}
    old_world = rig.matrix_world.copy()
    try:
        if mode == "POSE":
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in context.selected_objects:
            obj.select_set(False)
        rig.matrix_world = Matrix.Identity(4)
        for obj in objects:
            obj.hide_select = False
            obj.hide_set(False)
            obj.select_set(True)
        context.view_layer.objects.active = objects[0]
        context.view_layer.update()
        result = bpy.ops.wm.obj_export(
            filepath=filepath, export_selected_objects=True, apply_modifiers=False,
            forward_axis=rig.get("tacz_obj_forward", "NEGATIVE_Z"),
            up_axis=rig.get("tacz_obj_up", "Y"),
            global_scale=1 / rig.get("tacz_obj_scale", 1.0),
            export_materials=True, export_uv=True, export_object_groups=True,
            path_mode="RELATIVE",
        )
        if "FINISHED" not in result:
            raise FormatError(tr("Blender could not write OBJ."))
    finally:
        rig.matrix_world = old_world
        for obj, (hidden, locked) in old_visibility.items():
            obj.hide_set(hidden)
            obj.hide_select = locked
        restore_mode(context, active, selected, mode)
