"""Editable PNG decor associated with a Live2D model package."""

import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import tempfile

from PIL import Image, ImageOps

MANIFEST = "bongoparty.layers.json"
IMAGE_DIR = "bongoparty-layers"
MAX_LAYERS = 16
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_MANIFEST_BYTES = 32 * 1024
LAYER_FILE = re.compile(r"bongoparty-layers/[0-9a-f]{64}\.png\Z")


def _bounded(value, lower, upper):
    if type(value) not in (int, float) or not lower <= value <= upper or not math.isfinite(value):
        raise ValueError("Координата или масштаб слоя вне диапазона")
    return value


def validate_layers(raw):
    if isinstance(raw, dict):
        if raw.get("version") != 1:
            raise ValueError("Неизвестная версия формата слоёв")
        raw = raw.get("layers")
    if not isinstance(raw, list) or len(raw) > MAX_LAYERS:
        raise ValueError(f"Допустимо до {MAX_LAYERS} слоёв")
    result = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Повреждён слой")
        file, side, trigger = (item.get(key) for key in ("file", "side", "trigger"))
        if not isinstance(file, str) or not LAYER_FILE.fullmatch(file):
            raise ValueError("Неверное имя картинки слоя")
        if side not in ("back", "front") or trigger not in ("always", "move", "press"):
            raise ValueError("Неверный тип слоя или условие показа")
        result.append(dict(file=file, side=side, trigger=trigger,
                           x=_bounded(item.get("x"), 0, 1),
                           y=_bounded(item.get("y"), 0, 1),
                           scale=_bounded(item.get("scale"), .05, 2)))
    return result


def load_layers(model):
    manifest = Path(model).parent / MANIFEST
    try:
        with manifest.open("rb") as stream:
            data = stream.read(MAX_MANIFEST_BYTES + 1)
    except FileNotFoundError:
        return []
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("Слишком большой файл слоёв")
    return validate_layers(json.loads(data))


def _inside(parent, target):
    if not target.resolve().is_relative_to(parent.resolve()):
        raise ValueError("Файл слоя находится вне папки модели")
    return target


def image_path(model, file):
    if not isinstance(file, str) or not LAYER_FILE.fullmatch(file):
        raise ValueError("Неверное имя картинки слоя")
    parent = Path(model).parent
    return _inside(parent, parent / file)


def _write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def save_layers(model, items):
    clean = validate_layers(items)
    for item in clean:
        if not image_path(model, item["file"]).is_file():
            raise ValueError("Отсутствует картинка слоя")
    path = Path(model).parent / MANIFEST
    _write(path, json.dumps({"version": 1, "layers": clean}, separators=(",", ":")).encode())
    return clean


def import_image(model, source):
    if not isinstance(source, bytes):
        with Path(source).open("rb") as stream:
            source = stream.read(MAX_IMAGE_BYTES + 1)
    if not source or len(source) > MAX_IMAGE_BYTES:
        raise ValueError("Картинка должна занимать до 5 МБ")
    with Image.open(io.BytesIO(source), formats=("PNG", "JPEG", "WEBP")) as img:
        if img.width * img.height > 16_777_216:
            raise ValueError("Слишком большое разрешение картинки")
        img = ImageOps.exif_transpose(img).convert("RGBA")
        img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="PNG")
    data = out.getvalue()
    file = f"{IMAGE_DIR}/{hashlib.sha256(data).hexdigest()}.png"
    target = image_path(model, file)
    target.parent.mkdir(exist_ok=True)
    if not target.is_file():
        _write(target, data)
    return file
