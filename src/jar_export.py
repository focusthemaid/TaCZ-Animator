"""Replace explicitly selected JSON resources in a local TaCZ JAR."""

from .i18n import tr

from copy import copy
from datetime import datetime
import os
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory, mkdtemp
from time import sleep
from zipfile import BadZipFile, ZipFile

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, StringProperty

from .bedrock import FormatError, read_json, write_json
from .obj_geometry import export_obj_geometry
from .obj_mesh import OBJ_SOURCE
from .pack_export import export_actions
from .reload_event import apply_timings
from .rig import rig_from_context, validated_rig


HAND_OPTIONS = (
    ("AUTO", "Auto · Steve + Alex", "Keep the inner arm faces aligned for both skins"),
    ("STEVE", "Steve", "4-pixel arms"),
    ("ALEX", "Alex", "3-pixel arms"),
)


class TACZ_Resource(bpy.types.PropertyGroup):
    name: StringProperty()


class TACZ_Archive(bpy.types.PropertyGroup):
    stabilize_run: BoolProperty(name="Stabilize left hand during sprint", default=False,
                                description="When merging static_idle, remove left arm motion from existing sprint clips only")
    hand_skin: EnumProperty(name="In-game arms", items=HAND_OPTIONS, default="AUTO")
    path: StringProperty(name="Mod JAR", subtype="FILE_PATH")
    scanned: StringProperty()
    animations: CollectionProperty(type=TACZ_Resource)
    models: CollectionProperty(type=TACZ_Resource)
    clips: CollectionProperty(type=TACZ_Resource)
    animation: StringProperty(name="Animations")
    model: StringProperty(name="Model")
    include_model: BoolProperty(name="Also replace model", default=False)
    source: StringProperty()
    fallback: StringProperty(name="Copy folder", subtype="DIR_PATH",
                             description="Save JAR here if access is denied. Defaults to Downloads")
    saved_copy: StringProperty(subtype="FILE_PATH")


def archive_path(settings):
    path = Path(bpy.path.abspath(settings.path)).resolve()
    if path.suffix.lower() != ".jar" or not path.is_file():
        raise FormatError(tr("Select an existing mod JAR."))
    return path


def resources(archive):
    names = archive.namelist()
    if len(set(names)) != len(names):
        raise FormatError(tr("Duplicate filenames in JAR."))
    animations = sorted(n for n in names if n.endswith(".animation.json"))
    models = sorted(n for n in names if n.endswith(("_geo.json", ".geo.json"))
                    or ("/geo_models/gun/" in n and n.endswith(".json") and "/lod/" not in n))
    if not animations:
        raise FormatError(tr("No .animation.json files in JAR."))
    return animations, models


def scan(settings, rig):
    path = archive_path(settings)
    with ZipFile(path) as archive:
        animations, models = resources(archive)
    stem = bpy.path.clean_name(rig.name).removesuffix("_geo").removesuffix(".geo")
    for collection, entries, prop, endings in (
        (settings.animations, animations, "animation", (".animation.json",)),
        (settings.models, models, "model", ("_geo.json", ".geo.json", ".json")),
    ):
        collection.clear()
        for entry in entries:
            collection.add().name = entry
        matches = [entry for entry in entries if entry.split("/")[-1] in {stem + ext for ext in endings}]
        setattr(settings, prop, matches[0] if len(matches) == 1 else "")
    settings.scanned = str(path)
    settings.clips.clear()
    settings.source = ""


def animation_bytes(archive, name):
    if archive.getinfo(name).file_size > 128 * 1024 * 1024:
        raise FormatError(tr("Animation JSON exceeds 128 MB."))
    return archive.read(name)


def data_entry(archive, animation):
    base, sep, relative = ("/" + animation).rpartition("/assets/")
    namespace, _, _ = relative.partition("/")
    filename = animation.split("/")[-1].removesuffix(".animation.json") + "_data.json"
    entry = f"{base}/data/{namespace}/data/guns/{filename}".lstrip("/")
    if not sep or archive.namelist().count(entry) != 1:
        raise FormatError(tr("No unique match for {0}. Select the source file during JSON export.").format(filename))
    return entry


