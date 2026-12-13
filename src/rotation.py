"""Convert existing pose-bone rotation tracks to Blender quaternions."""

from .i18n import tr

from math import ceil, floor

from bpy_extras.anim_utils import action_get_channelbag_for_slot
from mathutils import Euler, Quaternion, Vector

from .bedrock import FormatError
from .pack_export import rig_actions


def _rotation(mode, values):
    if mode == "AXIS_ANGLE":
        angle, *axis = values
        direction = Vector(axis)
        return Quaternion(direction, angle) if direction.length else Quaternion()
    return Euler(values, mode).to_quaternion()


def _converted_keys(curves, mode, defaults, start, end):
    times = {start, end}
    times.update(range(ceil(start), floor(end) + 1))
    for curve in curves:
        points = list(curve.keyframe_points)
        times.update(key.co.x for key in points)
        times.update(key.co.x for key in curve.sampled_points)
        for previous, following in zip(points, points[1:]):
            if previous.interpolation == "CONSTANT":
                distance = following.co.x - previous.co.x
                times.add(following.co.x - min(0.001, distance * 0.1))
    curve_by_axis = {curve.array_index: curve for curve in curves}
    keys = []
    previous = None
    for frame in sorted(times):
        components = [curve_by_axis[i].evaluate(frame) if i in curve_by_axis else fallback
                      for i, fallback in enumerate(defaults)]
        quat = _rotation(mode, components)
        if previous is not None:
            quat.make_compatible(previous)
        keys.append((frame, tuple(quat)))
        previous = quat
    return keys


def convert_quaternion(rig):
    modes = {pose.name: pose.rotation_mode for pose in rig.pose.bones if pose.rotation_mode != "QUATERNION"}
    if not modes:
        return 0
    anim = rig.animation_data
    if anim and anim.use_tweak_mode:
        raise FormatError(tr("Exit NLA tweak mode before conversion."))
    needed = {}
    saved = {}
    for name, mode in modes.items():
        pose = rig.pose.bones[name]
        old_property = "rotation_axis_angle" if mode == "AXIS_ANGLE" else "rotation_euler"
        defaults = tuple(getattr(pose, old_property))
        needed[pose.path_from_id(old_property)] = (pose, mode, defaults)
        saved[name] = _rotation(mode, defaults)

    plans = []
    limit = 500_000
    for _, action, slot in rig_actions(rig):
        bag = action_get_channelbag_for_slot(action, slot)
        sources = {}
        for curve in bag.fcurves:
            if curve.data_path in needed and not curve.mute and not (curve.group and curve.group.mute):
                sources.setdefault(curve.data_path, []).append(curve)
        if not sources:
            continue
        if any(user != rig for user in slot.users()):
            raise FormatError(tr("Action {0} uses another object. Duplicate it for this rig.").format(action.name))
        start, end = action.frame_range
        for path, curves in sources.items():
            pose, mode, defaults = needed[path]
            if end - start + 2 > limit:
                raise FormatError(tr("Too many frames. Shorten the Action range."))
            new_path = pose.path_from_id("rotation_quaternion")
            keys = _converted_keys(curves, mode, defaults, start, end)
            limit -= len(keys)
            if limit < 0:
                raise FormatError(tr("Too many frames. Shorten the Action range."))
            replace = [curve for curve in bag.fcurves if curve.data_path in {path, new_path}]
            plans.append((bag, new_path, replace, curves[0].group, keys))

    for bag, path, old, group, keys in plans:
        for curve in old:
            bag.fcurves.remove(curve)
        for axis in range(4):
            curve = bag.fcurves.new(data_path=path, index=axis)
            if group:
                curve.group = group
            curve.keyframe_points.add(len(keys))
            curve.keyframe_points.foreach_set("co", [value for frame, quat in keys for value in (frame, quat[axis])])
            for point in curve.keyframe_points:
                point.interpolation = "LINEAR"
            curve.update()
    for name, rotation in saved.items():
        pose = rig.pose.bones[name]
        pose.rotation_mode = "QUATERNION"
        pose.rotation_quaternion = rotation
    return len(modes)
