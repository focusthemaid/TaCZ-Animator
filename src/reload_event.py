"""Convert per-Action insertion markers to TaCZ magazine reload timings."""

from .i18n import tr

import bpy
from bpy.props import StringProperty

from .bedrock import FormatError, is_number
from .rig import rig_from_context

MARKER = "TaCZ · Магазин вставлен"
CLIPS = {"reload_tactical", "reload_empty", "reload_tactical_xmag", "reload_empty_xmag"}


def collect_event(action, name, start, end, fps, timings):
    marker = action.pose_markers.get(MARKER)
    if marker is None:
        return
    if name not in CLIPS:
        raise FormatError(tr("Marker in {0} requires reload_tactical or reload_empty.").format(name))
    if end <= start or not start <= marker.frame <= end:
        raise FormatError(tr("{0} · frame {1} must be within {2}–{3}.").format(name, marker.frame, f'{start:g}', f'{end:g}'))
    timings[name] = (round((marker.frame - start) / fps, 7), round((end - start) / fps, 7))


def apply_timings(data, timings):
    reload = data.get("reload")
    if not isinstance(reload, dict) or reload.get("type") != "magazine":
        raise FormatError(tr("Data lacks a magazine reload."))
    script = data.get("script")
    params = data.get("script_param")
    if script and script != "tacz:xmag_reload_logic":
        raise FormatError(tr("Script {0} has custom logic. Check the data file.").format(script))
    for name, (feed, duration) in timings.items():
        kind = "empty" if name.startswith("reload_empty") else "tactical"
        prefix = "empty" if kind == "empty" else "reload"
        extended = name.endswith("_xmag")
        if not extended:
            for key, value in (("feed", feed), ("cooldown", duration)):
                section = reload.get(key)
                if not isinstance(section, dict) or not is_number(section.get(kind)):
                    raise FormatError(tr("Missing reload.{0}.{1}.").format(key, kind))
                section[kind] = value
        if script == "tacz:xmag_reload_logic":
            prefixes = [f"{prefix}_xmag_{level}" for level in range(1, 4)] if extended else [prefix]
            for field in prefixes:
                for suffix, value in (("feed", feed), ("cooldown", duration)):
                    key = f"{field}_{suffix}"
                    if not isinstance(params, dict) or not is_number(params.get(key)):
                        raise FormatError(tr("Missing script_param.{0}.").format(key))
                    params[key] = value
        elif extended:
            raise FormatError(tr("Separate _xmag events require tacz:xmag_reload_logic."))


class TACZ_OT_reload_event(bpy.types.Operator):
    bl_idname = "tacz.reload_event"
    bl_label = "Magazine inserted"
    bl_description = "Set the active Action’s refill time to this frame"
    bl_options = {"UNDO"}
    operation: StringProperty(default="SET")

    def execute(self, context):
        from .pack_export import clip_label
        rig = rig_from_context(context)
        action = rig.animation_data.action if rig and rig.animation_data else None
        if not action:
            return {"CANCELLED"}
        marker = action.pose_markers.get(MARKER)
        if self.operation == "REMOVE" and marker:
            action.pose_markers.remove(marker)
        elif self.operation == "GO" and marker:
            context.scene.frame_set(marker.frame)
        elif self.operation == "SET" and clip_label(action) in CLIPS:
            if marker is None:
                marker = action.pose_markers.new(MARKER)
            marker.frame = context.scene.frame_current
        else:
            return {"CANCELLED"}
        return {"FINISHED"}


def draw_event(layout, action, name, scene):
    marker = action.pose_markers.get(MARKER)
    if name not in CLIPS and not marker:
        return
    box = layout.box()
    box.label(text=tr("Reload event"), icon="TIME")
    if name in CLIPS:
        box.operator("tacz.reload_event", text=tr("Magazine inserted · current frame"), icon="ADD").operation = "SET"
    if marker:
        row = box.row(align=True)
        row.prop(marker, "frame", text=tr("Frame"))
        row.operator("tacz.reload_event", text=tr("Go to")).operation = "GO"
        row.operator("tacz.reload_event", text="", icon="X").operation = "REMOVE"
        start, end = action.frame_range
        if start <= marker.frame <= end and end > start:
            seconds = scene.render.fps_base / scene.render.fps
            box.label(text=tr("Insert {0} s · end {1} s").format(f'{(marker.frame - start) * seconds:.3f}', f'{(end - start) * seconds:.3f}'))
        else:
            box.label(text=tr("Check the keyframe range"), icon="ERROR")
