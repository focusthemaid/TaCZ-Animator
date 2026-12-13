"""Per-Action sound cues, in Blender frames until exported."""

from .i18n import tr

import json
from pathlib import Path
from math import floor
import re

import bpy
from bpy.props import FloatProperty, IntProperty, StringProperty

from .bedrock import FormatError
from .rig import rig_from_context

KEY = "tacz_sound_events"
SOUND_ID = re.compile(r"(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+")
_device = None
_handles = []
_previous = None


def current_action(context):
    rig = rig_from_context(context)
    if rig and rig.animation_data:
        return rig.animation_data.action


def events(action):
    return json.loads(action.get(KEY, "[]"))


def resource_id(path):
    parts = Path(bpy.path.abspath(path)).with_suffix("").parts
    for i in range(len(parts) - 2, 0, -1):
        if parts[i] in {"sounds", "tacz_sounds"} and re.fullmatch(r"[a-z0-9_.-]+", parts[i - 1]):
            return parts[i - 1] + ":" + "/".join(parts[i + 1:])
    return parts[-1] if parts else ""


def validate_id(effect):
    if (not SOUND_ID.fullmatch(effect) or effect.endswith(".ogg")
            or any(part in {"", ".", ".."} for part in effect.rsplit(":", 1)[-1].split("/"))):
        raise FormatError(tr("Enter an effect like aa12_inspect_magout or mypack:items/click without .ogg."))


def save_events(action, items):
    items.sort(key=lambda item: item["frame"])
    if len({item["frame"] for item in items}) != len(items):
        raise FormatError(tr("Frame already has audio. Choose another."))
    action[KEY] = json.dumps(items, ensure_ascii=False, allow_nan=False)


def export_events(action, start, end, fps):
    result = {}
    for item in events(action):
        frame = item["frame"]
        validate_id(item["effect"])
        if not start <= frame <= end:
            raise FormatError(tr("{0} · sound at {1} outside clip {2}–{3}.").format(action.name, f'{frame:g}', f'{start:g}', f'{end:g}'))
        time = f"{(frame - start) / fps:.7f}".rstrip("0").rstrip(".") or "0"
        if time in result:
            raise FormatError(tr("{0} · two cues at {1} s.").format(action.name, time))
        result[time] = {"effect": item["effect"]}
    return result


def play(path):
    global _device
    import aud
    filename = bpy.path.abspath(path)
    if not Path(filename).is_file():
        raise FormatError(tr("Preview file missing. Check OGG path."))
    if _device is None:
        _device = aud.Device()
    _handles[:] = [handle for handle in _handles if handle.status]
    _handles.append(_device.play(aud.Sound(filename)))


@bpy.app.handlers.persistent
def stop_preview(*args):
    global _previous
    _previous = None
    for handle in _handles:
        handle.stop()
    _handles.clear()


@bpy.app.handlers.persistent
def preview_frame(scene, depsgraph=None):
    global _previous
    context = bpy.context
    if not context.screen or not context.screen.is_animation_playing or scene != context.scene:
        return
    action = current_action(context)
    if not action or not scene.tacz_preview_audio or KEY not in action:
        _previous = None
        return
    frame = scene.frame_current + scene.frame_subframe
    previous = frame - 1
    if _previous and _previous[0] == action.as_pointer() and _previous[1] <= frame:
        previous = _previous[1]
    _previous = (action.as_pointer(), frame)
    for item in events(action):
        if (item["path"] or item.get("entry")) and previous < item["frame"] <= frame:
            try:
                from .sound_browser import audio_file
                play(item["path"] or audio_file(scene, item["entry"]))
            except Exception as error:
                print(f"TaCZ · {item['effect']} · {error}")


def register_preview():
    bpy.types.Scene.tacz_preview_audio = bpy.props.BoolProperty(name=tr("Audio during playback"), default=True)
    bpy.app.handlers.frame_change_post.append(preview_frame)
    bpy.app.handlers.animation_playback_post.append(stop_preview)


def unregister_preview():
    global _device
    bpy.app.handlers.frame_change_post.remove(preview_frame)
    bpy.app.handlers.animation_playback_post.remove(stop_preview)
    stop_preview()
    _device = None
    del bpy.types.Scene.tacz_preview_audio


class SoundOperator:
    @classmethod
    def poll(cls, context):
        return current_action(context) is not None


