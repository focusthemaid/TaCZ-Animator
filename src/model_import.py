"""Read TaCZ geometry and convert cube-based Blockbench or Java JSON models."""

from .i18n import tr

from math import cos, radians
from pathlib import Path
import re

from .bedrock import FACES, HANDS, FormatError, is_number, read_json, vector
from .texture_atlas import prepare_texture


def resource_path(source, reference, folder, extension):
    namespace, _, relative = reference.rpartition(":")
    parts = relative.split("/")
    if not relative or any(not re.fullmatch(r"[a-zA-Z0-9_.-]+", part) or part in {".", ".."} for part in parts):
        return None
    if namespace and not re.fullmatch(r"[a-zA-Z0-9_-]+", namespace):
        return None
    rel = Path(*parts)
    if not rel.name.endswith(extension):
        rel = rel.with_name(rel.name + extension)
    candidates = [source.parent / rel, source.parent / rel.name]
    for base in source.parents:
        if base.name == "assets":
            owning = source.relative_to(base).parts[0]
            candidates.insert(0, base / (namespace or owning) / folder / rel)
            break
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def java_project(data, path):
    own = data
    texture_map = {}
    source = path
    seen = {path.resolve()}
    while isinstance(data.get("parent"), str):
        parent = resource_path(source, data["parent"], "models", ".json")
        if parent is None:
            break
        if parent.resolve() in seen or len(seen) >= 32:
            raise FormatError(tr("Java JSON parent chain is cyclic or too long."))
        seen.add(parent.resolve())
        data = read_json(parent, relaxed=True)
        source = parent
        references = data.get("textures", {})
        if not isinstance(references, dict):
            raise FormatError(tr("Java textures must be an object."))
        for key, value in references.items():
            texture_map.setdefault(key, value)
        if "elements" not in own and isinstance(data.get("elements"), list):
            own = {**data, **own}
    references = own.get("textures", {})
    if not isinstance(references, dict):
        raise FormatError(tr("Java textures must be an object."))
    texture_map.update(references)
    if not isinstance(own.get("elements"), list):
        raise FormatError(tr("No Java elements. Check the template and parent file."))

    tex_ids, textures = {}, []

    def texture_index(reference):
        visited = set()
        while isinstance(reference, str) and reference.startswith("#"):
            key = reference[1:]
            if key in visited:
                raise FormatError(tr("Texture reference cycle at {0}.").format(reference))
            visited.add(key)
            reference = texture_map.get(key)
        if not isinstance(reference, str) or not reference:
            return False
        if reference not in tex_ids:
            tex_ids[reference] = len(textures)
            location = resource_path(path, reference, "textures", ".png")
            textures.append({"path": str(location) if location else "", "name": reference})
        return tex_ids[reference]

    elements = []
    for index, item in enumerate(own["elements"]):
        if not isinstance(item, dict):
            raise FormatError(tr("Expected a cube object in Java elements."))
        lo = vector(item.get("from"), 3, "Java / from")
        hi = vector(item.get("to"), 3, "Java / to")
        ax, ay, az = lo
        bx, by, bz = hi
        uv = {
            "north": [16 - bx, 16 - by, 16 - ax, 16 - ay],
            "south": [ax, 16 - by, bx, 16 - ay],
            "west": [az, 16 - by, bz, 16 - ay],
            "east": [16 - bz, 16 - by, 16 - az, 16 - ay],
            "up": [ax, az, bx, bz],
            "down": [ax, 16 - bz, bx, 16 - az],
        }
        options = item.get("rotation", {})
        if not isinstance(options, dict):
            raise FormatError(tr("Java rotation must be an object."))
        ang = [options.get(axis, 0) for axis in "xyz"]
        axis = options.get("axis")
        if axis in ("x", "y", "z"):
            ang["xyz".index(axis)] = options.get("angle", 0)
        vector(ang, 3, "Java / rotation")
        pivot = vector(options.get("origin", [(a + b) / 2 for a, b in zip(lo, hi)]), 3, "Java / pivot")
        lo, hi = list(lo), list(hi)
        if options.get("rescale") and axis in ("x", "y", "z"):
            c = cos(radians(ang["xyz".index(axis)]))
            if abs(c) < 0.1:
                raise FormatError(tr("Java rotation.rescale angle too large."))
            for i, label in enumerate("xyz"):
                if label != axis:
                    lo[i] = pivot[i] + (lo[i] - pivot[i]) / c
                    hi[i] = pivot[i] + (hi[i] - pivot[i]) / c
        raw_faces = item.get("faces")
        if not isinstance(raw_faces, dict) or any(not isinstance(face, dict) for face in raw_faces.values()):
            raise FormatError(tr("Element {0} lacks a faces object.").format(index + 1))
        faces = {
            side: {"uv": face.get("uv", uv[side]), "texture": texture_index(face.get("texture")),
                   "rotation": face.get("rotation", 0)}
            for side, face in raw_faces.items() if side in uv
        }
        elements.append({"name": item.get("name", item.get("__comment", f"part_{index + 1}")),
                         "uuid": str(index), "type": "cube", "from": lo, "to": hi, "origin": pivot,
                         "rotation": ang, "box_uv": False, "faces": faces})

    return {"meta": {"box_uv": False}, "resolution": {"width": 16, "height": 16},
            "elements": elements, "outliner": own.get("groups", []), "textures": textures}, (-8, 0, -8)


