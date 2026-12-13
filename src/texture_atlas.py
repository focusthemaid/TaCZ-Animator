"""Pack project textures into a PNG readable by the TaCZ renderer."""

from .i18n import tr

from base64 import b64decode
from math import ceil, sqrt
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import zlib

import bpy
import numpy as np

from .bedrock import FormatError, is_number


PNG = b"\x89PNG\r\n\x1a\n"
MAX_SIDE = 4096


def png_rgba(pixels, width, height):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    row = width * 4
    scanlines = b"".join(b"\0" + pixels[i:i + row] for i in range(0, len(pixels), row))
    return PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + chunk(
        b"IDAT", zlib.compress(scanlines)
    ) + chunk(b"IEND", b"")


def image_payload(spec, model_path, try_sibling):
    source = spec.get("source")
    if isinstance(source, str) and source.startswith("data:image/"):
        header, _, base64 = source.partition(",")
        ext = header.removeprefix("data:image/").removesuffix(";base64")
        if header.endswith(";base64") and ext in {"png", "jpeg", "jpg", "webp", "bmp", "gif"}:
            try:
                return b64decode(base64, validate=True), ext
            except ValueError as error:
                raise FormatError(tr("Could not read embedded texture.")) from error
    candidates = []
    for key in ("relative_path", "path", "name"):
        ref = spec.get(key)
        if isinstance(ref, str) and ref and not ref.startswith(("http:", "https:", "data:")):
            item = Path(ref.replace("\\", "/"))
            if not item.is_absolute():
                candidates.append(model_path.parent / item)
            else:
                candidates.append(item)
                candidates.append(model_path.parent / item.name)
    if try_sibling:
        candidates.append(model_path.with_suffix(".png"))
    for candidate in candidates:
        ext = candidate.suffix.lower().removeprefix(".")
        if ext in {"png", "jpeg", "jpg", "webp", "bmp", "gif"} and candidate.is_file():
            if candidate.stat().st_size > 64 * 1024 * 1024:
                raise FormatError(tr("Source texture exceeds 64 MB."))
            return candidate.read_bytes(), ext
    return None, ""


def pixel_array(payload, ext, directory):
    path = Path(directory) / f"source.{ext}"
    path.write_bytes(payload)
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        width, height = image.size
        if width < 1 or height < 1 or max(width, height) > MAX_SIDE:
            raise FormatError(tr("Cannot read texture or it exceeds 4096 × 4096."))
        image.colorspace_settings.name = "Non-Color"
        flat = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(flat)
        return np.rint(np.clip(flat.reshape(height, width, 4)[::-1], 0, 1) * 255).astype(np.uint8)
    finally:
        bpy.data.images.remove(image)


def next_power(size):
    return 1 << (size - 1).bit_length()


def place_tiles(tiles):
    ready = sorted(tiles, key=lambda tile: (-tiles[tile].shape[0], -tiles[tile].shape[1]))
    area = sum((image.shape[0] + 2) * (image.shape[1] + 2) for image in tiles.values())
    widest = max(image.shape[1] + 2 for image in tiles.values())
    target = next_power(max(widest, ceil(sqrt(area))))
    while target <= MAX_SIDE:
        x = y = row = 0
        positions = {}
        for key in ready:
            height, width = tiles[key].shape[:2]
            if x + width + 2 > target:
                x, y, row = 0, y + row, 0
            positions[key] = (x + 1, y + 1)
            x += width + 2
            row = max(row, height + 2)
        if y + row <= MAX_SIDE:
            atlas = np.zeros((next_power(y + row), target, 4), dtype=np.uint8)
            for key, (x, y) in positions.items():
                pixels = np.pad(tiles[key], ((1, 1), (1, 1), (0, 0)), mode="edge")
                h, w = pixels.shape[:2]
                atlas[y - 1:y - 1 + h, x - 1:x - 1 + w] = pixels
            return atlas, positions
        target *= 2
    raise FormatError(tr("Textures exceed the 4096 × 4096 atlas."))


