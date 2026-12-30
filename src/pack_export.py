"""Collect Actions for a rig and export them without leaking poses across clips."""

from .i18n import tr

import re
from math import floor
from os import replace
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory

import bpy
from bpy_extras.anim_utils import action_get_channelbag_for_slot

from .animation import (
    LOOPING, OBJECT_PATHS, PROPERTIES, RIG_ID, action_info, add_clips, animation_document, bake,
    hand_chain, make_action, pose_keys,
)
from .bedrock import HANDS, FormatError
from .ads import apply_constraints
from .reload_event import MARKER as RELOAD_MARKER, collect_event
from .pivots import SETUP
from .rig import validated_rig
from .sounds import KEY as SOUND_KEY, events

CLIP_NAME = re.compile(r"[A-Za-z0-9_.-]+\Z")
POSE_FIELDS = tuple(PROPERTIES)
DEFAULTS = {
    "location": (0, 0, 0),
    "rotation_euler": (0, 0, 0),
    "rotation_quaternion": (1, 0, 0, 0),
    "rotation_axis_angle": (0, 0, 1, 0),
    "scale": (1, 1, 1),
}
IDLE_REFERENCE = (
    ("inspect", "FIRST"), ("reload_tactical", "FIRST"), ("reload_empty", "FIRST"),
    ("inspect_empty", "FIRST"), ("draw", "LAST"), ("put_away", "FIRST"),
    ("bolt", "FIRST"), ("run_end", "LAST"),
)


def publish_files(staged, output_dir):
    """Replace a set of outputs only after every file has been generated."""
    completed = []
    with TemporaryDirectory(prefix="tacz_backup_", dir=output_dir) as folder:
        backups = Path(folder)
        try:
            for dest, candidate in staged.items():
                backup = backups / dest.name if dest.exists() else None
                if backup is not None:
                    copy2(dest, backup)
                replace(candidate, dest)
                completed.append((dest, backup))
        except OSError:
            for dest, backup in reversed(completed):
                if backup is None:
                    dest.unlink()
                else:
                    replace(backup, dest)
            raise


def clip_label(action):
    if not action:
        return ""
    return action.get("tacz_clip") or re.sub(r"[^a-z0-9_.-]+", "_", action.name.lower()).strip("_")


def animation_filename(filename):
    path = Path(filename)
    name = re.sub(r"(?i)\.json$", "", path.name)
    name = re.sub(r"(?i)(?:\.animation)+$", "", name)
    if not name or not name.strip("."):
        raise FormatError(tr("Enter a filename such as aug.animation.json."))
    return path.with_name(name + ".animation.json")


def active_slot(rig, action):
    anim = rig.animation_data
    if anim and anim.action == action and anim.action_slot:
        return anim.action_slot
    owner = rig.get(RIG_ID)
    if action.get(RIG_ID):
        if not owner or action[RIG_ID] != owner:
            return None
        handle = action.get("tacz_slot_handle")
        return next((slot for slot in action.slots if slot.handle == handle), None)
    if anim:
        for track in anim.nla_tracks:
            for strip in track.strips:
                if strip.action == action and strip.action_slot:
                    return strip.action_slot
    return next((slot for slot in action.slots
                 if slot.target_id_type == "OBJECT" and slot.name_display == rig.name), None)


def action_has_keys(action, slot):
    bag = action_get_channelbag_for_slot(action, slot)
    return bool(bag and any(
        not curve.mute and not (curve.group and curve.group.mute)
        and (curve.keyframe_points or curve.sampled_points)
        for curve in bag.fcurves
    ))


def rig_actions(rig, check_sounds=False):
    for action in bpy.data.actions:
        slot = active_slot(rig, action)
        if slot and action_has_keys(action, slot):
            yield clip_label(action), action, slot
        elif check_sounds and slot and SOUND_KEY in action and events(action):
            raise FormatError(tr("Clip {0} has audio. Add bone keys for export.").format(clip_label(action)))
        elif check_sounds and slot and action.pose_markers.get(RELOAD_MARKER):
            raise FormatError(tr("Add keys to marked clip {0}.").format(clip_label(action)))


def collect_actions(rig, all_actions, label, active_loop):
    anim = rig.animation_data
    if not all_actions and (anim is None or anim.action is None or anim.action_slot is None):
        raise FormatError(tr("Select an Action with bone keys."))
    if all_actions:
        entries = [(name, act, slot, name in LOOPING) for name, act, slot in rig_actions(rig, check_sounds=True)]
    else:
        entries = [(label, anim.action, anim.action_slot, active_loop)]
    if not entries:
        raise FormatError(tr("This rig has no keyed Actions."))
    seen = set()
    for name, action, _, _ in entries:
        if not isinstance(name, str) or not CLIP_NAME.fullmatch(name):
            raise FormatError(tr("Invalid clip name in Action {0}.").format(action.name))
        if name in seen:
            raise FormatError(tr("Two Actions export as {0}. Rename one.").format(name))
        seen.add(name)
    return entries


