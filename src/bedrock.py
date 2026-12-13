"""TaCZ geometry validation and JSON file handling."""

from .i18n import tr

import json
import math
import os
from pathlib import Path
import re
import tempfile


HANDS = ("lefthand_pos", "righthand_pos")
CAMERA = "camera"
IDLE_VIEW = "idle_view"
FACES = ("down", "up", "west", "north", "east", "south")


class FormatError(ValueError):
    pass


def read_json(path, relaxed=False):
    source = Path(path).read_text(encoding="utf-8-sig")
    if relaxed:
        # Match complete strings first so paths and slash sequences in strings survive.
        quoted = r'"(?:\\.|[^"\\])*"'
        source = re.sub(
            quoted + r"|//[^\r\n]*|/\*[\s\S]*?\*/",
            lambda match: match[0] if match[0].startswith('"')
            else "".join(char if char in "\r\n" else " " for char in match[0]),
            source,
        )
        source = re.sub(quoted + r"|,(?=\s*[}\]])",
                        lambda match: " " if match[0] == "," else match[0], source)
    try:
        data = json.loads(source)
    except json.JSONDecodeError as error:
        raise FormatError(
            tr("Invalid JSON at line {0}, column {1}.").format(error.lineno, error.colno)
        ) from error
    if not isinstance(data, dict):
        raise FormatError(tr("JSON root must be an object."))
    return data


def write_json(path, data):
    path = Path(path)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as file:
            temp_path = Path(file.name)
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
        os.replace(temp_path, path)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


def is_number(value):
    return type(value) in (float, int) and math.isfinite(value)


def vector(value, n, label):
    if not isinstance(value, list) or len(value) != n or not all(map(is_number, value)):
        raise FormatError(tr("{0} expects an array of {1} numbers.").format(label, n))
    return value


def ordered_bones(bones):
    by_name = {}
    for bone in bones:
        if not isinstance(bone, dict):
            raise FormatError(tr("Each model group must be an object."))
        name = bone.get("name")
        if not isinstance(name, str) or not name.strip() or "\0" in name:
            raise FormatError(tr("Every group needs a name."))
        if len(name.encode("utf-8")) > 63:
            raise FormatError(tr("Name {0} exceeds Blender’s 63-byte limit.").format(name))
        if name in by_name:
            raise FormatError(tr("Duplicate group name {0}.").format(name))
        by_name[name] = bone
        pivot = bone.setdefault("pivot", [0, 0, 0])
        vector(pivot, 3, f"{name} / pivot")
        if "rotation" in bone:
            vector(bone["rotation"], 3, f"{name} / rotation")

    ordered = {}
    for name in by_name:
        chain = {}
        node = name
        while node is not None and node not in ordered:
            if node in chain:
                raise FormatError(tr("Hierarchy cycle at group {0}.").format(node))
            chain[node] = by_name[node]
            parent = by_name[node].get("parent")
            if parent is not None and (not isinstance(parent, str) or parent not in by_name):
                raise FormatError(tr("Group {0} is missing parent {1}.").format(node, parent))
            node = parent
        for node in reversed(chain):
            ordered[node] = by_name[node]
    return list(ordered.values())


def geometry(data):
    entries = data.get("minecraft:geometry")
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        raise FormatError(tr("Select one model geometry for rigging."))
    entry = entries[0]
    description = entry.get("description")
    if not isinstance(description, dict):
        raise FormatError(tr("Model lacks description."))
    width = description.get("texture_width", 64)
    height = description.get("texture_height", 64)
    if not all(is_number(dimension) and dimension > 0 for dimension in (width, height)):
        raise FormatError(tr("Texture dimensions must be positive."))
    bones = entry.get("bones")
    if not isinstance(bones, list) or not bones:
        raise FormatError(tr("Model has no bones groups."))
    ordered = ordered_bones(bones)
    for bone in ordered:
        name = bone["name"]
        if any(bone.get(key) for key in ("poly_mesh", "texture_meshes")):
            raise FormatError(tr("{0} requires cube geometry.").format(name))
        cubes = bone.get("cubes", [])
        if not isinstance(cubes, list):
            raise FormatError(tr("{0} requires a cubes array.").format(name))
        for index, cube in enumerate(cubes, 1):
            label = tr("{0}, cube {1}").format(name, index)
            if not isinstance(cube, dict):
                raise FormatError(tr("{0} expects an object.").format(label))
            vector(cube.get("origin"), 3, f"{label} / origin")
            size = vector(cube.get("size"), 3, f"{label} / size")
            if min(size) < 0:
                raise FormatError(tr("{0} has negative size.").format(label))
            if "rotation" in cube:
                vector(cube["rotation"], 3, f"{label} / rotation")
            if "pivot" in cube:
                vector(cube["pivot"], 3, f"{label} / pivot")
            inflate = cube.get("inflate", 0)
            if not is_number(inflate) or min(size) + 2 * inflate < 0:
                raise FormatError(tr("{0} has invalid inflate.").format(label))
            uv = cube.get("uv", [0, 0])
            if isinstance(uv, dict):
                for face in FACES:
                    if face not in uv:
                        continue
                    item = uv[face]
                    if not isinstance(item, dict):
                        raise FormatError(tr("{0} / {1} expects an object.").format(label, face))
                    vector(item.get("uv"), 2, f"{label} / {face} / uv")
                    if "uv_size" in item:
                        vector(item["uv_size"], 2, f"{label} / {face} / uv_size")
            else:
                vector(uv, 2, f"{label} / uv")
    return description, ordered, (width, height)


