"""Bake Blender Actions to TaCZ animation clips."""

from .i18n import tr

from math import degrees, floor
from uuid import uuid4

import bpy
from bpy_extras.anim_utils import action_get_channelbag_for_slot
from mathutils import Euler, Matrix, Vector

from .bedrock import CAMERA, HANDS, FormatError, read_json, write_json
from .pivots import SETUP
from .sounds import KEY as SOUND_KEY, export_events
from .viewmodel import viewmodel_camera
from .rig import (
    JAVA_TO_BLENDER, checked_trs, detached_hands, editor_offsets, hand_preview_offsets, rest_matrices, rest_rotation,
    to_bedrock, validated_rig,
)


PROPERTIES = {
    "location": "position",
    "rotation_euler": "rotation",
    "rotation_quaternion": "rotation",
    "rotation_axis_angle": "rotation",
    "scale": "scale",
}
NEUTRAL = {"position": [0, 0, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1]}
OBJECT_PATHS = set(PROPERTIES) | {"delta_location", "delta_rotation_euler",
                                  "delta_rotation_quaternion", "delta_scale"}
LOOPING = {"static_idle", "run", "walk_aiming", "walk_forward", "walk_sideway", "walk_backward"}
HAND_POSE_CLIPS = {"static_idle", "draw", "put_away", "inspect", "inspect_empty",
                   "reload_empty", "reload_tactical", "bolt"}
SELECTOR_LAYERS = {"static_auto", "static_semi", "static_burst"}
RIG_ID = "tacz_action_owner"


def pose_keys(bones, frame):
    for pose in bones:
        rotation_property = {
            "QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle",
        }.get(pose.rotation_mode, "rotation_euler")
        properties = (rotation_property,) if pose.name == CAMERA else ("location", rotation_property, "scale")
        for prop in properties:
            pose.keyframe_insert(data_path=prop, frame=frame, group=pose.name)


def make_action(rig, label):
    action = bpy.data.actions.new(f"{rig.name} · {label}")
    action["tacz_clip"] = label
    action.use_fake_user = True
    anim = rig.animation_data_create()
    anim.action = action
    anim.action_slot = action.slots.new("OBJECT", rig.name)
    if RIG_ID not in rig:
        rig[RIG_ID] = uuid4().hex
    action[RIG_ID] = rig[RIG_ID]
    action["tacz_slot_handle"] = anim.action_slot.handle
    return action


def hand_chain(specs):
    parents = {bone["name"]: bone.get("parent") for bone in specs}
    chain = set()
    for hand in HANDS:
        name = hand if hand in parents else None
        while name is not None and name not in chain:
            chain.add(name)
            name = parents[name]
    return chain


def demo_actions(rig, scene):
    frame = scene.frame_start
    interval = round(scene.render.fps / scene.render.fps_base)
    root = rig.pose.bones["root"]
    make_action(rig, "static_idle")
    for bone in (rig.pose.bones["lefthand_pos"], rig.pose.bones["righthand_pos"]):
        pose_keys([bone], frame)
    make_action(rig, "inspect")
    for offset, amount in ((0, 0), (round(interval * 0.5), 1),
                           (interval, -0.5), (round(interval * 1.5), 0)):
        root.rotation_quaternion = Euler((0.13 * amount, -0.22 * amount, 0.35 * amount), "XYZ").to_quaternion()
        root.location = (0.07 * amount, 0, -0.05 * abs(amount))
        pose_keys([root], frame + offset)
    scene.frame_set(frame)
    action = rig.animation_data.action
    scene.use_preview_range = True
    scene.frame_preview_start = frame
    scene.frame_preview_end = round(action.frame_range[1])