def pose_state(rig):
    bones = {pose.name: {prop: tuple(getattr(pose, prop)) for prop in POSE_FIELDS}
             for pose in rig.pose.bones}
    constraints = [(constraint, constraint.influence) for pose in rig.pose.bones for constraint in pose.constraints]
    return bones, constraints


def apply_pose_state(rig, state):
    bones, constraints = state
    for name, transforms in bones.items():
        pose = rig.pose.bones[name]
        for prop, value in transforms.items():
            setattr(pose, prop, value)
    for constraint, influence in constraints:
        constraint.influence = influence


def constraint_baseline(constraints, sources):
    """Use keyed grip values rather than the influence at the user's playhead."""
    paths = {c.path_from_id("influence") for c, _ in constraints}
    if not paths:
        return constraints
    references = dict(IDLE_REFERENCE)
    priority = {name: i for i, name in enumerate(("static_idle", *references))}
    values = {}
    for name, action, slot in sorted(sources, key=lambda x: (priority.get(x[0], 99), x[1].name)):
        bag = action_get_channelbag_for_slot(action, slot)
        if not bag:
            continue
        frame = action.frame_range[1 if references.get(name) == "LAST" else 0]
        for curve in bag.fcurves:
            path = curve.data_path
            if (path in paths and path not in values and not curve.mute
                    and not (curve.group and curve.group.mute)
                    and (curve.keyframe_points or curve.sampled_points)):
                values[path] = curve.evaluate(frame)
    # Unanimated constraints retain the artist's configured influence.
    return [(c, values.get(c.path_from_id("influence"), value)) for c, value in constraints]


def neutralized_state(rig, state, entries):
    bones, constraints = state
    baseline = {name: channels.copy() for name, channels in bones.items()}
    keys = set()
    for _, action, slot, _ in entries:
        bag = action_get_channelbag_for_slot(action, slot)
        if bag:
            keys.update(curve.data_path for curve in bag.fcurves if not curve.mute
                        and not (curve.group and curve.group.mute))
    for name, channels in baseline.items():
        pose = rig.pose.bones[name]
        for prop, value in DEFAULTS.items():
            if pose.path_from_id(prop) in keys:
                channels[prop] = value
    return baseline, constraints


def set_source(rig, action, slot, baseline):
    anim = rig.animation_data
    anim.action = None
    apply_pose_state(rig, baseline)
    anim.action = action
    anim.action_slot = slot


def record_idle(context, rig):
    if rig.get(SETUP):
        raise FormatError(tr("Finish pivot setup before saving the pose."))
    _, bones = validated_rig(rig)
    if any(name not in rig.pose.bones for name in HANDS):
        raise FormatError(tr("Pose recording requires lefthand_pos and righthand_pos."))
    anim = rig.animation_data_create()
    if anim.use_tweak_mode:
        raise FormatError(tr("Exit NLA tweak mode before recording."))
    matches = [(action, slot) for action in bpy.data.actions if clip_label(action) == "static_idle"
               if (slot := active_slot(rig, action)) is not None]
    if len(matches) > 1:
        raise FormatError(tr("Multiple static_idle Actions. Rename the duplicate."))
    previous_action, previous_slot = anim.action, anim.action_slot
    before = pose_state(rig)
    if matches:
        action, slot = matches[0]
        start = action.frame_range[0] if action_has_keys(action, slot) else context.scene.frame_start
        set_source(rig, action, slot, before)
    else:
        start = context.scene.frame_start
        action = make_action(rig, "static_idle")
    action.use_fake_user = True
    try:
        chain = hand_chain(bones)
        pending = list(chain)
        while pending:
            pose = rig.pose.bones[pending.pop()]
            linked = {pose.parent.name} if pose.parent else set()
            linked.update(constraint.subtarget for constraint in pose.constraints
                          if getattr(constraint, "target", None) == rig
                          and getattr(constraint, "subtarget", "") in rig.pose.bones)
            additional = linked - chain
            pending.extend(additional)
            chain.update(additional)
        for pose in rig.pose.bones:
            if pose.name in chain:
                pose_keys([pose], start)
                for constraint in pose.constraints:
                    constraint.keyframe_insert(data_path="influence", frame=start, group=pose.name)
    finally:
        if previous_action:
            set_source(rig, previous_action, previous_slot, before)


