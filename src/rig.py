"""Build the Blender rig from the TaCZ geometry and its reference pivots."""

from .i18n import tr

import json
from math import radians
from pathlib import Path
import re

import bpy
from mathutils import Euler, Matrix, Vector

from .bedrock import CAMERA, FACES, HANDS, FormatError, add_controls, camera_spec, geometry
from .pose_display import part_controls, refresh_display
from .viewmodel import create_viewmodel_camera


UNIT = 1 / 16
JAVA_TO_BLENDER = Matrix(((1, 0, 0), (0, 0, 1), (0, -1, 0)))
FACE_CORNERS = (
    (5, 4, 0, 1), (2, 3, 7, 6), (0, 4, 7, 3),
    (1, 0, 3, 2), (5, 1, 2, 6), (4, 5, 6, 7),
)
MARKER = "tacz_geometry"
EDITOR_PIVOTS = "tacz_editor_pivots"
DETACHED_HANDS = "tacz_detached_hands"
EXTENDED_MAGAZINE = re.compile(r"mag_extended_[1-3]\Z")


def to_blender(position):
    x, y, z = position
    return Vector((x * UNIT, z * UNIT, y * UNIT))


def to_bedrock(position):
    x, y, z = position
    return [x / UNIT, z / UNIT, y / UNIT]


def rest_rotation(angles):
    java = Euler(tuple(map(radians, angles)), "XYZ").to_matrix()
    return JAVA_TO_BLENDER @ java @ JAVA_TO_BLENDER.transposed()


def rest_matrices(bones):
    result = {}
    pivots = {}
    for bone in bones:
        name, parent = bone["name"], bone.get("parent")
        pivot = to_blender(bone["pivot"])
        offset = pivot - pivots.get(parent, Vector((0, 0, 0)))
        rotation = rest_rotation(bone.get("rotation", [0, 0, 0]))
        local = Matrix.Translation(offset) @ rotation.to_4x4()
        result[name] = result[parent] @ local if parent else local
        pivots[name] = pivot
    return result


def editor_offsets(rig):
    data = json.loads(rig.get(EDITOR_PIVOTS, "{}"))
    return {name: Vector(offset) for name, offset in data.items()}


def detached_hands(rig):
    stored = rig.get(DETACHED_HANDS, "").split(",")
    return {name for name in HANDS if name in stored}


def checked_trs(name, matrix):
    loc, quat, scale = matrix.decompose()
    composed = Matrix.LocRotScale(loc, quat, scale)
    if any(abs(a - b) > 0.00005 for row_a, row_b in zip(matrix, composed) for a, b in zip(row_a, row_b)):
        raise FormatError(tr("Shear in {0}. Check nonuniform parent or target scale.").format(name))
    return loc, quat, scale


def editor_matrices(rig, source):
    offsets = editor_offsets(rig)
    return {name: matrix @ Matrix.Translation(offsets[name]) if name in offsets else matrix.copy()
            for name, matrix in source.items()}


def _edit_pivots(rig, matrices):
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        for name, matrix in matrices.items():
            bone = rig.data.edit_bones[name]
            bone.use_connect = False
            bone.matrix = matrix
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def move_editor_pivots(context, rig, targets, preserve_pose):
    _, bones = validated_rig(rig)
    source = rest_matrices(bones)
    previous = editor_matrices(rig, source)
    updated = editor_matrices(rig, source)
    corrections = {}
    for name, position in targets.items():
        old = previous[name]
        shift = position - old.translation
        if shift.length <= 1e-6:
            continue
        updated[name].translation = position
        if preserve_pose:
            pose = rig.pose.bones[name]
            local = old.to_3x3().transposed() @ shift
            # Conjugate the current pose by the rest-pivot translation.
            corrections[name] = pose.location + pose.matrix_basis.to_3x3() @ local - local
    offsets = {}
    for name, matrix in updated.items():
        origin = source[name]
        offset = origin.to_3x3().transposed() @ (matrix.translation - origin.translation)
        if offset.length > 1e-6:
            offsets[name] = list(offset)
    encoded = json.dumps(offsets, separators=(",", ":"), allow_nan=False)

    if any((matrix.translation - previous[name].translation).length > 1e-6
           for name, matrix in updated.items()):
        was_pose = context.mode == "POSE"
        if was_pose:
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            _edit_pivots(rig, updated)
        except Exception:
            _edit_pivots(rig, previous)
            raise
        finally:
            if was_pose:
                bpy.ops.object.mode_set(mode="POSE")
    rig[EDITOR_PIVOTS] = encoded
    return corrections