def action_info(rig, bones, divisions):
    anim = rig.animation_data
    if not anim or not anim.action or not anim.action_slot:
        raise FormatError(tr("Select an Action with bone keys."))
    if anim.use_tweak_mode:
        raise FormatError(tr("Exit NLA tweak mode before export."))
    action = anim.action
    if rig.data.pose_position != "POSE":
        raise FormatError(tr("Switch the armature to Pose Position before export."))
    bag = action_get_channelbag_for_slot(action, anim.action_slot)
    if bag is None:
        raise FormatError(tr("The active Action has no keys."))

    path_map = {
        rig.pose.bones[bone["name"]].path_from_id(prop): (bone["name"], channel)
        for bone in bones for prop, channel in PROPERTIES.items()
    }
    for pose in rig.pose.bones:
        if pose.bone.get("tacz_lookat_helper"):
            for prop in PROPERTIES:
                path_map[pose.path_from_id(prop)] = (CAMERA, "rotation")
    channels, landmarks, placement = set(), set(), set()
    for curve in bag.fcurves:
        if curve.mute or (curve.group and curve.group.mute):
            continue
        if curve.data_path in OBJECT_PATHS:
            points = curve.keyframe_points or curve.sampled_points
            if not points and not curve.modifiers:
                continue
            # A stationary object key from Auto Key must not extend a bone clip.
            if not curve.modifiers and not curve.sampled_points and curve.extrapolation == "CONSTANT" and all(
                k.co.y == points[0].co.y and
                (i == len(points)-1 or k.interpolation != "BEZIER" or k.handle_right.y == k.co.y) and
                (not i or points[i-1].interpolation != "BEZIER" or k.handle_left.y == k.co.y)
                for i, k in enumerate(points)
            ):
                placement.update(k.co.x for k in points)
                continue
            channels.add((None, "object"))
        if curve.data_path in path_map:
            channels.add(path_map[curve.data_path])
        landmarks.update(key.co.x for key in curve.keyframe_points)
        landmarks.update(key.co.x for key in curve.sampled_points)
    if not landmarks and placement:
        landmarks = placement
        channels.add((None, "placement"))
    if not landmarks:
        raise FormatError(tr("The active Action has no keys."))

    start, end = action.frame_range if action.use_frame_range else (min(landmarks), max(landmarks))
    intervals = int((end - start) * divisions)
    if intervals + len(landmarks) > 16000 or intervals * len(bones) > 1_000_000:
        raise FormatError(tr("Bake range too large. Shorten the Action or lower the sample rate."))
    frames = {start, end}
    frames.update(start + i / divisions for i in range(1, intervals + 1))
    frames.update(point for point in landmarks if start <= point <= end)
    return anim, channels, start, end, sorted(frames)


def sample_frames(anim, frames):
    """Evaluate both sides of Constant boundaries at the exact same scene time."""
    action, slot = anim.action, anim.action_slot
    bag = action_get_channelbag_for_slot(action, slot)
    jumps = {}
    for curve_index, curve in enumerate(bag.fcurves):
        if curve.mute or (curve.group and curve.group.mute):
            continue
        keys = curve.keyframe_points
        for index in range(1, len(keys)):
            left, right = keys[index - 1], keys[index]
            if left.interpolation == "CONSTANT" and left.co.y != right.co.y:
                if frames[0] < right.co.x <= frames[-1]:
                    jumps.setdefault(right.co.x, []).append((curve_index, index, left.co.y, right.co.y))
    temporary = None
    try:
        for frame in frames:
            if frame in jumps:
                # Only change the stepped components. Evaluate the full dependency
                # graph so constraints, camera and pivot corrections see the jump.
                if temporary is None:
                    temporary = action.copy()
                    temp_slot = next(item for item in temporary.slots if item.handle == slot.handle)
                    curves = action_get_channelbag_for_slot(temporary, temp_slot).fcurves
                for curve_index, index, before, _ in jumps[frame]:
                    curves[curve_index].keyframe_points[index].co.y = before
                temporary.update_tag()
                anim.action = temporary
                anim.action_slot = temp_slot
                yield frame, True
                anim.action = action
                anim.action_slot = slot
                for curve_index, index, _, after in jumps[frame]:
                    curves[curve_index].keyframe_points[index].co.y = after
            yield frame, False
    finally:
        if temporary is not None:
            if anim.action == temporary:
                anim.action = action
                anim.action_slot = slot
            bpy.data.actions.remove(temporary)


