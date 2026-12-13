"""Preview TaCZ first-person positioning and camera-bone rotation."""

from math import radians, tan

import bpy
from mathutils import Matrix, Vector

from .bedrock import CAMERA, IDLE_VIEW

VIEWMODEL = "tacz_viewmodel_camera"


def viewmodel_camera(rig):
    return next((obj for obj in rig.children if obj.type == "CAMERA" and obj.get(VIEWMODEL)), None)


def create_viewmodel_camera(context, rig, rests, reset=False):
    existing = viewmodel_camera(rig)
    if existing is not None and not reset:
        return existing
    anchor = rests.get(IDLE_VIEW, rests.get(CAMERA))
    horizontal_fov = radians(90)
    if anchor is not None:
        # Source axes are X across the model, Y toward the viewer, Z up.
        neutral = Vector((0, -1, 0)).to_track_quat("-Z", "Y").to_matrix().to_4x4()
        local = anchor @ neutral
        distance = 1.0
    else:
        local, distance = fit_camera(context, rig, horizontal_fov)

    camera = existing
    if camera is None:
        data = bpy.data.cameras.new(f"{rig.name} · Viewmodel")
        camera = bpy.data.objects.new(data.name, data)
        rig.users_collection[0].objects.link(camera)
        camera[VIEWMODEL] = True
    camera.data.sensor_fit = "HORIZONTAL"
    camera.data.lens_unit = "FOV"
    camera.data.angle_x = horizontal_fov
    camera.data.shift_x = camera.data.shift_y = 0
    camera.data.clip_start = max(0.001, min(0.02, distance * 0.02))
    camera.data.clip_end = max(50, distance * 12)
    camera.data.display_size = min(0.22, distance / 4)
    camera.parent = rig
    camera.parent_type = "OBJECT"
    camera.parent_bone = ""
    camera.matrix_parent_inverse = Matrix.Identity(4)
    camera.rotation_mode = "QUATERNION"
    camera.matrix_basis = local
    rotation = camera.constraints.get(VIEWMODEL)
    if CAMERA in rig.pose.bones:
        if rotation is None:
            rotation = camera.constraints.new("COPY_ROTATION")
            rotation.name = VIEWMODEL
        rotation.target = rig
        rotation.subtarget = CAMERA
        rotation.target_space = rotation.owner_space = "LOCAL"
        rotation.mix_mode = "AFTER"
    if context.scene.camera is None:
        context.scene.camera = camera
    return camera


def fit_camera(context, rig, horizontal_fov):
    context.view_layer.update()
    points = [obj.matrix_local @ Vector(point) for obj in rig.children
              if obj.type == "MESH" and obj.get("tacz_mesh") in {"model", "obj"}
              for point in obj.bound_box]
    if points:
        center = Vector(tuple((min(point[i] for point in points) + max(point[i] for point in points)) / 2
                              for i in range(3)))
    else:
        center = Vector((0, -0.5, 0.45))
        points = [center + Vector((0, 0.3, 0)), center + Vector((0, -0.3, 0))]
    direction = Vector((0.16, -1.0, -0.08)).normalized()
    orientation = direction.to_track_quat("-Z", "Y")
    inverse = orientation.inverted()
    half_width = tan(horizontal_fov / 2)
    render = context.scene.render
    aspect = render.resolution_x * render.pixel_aspect_x / (render.resolution_y * render.pixel_aspect_y)
    half_height = half_width / aspect
    relative = [inverse @ (point - center) for point in points]
    distance = max(0.45, max(
        point.z + 1.28 * max(abs(point.x) / half_width, abs(point.y) / half_height)
        for point in relative
    ))
    local = orientation.to_matrix().to_4x4()
    local.translation = center - direction * distance
    return local, distance


def show_viewmodel_camera(context, camera):
    area = context.area
    if area is not None and area.type == "VIEW_3D":
        space = area.spaces.active
        space.use_local_camera = True
        space.camera = camera
        if space.region_3d:
            space.region_3d.view_perspective = "CAMERA"
    else:
        context.scene.camera = camera