def restore_pose_locations(rig, corrections):
    for name, position in corrections.items():
        rig.pose.bones[name].location = position


def place_editor_controls(context, rig):
    context.view_layer.update()
    controls = part_controls(rig)
    if EDITOR_PIVOTS not in rig:
        targets = {name: center for name, (center, _) in controls.items()}
        corrections = move_editor_pivots(context, rig, targets, preserve_pose=rig.data.pose_position == "POSE")
    else:
        corrections = {}
    refresh_display(context, rig)
    restore_pose_locations(rig, corrections)
    return controls


def uv_rectangles(uv, size):
    if isinstance(uv, dict):
        dx, dy, dz = size
        defaults = ((dx, dz), (dx, dz), (dz, dy), (dx, dy), (dz, dy), (dx, dy))
        return {
            face: (*uv[face]["uv"], *uv[face].get("uv_size", default))
            for face, default in zip(FACES, defaults) if face in uv
        }
    x, y = uv
    dx, dy, dz = map(int, size)
    return {
        "down": (x + dz, y, dx, dz),
        "up": (x + dz + dx, y + dz, dx, -dz),
        "west": (x, y + dz, dz, dy),
        "north": (x + dz, y + dz, dx, dy),
        "east": (x + dz + dx, y + dz, dz, dy),
        "south": (x + 2 * dz + dx, y + dz, dx, dy),
    }


def mesh_data(cubes, pivot, rest, dimensions):
    vertices, faces, face_uv = [], [], []
    width, height = dimensions
    bone_pivot = to_blender(pivot)
    for cube in cubes:
        origin, size = cube["origin"], cube["size"]
        d = cube.get("inflate", 0)
        x, y, z = (value - d for value in origin)
        X, Y, Z = (value + length + d for value, length in zip(origin, size))
        uv = cube.get("uv", [0, 0])
        mirror = cube.get("mirror", False) and not isinstance(uv, dict)
        if mirror:
            x, X = X, x
        corners = (
            (x, Y, z), (X, Y, z), (X, y, z), (x, y, z),
            (x, Y, Z), (X, Y, Z), (X, y, Z), (x, y, Z),
        )
        offset = len(vertices)
        center = to_blender(cube.get("pivot", [
            value + length / 2 for value, length in zip(origin, size)
        ]))
        rot = rest_rotation(cube.get("rotation", [0, 0, 0]))
        vertices.extend(
            rest @ (center + rot @ (to_blender(point) - center) - bone_pivot)
            for point in corners
        )

        rectangles = uv_rectangles(uv, size)
        for side, indices in zip(FACES, FACE_CORNERS):
            if side not in rectangles:
                continue
            u, v, w, h = rectangles[side]
            coords = (
                ((u + w) / width, 1 - v / height), (u / width, 1 - v / height),
                (u / width, 1 - (v + h) / height),
                ((u + w) / width, 1 - (v + h) / height),
            )
            if mirror:
                indices, coords = indices[::-1], coords[::-1]
            faces.append(tuple(index + offset for index in indices))
            face_uv.extend(coords)

    return vertices, faces, face_uv


def arm_cube(bone, slim):
    x, y, z = bone["pivot"]
    width = 3 if slim else 4
    # Blockbench's X axis is mirrored in exported Bedrock geometry.
    dx = -4 - width if bone["name"] == HANDS[0] else 4
    return {"origin": [x + dx, y, z - 2], "size": [width, 12, 4], "uv": [0, 0]}


