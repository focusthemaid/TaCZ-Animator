"""Place pose controls over the geometry while keeping TaCZ rest pivots."""

from math import cos, pi, sin

import bpy
from mathutils import Vector

SHAPE_MARK = "tacz_part_control_v1"


def _bounds(points):
    return (
        Vector(tuple(min(point[i] for point in points) for i in range(3))),
        Vector(tuple(max(point[i] for point in points) for i in range(3))),
    )


def part_controls(rig):
    direct = {}
    wrists = {}
    for obj in rig.children:
        kind = obj.get("tacz_mesh")
        if kind not in {"model", "variant", "obj", "left", "right"} or obj.type != "MESH":
            continue
        name = obj.get("tacz_model_bone") or (obj.vertex_groups[0].name if obj.vertex_groups else "")
        bone = rig.data.bones.get(name)
        if bone is None or not obj.data.vertices:
            continue
        matrix = obj.matrix_local
        if kind in {"left", "right"}:
            local = bone.matrix_local.inverted() @ matrix
            lo, hi = _bounds([local @ vertex.co for vertex in obj.data.vertices])
            center = (lo + hi) / 2
            # The hand's near-palm end is its positive local Z end.
            center.z = hi.z - (hi.z - lo.z) * 0.125
            widths = hi - lo
            wrists[name] = (bone.matrix_local @ center, max(0.024, min(widths.x, widths.y) * 0.32))
        else:
            corners = [matrix @ Vector(corner) for corner in obj.bound_box]
            direct.setdefault(name, []).extend(_bounds(corners))

    # Parent controls with no mesh use the center of the descendant geometry.
    # Hand previews are independent and should not pull the root away from the model.
    combined = {name: _bounds(points) for name, points in direct.items()}
    for bone in reversed(tuple(rig.data.bones)):
        if bone.name in combined and bone.parent is not None:
            current = combined.get(bone.parent.name)
            combined[bone.parent.name] = _bounds((*current, *combined[bone.name])) if current else combined[bone.name]

    result = {}
    for name, limits in combined.items():
        lo, hi = _bounds(direct[name]) if name in direct else limits
        center = (lo + hi) / 2
        dimensions = sorted(hi - lo)
        radius = max(0.019, min(0.11, dimensions[1] * 0.27))
        if name == "root" and name not in direct:
            radius = max(radius, 0.075)
        result[name] = (center, radius)
    result.update(wrists)
    return result


def _control_shape(scene):
    collection = next((item for item in bpy.data.collections if item.get(SHAPE_MARK)), None)
    if collection is None:
        collection = bpy.data.collections.new("TaCZ · Controls")
        collection[SHAPE_MARK] = True
        collection.hide_render = True
        collection.hide_viewport = True
    if scene.collection.children.get(collection.name) is None:
        scene.collection.children.link(collection)
    shape = next((item for item in collection.objects if item.get(SHAPE_MARK)), None)
    if shape:
        return shape
    vertices, edges = [], []
    sides = 16
    for axis in range(3):
        base = len(vertices)
        for i in range(sides):
            theta = 2 * pi * i / sides
            point = [0.0, 0.0, 0.0]
            point[(axis + 1) % 3] = cos(theta)
            point[(axis + 2) % 3] = sin(theta)
            vertices.append(point)
            edges.append((base + i, base + (i + 1) % sides))
    mesh = bpy.data.meshes.new("TaCZ · Part Control")
    mesh.from_pydata(vertices, edges, [])
    mesh.update()
    shape = bpy.data.objects.new("TaCZ · Part Control", mesh)
    shape[SHAPE_MARK] = True
    collection.objects.link(shape)
    return shape


def refresh_display(context, rig):
    context.view_layer.update()
    controls = part_controls(rig)
    shape = _control_shape(context.scene) if controls else None
    for bone in rig.pose.bones:
        spec = controls.get(bone.name)
        if spec is None:
            if bone.custom_shape and bone.custom_shape.get(SHAPE_MARK):
                bone.custom_shape = None
            continue
        if bone.custom_shape and not bone.custom_shape.get(SHAPE_MARK):
            continue
        _, radius = spec
        bone.custom_shape = shape
        bone.use_custom_shape_bone_size = False
        bone.custom_shape_translation = (0, 0, 0)
        bone.custom_shape_scale_xyz = (radius,) * 3
        bone.custom_shape_wire_width = 1.5
    return controls
