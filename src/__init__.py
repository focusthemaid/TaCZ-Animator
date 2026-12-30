"""TaCZ Animator extension entry point."""

from pathlib import Path
from importlib import invalidate_caches
import math
import sys
from tempfile import TemporaryDirectory

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper
from mathutils import Euler, Vector

# Blender can reload this entry point after an update while retaining modules
# from the previous package. Import the extension's own modules from disk again.
_cached_modules = tuple(name for name in sys.modules if name.startswith(__name__ + "."))
if _cached_modules:
    invalidate_caches()
    for _module_name in _cached_modules:
        sys.modules.pop(_module_name, None)

from .i18n import tr, localize_classes, set_language, LANGUAGES
from .animation import LOOPING, demo_actions, make_action, pose_keys
from .ads import TACZ_AdsSettings, TACZ_OT_ads_source, TACZ_OT_ads_deagle, draw_ads
from .bedrock import CAMERA, HANDS, FormatError, demo_geometry, write_json
from .hand_space import release_hands
from .arm_fit import TACZ_OT_fit_hands, draw_fit
from .magazines import (
    ADDITIONAL, MAGAZINE, SECOND, STANDARD, VARIANT, VARIANTS, available_variants, update_magazines,
)
from .model_import import load_model
from .obj_geometry import export_obj_geometry
from .obj_mesh import AXES, OBJ_SOURCE, export_obj, import_obj
from .pack_export import (
    CLIP_NAME, animation_filename, clip_label, export_actions, publish_files, record_idle, rig_actions,
)
from .pivots import PIVOT, SETUP, begin_setup, center_selected_pivots, finish_setup
from .rig import (
    assign_texture, build_rig, ensure_camera_control, find_texture, place_editor_controls, rest_matrices,
    rig_from_context, select_bone, validated_rig,
)
from .rotation import convert_quaternion
from .lookat import TACZ_OT_lookat, draw_lookat
from .sounds import SOUND_CLASSES, draw_sounds, register_preview, unregister_preview
from .sound_browser import TACZ_OT_audio_browser, TACZ_OT_audio_add, draw_browser, register_browser, unregister_browser
from .clip_groups import CATEGORIES, presets, reset_preset
from .jar_export import HAND_OPTIONS, TACZ_Archive, TACZ_Resource, TACZ_OT_archive, draw_archive, stage_timings
from .reload_event import TACZ_OT_reload_event, draw_event
from .viewmodel import create_viewmodel_camera, show_viewmodel_camera, viewmodel_camera


STYLES = (
    ("STEVE", "Steve", "4-pixel arms"),
    ("ALEX", "Alex", "3-pixel arms"),
)
FILE_ERRORS = (OSError, ValueError, OverflowError, RuntimeError)


def view_model(context, rig):
    if not context.area or context.area.type != "VIEW_3D":
        return
    space = context.area.spaces.active
    context.view_layer.update()
    vertices = [child.matrix_world @ Vector(corner) for child in rig.children
                if child.type == "MESH" and not child.hide_get() for corner in child.bound_box]
    if not vertices:
        return
    mins = Vector([min(point[i] for point in vertices) for i in range(3)])
    maxs = Vector([max(point[i] for point in vertices) for i in range(3)])
    view = space.region_3d
    if view:
        view.view_location = (mins + maxs) / 2
        view.view_rotation = Euler(tuple(map(math.radians, (73, 0, 68))), "XYZ").to_quaternion()
        view.view_distance = max(1.0, (maxs - mins).length * 1.65)
    if space.shading.type == "SOLID":
        space.shading.color_type = "MATERIAL"


def apply_preview_texture(rig, path):
    materials = {obj.data.materials[0] for obj in rig.children
                 if obj.get("tacz_mesh") in {"model", "variant"} and obj.data.materials}
    if not materials:
        raise FormatError(tr("No cubes to texture."))
    for material in materials:
        assign_texture(material, path)


class TACZ_Settings(bpy.types.PropertyGroup):
    skin: EnumProperty(name="Arms", items=STYLES, default="STEVE")
    complete: BoolProperty(
        name="Add missing groups",
        description="Add missing root and hand positions on import",
        default=True,
    )


