"""Preserve TaCZ's per-axis animation constraint weights during clip replacement."""

from .i18n import tr

import json
from pathlib import Path

import bpy
from bpy.props import FloatProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .bedrock import FormatError, is_number, read_json
from .rig import rig_from_context


class TACZ_AdsSettings(bpy.types.PropertyGroup):
    strength: FloatProperty(name="ADS strength", subtype="PERCENTAGE", default=100, min=0, max=200,
                            description="Multiplier for original shoot values. 100% restores the original")
    reference: StringProperty()
    label: StringProperty()
    cache: StringProperty()


def extract(document):
    animations = document.get("animations")
    if not isinstance(animations, dict):
        raise FormatError(tr("Select an .animation.json with an animations section."))
    channels = {}
    for name, clip in animations.items():
        bones = clip.get("bones") if isinstance(clip, dict) else None
        if isinstance(bones, dict) and isinstance(bones.get("constraint"), dict) and bones["constraint"]:
            channels[name] = bones["constraint"]
    return channels


def scale_value(value, factor):
    if isinstance(value, dict):
        return {key: item if key == "lerp_mode" else scale_value(item, factor)
                for key, item in value.items()}
    if isinstance(value, list):
        return [scale_value(item, factor) for item in value]
    if is_number(value):
        return round(max(-1, min(1, value * factor)), 7)
    raise FormatError(tr("Expression in constraint. Use 100% to preserve it."))


def apply_constraints(rig, document, clips):
    settings = rig.tacz_ads
    existing = extract(document)
    reference = json.loads(settings.reference or "{}")
    cache = json.loads(settings.cache or "{}")
    factor = settings.strength / 100
    for name, clip in clips.items():
        previous = existing.get(name)
        remembered = cache.get(name, {})
        original = reference.get(name)
        if original is None:
            if previous is not None and previous != remembered.get("output"):
                original = previous
            else:
                original = remembered.get("original")
        if original is None:
            original = clip["bones"].get("constraint")
        if name == "shoot" and factor != 1 and not original:
            if "constraint" not in rig.data.bones:
                raise FormatError(tr("ADS motion requires a constraint group."))
            original = {"rotation": [0.5] * 3, "position": [0.5] * 3}
        if not original:
            continue
        result = original
        if name == "shoot" and factor != 1:
            result = {key: scale_value(value, factor) if key in {"position", "rotation"} else value
                      for key, value in original.items()}
        clip["bones"]["constraint"] = result
        cache[name] = {"original": original, "output": result}
    encoded = json.dumps(cache, separators=(",", ":"), allow_nan=False)
    if settings.cache != encoded:
        settings.cache = encoded


class TACZ_OT_ads_source(bpy.types.Operator, ImportHelper):
    bl_idname = "tacz.ads_source"
    bl_label = "Load constraint from JSON"
    bl_options = {"UNDO"}
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        settings = rig_from_context(context).tacz_ads
        try:
            channels = extract(read_json(self.filepath, relaxed=True))
            if not channels:
                raise FormatError(tr("No constraint channels in this file."))
            settings.reference = json.dumps(channels, allow_nan=False)
        except (OSError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        settings.label = Path(self.filepath).name
        settings.cache = ""
        self.report({"INFO"}, tr("Constraint channels loaded — {0}.").format(len(channels)))
        return {"FINISHED"}


class TACZ_OT_ads_deagle(bpy.types.Operator):
    bl_idname = "tacz.ads_deagle"
    bl_label = "Restore Deagle"
    bl_description = "Apply TaCZ Deagle defaults for static_idle and shoot"
    bl_options = {"UNDO"}

    def execute(self, context):
        settings = rig_from_context(context).tacz_ads
        # TaCZ Forge 1.20.1, deagle.animation.json, ICA weights (dimensionless).
        channels = json.loads(settings.reference or "{}")
        channels["static_idle"] = {"rotation": [0.2] * 3, "position": [0.2] * 3}
        channels["shoot"] = {
            "rotation": {"0.1667": [0.7, 0.4, 0.4], "0.2667": [0, 0, 0]},
            "position": {"0.1667": [0.2, 0.3, 1], "0.2667": [0, 0, 0]},
        }
        settings.reference = json.dumps(channels)
        settings.strength = 100
        settings.label = "Deagle · static_idle + shoot"
        self.report({"INFO"}, tr("Rig settings restored. Export all clips."))
        return {"FINISHED"}


def draw_ads(layout, rig):
    if "constraint" not in rig.data.bones:
        return
    settings = rig.tacz_ads
    box = layout.box()
    box.label(text=tr("ADS visual recoil"), icon="CAMERA_DATA")
    box.prop(settings, "strength", slider=True)
    if settings.label:
        box.label(text=settings.label, icon="CHECKMARK")
    box.operator("tacz.ads_source", icon="FILE_FOLDER")
    if "deagle" in rig.name.lower() or "Deagle" in rig.data.bones:
        box.operator("tacz.ads_deagle", icon="FILE_REFRESH")