def stage_timings(target, timings, source_path="", settings=None, archive=None, animation=""):
    if source_path:
        source = Path(bpy.path.abspath(source_path))
        if not source.is_file():
            raise FormatError(tr("Select an existing source *_data.json."))
        data = read_json(source, relaxed=True)
    elif archive is not None:
        entry = data_entry(archive, animation)
        target.write_bytes(animation_bytes(archive, entry))
        data = read_json(target, relaxed=True)
    elif settings and settings.path and settings.animation.split("/")[-1] == animation:
        try:
            with ZipFile(selected(settings)) as jar:
                stage_timings(target, timings, archive=jar, animation=settings.animation)
                return
        except BadZipFile as error:
            raise FormatError(tr("Could not read JAR.")) from error
    else:
        raise FormatError(tr("Select the source *_data.json or matching JAR animation for insertion events."))
    apply_timings(data, timings)
    write_json(target, data)
    if archive is not None:
        return entry


def selected(settings):
    path = archive_path(settings)
    if str(path) != settings.scanned or not settings.animation:
        raise FormatError(tr("Read the JAR and select an animation file."))
    return path


def load_clips(settings):
    path = selected(settings)
    with ZipFile(path) as archive, TemporaryDirectory() as temp:
        if settings.animation not in resources(archive)[0]:
            raise FormatError(tr("Animation file missing from JAR."))
        source = Path(temp) / "source.json"
        source.write_bytes(animation_bytes(archive, settings.animation))
        clips = read_json(source, relaxed=True).get("animations")
        if not isinstance(clips, dict) or not clips:
            raise FormatError(tr("No clips in the selected file."))
    settings.clips.clear()
    for name in clips:
        settings.clips.add().name = name
    settings.source = settings.animation


def check_source(path, original):
    current = path.stat()
    if (current.st_mtime_ns, current.st_size, current.st_ino) != (
            original.st_mtime_ns, original.st_size, original.st_ino):
        raise FormatError(tr("JAR changed during export. Read it again."))


def install_archive(candidate, path, original):
    backup = path.with_suffix(".jar." + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".bak")
    check_source(path, original)
    with path.open("rb") as reader, backup.open("xb") as writer:
        copyfileobj(reader, writer)
    for delay in (0, 0.15, 0.4, 0.8):
        if delay:
            sleep(delay)
        check_source(path, original)
        try:
            os.replace(candidate, path)
            return backup
        except PermissionError:
            if delay == 0.8:
                raise


def save_copy(candidate, path, settings):
    root = Path(bpy.path.abspath(settings.fallback)) if settings.fallback else Path.home() / "Downloads"
    root = root.resolve()
    if path.parent == root or path.parent in root.parents:
        raise FormatError(tr("Choose a copy folder outside the mods directory."))
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="TaCZ-", dir=root))
    output = folder / path.name
    with TemporaryDirectory(dir=folder) as temp:
        staged = Path(temp) / "copy.tmp"
        with candidate.open("rb") as reader, staged.open("xb") as writer:
            copyfileobj(reader, writer)
        os.replace(staged, output)
    settings.saved_copy = str(output)


def update_archive(context, rig, settings):
    path = selected(settings)
    original = path.stat()
    settings.saved_copy = ""
    try:
        staging = TemporaryDirectory(dir=path.parent, prefix="tacz_")
        can_install = True
    except PermissionError:
        staging = TemporaryDirectory(prefix="tacz_")
        can_install = False
    with staging as folder:
        stage = Path(folder)
        candidate = stage / "updated.jar"
        with ZipFile(path) as source:
            animations, models = resources(source)
            if settings.animation not in animations or (settings.include_model and settings.model not in models):
                raise FormatError(tr("Select existing JAR resources."))
            if any(n.upper().startswith("META-INF/") and n.upper().endswith((".SF", ".RSA", ".DSA", ".EC"))
                   for n in source.namelist()):
                raise FormatError(tr("Editing this signed JAR would invalidate its signature. Export JSON instead."))
            animation = stage / "clip.animation.json"
            animation.write_bytes(animation_bytes(source, settings.animation))
            timings = {}
            document, count, _, _ = export_actions(context, rig, animation, True, "", False, True, 1, True,
                                                   hand_skin=settings.hand_skin, timings=timings,
                                                   stabilize_run=settings.stabilize_run)
            write_json(animation, document)
            updates = {settings.animation: animation.read_bytes()}
            if timings:
                data_file = stage / "data.json"
                entry = stage_timings(data_file, timings, archive=source, animation=settings.animation)
                updates[entry] = data_file.read_bytes()
            if settings.include_model:
                model = stage / "model.json"
                if rig.get(OBJ_SOURCE):
                    export_obj_geometry(context, model, rig, 18)
                else:
                    write_json(model, validated_rig(rig)[0])
                updates[settings.model] = model.read_bytes()
            with ZipFile(candidate, "w") as target:
                target.comment = source.comment
                for entry in source.infolist():
                    if entry.filename in updates:
                        target.writestr(copy(entry), updates[entry.filename])
                    else:
                        with source.open(entry) as reader, target.open(copy(entry), "w") as writer:
                            copyfileobj(reader, writer)
        with ZipFile(candidate) as check:
            if check.testzip() or any(check.read(key) != value for key, value in updates.items()):
                raise FormatError(tr("Updated archive failed validation."))
        if can_install:
            try:
                return count, install_archive(candidate, path, original)
            except PermissionError:
                pass
        save_copy(candidate, path, settings)
        return count, None


