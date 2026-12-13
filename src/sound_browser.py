"""Read-only OGG catalogue for the selected TaCZ JAR."""

from .i18n import tr
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import bpy
from bpy.props import BoolProperty, IntProperty, StringProperty

from .bedrock import FormatError
from .sounds import current_action, events, play, save_events, stop_preview, validate_id

RESOURCE = re.compile(r"(?:^|/)assets/([a-z0-9_.-]+)/(tacz_sounds|sounds)/([a-z0-9_./-]+)\.ogg$")
PAGE = 7
_catalog = {}
_temp = None


def source(scene):
    return bpy.path.abspath(scene.tacz_archive.path)


def effect_for(entry):
    match = RESOURCE.search(entry)
    if not match:
        raise FormatError(tr("Unknown sound path in JAR."))
    effect = match[1] + ":" + match[3]
    validate_id(effect)
    return effect


def signature(path):
    if not path.lower().endswith(".jar"):
        raise FormatError(tr("Select a mod JAR in Sound Browser."))
    info = Path(path).stat()
    return path, info.st_size, info.st_mtime_ns


def scan(path):
    stamp = signature(path)
    found = {}
    with ZipFile(path) as archive:
        for entry in archive.namelist():
            if not entry.endswith(".ogg"):
                continue
            try:
                effect = effect_for(entry)
            except FormatError:
                continue
            if entry in found:
                raise FormatError(tr("Duplicate OGG path in JAR."))
            found[entry] = effect
    if not found:
        raise FormatError(tr("No audio in assets/<pack>/tacz_sounds or sounds."))
    _catalog.clear()
    _catalog[path] = (stamp, sorted(found.items(), key=lambda pair: pair[1]))
    filtered.cache_clear()
    return len(found)


@lru_cache(maxsize=12)
def filtered(path, query):
    words = query.lower().split()
    return [(entry, effect) for entry, effect in _catalog[path][1]
            if all(word in effect for word in words)]


def audio_file(scene, entry):
    global _temp
    effect_for(entry)
    path = source(scene)
    key = sha256(repr((signature(path), entry)).encode()).hexdigest()
    if _temp is None:
        _temp = TemporaryDirectory(prefix="tacz_audio_", ignore_cleanup_errors=True)
    file = Path(_temp.name) / (key + ".ogg")
    if not file.exists():
        with ZipFile(path) as archive:
            info = archive.getinfo(entry)
            if info.file_size > 32 * 1024 * 1024:
                raise FormatError(tr("Choose an OGG up to 32 MB."))
            raw = archive.read(info)
        if not raw.startswith(b"OggS"):
            raise FormatError(tr("Invalid OGG file."))
        file.write_bytes(raw)
    return str(file)


def reset_page(self, context):
    self.tacz_audio_page = 0


def register_browser():
    scene = bpy.types.Scene
    scene.tacz_audio_open = BoolProperty(name="Sound Browser", default=False)
    scene.tacz_audio_search = StringProperty(name=tr("Search"), update=reset_page, options={"TEXTEDIT_UPDATE"})
    scene.tacz_audio_page = IntProperty(min=0)


def unregister_browser():
    global _temp
    _catalog.clear()
    filtered.cache_clear()
    if _temp:
        _temp.cleanup()
        _temp = None
    del bpy.types.Scene.tacz_audio_open
    del bpy.types.Scene.tacz_audio_search
    del bpy.types.Scene.tacz_audio_page


class TACZ_OT_audio_browser(bpy.types.Operator):
    bl_idname = "tacz.audio_browser"
    bl_label = "Sound Browser"
    operation: StringProperty(options={"SKIP_SAVE"})
    entry: StringProperty(options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        return {"PLAY": tr("Preview "), "SCAN": tr("Read sounds from JAR"),
                "STOP": tr("Stop audio"), "FILTER": tr("Show sounds for selected model")}.get(
                    properties.operation, "") + properties.entry

    def execute(self, context):
        scene = context.scene
        path = source(scene)
        try:
            if self.operation == "SCAN":
                count = scan(path)
                scene.tacz_audio_page = 0
                scene.tacz_audio_search = ""
                self.report({"INFO"}, tr("Sounds in JAR — {0}").format(count))
            elif self.operation == "FILTER":
                scene.tacz_audio_search = Path(scene.tacz_archive.animation).name.removesuffix(".animation.json")
            elif self.operation == "STOP":
                stop_preview()
            elif self.operation == "PLAY":
                stop_preview()
                play(audio_file(scene, self.entry))
            else:
                return {"CANCELLED"}
        except Exception as error:
            self.report({"ERROR"}, f"Sound Browser · {error}")
            return {"CANCELLED"}
        return {"FINISHED"}


class TACZ_OT_audio_add(bpy.types.Operator):
    bl_idname = "tacz.audio_add"
    bl_label = "Add sound at current frame"
    bl_options = {"UNDO"}
    entry: StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        scene = context.scene
        path = source(scene)
        action = current_action(context)
        try:
            effect = effect_for(self.entry)
            if not action or path not in _catalog or signature(path) != _catalog[path][0]:
                raise FormatError(tr("Select an Action and refresh JAR sounds."))
            if (self.entry, effect) not in _catalog[path][1]:
                raise FormatError(tr("Refresh the sound list."))
            frame = scene.frame_current + scene.frame_subframe
            items = events(action)
            items.append(dict(effect=effect, frame=frame, path="", entry=self.entry))
            save_events(action, items)
            self.report({"INFO"}, tr("{0} · frame {1}").format(effect, f'{frame:g}'))
        except (ValueError, OSError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


def draw_browser(layout, scene):
    box = layout.box()
    box.prop(scene, "tacz_audio_open", text=tr("Sound Browser"), icon="TRIA_DOWN" if scene.tacz_audio_open else "TRIA_RIGHT",
             emboss=False)
    if not scene.tacz_audio_open:
        return
    settings = scene.tacz_archive
    box.prop(settings, "path")
    row = box.row(align=True)
    path = source(scene)
    row.operator("tacz.audio_browser", text=tr("Refresh") if path in _catalog else tr("Load sounds"),
                 icon="FILE_REFRESH").operation = "SCAN"
    row.operator("tacz.audio_browser", text=tr("Stop"), icon="PAUSE").operation = "STOP"
    if path not in _catalog:
        return
    row = box.row(align=True)
    row.prop(scene, "tacz_audio_search", text="", icon="VIEWZOOM")
    if settings.animation:
        row.operator("tacz.audio_browser", text=tr("From model")).operation = "FILTER"
    results = filtered(path, scene.tacz_audio_search)
    pages = max(1, (len(results) + PAGE - 1) // PAGE)
    page = min(scene.tacz_audio_page, pages - 1)
    row = box.row(align=True)
    for delta, icon in [(-1, "TRIA_LEFT"), (1, "TRIA_RIGHT")]:
        if delta == 1:
            row.label(text=tr("{0} · page {1}/{2}").format(len(results), page + 1, pages))
        cell = row.row(align=True)
        cell.enabled = 0 <= page + delta < pages
        op = cell.operator("wm.context_set_int", text="", icon=icon)
        op.data_path, op.value = "scene.tacz_audio_page", max(0, page + delta)
    for entry, effect in results[page*PAGE:(page+1)*PAGE]:
        row = box.row(align=True)
        button = row.operator("tacz.audio_browser", text=effect.split("/")[-1], icon="PLAY")
        button.operation, button.entry = "PLAY", entry
        row.operator("tacz.audio_add", text="", icon="ADD").entry = entry
    box.label(text=tr("▶ Preview    + Add at current frame"))