def hand_preview_offsets(context, rig, bones, skin):
    """Local offset from TaCZ's arm to the authored Blender preview arm."""
    specs = {bone["name"]: bone for bone in bones}
    rest = rest_matrices(bones)
    offsets = {}
    context.view_layer.update()
    for obj in rig.children:
        kind = obj.get("tacz_mesh")
        if kind not in {"left", "right"} or obj.type != "MESH" or not obj.data.vertices:
            continue
        name = HANDS[kind == "right"]
        if name not in specs:
            continue
        to_source = rest[name].inverted() @ obj.matrix_local
        points = [to_source @ vertex.co for vertex in obj.data.vertices]
        bounds = [(min(point[i] for point in points), max(point[i] for point in points)) for i in range(3)]
        preview_center = Vector([(low + high) / 2 for low, high in bounds])
        width = (bounds[0][1] - bounds[0][0]) / UNIT
        # The importer replaces JSON hand cubes. Match the mesh the animator
        # actually posed, measured in its unposed bone space.
        slim = skin == "ALEX" or (skin == "AUTO" and width < 3.5)
        template = arm_cube({"name": name, "pivot": [0, 0, 0]}, slim)
        game_center = to_blender([origin + size / 2 for origin, size in zip(template["origin"], template["size"])])
        offset = preview_center - game_center
        if skin == "AUTO":
            # Both player meshes start four pixels from the hand pivot.
            # Keep the contact plane fixed regardless of the skin at runtime.
            sign = 1 if kind == "right" else -1
            offset.x = preview_center.x - sign * (4 + width/2) * UNIT
        offset += Vector(rig.get("tacz_fit_" + kind, (0, 0, 0))) * UNIT
        if offset.length > 0.00001:
            offsets[name] = offset
    return offsets


def material(name, color):
    result = bpy.data.materials.new(name)
    result.diffuse_color = (*color, 1)
    result.use_nodes = True
    shader = result.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = 0.8
    return result


def assign_texture(mat, path):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        if not all(image.size):
            raise FormatError(tr("Could not read image."))
        image.pack()
    except Exception:
        bpy.data.images.remove(image)
        raise
    tree = mat.node_tree
    node = tree.nodes.get("TaCZ Texture")
    previous = node.image if node else None
    if node is None:
        node = tree.nodes.new("ShaderNodeTexImage")
        node.name = "TaCZ Texture"
        node.interpolation = "Closest"
        node.location = (-300, 240)
    node.image = image
    shader = tree.nodes.get("Principled BSDF")
    tree.links.new(node.outputs["Color"], shader.inputs["Base Color"])
    tree.links.new(node.outputs["Alpha"], shader.inputs["Alpha"])
    if previous and previous.get("tacz_preview_image") and not previous.users:
        bpy.data.images.remove(previous)
    image["tacz_preview_image"] = True


def find_texture(model_path):
    path = Path(model_path)
    stem = path.stem
    for ending in (".geo", "_geo"):
        if stem.endswith(ending):
            stem = stem[:-len(ending)]
            break
    candidates = [path.with_name(f"{stem}.png"), path.with_suffix(".png")]
    for parent in path.parents:
        if parent.name == "geo_models":
            candidates.append(parent.parent / "textures" / "gun" / "uv" / f"{stem}.png")
            break
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    prefixes = (f"{stem}_palette_", f"{path.stem.removesuffix('.geo')}_palette_")
    palettes = [item for item in path.parent.glob("*.png") if item.name.startswith(prefixes)]
    return palettes[0] if len(palettes) == 1 else None