def interpolation_keys(values):
    result = {}
    for time, value in values.items():
        if time.startswith("pre:"):
            continue
        before = values.get("pre:" + time, value)
        result[time] = {"pre": before, "post": value} if before != value else value
    return result


def local_transform(bone, inverse_rest):
    if not bone.constraints:
        if bone.rotation_mode == "QUATERNION":
            rotation = bone.rotation_quaternion.normalized().to_matrix()
        elif bone.rotation_mode == "AXIS_ANGLE":
            angle, x, y, z = bone.rotation_axis_angle
            rotation = Matrix.Rotation(angle, 3, (x, y, z))
        else:
            rotation = bone.rotation_euler.to_matrix()
        return bone.location, rotation, bone.scale
    try:
        local = bone.parent.matrix.inverted() @ bone.matrix if bone.parent else bone.matrix
        delta = inverse_rest @ local
    except ValueError as error:
        raise FormatError(tr("Cannot evaluate {0} with zero parent scale.").format(bone.name)) from error
    loc, quat, scale = checked_trs(bone.name, delta)
    return loc, quat.to_matrix(), scale


def detached_motion(evaluated, pose, parent_name, inverse_source, to_source):
    world = pose.matrix @ to_source[pose.name]
    if parent_name:
        parent_world = evaluated.pose.bones[parent_name].matrix @ to_source[parent_name]
        try:
            world = parent_world.inverted() @ world
        except ValueError as error:
            raise FormatError(tr("The in-game parent of arm {0} has zero scale.").format(pose.name)) from error
    loc, quat, scale = checked_trs(pose.name, inverse_source @ world)
    return loc, quat.to_matrix(), scale


def shoot_channel(name, key, values):
    """TaCZ adds positions and Euler angles, and multiplies scale on the mixed layer."""
    origin = next(iter(values.values()))
    if all(value == origin for value in values.values()):
        return {}
    relative = {}
    for time, value in values.items():
        if key == "scale":
            if any(start == 0 and current != 0 for current, start in zip(value, origin)):
                raise FormatError(tr("shoot · {0} has zero scale on the first frame. Set an initial pose.").format(name))
            delta = [current / start if start else 1 for current, start in zip(value, origin)]
        else:
            delta = [current - start for current, start in zip(value, origin)]
        relative[time] = [round(component, 5) or 0 for component in delta]
    return relative