def convert_project(project, path, shift=(0, 0, 0)):
    meta = project.get("meta") or {}
    resolution = project.get("resolution") or {}
    raw_elements = project.get("elements")
    texture_specs = project.get("textures") or []
    if not isinstance(meta, dict) or not isinstance(resolution, dict):
        raise FormatError(tr("Invalid project meta or resolution."))
    if not isinstance(raw_elements, list) or not all(isinstance(item, dict) for item in raw_elements):
        raise FormatError(tr("Project lacks an elements list."))
    if not isinstance(texture_specs, list) or not all(isinstance(item, dict) for item in texture_specs):
        raise FormatError(tr("Project textures must be a list."))
    dimensions = resolution.get("width", 64), resolution.get("height", 64)
    if any(not is_number(dim) or dim <= 0 or int(dim) != dim or dim > 4096 for dim in dimensions):
        raise FormatError(tr("Invalid UV resolution."))
    dimensions = tuple(map(int, dimensions))
    elements = {}
    for i, item in enumerate(raw_elements):
        ident = item.get("uuid", str(i))
        if not isinstance(ident, str) or not ident or ident in elements:
            raise FormatError(tr("Duplicate or invalid element UUID."))
        elements[ident] = item
    by_index = list(elements)
    raw_groups = project.get("groups") or []
    if not isinstance(raw_groups, list) or not all(isinstance(item, dict) for item in raw_groups):
        raise FormatError(tr("Project groups must be a list."))
    modern_groups = {item["uuid"]: item for item in raw_groups if isinstance(item.get("uuid"), str)}
    outliner = project.get("outliner") or []
    if not isinstance(outliner, list):
        raise FormatError(tr("Invalid outliner hierarchy."))

    bones, by_name, bindings = [], {}, []
    inferred_pivots = set()
    names, visited_elements, visited_groups = set(), set(), set()
    texture_ids = {str(item.get("uuid")): i for i, item in enumerate(texture_specs) if "uuid" in item}
    texture_names = {str(item.get("id")): i for i, item in enumerate(texture_specs) if "id" in item}
    all_skipped = set()

    def pivot(point):
        x, y, z = [a + b for a, b in zip(point, shift)]
        return [-x, y, z]

    def rotated(angles):
        return [-angles[0], -angles[1], angles[2]]

    def add_bone(label, origin, rotation, parent=None, allow_root=True):
        stem = label.strip() if isinstance(label, str) and label.strip() else "part"
        stem = stem.replace("\0", "")
        stem = stem.encode("utf-8")[:54].decode("utf-8", "ignore") or "part"
        if stem == "root" and not allow_root:
            stem = "root_part"
        name, suffix = stem, 2
        while name.casefold() in names:
            name = f"{stem}_{suffix}"
            suffix += 1
        names.add(name.casefold())
        entry = {"name": name, "pivot": pivot(origin)}
        if any(rotation):
            entry["rotation"] = rotated(rotation)
        if parent is not None:
            entry["parent"] = parent
        bones.append(entry)
        by_name[name] = entry
        return name

    def tex_index(value):
        if value is False or value is None:
            return None
        if value is True:
            return 0 if texture_specs else None
        if isinstance(value, str):
            if value in texture_ids:
                return texture_ids[value]
            if value in texture_names:
                return texture_names[value]
            if value.isascii() and value.isdecimal() and len(value) < 8:
                value = int(value)
        if type(value) is int and 0 <= value < len(texture_specs):
            return value
        return None

    def add_element(ident, parent):
        item = elements[ident]
        if ident in visited_elements:
            raise FormatError(tr("Element repeated in group hierarchy."))
        visited_elements.add(ident)
        if item.get("export") is False:
            return
        kind = item.get("type", "cube")
        if not isinstance(kind, str):
            raise FormatError(tr("Invalid project element type."))
        label = item.get("name") or kind
        if kind in {"locator", "null_object", "camera"}:
            at = vector(item.get("position", item.get("origin", [0, 0, 0])), 3, f"{label} / position")
            angle = vector(item.get("rotation", [0, 0, 0]), 3, f"{label} / rotation")
            if not any(bone["name"] == label for bone in bones):
                add_bone(label, at, angle, parent)
            return
        if kind != "cube":
            if kind in {"mesh", "texture_mesh"}:
                raise FormatError(tr("{0} is a polygon mesh. Use Import OBJ.").format(label))
            all_skipped.add(kind)
            return

        lo = vector(item.get("from"), 3, f"{label} / from")
        hi = vector(item.get("to"), 3, f"{label} / to")
        center = vector(item.get("origin", [(a + b) / 2 for a, b in zip(lo, hi)]), 3, f"{label} / origin")
        angle = vector(item.get("rotation", [0, 0, 0]), 3, f"{label} / rotation")
        stretch = vector(item.get("stretch", [1, 1, 1]), 3, f"{label} / stretch")
        corners = [[p + (v - p) * s for p, v, s in zip(center, corner, stretch)] for corner in (lo, hi)]
        lo = [min(a, b) for a, b in zip(*corners)]
        hi = [max(a, b) for a, b in zip(*corners)]
        origin = pivot([hi[0], lo[1], lo[2]])
        cube = {"origin": origin, "size": [b - a for a, b in zip(lo, hi)]}
        if item.get("inflate", 0) != 0:
            cube["inflate"] = item["inflate"]
        if any(angle):
            cube.update({"pivot": pivot(center), "rotation": rotated(angle)})
        faces = item.get("faces") or {}
        if not isinstance(faces, dict) or any(not isinstance(face, dict) for face in faces.values()):
            raise FormatError(tr("Invalid faces on cube {0}.").format(label))
        if item.get("box_uv", meta.get("box_uv", False)):
            cube["uv"] = vector(item.get("uv_offset", [0, 0]), 2, f"{label} / uv_offset").copy()
            if item.get("mirror_uv"):
                cube["mirror"] = True
            used = {tex_index(face.get("texture")) for face in faces.values()} - {None}
            if len(used) > 1:
                raise FormatError(tr("Cube {0} uses multiple Box UV textures.").format(label))
            if used or texture_specs:
                bindings.append((cube, next(iter(used), 0), 0))
        else:
            cube["uv"] = {}
            for side in FACES:
                face = faces.get(side)
                if face is None or ("texture" in face and face["texture"] is None):
                    continue
                x, y, X, Y = vector(face.get("uv", [0, 0, 0, 0]), 4, f"{label} / UV {side}")
                if side in {"up", "down"}:
                    x, y, X, Y = X, Y, x, y
                entry = {"uv": [x, y], "uv_size": [X - x, Y - y]}
                rotation = face.get("rotation", 0)
                if not is_number(rotation) or rotation % 90:
                    raise FormatError(tr("Face {0} needs UV rotation in 90° steps.").format(label))
                texture = tex_index(face.get("texture", 0))
                cube["uv"][side] = entry
                if texture is not None:
                    bindings.append((entry, texture, int(rotation) % 360))
                elif rotation % 360:
                    all_skipped.add(tr("Untextured UV"))
        if parent is None:
            parent = add_bone(label, center, [0, 0, 0], allow_root=False)
        by_name[parent].setdefault("cubes", []).append(cube)

    def visit(nodes, parent=None, depth=0):
        if depth > 64:
            raise FormatError(tr("Groups nested beyond 64 levels."))
        for node in nodes:
            if type(node) is int and 0 <= node < len(by_index):
                node = by_index[node]
            if isinstance(node, str) and node in elements:
                add_element(node, parent)
                continue
            if isinstance(node, str) and node in modern_groups:
                node = {"uuid": node}
            if not isinstance(node, dict):
                raise FormatError(tr("Group refers to missing element {0}.").format(node))
            ident = node.get("uuid")
            if isinstance(ident, str):
                if ident in visited_groups:
                    raise FormatError(tr("Group repeated in hierarchy."))
                visited_groups.add(ident)
            spec = {**modern_groups.get(ident, {}), **node}
            children = spec.get("children", [])
            if not isinstance(children, list):
                raise FormatError(tr("Invalid group children list."))
            origin = vector(spec.get("origin", [0, 0, 0]), 3, tr("Group / origin"))
            rotation = vector(spec.get("rotation", [0, 0, 0]), 3, tr("Group / rotation"))
            group = add_bone(spec.get("name"), origin, rotation, parent)
            if "origin" not in spec and not any(rotation) and group not in HANDS and group != "camera":
                inferred_pivots.add(group)
            visit(children, group, depth + 1)

    visit(outliner)
    for ident in elements:
        if ident not in visited_elements:
            add_element(ident, None)
    if inferred_pivots:
        tree_bounds = {}
        for bone in reversed(bones):
            name, parent = bone["name"], bone.get("parent")
            points = tree_bounds.pop(name, [])
            for cube in bone.get("cubes", []):
                points.extend((cube["origin"], [a + b for a, b in zip(cube["origin"], cube["size"])]))
            if not points or name in HANDS:
                continue
            lower = [min(point[i] for point in points) for i in range(3)]
            upper = [max(point[i] for point in points) for i in range(3)]
            if name in inferred_pivots:
                bone["pivot"] = [(a + b) / 2 for a, b in zip(lower, upper)]
            if parent:
                tree_bounds.setdefault(parent, []).extend((lower, upper))
    cubes = [cube for bone in bones for cube in bone.get("cubes", [])]
    if not cubes:
        raise FormatError(tr("No cubes to rig in selected model."))
    png, dimensions, texture_note = prepare_texture(texture_specs, dimensions, bindings, path)
    center_y = (min(cube["origin"][1] for cube in cubes)
                + max(cube["origin"][1] + cube["size"][1] for cube in cubes)) / 32
    extent = max(1, max(
        max(cube["origin"][i] + cube["size"][i] for cube in cubes) - min(cube["origin"][i] for cube in cubes)
        for i in range(3)
    ) / 16 * 1.5)
    label = project.get("model_identifier") or project.get("geometry_name") or path.stem
    clean_name = re.sub(r"[^a-z0-9_.-]", "_", str(label).lower()).removeprefix("geometry.")
    description = {
        "identifier": f"geometry.{clean_name or 'model'}",
        "texture_width": dimensions[0], "texture_height": dimensions[1],
        "visible_bounds_width": extent, "visible_bounds_height": extent,
        "visible_bounds_offset": [0, center_y, 0],
    }
    notes = []
    if texture_note:
        notes.append(texture_note)
    if all_skipped:
        notes.append(tr("Skipped elements — ") + ", ".join(sorted(map(str, all_skipped))))
    if project.get("animations"):
        notes.append(tr("Project clips are skipped. Create an Action to animate."))
    geometry = {"format_version": "1.12.0", "minecraft:geometry": [{
        "description": description, "bones": bones,
    }]}
    return geometry, png, notes