def make_mesh(collection, armature, bone, parts, mat, kind):
    vertices, faces, uv = parts
    if not faces:
        return
    mesh = bpy.data.meshes.new(bone)
    obj = bpy.data.objects.new(bone, mesh)
    collection.objects.link(obj)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    layer = mesh.uv_layers.new(name="TaCZ UV")
    layer.uv.foreach_set("vector", [value for pair in uv for value in pair])
    mesh.materials.append(mat)
    obj.parent = armature
    obj["tacz_mesh"] = kind
    group = obj.vertex_groups.new(name=bone)
    group.add(list(range(len(vertices))), 1, "REPLACE")
    modifier = obj.modifiers.new("TaCZ", "ARMATURE")
    modifier.object = armature
    obj.hide_select = True


def rig_from_context(context):
    obj = context.object
    if obj and obj.type == "ARMATURE" and MARKER in obj:
        return obj
    if obj and obj.parent and obj.parent.type == "ARMATURE" and MARKER in obj.parent:
        return obj.parent
    return None


def select_bone(rig, name):
    pose_selection = bpy.app.version >= (5, 0, 0)
    for pose in rig.pose.bones:
        item = pose if pose_selection else pose.bone
        item.select = pose.name == name
        if item.select:
            item.hide = False
    rig.data.bones.active = rig.data.bones.get(name)


def ensure_camera_control(context, rig):
    data, specs = validated_rig(rig)
    if CAMERA in rig.data.bones:
        return rest_matrices(specs)
    spec = camera_spec(specs)
    rests = rest_matrices([*specs, spec])
    was_pose = context.mode == "POSE"
    if not was_pose:
        for obj in context.selected_objects:
            obj.select_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        bone = rig.data.edit_bones.new(CAMERA)
        bone.length = 0.09
        bone.matrix = rests[CAMERA]
        bone.use_deform = False
    finally:
        bpy.ops.object.mode_set(mode="POSE" if was_pose else "OBJECT")
    data["minecraft:geometry"][0]["bones"].append(spec)
    rig[MARKER] = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    pose = rig.pose.bones[CAMERA]
    pose.rotation_mode = "QUATERNION"
    pose.lock_location = pose.lock_scale = (True, True, True)
    return rests


def build_rig(context, data, name, create_controls=True, slim=False, preview_model=True):
    _, bones, dimensions = geometry(data)
    new = []
    if create_controls:
        new = add_controls(data["minecraft:geometry"][0]["bones"])
        _, bones, dimensions = geometry(data)
    if context.mode not in {"OBJECT", "POSE"}:
        raise FormatError(tr("Switch to Object or Pose Mode before importing."))

    rests = rest_matrices(bones)
    original_mode, original_active = context.mode, context.view_layer.objects.active
    original_selection = tuple(context.selected_objects)
    context.window.cursor_set("WAIT")
    try:
        return _build_rig(context, data, name, bones, dimensions, rests, new, slim, preview_model)
    except Exception:
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in tuple(context.selected_objects):
            obj.select_set(False)
        for obj in original_selection:
            obj.select_set(True)
        context.view_layer.objects.active = original_active
        if original_mode == "POSE":
            bpy.ops.object.mode_set(mode="POSE")
        raise
    finally:
        context.window.cursor_set("DEFAULT")