class TACZ_OT_import(bpy.types.Operator, ImportHelper):
    bl_idname = "tacz.import_geometry"
    bl_label = "Import model"
    bl_description = "Open TaCZ JSON, cuboid Java JSON or .bbmodel directly"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ""
    filter_glob: StringProperty(default="*.json;*.bbmodel", options={"HIDDEN"})
    skin: EnumProperty(name="Arms", items=STYLES, default="STEVE")
    complete: BoolProperty(name="Add missing groups", default=True)
    geometry_index: IntProperty(
        name="Geometry number", description="Select a model when the TaCZ JSON contains several geometries",
        default=1, min=1, max=512,
    )

    def invoke(self, context, event):
        settings = context.scene.tacz_settings
        self.skin, self.complete = settings.skin, settings.complete
        return ImportHelper.invoke(self, context, event)

    def draw(self, context):
        self.layout.prop(self, "complete")
        self.layout.prop(self, "skin")
        self.layout.prop(self, "geometry_index")

    def execute(self, context):
        try:
            path = Path(self.filepath)
            data, png, notes, converted = load_model(path, self.geometry_index)
            rig = build_rig(context, data, path.stem, self.complete, self.skin == "ALEX")
            if converted:
                rig["tacz_converted_model"] = True
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        view_model(context, rig)
        texture = None if png else find_texture(path)
        if png or texture:
            try:
                if png:
                    with TemporaryDirectory(prefix="tacz_preview_") as folder:
                        bitmaps = Path(folder) / (path.stem + ".png")
                        bitmaps.write_bytes(png)
                        apply_preview_texture(rig, bitmaps)
                else:
                    apply_preview_texture(rig, texture)
                if context.area and context.area.type == "VIEW_3D":
                    context.area.spaces.active.shading.type = "MATERIAL"
            except FILE_ERRORS as error:
                self.report({"WARNING"}, tr("Rig ready. Texture failed to load — {0}").format(error))
                return {"FINISHED"}
        if notes:
            self.report({"INFO"}, tr("Rig ready. ") + " ".join(notes))
        elif converted:
            self.report({"INFO"}, tr("Rig ready. Export .geo.json for TaCZ."))
        elif rig["tacz_added"]:
            self.report({"INFO"}, tr("Rig ready. Export .geo.json for new groups."))
        else:
            self.report({"INFO"}, tr("Rig ready. Select bones in Pose Mode."))
        return {"FINISHED"}


class TACZ_OT_import_obj(bpy.types.Operator, ImportHelper):
    bl_idname = "tacz.import_obj"
    bl_label = "Import OBJ"
    bl_description = "Open an OBJ and create bones for its objects and groups"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".obj"
    filter_glob: StringProperty(default="*.obj", options={"HIDDEN"})
    skin: EnumProperty(name="Arms", items=STYLES, default="STEVE")
    forward: EnumProperty(name="Forward", items=AXES, default="NEGATIVE_Z")
    up: EnumProperty(name="Up", items=AXES, default="Y")
    scale: FloatProperty(name="Scale", min=0.0001, max=1000, default=1.0, precision=4)
    loose: BoolProperty(
        name="Split loose parts",
        description="Create bones for disconnected islands in each OBJ group",
        default=False,
    )

    def invoke(self, context, event):
        self.skin = context.scene.tacz_settings.skin
        return ImportHelper.invoke(self, context, event)

    def draw(self, context):
        for name in ("skin", "forward", "up", "scale", "loose"):
            self.layout.prop(self, name)

    def execute(self, context):
        try:
            rig = import_obj(context, self.filepath, self.forward, self.up, self.scale, self.loose,
                             self.skin == "ALEX")
            view_model(context, rig)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        count = len(rig.data.bones) - 3
        self.report({"INFO"}, tr("OBJ rigged. Parts — {0}. You can adjust the pivots.").format(count))
        return {"FINISHED"}


class TACZ_OT_demo(bpy.types.Operator):
    bl_idname = "tacz.demo"
    bl_label = "Open demo"
    bl_description = "Add a sample model with arms and static_idle and inspect clips"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            cursor = context.scene.cursor.location.copy()
            occupied = any(obj.type == "MESH" and obj.visible_get() for obj in context.scene.objects)
            rig = build_rig(
                context, demo_geometry(), "TaCZ Demo",
                slim=context.scene.tacz_settings.skin == "ALEX",
            )
            rig.location = cursor + Vector((3, 0, 0)) if occupied else cursor
            demo_actions(rig, context.scene)
            view_model(context, rig)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, tr("Demo ready. Press Space to play inspect."))
        return {"FINISHED"}


class RigOperator:
    @classmethod
    def poll(cls, context):
        return rig_from_context(context) is not None and context.mode in {"OBJECT", "POSE"}


