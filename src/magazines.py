"""Viewport selection and previews for magazine groups rendered by TaCZ."""

from .i18n import tr

import bpy
from mathutils import Matrix

from .bedrock import FormatError
from .rig import EXTENDED_MAGAZINE, rest_matrices, validated_rig

VARIANT = "tacz_mag_variant"
SECOND = "tacz_show_second_magazine"
PROXY = "tacz_magazine_proxy"
MAGAZINE = "magazine"
ADDITIONAL = "additional_magazine"
STANDARD = "mag_standard"
ALL = "ALL"
VARIANTS = (
    (STANDARD, "Standard", "Standard magazine"),
    ("mag_extended_1", "Extended 1", "Level 1 magazine"),
    ("mag_extended_2", "Extended 2", "Level 2 magazine"),
    ("mag_extended_3", "Extended 3", "Level 3 magazine"),
    (ALL, "All variants", "Show all magazine meshes. They may overlap"),
)


def magazine_objects(rig):
    real = {
        obj.get("tacz_model_bone") or obj.vertex_groups[0].name: obj
        for obj in rig.children if obj.type == "MESH" and obj.vertex_groups
        and obj.get("tacz_mesh") in {"model", "variant", "obj"}
    }
    groups = {}
    for name, obj in real.items():
        bone = rig.data.bones.get(name)
        branch = None
        while bone:
            if bone.name == ADDITIONAL:
                groups[obj] = ADDITIONAL
                break
            if bone.name == STANDARD or EXTENDED_MAGAZINE.fullmatch(bone.name):
                branch = bone.name
            if bone.name == MAGAZINE:
                groups[obj] = branch or MAGAZINE
                break
            bone = bone.parent
    return groups


def available_variants(rig, groups=None):
    if groups is None:
        groups = magazine_objects(rig)
    available = {name for name in groups.values() if name not in {MAGAZINE, ADDITIONAL}}
    if MAGAZINE in groups.values() and not available:
        available.add(STANDARD)
    return available


def _create_preview(rig, source, copy_transform):
    data = source.data.copy()
    data.name = f"TaCZ · 2 · {source.data.name}"
    data.transform(copy_transform @ source.matrix_local)
    data.update()
    preview = bpy.data.objects.new(tr("Second magazine · {0}").format(source.name), data)
    rig.users_collection[0].objects.link(preview)
    preview.parent = rig
    preview.matrix_parent_inverse = Matrix.Identity(4)
    preview.matrix_basis = Matrix.Identity(4)
    preview["tacz_mesh"] = "magazine_preview"
    preview[PROXY] = True
    preview.hide_select = True
    preview.vertex_groups.clear()
    group = preview.vertex_groups.new(name=ADDITIONAL)
    group.add(list(range(len(data.vertices))), 1, "REPLACE")
    modifier = preview.modifiers.new("TaCZ", "ARMATURE")
    modifier.object = rig
    return preview


def _build_second(rig, specs, source):
    previous = [obj for obj in rig.children if obj.get(PROXY)]
    created = []
    rest = rest_matrices(specs)
    try:
        if source:
            transform = rest[ADDITIONAL] @ rest[MAGAZINE].inverted()
            for obj in source:
                created.append(_create_preview(rig, obj, transform))
    except Exception:
        for obj in created:
            _remove_proxy(obj)
        raise
    for obj in previous:
        _remove_proxy(obj)


def _remove_proxy(obj):
    mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if not mesh.users:
        bpy.data.meshes.remove(mesh)


def update_magazines(context, rig, variant, show_second):
    _, specs = validated_rig(rig)
    groups = magazine_objects(rig)
    variants = available_variants(rig, groups)
    if variant != ALL and variant not in variants:
        if not variants:
            raise FormatError(tr("No mesh in magazine group."))
        raise FormatError(tr("Magazine variant unavailable."))
    has_additional = ADDITIONAL in rig.data.bones
    if show_second and not has_additional:
        raise FormatError(tr("Missing additional_magazine bone."))
    if "tacz_pivot_setup" in rig:
        raise FormatError(tr("Finish pivot setup before switching variants."))

    visible = [obj for obj, kind in groups.items()
               if kind != ADDITIONAL and (kind == MAGAZINE or variant in (ALL, kind))]
    authored_second = [obj for obj, kind in groups.items() if kind == ADDITIONAL]
    # The second copy uses the selected magazine. In the All view it uses the standard variant.
    primary = variant if variant != ALL else next((name for name, _, _ in VARIANTS if name in variants), STANDARD)
    copies = [obj for obj in visible if groups[obj] in (MAGAZINE, primary)]
    context.view_layer.update()
    _build_second(rig, specs, copies if show_second and not authored_second else [])
    for obj, kind in groups.items():
        obj.hide_set((not show_second) if kind == ADDITIONAL else obj not in visible)
    for group in rig.data.collections:
        if group.get("tacz_extended_variants") or group.name == "Расширенные магазины":
            group.is_visible = variant not in {STANDARD}
    rig[VARIANT], rig[SECOND] = variant, show_second
