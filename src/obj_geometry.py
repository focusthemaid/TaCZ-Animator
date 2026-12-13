"""Convert an OBJ preview mesh to a cuboid-only TaCZ geometry and color palette."""

from .i18n import tr

from bisect import bisect_right
from itertools import product
from math import ceil, sqrt

from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .bedrock import FACES, FormatError, write_json
from .obj_mesh import MODEL_BONE, bounds
from .rig import to_bedrock, validated_rig


def srgb(value):
    value = max(0.0, min(1.0, value))
    return round(255 * (12.92 * value if value < 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055))


def color_at(material):
    if not material:
        return (130, 138, 148, 255)
    color = material.diffuse_color
    alpha = color[3]
    if material.node_tree:
        shader = next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
        if shader:
            color = shader.inputs["Base Color"].default_value
            alpha = shader.inputs["Alpha"].default_value
    return tuple(map(srgb, color[:3])) + (round(255 * max(0, min(1, alpha))),)


def mesh_inputs(obj):
    mesh = obj.data
    matrix = obj.matrix_local
    vertices = [to_bedrock(matrix @ point.co) for point in mesh.vertices]
    faces = [tuple(face.vertices) for face in mesh.polygons]
    slots = [color_at(slot.material) for slot in obj.material_slots]
    colors = [slots[face.material_index] if face.material_index < len(slots) else color_at(None)
              for face in mesh.polygons]
    return vertices, faces, colors


def box_faces(vertices, faces, lo, hi):
    eps = 0.00005
    if len({tuple(round(v, 5) for v in point) for point in vertices}) != 8:
        return None
    if min(b - a for a, b in zip(lo, hi)) < eps:
        return None
    if any(any(min(abs(v - a), abs(v - b)) > eps for v, a, b in zip(point, lo, hi))
           for point in vertices):
        return None
    planes = ((1, hi[1]), (1, lo[1]), (0, lo[0]), (2, lo[2]), (0, hi[0]), (2, hi[2]))
    matched = {}
    for i, face in enumerate(faces):
        plane = next((j for j, (axis, value) in enumerate(planes)
                      if all(abs(vertices[pt][axis] - value) < eps for pt in face)), None)
        if plane is None:
            return None
        matched.setdefault(FACES[plane], i)
    return matched if len(matched) == 6 else None


def occupied_cells(vertices, faces, colors, lo, hi, resolution, budget):
    tree = BVHTree.FromPolygons(vertices, faces)
    span = [b - a for a, b in zip(lo, hi)]
    largest = max(span)
    if largest < 0.00005:
        return {}, lo, [1, 1, 1], 0
    shape = [max(1, ceil(length / largest * resolution)) for length in span]
    count = shape[0] * shape[1] * shape[2]
    if count > budget:
        raise FormatError(tr("Too many cells. Reduce export detail."))
    step = [max(length, largest / resolution * 0.35) / n for length, n in zip(span, shape)]
    origin = [(a + b - s * n) / 2 for a, b, s, n in zip(lo, hi, step, shape)]
    radius = sqrt(sum(s * s for s in step)) * 0.43
    nudge = largest * 0.00001
    dx = Vector((1, 0, 0))
    cells = {}
    for y, z in product(range(shape[1]), range(shape[2])):
        cy, cz = origin[1] + (y + 0.5) * step[1], origin[2] + (z + 0.5) * step[2]
        ray = Vector((origin[0] - nudge, cy, cz))
        hits = []
        while len(hits) < 128:
            hit, _, _, _ = tree.ray_cast(ray, dx)
            if hit is None:
                break
            hits.append(hit.x)
            ray.x = hit.x + nudge
        closed = len(hits) % 2 == 0 and len(hits) < 128
        for x in range(shape[0]):
            center = Vector((origin[0] + (x + 0.5) * step[0], cy, cz))
            interior = closed and bisect_right(hits, center.x) % 2 == 1
            near, _, polygon, _ = tree.find_nearest(center, largest * 2 if interior else radius)
            if near is not None:
                cells[x, y, z] = colors[polygon]
    return cells, origin, step, count


def merge_cells(cells, origin, step):
    for x, y, z in sorted(cells):
        key = (x, y, z)
        if key not in cells:
            continue
        color = cells[key]
        X, Y, Z = x + 1, y + 1, z + 1
        while cells.get((X, y, z)) == color:
            X += 1
        while all(cells.get((i, Y, z)) == color for i in range(x, X)):
            Y += 1
        while all(cells.get((i, j, Z)) == color for i in range(x, X) for j in range(y, Y)):
            Z += 1
        for point in product(range(x, X), range(y, Y), range(z, Z)):
            del cells[point]
        low = [a + i * d for a, i, d in zip(origin, key, step)]
        size = [(i - j) * d for i, j, d in zip((X, Y, Z), key, step)]
        yield low, size, dict.fromkeys(FACES, color)


def export_obj_geometry(context, path, rig, resolution):
    data, specs = validated_rig(rig)
    context.view_layer.update()
    by_name = {}
    for obj in rig.children:
        if obj.get(MODEL_BONE):
            name = obj[MODEL_BONE]
            if name in by_name:
                raise FormatError(tr("Two OBJ parts use group {0}.").format(name))
            by_name[name] = obj

    palette = {}
    cubes_by_bone = {}
    budget = 450_000
    num_cubes = 0
    for bone in specs:
        name = bone["name"]
        if "cubes" not in bone:
            continue
        obj = by_name.get(name)
        if obj is None or obj.type != "MESH" or not obj.data.polygons:
            raise FormatError(tr("Group {0} has no OBJ mesh.").format(name))
        vertices, faces, colors = mesh_inputs(obj)
        lo, hi = bounds(vertices)
        planes = box_faces(vertices, faces, lo, hi)
        if planes:
            pieces = [(lo, [b - a for a, b in zip(lo, hi)], {side: colors[i] for side, i in planes.items()})]
        else:
            cells, origin, step, count = occupied_cells(vertices, faces, colors, lo, hi, resolution, budget)
            budget -= count
            pieces = merge_cells(cells, origin, step)
        target = []
        for origin, size, side_colors in pieces:
            num_cubes += 1
            if num_cubes > 4096:
                raise FormatError(tr("Over 4096 cubes. Reduce detail."))
            uv = {}
            for side, color in side_colors.items():
                index = palette.setdefault(color, len(palette))
                uv[side] = {"uv": [index % 64, index // 64], "uv_size": [1, 1]}
            target.append({"origin": [round(v, 6) for v in origin],
                           "size": [round(v, 6) for v in size], "uv": uv})
        if not target:
            raise FormatError(tr("Cannot build cubes from {0}. Increase scale or detail.").format(name))
        cubes_by_bone[name] = target

    if not palette:
        raise FormatError(tr("No visible OBJ parts to export."))
    height = 1 << (max(0, (len(palette) - 1) // 64).bit_length())
    description = data["minecraft:geometry"][0]["description"]
    description["texture_width"], description["texture_height"] = 64, height
    for bone in specs:
        if bone["name"] in cubes_by_bone:
            bone["cubes"] = cubes_by_bone[bone["name"]]
    write_json(path, data)
    return num_cubes