def prepare_texture(specs, default_size, bindings, model_path):
    if not specs:
        return None, default_size, None
    ids = sorted({index for _, index, _ in bindings}) or [0]
    logical, sources, missing = {}, {}, []
    decoded_pixels = 0
    with TemporaryDirectory(prefix="tacz_texture_") as scratch:
        for index in ids:
            spec = specs[index]
            size = tuple(spec.get(key, fallback) for key, fallback in zip(("uv_width", "uv_height"), default_size))
            logical[index] = tuple(int(dim) if is_number(dim) and 1 <= dim <= MAX_SIDE else fallback
                                   for dim, fallback in zip(size, default_size))
            payload, ext = image_payload(spec, model_path, len(ids) == 1)
            if payload is None:
                missing.append(str(spec.get("name") or f"#{index}"))
            else:
                pixels = pixel_array(payload, ext, scratch)
                decoded_pixels += pixels.shape[0] * pixels.shape[1]
                if decoded_pixels > MAX_SIDE * MAX_SIDE * 2:
                    raise FormatError(tr("Total texture size too large."))
                sources[index] = (pixels, payload if payload.startswith(PNG) else None)
    if not sources:
        return None, default_size, tr("Missing PNGs — ") + ", ".join(missing)
    if len(ids) == 1 and not any(rotation for _, _, rotation in bindings):
        index = ids[0]
        pixels, original = sources[index]
        return original or png_rgba(pixels.tobytes(), pixels.shape[1], pixels.shape[0]), logical[index], None

    scale = min(8, max(1, ceil(max(
        max(pixels.shape[1] / logical[index][0], pixels.shape[0] / logical[index][1])
        for index, (pixels, _) in sources.items()
    ))))
    tiles = {}
    total_pixels = 0
    for index in ids:
        width, height = (side * scale for side in logical[index])
        total_pixels += (width + 2) * (height + 2)
        if max(width, height) + 2 > MAX_SIDE or total_pixels > MAX_SIDE * MAX_SIDE:
            raise FormatError(tr("Textures exceed the 4096 × 4096 atlas."))
        if index in sources:
            pixels = sources[index][0]
            x = np.minimum(((np.arange(width) + 0.5) * pixels.shape[1] / width).astype(int), pixels.shape[1] - 1)
            y = np.minimum(((np.arange(height) + 0.5) * pixels.shape[0] / height).astype(int), pixels.shape[0] - 1)
            tiles[index] = pixels[y[:, None], x[None, :]]
        else:
            tile = np.empty((height, width, 4), dtype=np.uint8)
            tile[:] = [240, 32, 180, 255]
            tiles[index] = tile

    changes = []
    for entry, index, rotation in bindings:
        key = index
        if rotation and "uv_size" in entry:
            key = (index, *entry["uv"], *entry["uv_size"], rotation)
            if key not in tiles:
                x, y = entry["uv"]
                w, h = entry["uv_size"]
                width, height = max(1, ceil(abs(w) * scale)), max(1, ceil(abs(h) * scale))
                total_pixels += (width + 2) * (height + 2)
                if max(width, height) + 2 > MAX_SIDE or total_pixels > MAX_SIDE * MAX_SIDE:
                    raise FormatError(tr("UV rotations made the atlas too large."))
                source = tiles[index]
                xs = np.floor(x * scale + (np.arange(width) + 0.5) * w * scale / width)
                ys = np.floor(y * scale + (np.arange(height) + 0.5) * h * scale / height)
                xs = np.clip(xs, 0, source.shape[1] - 1).astype(int)
                ys = np.clip(ys, 0, source.shape[0] - 1).astype(int)
                tiles[key] = np.rot90(source[ys[:, None], xs[None, :]], -(rotation // 90))
        changes.append((entry, key))
    atlas, origins = place_tiles(tiles)
    for entry, key in changes:
        x, y = origins[key]
        if isinstance(key, tuple):
            height, width = tiles[key].shape[:2]
            entry["uv"] = [x / scale, y / scale]
            entry["uv_size"] = [width / scale, height / scale]
        else:
            entry["uv"] = [entry["uv"][0] + x / scale, entry["uv"][1] + y / scale]
    # TaCZ dimensions are integral logical UV units, distinct from image pixel resolution.
    extra_h, extra_w = (-atlas.shape[0]) % scale, (-atlas.shape[1]) % scale
    if extra_h or extra_w:
        atlas = np.pad(atlas, ((0, extra_h), (0, extra_w), (0, 0)))
    height, width = atlas.shape[:2]
    note = tr("Missing textures replaced — ") + ", ".join(missing) if missing else None
    return png_rgba(atlas.tobytes(), width, height), (width // scale, height // scale), note