def normalized_geometry(entry, identifier):
    if not isinstance(entry, dict):
        raise FormatError(tr("Geometry must be a JSON object."))
    description = entry.setdefault("description", {})
    if not isinstance(description, dict):
        raise FormatError(tr("Invalid JSON description."))
    description.setdefault("identifier", identifier)
    for target, sources, fallback in (
        ("texture_width", ("texturewidth", "texture_width"), 64),
        ("texture_height", ("textureheight", "texture_height"), 64),
        ("visible_bounds_width", ("visible_bounds_width",), 2),
        ("visible_bounds_height", ("visible_bounds_height",), 2),
        ("visible_bounds_offset", ("visible_bounds_offset",), [0, 0, 0]),
    ):
        description.setdefault(target, next((entry[key] for key in sources if key in entry), fallback))
    if isinstance(entry.get("bones"), list):
        for bone in entry["bones"]:
            if not isinstance(bone, dict) or not isinstance(bone.get("cubes"), list):
                continue
            for cube in bone["cubes"]:
                if isinstance(cube, dict):
                    for key in ("mirror", "inflate"):
                        if key in bone:
                            cube.setdefault(key, bone[key])
    return entry


def load_model(path, geometry_index):
    data = read_json(path, relaxed=True)
    entries = data.get("minecraft:geometry")
    if isinstance(entries, dict):
        entries = [entries]
    if entries is None:
        legacy = [(key, value) for key, value in data.items() if key.startswith("geometry.") and isinstance(value, dict)]
        entries = [normalized_geometry(entry, name) for name, entry in legacy] if legacy else None
    if entries is None and isinstance(data.get("bones"), list):
        # Some editors save the inner geometry record directly.
        data = {"format_version": data.get("format_version", "1.12.0"),
                "minecraft:geometry": [data]}
        entries = data["minecraft:geometry"]
    if entries is not None:
        if not isinstance(entries, list) or not entries or not all(isinstance(item, dict) for item in entries):
            raise FormatError(tr("No minecraft:geometry objects in JSON."))
        if geometry_index > len(entries):
            raise FormatError(tr("File contains {0} geometries. Choose 1–{1}.").format(len(entries), len(entries)))
        entry = normalized_geometry(entries[geometry_index - 1], f"geometry.{path.stem}")
        data["minecraft:geometry"] = [entry]
        for key in tuple(data):
            if key.startswith("geometry."):
                del data[key]
        try:
            modern = tuple(map(int, str(data.get("format_version")).split(".")))[1] >= 12
        except (IndexError, ValueError):
            modern = False
        if not modern:
            data["format_version"] = "1.12.0"
        notes = [tr("Imported geometry {0} of {1}").format(geometry_index, len(entries))] if len(entries) > 1 else []
        return data, None, notes, False
    if isinstance(data.get("meta"), dict) or (path.suffix.lower() == ".bbmodel" and "elements" in data):
        result, png, notes = convert_project(data, path)
        return result, png, notes, True
    if "elements" in data or "parent" in data:
        project, shift = java_project(data, path)
        result, png, notes = convert_project(project, path, shift)
        return result, png, notes, True
    if isinstance(data.get("model"), str):
        raise FormatError(tr("This is _display.json. Select {0} in geo_models.").format(data['model']))
    if "animations" in data:
        raise FormatError(tr("Animation JSON selected. Choose model geometry."))
    raise FormatError(tr("No geometry. Use TaCZ geo JSON, Java JSON with elements or .bbmodel."))
