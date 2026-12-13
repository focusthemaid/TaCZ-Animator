"""Independent UI locale. Blender stores RNA labels when a class is registered."""
import json
from pathlib import Path

LANGUAGES = (("EN", "English", ""), ("RU", "Русский", ""), ("ES", "Español", ""),
             ("JA", "日本語", ""), ("ZH", "简体中文", ""))
_catalog = json.loads(Path(__file__).with_name("messages.json").read_text(encoding="utf8"))
_locale = 0
_original = {}
_enums = {}


def set_language(code):
    global _locale
    _locale = next((i for i, item in enumerate(LANGUAGES) if item[0] == code), 0)


def tr(text):
    if _locale and text in _catalog:
        return _catalog[text][_locale - 1]
    return text


def enum_items(items):
    # Blender retains references to strings supplied by dynamic enum callbacks.
    key = (_locale, tuple(items))
    if key not in _enums:
        _enums[key] = [(identifier, tr(label), tr(hint), *rest)
                       for identifier, label, hint, *rest in items]
    return _enums[key]


def localize_classes(classes):
    for cls in classes:
        for attr in ("bl_label", "bl_description"):
            if attr in cls.__dict__:
                original = _original.setdefault((cls, attr), getattr(cls, attr))
                setattr(cls, attr, tr(original))
        for field, prop in cls.__dict__.get("__annotations__", {}).items():
            if not hasattr(prop, "keywords"):
                continue
            options = prop.keywords
            for attr in ("name", "description", "items"):
                if attr not in options or callable(options[attr]):
                    continue
                original = _original.setdefault((cls, field, attr), options[attr])
                options[attr] = enum_items(original) if attr == "items" else tr(original)