def add_controls(bones):
    """Add missing groups without changing an existing hierarchy."""
    by_name = {bone["name"]: bone for bone in bones}
    cubes = [cube for bone in bones if bone["name"] not in HANDS for cube in bone.get("cubes", [])]
    lo = [min(cube["origin"][i] for cube in cubes) for i in range(3)] if cubes else [-2, 0, -10]
    hi = [max(cube["origin"][i] + cube["size"][i] for cube in cubes) for i in range(3)] if cubes else [2, 8, 10]
    center = (lo[0] + hi[0]) / 2
    new = []
    if "root" not in by_name:
        root = {"name": "root", "pivot": [center, lo[1], hi[2]]}
        for bone in bones:
            name = bone["name"]
            separate = name in {CAMERA, IDLE_VIEW} or (name.endswith("_pos") and name not in HANDS)
            if bone.get("parent") is None and not separate:
                bone["parent"] = "root"
        bones.insert(0, root)
        new.append("root")
    for name, side, fraction in zip(HANDS, (1, -1), (0.32, 0.79)):
        if name not in by_name:
            bones.append({
                "name": name,
                "parent": "root",
                "pivot": [
                    round(center + side * 3, 5),
                    round(lo[1] + (hi[1] - lo[1]) * 0.38 - 3, 5),
                    round(lo[2] + (hi[2] - lo[2]) * fraction + 11, 5),
                ],
                "rotation": [75, 0, 0],
            })
            new.append(name)
    if CAMERA not in by_name:
        bones.append(camera_spec(bones))
        new.append(CAMERA)
    return new


def camera_spec(bones):
    idle = next((bone for bone in bones if bone["name"] == IDLE_VIEW), None)
    if idle:
        return {"name": CAMERA, "pivot": idle["pivot"].copy()}
    excluded = set(HANDS)
    cubes = []
    for spec in ordered_bones(bones):
        if spec.get("parent") in excluded:
            excluded.add(spec["name"])
        if spec["name"] not in excluded:
            cubes.extend(spec.get("cubes", ()))
    lo = [min(cube["origin"][i] for cube in cubes) for i in range(3)] if cubes else [-2, 0, -10]
    hi = [max(cube["origin"][i] + cube["size"][i] for cube in cubes) for i in range(3)] if cubes else [2, 8, 10]
    return {"name": CAMERA, "pivot": [
        hi[0], hi[1] + max(1, (hi[1] - lo[1]) / 4), hi[2] + max(2, (hi[2] - lo[2]) / 4),
    ]}


def demo_geometry():
    return {
        "format_version": "1.12.0",
        "minecraft:geometry": [{
            "description": {
                "identifier": "geometry.tacz_animator_demo",
                "texture_width": 64,
                "texture_height": 64,
                "visible_bounds_width": 3,
                "visible_bounds_height": 2,
                "visible_bounds_offset": [0, 0.5, 0],
            },
            "bones": [
                {"name": "root", "pivot": [0, 7, 5], "cubes": [
                    {"origin": [-2, 7, -9], "size": [4, 4, 19], "uv": [0, 0]},
                    {"origin": [-2.5, 7.5, -12], "size": [5, 3, 10], "uv": [0, 22]},
                    {"origin": [-1, 8, -16], "size": [2, 2, 4], "uv": [0, 36]},
                    {"origin": [-1.4, 3, 4], "size": [2.8, 4, 3], "rotation": [-16, 0, 0],
                     "pivot": [0, 7, 5], "uv": [20, 36]},
                ]},
                {"name": "magazine", "parent": "root", "pivot": [0, 7, -2]},
                {"name": "mag_standard", "parent": "magazine", "pivot": [0, 7, -2], "cubes": [
                    {"origin": [-1.3, 2, -3.2], "size": [2.6, 5, 3], "uv": [0, 46]},
                ]},
                {"name": "bolt", "parent": "root", "pivot": [0, 10, 1], "cubes": [
                    {"origin": [1.5, 9.5, -1], "size": [1.5, 0.8, 3], "uv": [20, 46]},
                ]},
                {"name": "camera", "pivot": [0, 14, 14]},
            ],
        }],
    }