def _build_rig(context, data, name, bones, dimensions, rests, new, slim, preview_model):
    if context.mode == "POSE":
        bpy.ops.object.mode_set(mode="OBJECT")
    existing = {
        pool: set(getattr(bpy.data, pool))
        for pool in ("collections", "objects", "armatures", "meshes", "materials", "cameras")
    }
    try:
        collection = bpy.data.collections.new(f"TaCZ · {name}")
        context.scene.collection.children.link(collection)
        armature = bpy.data.armatures.new(name)
        rig = bpy.data.objects.new(name, armature)
        collection.objects.link(rig)
        rig[MARKER] = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        rig["tacz_added"] = ", ".join(new)
        rig.show_in_front = True
        armature.display_type = "STICK"

        for obj in context.selected_objects:
            obj.select_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        hand_tree, extended_magazines = set(), set()
        parents = {bone.get("parent") for bone in bones}
        for bone in bones:
            name = bone["name"]
            parent = bone.get("parent")
            if name in HANDS or parent in hand_tree:
                hand_tree.add(name)
            if EXTENDED_MAGAZINE.fullmatch(name) or parent in extended_magazines:
                extended_magazines.add(name)
            item = armature.edit_bones.new(name)
            if parent:
                item.parent = armature.edit_bones[parent]
            item.inherit_scale = "FULL"
            item.length = 0.18 if name in HANDS or name == "root" else 0.09
            item.matrix = rests[name]
        bpy.ops.object.mode_set(mode="OBJECT")

        main, hands, helpers, variants = [armature.collections.new(label) for label in (
            tr("Model"), tr("Arms"), tr("Helpers"), tr("Extended magazines"),
        )]
        variants["tacz_extended_variants"] = True
        materials = {}
        for bone in bones:
            name = bone["name"]
            item = armature.bones[name]
            pose = rig.pose.bones[name]
            pose.rotation_mode = "QUATERNION"
            if name == CAMERA:
                pose.lock_location = pose.lock_scale = (True, True, True)
            for group in tuple(item.collections):
                group.unassign(item)
            if name in HANDS:
                hands.assign(item)
                item.color.palette = "THEME04" if name == HANDS[0] else "THEME03"
                kind = "left" if name == HANDS[0] else "right"
                cubes = [arm_cube(bone, slim)]
            elif name in extended_magazines:
                variants.assign(item)
                kind, cubes = "variant", bone.get("cubes", [])
            elif name == "root" or (name not in hand_tree and (bone.get("cubes") or name in {
                "magazine", "additional_magazine", "bolt", "slide", "trigger", "safety",
            } or name in parents)):
                main.assign(item)
                item.color.palette = "THEME09" if name == "root" else "DEFAULT"
                kind, cubes = "model", bone.get("cubes", [])
            else:
                helpers.assign(item)
                kind, cubes = "model", bone.get("cubes", []) if name not in hand_tree else []
            if not cubes or (kind in {"model", "variant"} and not preview_model):
                continue
            material_kind = "model" if kind == "variant" else kind
            if material_kind not in materials:
                color = {"model": (0.25, 0.36, 0.43), "left": (0.56, 0.32, 0.18),
                         "right": (0.65, 0.41, 0.25)}[material_kind]
                materials[material_kind] = material(f"TaCZ · {material_kind}", color)
            parts = mesh_data(cubes, bone["pivot"], rests[name], dimensions)
            make_mesh(collection, rig, name, parts, materials[material_kind], kind)
        for obj in rig.children:
            if obj.get("tacz_mesh") == "variant":
                obj.hide_set(True)
        variants.is_visible = False
        helpers.is_visible = False
        bpy.ops.object.mode_set(mode="POSE")
        if preview_model:
            place_editor_controls(context, rig)
            create_viewmodel_camera(context, rig, rests)
        select_bone(rig, "root")
        return rig
    except Exception:
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for pool, previous in existing.items():
            items = getattr(bpy.data, pool)
            for item in set(items) - previous:
                items.remove(item)
        raise


def validated_rig(rig):
    data = json.loads(rig[MARKER])
    _, bones, _ = geometry(data)
    rests = editor_matrices(rig, rest_matrices(bones))
    detached = detached_hands(rig)
    helpers = sum(1 for bone in rig.data.bones if bone.get("tacz_lookat_helper"))
    if len(rig.data.bones) != len(bones) + helpers:
        raise FormatError(tr("Bone list changed. Reimport the model."))
    for spec in bones:
        name = spec["name"]
        bone = rig.data.bones.get(name)
        expected_parent = None if name in detached else spec.get("parent")
        if bone is None or (bone.parent.name if bone.parent else None) != expected_parent:
            raise FormatError(tr("Bone {0} was renamed or reparented.").format(name))
        if any(abs(a - b) > 0.00005 for row_a, row_b in zip(bone.matrix_local, rests[name])
               for a, b in zip(row_a, row_b)):
            raise FormatError(tr("Pivot or orientation of {0} changed in Edit Mode. Use TaCZ pivot setup.").format(name))
    return data, bones
