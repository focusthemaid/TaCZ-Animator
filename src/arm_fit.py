"""Preview both Minecraft arm widths without changing rest poses or animation."""
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatVectorProperty
from mathutils import Vector

from .bedrock import HANDS, FormatError
from .i18n import tr
from .rig import UNIT, rest_matrices, rig_from_context, validated_rig

SHAPE = "TaCZ · Player preview"
PAD = 0.25


class TACZ_OT_fit_hands(bpy.types.Operator):
    bl_idname = "tacz.fit_hands"
    bl_label = "Arm preview and fit"
    bl_options = {"UNDO"}
    style: EnumProperty(name="Preview", items=(("ORIGINAL","Original",""),("STEVE","Steve",""),("ALEX","Alex","")))
    sleeve: BoolProperty(name="Sleeves (+0.25 px)")
    left: FloatVectorProperty(name="Left offset (px)", precision=3, step=1, default=(0,0,0))
    right: FloatVectorProperty(name="Right offset (px)", precision=3, step=1, default=(0,0,0))
    reset: BoolProperty(default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT","POSE"} and rig_from_context(context) is not None

    def invoke(self, context, event):
        rig = rig_from_context(context)
        if not self.reset:
            self.left = rig.get("tacz_fit_left", (0,0,0))
            self.right = rig.get("tacz_fit_right", (0,0,0))
            if not self.properties.is_property_set("style"):
                self.style = rig.get("tacz_fit_style", "ORIGINAL")
            if not self.properties.is_property_set("sleeve"):
                self.sleeve = rig.get("tacz_fit_sleeve", False)
        if self.reset or self.quick:
            return self.execute(context)
        return context.window_manager.invoke_props_dialog(self, width=380)

    quick: BoolProperty(default=False, options={"SKIP_SAVE"})

    def draw(self, context):
        self.layout.prop(self,"style",expand=True)
        self.layout.prop(self,"sleeve")
        self.layout.label(text=tr("Only the offsets affect export."))
        self.layout.prop(self,"left")
        self.layout.prop(self,"right")

    def execute(self, context):
        rig = rig_from_context(context)
        if self.reset:
            self.style, self.sleeve = "ORIGINAL", False
            self.left = self.right = (0,0,0)
        try:
            context.view_layer.update()
            rest = rest_matrices(validated_rig(rig)[1])
            updates = []
            for obj in rig.children:
                kind = obj.get("tacz_mesh")
                if kind not in ("left", "right") or obj.type != "MESH":
                    continue
                if len(obj.data.vertices) != 8 or obj.data.users != 1:
                    raise FormatError(tr("Preview requires unshared cube arms."))
                keys = obj.data.shape_keys
                if keys and (not keys.use_relative or not obj.get("tacz_fit_shape")
                             or len(keys.key_blocks)!=2 or SHAPE not in keys.key_blocks):
                    raise FormatError(tr("Preview requires unshared cube arms."))
                right = kind == "right"
                transform = rest[HANDS[right]].inverted() @ obj.matrix_local
                inverse = transform.inverted()
                points = [transform @ v.co / UNIT for v in obj.data.vertices]
                lo = Vector([min(v[i] for v in points) for i in range(3)])
                hi = Vector([max(v[i] for v in points) for i in range(3)])
                width = {"STEVE":4, "ALEX":3}.get(self.style,hi.x-lo.x)
                pad = PAD if self.sleeve else 0
                offset = Vector(self.right if right else self.left)
                center = (lo+hi)*0.5
                coords = []
                for v in points:
                    q = v.copy()
                    # Keep the inner face on the same plane for both models.
                    if (v.x > center.x) == right:
                        q.x = lo.x + width if right else hi.x - width
                    for i in range(3):
                        q[i] += pad if v[i]>center[i] else -pad
                    coords.append(inverse @ ((q+offset)*UNIT))
                updates.append((obj,coords))
            if not updates:
                raise FormatError(tr("Selected arm bones missing from model."))
        except (ValueError, KeyError) as e:
            self.report({"ERROR"},str(e))
            return {"CANCELLED"}
        for obj,coords in updates:
            if not obj.data.shape_keys:
                if self.reset:
                    continue
                obj.shape_key_add(name="Basis",from_mix=False)
                obj.shape_key_add(name=SHAPE,from_mix=False)
                obj["tacz_fit_shape"] = True
            key = obj.data.shape_keys.key_blocks[SHAPE]
            for point,co in zip(key.data,coords):
                point.co = co
            key.value = 0 if self.reset else 1
            obj.data.update()
        rig["tacz_fit_style"], rig["tacz_fit_sleeve"] = self.style, self.sleeve
        rig["tacz_fit_left"], rig["tacz_fit_right"] = list(self.left), list(self.right)
        return {"FINISHED"}


def draw_fit(box,rig):
    box.operator("tacz.fit_hands",icon="MOD_ARMATURE")
    row = box.row(align=True)
    for style in ("Steve","Alex"):
        op = row.operator("tacz.fit_hands",text=style,depress=rig.get("tacz_fit_style")==style.upper())
        op.style,op.quick=style.upper(),True
    op=row.operator("tacz.fit_hands",text=tr("Reset fit"),icon="LOOP_BACK")
    op.reset=True