class TACZ_OT_archive(bpy.types.Operator):
    bl_idname = "tacz.archive"
    bl_label = "TaCZ resources"
    operation: StringProperty()

    def invoke(self, context, event):
        if self.operation == "WRITE":
            return context.window_manager.invoke_props_dialog(self, width=620, title=tr("Replace JSON in JAR?"),
                                                              confirm_text=tr("Back up and replace"))
        return self.execute(context)

    def draw(self, context):
        settings = context.scene.tacz_archive
        self.layout.label(text=settings.path)
        self.layout.label(text=settings.animation)
        self.layout.prop(settings, "hand_skin")
        self.layout.prop(settings, "stabilize_run")
        self.layout.label(text=tr("Insertion markers update timing in the matching *_data.json."))
        if settings.include_model:
            self.layout.label(text=settings.model)
        self.layout.label(text=tr("All rig clips. A .bak backup will be saved beside the JAR."))

    def execute(self, context):
        settings = context.scene.tacz_archive
        rig = rig_from_context(context)
        try:
            if self.operation == "SCAN":
                scan(settings, rig)
            elif self.operation == "CLIPS":
                load_clips(settings)
                self.report({"INFO"}, tr("Clips from JAR — {0}").format(len(settings.clips)))
            elif self.operation == "WRITE":
                count, backup = update_archive(context, rig, settings)
                if backup:
                    self.report({"INFO"}, tr("Clips updated — {0}. Backup — {1}").format(count, backup.name))
                else:
                    self.report({"WARNING"}, tr("Windows blocked replacement. Original JAR unchanged. Open the copy folder or close the game and retry."))
        except PermissionError as error:
            self.report({"ERROR"}, tr("Access denied to {0}. Close the game and check folder permissions.").format(error.filename))
            return {"CANCELLED"}
        except (OSError, RuntimeError, ValueError, BadZipFile, KeyError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


def draw_archive(layout, settings):
    box = layout.box()
    box.prop(settings, "path")
    if settings.saved_copy:
        box.label(text=tr("Updated JAR saved separately"), icon="INFO")
        box.operator("wm.path_open", text=tr("Open updated JAR folder"),
                     icon="FILE_FOLDER").filepath = str(Path(settings.saved_copy).parent)
    if not settings.path:
        return
    box.operator("tacz.archive", text=tr("Read JAR"), icon="FILE_REFRESH").operation = "SCAN"
    if not settings.animations or str(Path(bpy.path.abspath(settings.path)).resolve()) != settings.scanned:
        return
    box.prop_search(settings, "animation", settings, "animations")
    if not settings.animation:
        return
    box.operator("tacz.archive", text=tr("Load clip names")).operation = "CLIPS"
    box.prop(settings, "hand_skin")
    box.prop(settings, "stabilize_run")
    box.prop(settings, "include_model")
    if settings.include_model:
        box.prop_search(settings, "model", settings, "models")
        if not settings.model:
            return
    box.prop(settings, "fallback")
    box.operator("tacz.archive", text=tr("Export to JAR"), icon="PACKAGE").operation = "WRITE"