class TACZ_OT_sound_edit(SoundOperator, bpy.types.Operator):
    bl_idname = "tacz.sound_edit"
    bl_label = "Clip sound"
    bl_options = {"UNDO"}

    index: IntProperty(default=-1, options={"SKIP_SAVE"})
    frame: FloatProperty(name="Frame", precision=3, options={"SKIP_SAVE"})
    effect: StringProperty(name="Name (effect)", description="JSON effect value. Leave blank to use file path", options={"SKIP_SAVE"})
    path: StringProperty(name="OGG file", subtype="FILE_PATH", options={"SKIP_SAVE"})

    def invoke(self, context, event):
        self.frame = context.scene.frame_current + context.scene.frame_subframe
        if self.index >= 0:
            item = events(current_action(context))[self.index]
            self.frame, self.effect, self.path = item["frame"], item["effect"], item["path"]
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "frame")
        layout.prop(self, "path")
        layout.prop(self, "effect")
        detected = resource_id(self.path) if self.path else ""
        if detected and not self.effect:
            layout.label(text=tr("From path · ") + detected)
        else:
            layout.label(text=tr("Example · aa12_inspect_magout or mypack:items/click"))
        if self.path:
            layout.operator("tacz.sound_play", icon="PLAY").path = self.path
        layout.label(text=tr("Export replaces this clip’s sound list."), icon="INFO")

    def execute(self, context):
        action = current_action(context)
        items = events(action)
        try:
            if self.path and Path(self.path).suffix.lower() != ".ogg":
                raise FormatError(tr("Choose an .ogg file or enter just the sound ID."))
            effect = self.effect.strip() or (resource_id(self.path) if self.path else "")
            validate_id(effect)
            item = {"frame": self.frame, "effect": effect, "path": self.path}
            if self.index < 0:
                items.append(item)
            else:
                if not self.path and items[self.index].get("entry"):
                    item["entry"] = items[self.index]["entry"]
                items[self.index] = item
            save_events(action, items)
        except (ValueError, IndexError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class TACZ_OT_sound_play(bpy.types.Operator):
    bl_idname = "tacz.sound_play"
    bl_label = "Preview OGG"
    path: StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        try:
            play(self.path)
        except Exception as error:
            self.report({"ERROR"}, tr("Audio playback failed. {0}").format(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class TACZ_OT_sound_cue(SoundOperator, bpy.types.Operator):
    bl_idname = "tacz.sound_cue"
    bl_label = "Sound action"
    bl_options = {"UNDO"}
    index: IntProperty()
    operation: StringProperty()

    @classmethod
    def description(cls, context, properties):
        return {"MOVE": tr("Move to current frame"), "REMOVE": tr("Remove sound from clip"),
                "GO": tr("Go to sound frame")}.get(properties.operation, "")

    def execute(self, context):
        action = current_action(context)
        items = events(action)
        scene = context.scene
        try:
            item = items[self.index]
            if self.operation == "GO":
                frame = item["frame"]
                scene.frame_set(floor(frame), subframe=frame % 1)
                return {"FINISHED"}
            if self.operation == "MOVE":
                item["frame"] = scene.frame_current + scene.frame_subframe
            elif self.operation == "REMOVE":
                items.pop(self.index)
            save_events(action, items)
        except (ValueError, IndexError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


def draw_sounds(layout, scene, action):
    box = layout.box()
    box.label(text=tr("Clip sounds"), icon="SOUND")
    box.operator("tacz.sound_edit", text=tr("Sound at current frame"), icon="ADD").index = -1
    items = events(action)
    if any(item["path"] or item.get("entry") for item in items):
        box.prop(scene, "tacz_preview_audio", text=tr("Audio during playback"))
    for index, item in enumerate(items):
        row = box.row(align=True)
        jump = row.operator("tacz.sound_cue", text=f'{item["frame"]:g}')
        jump.index, jump.operation = index, "GO"
        row.operator("tacz.sound_edit", text=item["effect"]).index = index
        if item["path"]:
            row.operator("tacz.sound_play", text="", icon="PLAY").path = item["path"]
        elif item.get("entry"):
            button = row.operator("tacz.audio_browser", text="", icon="PLAY")
            button.operation, button.entry = "PLAY", item["entry"]
        for operation, icon in (("MOVE", "TIME"), ("REMOVE", "X")):
            button = row.operator("tacz.sound_cue", text="", icon=icon)
            button.index, button.operation = index, operation


SOUND_CLASSES = (TACZ_OT_sound_edit, TACZ_OT_sound_cue, TACZ_OT_sound_play)