def bake(context, rig, divisions, loop, clip_name="", still=None, hand_skin="AUTO"):
    if rig.get(SETUP):
        raise FormatError(tr("Apply or cancel pivot changes before export."))
    _, bones = validated_rig(rig)
    has_target = any(b.get("tacz_lookat_helper") for b in rig.data.bones)
    camera = viewmodel_camera(rig) if has_target else None
    if has_target and (not camera or not camera.constraints.get("TaCZ · LookAt Track")):
        raise FormatError(tr("Restore the camera with Add camera_eye before export."))
    if camera:
        camera_base = camera.matrix_basis.to_quaternion().to_matrix().transposed()
    if clip_name == "shoot":
        divisions = max(2, divisions)
        loop = False
    anim, channels, start, end, frames = action_info(rig, bones, divisions)
    # TaCZ holds the selector layer additively over the current animation.
    # Full-pose keys here would apply the arms and magazine a second time.
    selector_only = clip_name in SELECTOR_LAYERS and any(name == "selector" for name, _ in channels)
    object_motion = (None, "object") in channels
    object_start = start
    roots = {b["name"] for b in bones if not b.get("parent") and b["name"] != CAMERA}
    hand_bones = hand_chain(bones)
    required = hand_bones if clip_name in HAND_POSE_CLIPS else set()
    if still is not None:
        start = end = end if still == "LAST" else start
        frames = [start]
    scene = context.scene
    fps = scene.render.fps / scene.render.fps_base
    stored_frame = scene.frame_current, scene.frame_subframe
    stored_nla = anim.use_nla
    inverses, rotations = {}, {}
    samples, previous_euler = {}, {}
    offsets = editor_offsets(rig)
    preview_offsets = hand_preview_offsets(context, rig, bones, hand_skin)
    released = detached_hands(rig)
    initial_hand_pose = {}
    moving_hands = set()
    source_rest = rest_matrices(bones) if released else {}
    source_parents, source_inverse, to_source = {}, {}, {}
    blender_to_java = JAVA_TO_BLENDER.transposed()
    for spec in bones:
        name = spec["name"]
        if selector_only and name != "selector":
            continue
        rest = rig.data.bones[name].matrix_local
        parent = rig.data.bones[name].parent
        inverses[name] = (parent.matrix_local.inverted() @ rest if parent else rest).inverted()
        if name in released:
            source_parent = spec.get("parent")
            source_parents[name] = source_parent
            source_local = source_rest[name]
            if source_parent:
                source_local = source_rest[source_parent].inverted() @ source_local
            source_inverse[name] = source_local.inverted()
            for key in (name, source_parent):
                if key:
                    to_source[key] = Matrix.Translation(-offsets[key]) if key in offsets else Matrix.Identity(4)
        rotations[name] = rest_rotation(spec.get("rotation", [0, 0, 0]))
        samples[name] = {key: {} for key in NEUTRAL}

    sampling = sample_frames(anim, frames)
    try:
        anim.use_nla = False
        if object_motion:
            scene.frame_set(floor(object_start), subframe=object_start - floor(object_start))
            reference = rig.evaluated_get(context.evaluated_depsgraph_get()).matrix_basis.copy()
            try:
                inverse_object = reference.inverted()
            except ValueError as error:
                raise FormatError(tr("Zero armature scale at the start of {0}.").format(anim.action.name)) from error
        for frame, before_jump in sampling:
            whole = floor(frame)
            scene.frame_set(whole, subframe=frame - whole)
            depsgraph = context.evaluated_depsgraph_get()
            evaluated = rig.evaluated_get(depsgraph)
            motion = None
            if object_motion and evaluated.matrix_basis != reference:
                motion = inverse_object @ evaluated.matrix_basis
            time = f"{(frame - start) / fps:.7f}".rstrip("0").rstrip(".") or "0"
            if before_jump:
                time = "pre:" + time
            for name in samples:
                pose = evaluated.pose.bones[name]
                if motion is not None and name in roots:
                    # Fold the armature delta into each game root exactly once.
                    # Local child transforms, including detached hands, cancel it.
                    matrix = motion @ pose.matrix
                    if name in released:
                        matrix = source_inverse[name] @ matrix @ to_source[name]
                    else:
                        matrix = inverses[name] @ matrix
                    loc, quat, scale = checked_trs(name, matrix)
                    rot = quat.to_matrix()
                elif name in released:
                    if clip_name == "shoot":
                        basis = pose.matrix_basis
                        initial = initial_hand_pose.setdefault(name, basis.copy())
                        if any(abs(a - b) > 1e-6 for row, ref in zip(basis, initial)
                               for a, b in zip(row, ref)):
                            moving_hands.add(name)
                    loc, rot, scale = detached_motion(evaluated, pose, source_parents[name],
                                                      source_inverse[name], to_source)
                else:
                    loc, rot, scale = local_transform(pose, inverses[name])
                if name not in released and name in offsets:
                    offset = offsets[name]
                    scaled = Vector(tuple(a * b for a, b in zip(scale, offset)))
                    # TaCZ uses the source pivot instead of the editor offset.
                    loc = loc + offset - rot @ scaled
                if name == CAMERA:
                    if camera:
                        view = camera.evaluated_get(depsgraph)
                        local = evaluated.matrix_world.inverted() @ view.matrix_world
                        rot = camera_base @ local.to_quaternion().to_matrix()
                    # The game's view matrix rotates the scene in the opposite direction
                    # to the Blender camera. Its camera listener also flips the roll.
                    inv = rot.transposed()
                    prev = previous_euler.get(name)
                    euler = inv.to_euler("XYZ", prev) if prev is not None else inv.to_euler("XYZ")
                    previous_euler[name] = euler
                    samples[name]["rotation"][time] = [round(degrees(v), 5) or 0
                                                       for v in (euler.x, euler.y, -euler.z)]
                    continue
                if name in preview_offsets:
                    offset = preview_offsets[name]
                    scaled = Vector(tuple(a * b for a, b in zip(scale, offset)))
                    # Preserve the authored preview's hand placement when the
                    # game substitutes its actual player arm for that mesh.
                    loc = loc + rot @ scaled
                br = blender_to_java @ rot @ JAVA_TO_BLENDER
                prev = previous_euler.get(name)
                euler = br.to_euler("XYZ", prev) if prev is not None else br.to_euler("XYZ")
                previous_euler[name] = euler
                values = {
                    "position": to_bedrock(rotations[name] @ loc),
                    "rotation": tuple(map(degrees, euler)),
                    "scale": (scale.x, scale.z, scale.y),
                }
                for key, value in values.items():
                    samples[name][key][time] = [round(v, 5) or 0 for v in value]
    finally:
        sampling.close()
        anim.use_nla = stored_nla
        scene.frame_set(stored_frame[0], subframe=stored_frame[1])

    tracks = {}
    has_length = False
    for name, transforms in samples.items():
        for key, values in transforms.items():
            if not values:
                continue
            first = next(iter(values.values()))
            keyed = (name, key) in channels
            if clip_name == "shoot":
                # Detached hands with no authored motion should follow the game hierarchy.
                if name in released and name not in moving_hands:
                    continue
                relative = shoot_channel(name, key, values)
                if relative:
                    tracks.setdefault(name, {})[key] = interpolation_keys(relative)
                    has_length = True
                continue
            if all(value == first for value in values.values()):
                if keyed or name in required or first != NEUTRAL[key]:
                    tracks.setdefault(name, {})[key] = first
            else:
                has_length = True
                tracks.setdefault(name, {})[key] = interpolation_keys(values)
    if not tracks and (clip_name == "shoot" or object_motion or (None, "placement") in channels):
        # A stationary clip can still carry timed effects in a merged document.
        neutral_bone = "root" if "root" in samples else next(iter(samples))
        tracks[neutral_bone] = {"rotation": [0, 0, 0]}
    if not tracks:
        raise FormatError(tr("No bone location, rotation or scale keys."))

    duration = round((end - start) / fps, 7)
    if duration and not has_length:
        name = next(iter(tracks))
        key = next(iter(tracks[name]))
        tracks[name][key] = {"0": tracks[name][key], list(samples[name][key])[-1]: tracks[name][key]}
    clip = {"loop": loop, "animation_length": duration, "bones": tracks}
    if still is None and SOUND_KEY in anim.action:
        clip["sound_effects"] = export_events(anim.action, start, end, fps)
    return clip


def animation_document(path, merge):
    root = {"format_version": "1.8.0", "animations": {}}
    if merge and path.is_file():
        root = read_json(path, relaxed=True)
        if not isinstance(root.get("animations"), dict):
            raise FormatError(tr("Missing animations object in existing file."))
    return root


def add_clips(root, clips):
    for name, clip in clips.items():
        existing = root["animations"].get(name, {})
        if not isinstance(existing, dict):
            raise FormatError(tr("Existing clip {0} must be an object.").format(name))
        root["animations"][name] = {**existing, **clip}
        if clip.get("sound_effects") == {}:
            root["animations"][name].pop("sound_effects", None)


def export_clip(path, name, clip, merge):
    root = animation_document(path, merge)
    add_clips(root, {name: clip})
    write_json(path, root)