class TACZ_OT_begin_pivots(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.begin_pivots"
    bl_label = "Adjust pivots"
    bl_description = "Show pivot markers. Press G to move them"
    bl_options = {"UNDO"}
    selected_only: BoolProperty(
        name="Selected bones only",
        description="Show all bones in Object Mode or when none are selected",
        default=True,
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        try:
            begin_setup(context, rig_from_context(context), self.selected_only)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, tr("Move markers with G, then click Apply pivots."))
        return {"FINISHED"}


class TACZ_OT_finish_pivots(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.finish_pivots"
    bl_label = "Finish pivot setup"
    bl_options = {"UNDO"}
    apply: BoolProperty(default=True)

    def execute(self, context):
        try:
            finish_setup(context, rig_from_context(context), self.apply)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if self.apply:
            self.report({"INFO"}, tr("Blender pivots updated."))
        return {"FINISHED"}


class TACZ_OT_center_pivots(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.center_pivots"
    bl_label = "Center on part"
    bl_description = "Move selected pivot markers to their geometry centers"
    bl_options = {"UNDO"}

    def execute(self, context):
        try:
            count = center_selected_pivots(context, rig_from_context(context))
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, tr("Markers centered — {0}. Click Apply pivots.").format(count))
        return {"FINISHED"}


class TACZ_OT_refresh_controls(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.refresh_controls"
    bl_label = "Refresh controls"
    bl_description = "Refresh shapes and place pivots on parts in older rigs"
    bl_options = {"UNDO"}

    def execute(self, context):
        rig = rig_from_context(context)
        if rig.get(SETUP):
            self.report({"ERROR"}, tr("Finish pivot setup before refreshing controls."))
            return {"CANCELLED"}
        active = context.view_layer.objects.active
        if active != rig:
            self.report({"ERROR"}, tr("Select the rig to refresh controls."))
            return {"CANCELLED"}
        try:
            controls = place_editor_controls(context, rig)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if not controls:
            self.report({"WARNING"}, tr("This rig has no meshes for controls."))
            return {"CANCELLED"}
        rig.data.show_bone_custom_shapes = True
        self.report({"INFO"}, tr("Control rings aligned with Blender pivots."))
        return {"FINISHED"}


class TACZ_OT_texture(RigOperator, bpy.types.Operator, ImportHelper):
    bl_idname = "tacz.load_texture"
    bl_label = "Load PNG"
    bl_description = "Apply the model texture and pack it into the .blend file"
    bl_options = {"UNDO"}
    filename_ext = ".png"
    filter_glob: StringProperty(default="*.png", options={"HIDDEN"})

    def execute(self, context):
        try:
            apply_preview_texture(rig_from_context(context), Path(self.filepath))
            if context.area and context.area.type == "VIEW_3D":
                context.area.spaces.active.shading.type = "MATERIAL"
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, tr("Texture packed into the .blend file."))
        return {"FINISHED"}


class TACZ_OT_controls(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.select_control"
    bl_label = "Select bone"
    bl_description = "Select a control bone in Pose Mode"
    bl_options = {"UNDO"}
    control: StringProperty()

    def execute(self, context):
        rig = rig_from_context(context)
        bone = rig.data.bones.get(self.control)
        if bone is None:
            self.report({"WARNING"}, tr("Missing model group “{0}”.").format(self.control))
            return {"CANCELLED"}
        if context.mode == "OBJECT":
            for obj in context.selected_objects:
                obj.select_set(False)
            rig.select_set(True)
            context.view_layer.objects.active = rig
            bpy.ops.object.mode_set(mode="POSE")
        for group in bone.collections:
            group.is_visible = True
        select_bone(rig, self.control)
        return {"FINISHED"}


class TACZ_OT_toggle_hands(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.toggle_hands"
    bl_label = "Show / hide arms"
    bl_description = "Toggle arm visibility in the viewport"
    bl_options = {"UNDO"}

    def execute(self, context):
        rig = rig_from_context(context)
        hands = [obj for obj in rig.children if obj.get("tacz_mesh") in {"left", "right"}]
        hide = any(not obj.hide_get() for obj in hands)
        for obj in hands:
            obj.hide_set(hide)
        return {"FINISHED"}


class TACZ_OT_detach_hands(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.detach_hands"
    bl_label = "Detach arms"
    bl_description = "Remove arm parents in Blender for use with Child Of"
    bl_options = {"UNDO"}

    hand: EnumProperty(
        name="Detach",
        items=(("BOTH", "Both arms", ""), ("LEFT", "Left arm", ""), ("RIGHT", "Right arm", "")),
        default="BOTH",
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        rig = rig_from_context(context)
        if rig.get(SETUP):
            self.report({"ERROR"}, tr("Finish pivot setup before detaching arms."))
            return {"CANCELLED"}
        names = HANDS if self.hand == "BOTH" else (HANDS[self.hand == "RIGHT"],)
        try:
            count = release_hands(context, rig, names)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if count:
            active = next((name for name in names if name in rig.data.bones), "")
            select_bone(rig, active)
            self.report({"INFO"}, tr("Arms detached. Use Child Of to attach them."))
        else:
            self.report({"INFO"}, tr("Selected arms already have no parent."))
        return {"FINISHED"}


class TACZ_OT_magazines(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.magazines"
    bl_label = "Magazine preview"
    bl_description = "Switch magazine variants and preview a copy on additional_magazine"
    bl_options = {"UNDO"}

    variant: EnumProperty(name="Variant", items=VARIANTS, default=STANDARD)
    second: BoolProperty(name="Show second magazine", default=False)

    def invoke(self, context, event):
        rig = rig_from_context(context)
        choices = available_variants(rig)
        self.variant = rig.get(VARIANT) or next((name for name, _, _ in VARIANTS if name in choices), STANDARD)
        self.second = rig.get(SECOND, False)
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        rig = rig_from_context(context)
        self.layout.prop(self, "variant")
        if rig and ADDITIONAL in rig.data.bones:
            self.layout.prop(self, "second")

    def execute(self, context):
        try:
            update_magazines(context, rig_from_context(context), self.variant, self.second)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if self.second:
            self.report({"INFO"}, tr("Second magazine visible. Move additional_magazine."))
        return {"FINISHED"}


class TACZ_OT_quaternion(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.quaternion"
    bl_label = "Convert bones to quaternion"
    bl_description = "Use Quaternion (WXYZ) and bake existing rotation keys"
    bl_options = {"UNDO"}

    def execute(self, context):
        rig = rig_from_context(context)
        if rig.get(SETUP):
            self.report({"ERROR"}, tr("Finish pivot setup before conversion."))
            return {"CANCELLED"}
        try:
            count = convert_quaternion(rig)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if count:
            self.report({"INFO"}, tr("Bones converted to Quaternion (WXYZ) — {0}.").format(count))
        else:
            self.report({"INFO"}, tr("All bones already use Quaternion (WXYZ)."))
        return {"FINISHED"}


class TACZ_OT_viewmodel_camera(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.viewmodel_camera"
    bl_label = "Viewmodel camera view"
    bl_description = "Switch to first-person view or create the camera for an older rig"
    bl_options = {"UNDO"}

    def execute(self, context):
        rig = rig_from_context(context)
        camera = viewmodel_camera(rig)
        if camera is None:
            try:
                _, specs = validated_rig(rig)
                camera = create_viewmodel_camera(context, rig, rest_matrices(specs))
            except FILE_ERRORS as error:
                self.report({"ERROR"}, str(error))
                return {"CANCELLED"}
        show_viewmodel_camera(context, camera)
        return {"FINISHED"}


class TACZ_OT_setup_camera(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.setup_camera"
    bl_label = "Set up viewmodel camera"
    bl_description = "Reset framing, set FOV to 90° and link to the camera bone"
    bl_options = {"UNDO"}

    def execute(self, context):
        rig = rig_from_context(context)
        try:
            rests = ensure_camera_control(context, rig)
            camera = create_viewmodel_camera(context, rig, rests, reset=True)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        show_viewmodel_camera(context, camera)
        return {"FINISHED"}


class TACZ_OT_new_action(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.new_action"
    bl_label = "New clip"
    bl_description = "Create a Blender Action named after the TaCZ clip"
    bl_options = {"UNDO"}
    category: EnumProperty(name="Category", items=CATEGORIES, update=reset_preset)
    preset: EnumProperty(name="Clip", items=presets, default=0)
    jar_clip: StringProperty(name="JAR clip")
    custom: StringProperty(name="Clip name")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        self.layout.prop(self, "category")
        if self.category == "JAR":
            settings = context.scene.tacz_archive
            if settings.clips and settings.source == settings.animation:
                self.layout.prop_search(self, "jar_clip", settings, "clips")
            else:
                self.layout.label(text=tr("Load clip names in the JAR export section."))
            return
        self.layout.prop(self, "preset")
        if self.preset == "custom":
            self.layout.prop(self, "custom")

    def execute(self, context):
        name = self.custom.strip() if self.preset == "custom" else self.preset
        if self.category == "JAR":
            settings = context.scene.tacz_archive
            if settings.source != settings.animation or self.jar_clip not in settings.clips:
                self.report({"ERROR"}, tr("Choose a clip from the loaded JAR."))
                return {"CANCELLED"}
            name = self.jar_clip
        if not CLIP_NAME.fullmatch(name):
            self.report({"ERROR"}, tr("Use Latin letters, digits, dots, hyphens or underscores."))
            return {"CANCELLED"}
        rig = rig_from_context(context)
        anim = rig.animation_data
        if anim and anim.use_tweak_mode:
            self.report({"ERROR"}, tr("Exit NLA tweak mode first."))
            return {"CANCELLED"}
        if anim and anim.action:
            anim.action.use_fake_user = True
        make_action(rig, name)
        self.report({"INFO"}, tr("Created {0}. Select bones and insert keys.").format(name))
        return {"FINISHED"}


class TACZ_OT_key_pose(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.key_pose"
    bl_label = "Key selected bones"
    bl_description = "Key location, rotation and scale of selected bones"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        rig = rig_from_context(context)
        return bool(
            rig and context.mode == "POSE" and context.selected_pose_bones
            and rig.animation_data and rig.animation_data.action
        )

    def execute(self, context):
        frame = context.scene.frame_current_final
        pose_keys(context.selected_pose_bones, frame)
        return {"FINISHED"}


class TACZ_OT_record_idle(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.record_idle"
    bl_label = "Save static_idle pose"
    bl_description = "Save the current hand pose to the first key of static_idle"
    bl_options = {"UNDO"}

    def execute(self, context):
        try:
            record_idle(context, rig_from_context(context))
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, tr("Pose saved to static_idle."))
        return {"FINISHED"}


class TACZ_OT_validate(RigOperator, bpy.types.Operator):
    bl_idname = "tacz.validate"
    bl_label = "Check rig"
    bl_description = "Check bone names, hierarchy, pivots and arm groups"

    def execute(self, context):
        rig = rig_from_context(context)
        try:
            _, bones = validated_rig(rig)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        names = {bone["name"] for bone in bones}
        missing = [name for name in ("root", *HANDS) if name not in names]
        if missing:
            self.report({"WARNING"}, tr("Missing groups — ") + ", ".join(missing))
        else:
            self.report({"INFO"}, tr("Rig valid. Bones — {0}. Axes match TaCZ export.").format(len(bones)))
        return {"FINISHED"}


class TACZ_OT_export_animation(RigOperator, bpy.types.Operator, ExportHelper):
    bl_idname = "tacz.export_animation"
    bl_label = "Export TaCZ animations"
    bl_description = "Bake rig clips into one .animation.json and optionally export the model"

    filename_ext = ".animation.json"
    filter_glob: StringProperty(default="*.animation.json", options={"HIDDEN"})
    check_extension = None
    clip: StringProperty(name="Clip name")
    loop: BoolProperty(name="Loop")
    scope: EnumProperty(
        name="Clips", items=(("ALL", "All rig Actions", ""), ("ACTIVE", "Active Action only", "")),
        default="ACTIVE",
    )
    include_model: BoolProperty(name="Also save model JSON", default=False)
    data_source: StringProperty(name="Source *_data.json", subtype="FILE_PATH", options={"SKIP_SAVE"},
                                description="For insertion markers. Defaults to a nearby file or the selected JAR")
    auto_idle: BoolProperty(
        name="Add missing static_idle",
        description="Use the start of inspect or reload, or the end of draw in new files",
        default=True,
    )
    resolution: IntProperty(name="OBJ detail", default=18, min=4, max=40)
    stabilize_run: BoolProperty(name="Stabilize left hand during sprint", default=False,
                                description="When merging static_idle, remove left arm motion from existing sprint clips only")
    hand_skin: EnumProperty(
        name="In-game arms",
        items=HAND_OPTIONS,
        default="AUTO",
    )
    merge: BoolProperty(
        name="Merge with existing file",
        description="Update matching bone channels and keep other clips and events",
        default=True,
    )
    divisions: IntProperty(
        name="Samples per frame", description="Baking frequency. Includes exact subframe keys",
        default=1, min=1, max=4,
    )

    def invoke(self, context, event):
        rig = rig_from_context(context)
        if not self.properties.is_property_set("scope"):
            self.scope = "ALL"
        self.clip = clip_label(rig.animation_data.action if rig.animation_data else None)
        self.loop = self.clip in LOOPING
        name = bpy.path.clean_name(rig.name).removesuffix("_geo").removesuffix(".geo")
        self.filepath = str(animation_filename(name))
        return ExportHelper.invoke(self, context, event)

    def check(self, context):
        if not self.filepath or self.filepath.endswith(("/", "\\")):
            return False
        try:
            path = str(animation_filename(self.filepath))
        except FormatError:
            return False
        if path == self.filepath:
            return False
        self.filepath = path
        return True

    def draw(self, context):
        rig = rig_from_context(context)
        layout = self.layout
        layout.prop(self, "scope")
        if self.scope == "ALL":
            layout.prop(self, "auto_idle")
            if rig:
                layout.label(text=tr("Keyed Actions — {0}").format(sum((1 for _ in rig_actions(rig)))))
        else:
            layout.prop(self, "clip")
            layout.prop(self, "loop")
        layout.prop(self, "include_model")
        layout.prop(self, "data_source")
        if self.include_model and rig and rig.get(OBJ_SOURCE):
            layout.prop(self, "resolution")
        layout.prop(self, "merge")
        layout.prop(self, "hand_skin")
        if self.merge:
            layout.prop(self, "stabilize_run")
        layout.prop(self, "divisions")

    def execute(self, context):
        rig = rig_from_context(context)
        context.window.cursor_set("WAIT")
        try:
            anim = rig.animation_data
            name = self.clip.strip() or clip_label(anim.action if anim else None)
            output = animation_filename(self.filepath).resolve()
            timings = {}
            document, count, generated_idle, has_idle = export_actions(
                context, rig, output, self.scope == "ALL", name, self.loop,
                self.merge, self.divisions, self.auto_idle, self.hand_skin, timings=timings,
                stabilize_run=self.stabilize_run,
            )
            if self.include_model or timings:
                with TemporaryDirectory(prefix="tacz_export_", dir=output.parent) as temp:
                    folder = Path(temp)
                    stem = output.name.removesuffix(self.filename_ext)
                    staged = {}
                    if timings:
                        dest = output.with_name(stem + "_data.json")
                        source = self.data_source or (str(dest) if dest.is_file() else "")
                        stage_timings(folder / dest.name, timings, source, context.scene.tacz_archive,
                                      animation=output.name)
                        staged[dest] = folder / dest.name
                    if self.include_model:
                        model_name = stem + "_geo.json"
                        model = folder / model_name
                        if rig.get(OBJ_SOURCE):
                            export_obj_geometry(context, model, rig, self.resolution)
                        else:
                            data, _ = validated_rig(rig)
                            write_json(model, data)
                        staged[output.parent / model.name] = model
                    animation = folder / output.name
                    write_json(animation, document)
                    staged[output] = animation
                    publish_files(staged, output.parent)
            else:
                write_json(output, document)
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        finally:
            context.window.cursor_set("DEFAULT")
        summary = tr("Clips saved — {0}.").format(count)
        if timings:
            summary += tr(" Reload timing — {0}.").format(dest.name)
        if self.include_model:
            summary += tr(" Model — {0}.").format(model_name)
        if generated_idle:
            summary += tr(" Created static_idle.")
        if not has_idle and self.scope == "ALL":
            self.report({"WARNING"}, summary + tr(" No static_idle for the initial pose."))
        else:
            self.report({"INFO"}, summary)
        return {"FINISHED"}


class TACZ_OT_export_geometry(RigOperator, bpy.types.Operator, ExportHelper):
    bl_idname = "tacz.export_geometry"
    bl_label = "Export .geo.json"
    bl_description = "Save TaCZ cube geometry with pivots and rig groups"

    filename_ext = ".geo.json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})
    check_extension = False
    resolution: IntProperty(
        name="OBJ detail", description="Maximum cells along the longest axis of a part",
        default=18, min=4, max=40,
    )

    def invoke(self, context, event):
        rig = rig_from_context(context)
        stem = rig.name
        if not stem.endswith((".geo", "_geo")):
            stem += "_geo"
        self.filepath = bpy.path.clean_name(stem) + ".json"
        return ExportHelper.invoke(self, context, event)

    def draw(self, context):
        rig = rig_from_context(context)
        if rig and rig.get(OBJ_SOURCE):
            self.layout.label(text=tr("Cube version of OBJ for TaCZ"), icon="INFO")
            self.layout.prop(self, "resolution")

    def execute(self, context):
        rig = rig_from_context(context)
        context.window.cursor_set("WAIT")
        try:
            if rig.get(SETUP):
                raise FormatError(tr("Apply or cancel pivot changes before export."))
            output = Path(bpy.path.ensure_ext(self.filepath, ".json"))
            if rig.get(OBJ_SOURCE):
                count = export_obj_geometry(context, output, rig, self.resolution)
                self.report({"INFO"}, tr("Cubes saved — {0}.").format(count))
            else:
                data, _ = validated_rig(rig)
                write_json(output, data)
                self.report({"INFO"}, tr("Geometry saved."))
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        finally:
            context.window.cursor_set("DEFAULT")
        return {"FINISHED"}


class TACZ_OT_export_obj(RigOperator, bpy.types.Operator, ExportHelper):
    bl_idname = "tacz.export_obj"
    bl_label = "Export .obj mesh"
    bl_description = "Export original model geometry, UVs and materials to OBJ/MTL"

    filename_ext = ".obj"
    filter_glob: StringProperty(default="*.obj", options={"HIDDEN"})

    def invoke(self, context, event):
        self.filepath = bpy.path.clean_name(rig_from_context(context).name) + self.filename_ext
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        try:
            rig = rig_from_context(context)
            if rig.get(SETUP):
                raise FormatError(tr("Apply or cancel pivot changes before export."))
            export_obj(context, rig, bpy.path.ensure_ext(self.filepath, self.filename_ext))
        except FILE_ERRORS as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, tr("Mesh saved to OBJ/MTL."))
        return {"FINISHED"}


class TACZ_PT_tools(bpy.types.Panel):
    bl_idname = "TACZ_PT_tools"
    bl_label = "TaCZ Animator"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "TaCZ"

    def draw(self, context):
        layout = self.layout
        prefs = addon_preferences(context)
        if prefs:
            layout.prop(prefs, "language", text="", icon="WORLD")
        rig = rig_from_context(context)
        settings = context.scene.tacz_settings

        box = layout.box()
        box.label(text=tr("Model"), icon="MESH_CUBE")
        box.operator("tacz.import_geometry", text=tr("Import JSON / .bbmodel"), icon="IMPORT")
        box.operator("tacz.import_obj", icon="IMPORT")
        box.operator("tacz.demo", icon="PLAY")
        box.prop(settings, "skin")
        box.prop(settings, "complete")
        if not rig:
            return

        box = layout.box()
        box.label(text=tr("Rig"), icon="ARMATURE_DATA")
        status = box.column(align=True)
        status.label(text=rig.name)
        if rig.get(SETUP):
            box.label(text=tr("Press G to move markers"))
            if context.object and context.object.get(PIVOT):
                box.label(text=tr("Bone · {0}").format(context.object[PIVOT]))
            box.operator("tacz.center_pivots", icon="PIVOT_MEDIAN")
            box.operator("tacz.finish_pivots", text=tr("Apply pivots"), icon="CHECKMARK").apply = True
            box.operator("tacz.finish_pivots", text=tr("Cancel setup"), icon="X").apply = False
            return
        if rig.get("tacz_added"):
            status.label(text=tr("TaCZ groups added"), icon="INFO")
        row = box.row(align=True)
        for bone, label in ((HANDS[0], tr("Left")), (HANDS[1], tr("Right")), ("root", tr("Root"))):
            cell = row.row(align=True)
            cell.enabled = bone in rig.data.bones
            cell.operator("tacz.select_control", text=label).control = bone
        box.operator("tacz.begin_pivots", icon="EMPTY_AXIS")
        box.operator("tacz.refresh_controls", icon="FILE_REFRESH")
        box.prop(rig.data, "show_bone_custom_shapes", text=tr("Circular controls"))
        if any(pose.rotation_mode != "QUATERNION" for pose in rig.pose.bones):
            box.operator("tacz.quaternion", icon="DRIVER_ROTATIONAL_DIFFERENCE")
        if not rig.get(OBJ_SOURCE):
            box.operator("tacz.load_texture", icon="IMAGE_DATA")
        box.operator("tacz.toggle_hands", icon="HIDE_OFF")
        draw_fit(box, rig)
        box.operator("tacz.detach_hands", icon="UNLINKED")
        if MAGAZINE in rig.data.bones:
            box.operator("tacz.magazines", icon="HIDE_OFF")
            if ADDITIONAL in rig.data.bones:
                box.operator("tacz.select_control", text=tr("Second magazine bone")).control = ADDITIONAL
        box.operator("tacz.viewmodel_camera", icon="CAMERA_DATA")
        row = box.row(align=True)
        row.operator("tacz.setup_camera", text=tr("Reset view"), icon="FILE_REFRESH")
        if CAMERA in rig.data.bones:
            row.operator("tacz.select_control", text=tr("Camera bone")).control = CAMERA
        draw_lookat(box, rig)
        box.operator("tacz.validate", icon="CHECKMARK")

        box = layout.box()
        box.label(text=tr("Animation"), icon="ACTION")
        if rig.animation_data:
            box.template_ID(rig.animation_data, "action")
            action = rig.animation_data.action
            if action and action.get("tacz_clip"):
                box.label(text=clip_label(action))
        box.operator("tacz.new_action", icon="ADD")
        box.operator("tacz.key_pose", icon="KEY_HLT")
        box.operator("tacz.record_idle", icon="POSE_HLT")
        if rig.animation_data and rig.animation_data.action:
            action = rig.animation_data.action
            draw_event(layout, action, clip_label(action), context.scene)
            draw_browser(layout, context.scene)
            draw_sounds(layout, context.scene, action)

        box = layout.box()
        box.label(text=tr("Export"), icon="EXPORT")
        draw_ads(box, rig)
        pack = box.operator("tacz.export_animation", text=tr("Export TaCZ bundle"), icon="PACKAGE")
        pack.scope = "ALL"
        pack.include_model = True
        box.operator("tacz.export_animation", text=tr("Export animations (.json)")).scope = "ALL"
        box.operator("tacz.export_geometry")
        box.operator("tacz.export_obj")
        draw_archive(layout, context.scene.tacz_archive)


CLASSES = (
    TACZ_AdsSettings, TACZ_OT_ads_source, TACZ_OT_ads_deagle,
    TACZ_Resource, TACZ_Archive, TACZ_OT_archive,
    *SOUND_CLASSES,
    TACZ_OT_audio_browser, TACZ_OT_audio_add,
    TACZ_OT_reload_event,
    TACZ_OT_fit_hands,
    TACZ_Settings, TACZ_OT_import, TACZ_OT_import_obj, TACZ_OT_demo, TACZ_OT_texture, TACZ_OT_controls,
    TACZ_OT_toggle_hands, TACZ_OT_detach_hands, TACZ_OT_magazines, TACZ_OT_quaternion,
    TACZ_OT_viewmodel_camera, TACZ_OT_setup_camera, TACZ_OT_lookat, TACZ_OT_new_action,
    TACZ_OT_key_pose, TACZ_OT_record_idle, TACZ_OT_validate,
    TACZ_OT_begin_pivots, TACZ_OT_finish_pivots, TACZ_OT_center_pivots, TACZ_OT_refresh_controls,
    TACZ_OT_export_animation,
    TACZ_OT_export_geometry, TACZ_OT_export_obj, TACZ_PT_tools,
)


def import_menu(self, context):
    self.layout.operator("tacz.import_geometry", text=tr("TaCZ Model (.json / .bbmodel)"))
    self.layout.operator("tacz.import_obj", text=tr("TaCZ OBJ (.obj)"))


def export_menu(self, context):
    self.layout.operator("tacz.export_animation", text=tr("TaCZ Animation (.animation.json)"))
    self.layout.operator("tacz.export_geometry", text=tr("TaCZ Bedrock Geometry (.geo.json)"))
    self.layout.operator("tacz.export_obj", text=tr("TaCZ Mesh (.obj)"))


def addon_preferences(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def refresh_language():
    prefs = addon_preferences(bpy.context)
    if not prefs:
        return
    unregister_ui()
    register_ui(prefs.language)
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            area.tag_redraw()


def language_changed(self, context):
    # Do not replace RNA classes during the menu's own update callback.
    if not bpy.app.timers.is_registered(refresh_language):
        bpy.app.timers.register(refresh_language, first_interval=0.05)


class TACZ_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__
    language: EnumProperty(name="Language", items=LANGUAGES, default="EN", update=language_changed)

    def draw(self, context):
        self.layout.prop(self, "language", text="", icon="WORLD")


def register_ui(language):
    set_language(language)
    localize_classes(CLASSES)
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tacz_settings = PointerProperty(type=TACZ_Settings)
    bpy.types.Scene.tacz_archive = PointerProperty(type=TACZ_Archive)
    bpy.types.Object.tacz_ads = PointerProperty(type=TACZ_AdsSettings)


def register():
    bpy.utils.register_class(TACZ_Preferences)
    prefs = addon_preferences(bpy.context)
    register_ui(prefs.language if prefs else "EN")
    register_preview()
    register_browser()
    bpy.types.TOPBAR_MT_file_import.append(import_menu)
    bpy.types.TOPBAR_MT_file_export.append(export_menu)


def unregister():
    unregister_preview()
    unregister_browser()
    bpy.types.TOPBAR_MT_file_export.remove(export_menu)
    bpy.types.TOPBAR_MT_file_import.remove(import_menu)
    if bpy.app.timers.is_registered(refresh_language):
        bpy.app.timers.unregister(refresh_language)
    unregister_ui()
    bpy.utils.unregister_class(TACZ_Preferences)


def unregister_ui():
    del bpy.types.Scene.tacz_settings
    del bpy.types.Scene.tacz_archive
    del bpy.types.Object.tacz_ads
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