def stabilize_existing_run(animations, specs, authored):
    """Remove additive motion only from the left hand's private branch."""
    by_name = {bone["name"]: bone for bone in specs}
    children = {}
    for bone in specs:
        children.setdefault(bone.get("parent"), set()).add(bone["name"])
    name = HANDS[0]
    if name not in by_name:
        return
    branch = {name}
    while (parent := by_name[name].get("parent")) and parent in by_name:
        bone = by_name[parent]
        if (children[parent] != {name} or bone.get("cubes") or bone.get("locators")
                or not bone.get("parent") or parent in branch or parent == HANDS[1]):
            break
        branch.add(parent)
        name = parent
    for label in ("run_start", "run", "run_hold", "run_end"):
        clip = animations.get(label)
        if label in authored or not isinstance(clip, dict):
            continue
        bones = clip.get("bones")
        if isinstance(bones, dict):
            for key in branch:
                bones.pop(key, None)


def export_actions(context, rig, output, all_actions, label, loop, merge, divisions, auto_idle, hand_skin="AUTO",
                   timings=None, stabilize_run=False):
    if rig.get(SETUP):
        raise FormatError(tr("Apply or cancel pivot changes before export."))
    entries = collect_actions(rig, all_actions, label, loop)
    anim = rig.animation_data_create()
    if anim.use_tweak_mode:
        raise FormatError(tr("Exit NLA tweak mode before export."))
    document = animation_document(output, merge)
    existing_idle = document["animations"].get("static_idle")
    _, specs = validated_rig(rig)
    scene = context.scene
    action_before, slot_before, nla_before = anim.action, anim.action_slot, anim.use_nla
    frame_before = scene.frame_current, scene.frame_subframe
    pose_before = pose_state(rig)
    keyed_object_paths = {curve.data_path for _, action, slot, _ in entries
                          if (bag := action_get_channelbag_for_slot(action, slot))
                          for curve in bag.fcurves if curve.data_path in OBJECT_PATHS
                          and not curve.mute and not (curve.group and curve.group.mute)}
    object_before = {key: tuple(getattr(rig, key)) for key in keyed_object_paths}

    def select_clip(action, slot):
        if object_before:
            anim.action = None
        for key, value in object_before.items():
            setattr(rig, key, value)
        set_source(rig, action, slot, base)

    initial = pose_before[0], constraint_baseline(pose_before[1], rig_actions(rig))
    base = neutralized_state(rig, initial, entries) if all_actions else initial
    clips = {}
    created_idle = False
    idle_entries = [item for item in entries if item[0] == "static_idle"]
    regular = [item for item in entries if item[0] != "static_idle"]
    try:
        anim.use_nla = False
        for name, action, slot, repeat in idle_entries:
            select_clip(action, slot)
            clips[name] = bake(context, rig, divisions, repeat, name, hand_skin=hand_skin)
            if all_actions:
                _, _, start, _, _ = action_info(rig, specs, divisions)
                whole = floor(start)
                scene.frame_set(whole, subframe=start - whole)
                base = pose_state(rig)
        if all_actions and auto_idle and not idle_entries and not (
            isinstance(existing_idle, dict) and existing_idle.get("bones")
        ):
            by_name = {item[0]: item for item in regular}
            candidate = next(((by_name[name], still) for name, still in IDLE_REFERENCE if name in by_name), None)
            if candidate:
                (_, action, slot, _), still = candidate
                select_clip(action, slot)
                clips["static_idle"] = bake(context, rig, divisions, True, "static_idle", still=still,
                                            hand_skin=hand_skin)
                _, _, start, end, _ = action_info(rig, specs, divisions)
                grip_frame = end if still == "LAST" else start
                whole = floor(grip_frame)
                scene.frame_set(whole, subframe=grip_frame - whole)
                base = pose_state(rig)
                created_idle = True
        for name, action, slot, repeat in regular:
            select_clip(action, slot)
            if timings is not None and action.pose_markers.get(RELOAD_MARKER):
                _, _, start, end, _ = action_info(rig, specs, divisions)
                collect_event(action, name, start, end, scene.render.fps / scene.render.fps_base, timings)
            clips[name] = bake(context, rig, divisions, repeat, name, hand_skin=hand_skin)
    finally:
        if object_before:
            anim.action = None
        for key, value in object_before.items():
            setattr(rig, key, value)
        anim.action = action_before
        if slot_before is not None:
            anim.action_slot = slot_before
        anim.use_nla = nla_before
        scene.frame_set(frame_before[0], subframe=frame_before[1])
        apply_pose_state(rig, pose_before)
    apply_constraints(rig, document, clips)
    if merge and stabilize_run and "static_idle" in clips:
        stabilize_existing_run(document["animations"], specs, clips)
    add_clips(document, clips)
    has_idle = bool(isinstance(document["animations"].get("static_idle"), dict)
                    and document["animations"]["static_idle"].get("bones"))
    return document, len(clips), created_idle, has_idle
