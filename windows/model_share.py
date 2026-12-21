"""Transfer only the files needed to render a two-person room's selected pet."""
import base64
import hashlib
import io
import json
import queue
import re
import secrets
import shutil
import stat
import tempfile
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image
from network import ROOM_LIMIT

MAX_PACKAGE = 64 * 1024 * 1024
MAX_FILES = 128
MAX_PIXELS = 32 * 1024 * 1024
CHUNK = 48 * 1024
REQUEST_ATTEMPTS = 10
RETRY_DELAYS = (2.0, 5.0, 12.0)
KEY = re.compile(r"[0-9a-f]{64}")
MANIFEST = "bongoparty.layers.json"
INVALID_WINDOWS_NAMES = {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(10)],
                         *[f"LPT{i}" for i in range(10)]}


def _safe_name(value):
    if not isinstance(value, str) or not value or len(value) > 180:
        raise ValueError("Недопустимый путь к ресурсу модели.")
    value = value.replace(chr(92), "/")
    parts = value.split("/")
    if any(not p or p in (".", "..") or p.endswith((" ", "."))
           or p.split(".")[0].upper() in INVALID_WINDOWS_NAMES
           or any(ord(c) < 32 or c in '<>:"|?*' for c in p) for p in parts):
        raise ValueError("Недопустимый путь к ресурсу модели.")
    return PurePosixPath(value).as_posix()


def _reference(value, suffixes):
    path = _safe_name(value)
    if not path.lower().endswith(suffixes):
        raise ValueError("Неподдерживаемый тип ресурса модели.")
    return path


def model_files(model):
    """Return absolute paths of the exact transferable files."""
    model = Path(model).resolve(strict=True)
    root = model.parent
    names = {_reference(model.name, (".model3.json",))}

    def resolve(name, limit=MAX_PACKAGE):
        candidate = root.joinpath(*name.split("/"))
        path = candidate.resolve(strict=True)
        if path != candidate or not path.is_relative_to(root) or not path.is_file():
            raise ValueError("Ресурс находится за пределами папки модели.")
        size = path.stat().st_size
        if not 0 < size <= limit:
            raise ValueError("Превышен размер файла модели.")
        return path

    description = json.loads(resolve(model.name, 256 * 1024).read_text("utf-8-sig"))
    if description == {"BongoPartyLayers": 1}:
        from pet_layers import validate
        manifest = resolve("pet-layer-model.json", 65536)
        document = validate(json.loads(manifest.read_text("utf-8")))
        files = {f for layer in document["layers"] for f in (layer["image"], layer["alternate"]) if f}
        files.update((document.get("afk") or {}).get("frames", []))
        paths = [model, manifest, *(resolve(f, 5 * 1024 * 1024) for f in sorted(files))]
        if sum(p.stat().st_size for p in paths) > MAX_PACKAGE:
            raise ValueError("Пакет питомца превышает 64 МиБ.")
        return paths
    refs = description["FileReferences"]
    if not isinstance(refs, dict) or set(refs) - {
            "Moc", "Textures", "Physics", "Pose", "UserData", "DisplayInfo", "Expressions", "Motions"}:
        raise ValueError("Неподдерживаемые ссылки Live2D.")
    names.add(_reference(refs["Moc"], (".moc3",)))
    textures = refs["Textures"]
    if not isinstance(textures, list) or not 1 <= len(textures) <= 16:
        raise ValueError("Некорректный список текстур.")
    for name in textures:
        names.add(_reference(name, (".png",)))
    for field, suffix in (("Physics", ".physics3.json"), ("Pose", ".pose3.json"),
                          ("UserData", ".userdata3.json"), ("DisplayInfo", ".cdi3.json")):
        if refs.get(field):
            names.add(_reference(refs[field], (suffix,)))
    for entry in refs.get("Expressions", []):
        names.add(_reference(entry["File"], (".exp3.json",)))
    for entries in refs.get("Motions", {}).values():
        for entry in entries:
            names.add(_reference(entry["File"], (".motion3.json",)))
            if entry.get("Sound"):
                names.add(_reference(entry["Sound"], (".wav", ".ogg", ".flac", ".mp3")))
    for name in ("resources/background.png", "resources/left-keys/KeyA.png"):
        if (root / name).is_file():
            names.add(name)
    if (root / MANIFEST).is_file():
        from layers import validate_layers
        manifest = resolve(MANIFEST, 64 * 1024)
        for layer in validate_layers(json.loads(manifest.read_text("utf-8-sig"))):
            names.add(_reference(layer["file"], (".png",)))
        names.add(MANIFEST)
    sprite_path = root / "bongoparty-sprite.json"
    if sprite_path.is_file():
        from layers import LAYER_FILE
        sprite = json.loads(resolve("bongoparty-sprite.json", 32768).read_text("utf-8"))
        files = sprite.get("layers") if isinstance(sprite, dict) and sprite.get("version") == 1 else None
        if not isinstance(files, list) or len(files) != 18 or any(not isinstance(f, str) or not LAYER_FILE.fullmatch(f) for f in files):
            raise ValueError("Некорректная модель из слоёв.")
        blink = sprite.get("blink")
        if blink is not None:
            if not isinstance(blink, str) or not LAYER_FILE.fullmatch(blink):
                raise ValueError("Некорректный слой моргания.")
            names.add(blink)
        frames = sprite.get("frames")
        frame_keys = {"upper", "desk", "keyboard", "mouse_rest", "mouse_left", "mouse_right", "hand_mouse_rest", "hand_mouse_press", "hand_mouse_left", "hand_mouse_right", "hand_key_rest", "hand_key_press", "half_R", "half_L", "closed_R", "closed_L"}
        if frames is not None:
            if not isinstance(frames, dict) or set(frames) != frame_keys or any(not isinstance(f, str) or not LAYER_FILE.fullmatch(f) for f in frames.values()):
                raise ValueError("Некорректные кадры питомца.")
            names.update(frames.values())
        names.add("bongoparty-sprite.json")
        names.update(files)
    layered_path = root / "pet-layer-model.json"
    if layered_path.is_file():
        from pet_layers import validate
        document = validate(json.loads(resolve("pet-layer-model.json", 65536).read_text("utf-8")))
        names.add("pet-layer-model.json")
        names.update((document.get("afk") or {}).get("frames", []))
        for layer in document["layers"]:
            names.add(_reference(layer["image"], (".png",)))
            if layer["alternate"]:
                names.add(_reference(layer["alternate"], (".png",)))
    if len(names) > MAX_FILES or len({name.casefold() for name in names}) != len(names):
        raise ValueError("Некорректный список ресурсов модели.")
    paths = [resolve(name) for name in sorted(names)]
    if sum(p.stat().st_size for p in paths) > MAX_PACKAGE:
        raise ValueError("Пакет питомца превышает 64 МиБ.")
    return paths


def model_key(path):
    path = Path(path).resolve()
    digest = hashlib.sha256()
    for file in model_files(path):
        digest.update(file.relative_to(path.parent).as_posix().encode("utf-8") + b"\0")
        digest.update(file.stat().st_size.to_bytes(8, "big"))
        with file.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _pack(model):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
        for path in model_files(model):
            archive.write(path, path.relative_to(model.parent).as_posix())
    if data.tell() > MAX_PACKAGE:
        raise ValueError("Архив питомца превышает 64 МиБ.")
    return data.getvalue()


def _cached(cache, key):
    folder = cache / key
    models = list(folder.glob("*.model3.json"))
    if len(models) == 1 and model_key(models[0]) == key:
        return models[0]
    return None


def _unpack(data, cache, key):
    cache.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="model-", dir=cache))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if not 1 <= len(entries) <= MAX_FILES or sum(e.file_size for e in entries) > MAX_PACKAGE:
                raise ValueError("Пакет питомца слишком велик.")
            names = set()
            for entry in entries:
                name = _safe_name(entry.filename)
                mode = entry.external_attr >> 16
                if (name != entry.filename or entry.is_dir() or stat.S_ISLNK(mode)
                        or name.casefold() in names
                        or not name.lower().endswith((".moc3", ".json", ".png", ".wav", ".ogg", ".flac", ".mp3"))):
                    raise ValueError("Некорректный архив питомца.")
                names.add(name.casefold())
                target = work.joinpath(*name.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(entry))
        models = list(work.glob("*.model3.json"))
        if len(models) != 1 or len(model_files(models[0])) != len(entries) or model_key(models[0]) != key:
            raise ValueError("Полученная модель отличается от выбранной другом.")
        pixels = 0
        for path in model_files(models[0]):
            if path.suffix.lower() == ".moc3":
                with path.open("rb") as stream:
                    if stream.read(4) != b"MOC3":
                        raise ValueError("Некорректный файл Live2D.")
            if path.suffix.lower() == ".png":
                if path.parent.name == "bongoparty-layers" and hashlib.sha256(path.read_bytes()).hexdigest() != path.stem:
                    raise ValueError("Изображение слоя повреждено.")
                with Image.open(path) as image:
                    if image.format != "PNG" or max(image.size) > 4096:
                        raise ValueError("Некорректная текстура модели.")
                    pixels += image.width * image.height
                    if pixels > MAX_PIXELS:
                        raise ValueError("Текстуры модели занимают слишком много памяти.")
                    image.verify()
        try:
            work.rename(cache / key)
        except FileExistsError:
            found = _cached(cache, key)
            if found:
                return found
            raise
        return cache / key / models[0].name
    finally:
        if work.exists():
            shutil.rmtree(work)


class ModelShare:
    def __init__(self, client, own_key, own_path, cache_dir):
        self.client = client
        self.own_key = own_key
        self.own_path = Path(own_path).resolve() if own_path else None
        self.cache = Path(cache_dir)
        self.events = queue.Queue()
        self.requests = queue.Queue(maxsize=ROOM_LIMIT - 1)
        self.wanted = set()
        self.closed = threading.Event()
        self.package = None
        self.download = None
        self.next_reply = 0.
        self.package_expires = 0.
        self.chunk = max(512, min(CHUNK, int(getattr(client, "asset_chunk", CHUNK))))
        self.reply_interval = 0.025 if self.chunk < CHUNK else 0.075
        self.next_chunk_delay = 0.03 if self.chunk < CHUNK else 0.09
        threading.Thread(target=self._run, daemon=True).start()

    def want(self, remote_id, key):
        if not isinstance(key, str) or not KEY.fullmatch(key) or self.closed.is_set():
            return
        pair = (remote_id, key)
        if pair not in self.wanted:
            try:
                self.requests.put_nowait(pair)
                self.wanted.add(pair)
            except queue.Full:
                pass

    def close(self):
        self.closed.set()

    def _run(self):
        while not self.closed.is_set():
            try:
                if self.package is not None and time.monotonic() >= self.package_expires:
                    self.package = None
                self._request()
                source, message = self.client.assets.get(timeout=.045)
                self._message(source, message)
            except queue.Empty:
                continue
            except (OSError, ValueError, TypeError, KeyError, RuntimeError,
                    zipfile.BadZipFile, Image.DecompressionBombError) as exc:
                if self.download:
                    self.events.put(("error", (self.download["key"], str(exc))))
                    self.download = None

    def _request(self):
        if self.download is None:
            peer, key = self.requests.get_nowait() if not self.requests.empty() else (None, None)
            if peer is None:
                return
            try:
                found = _cached(self.cache, key)
                if found:
                    self.events.put(("ready", (key, found)))
                    return
            except (OSError, ValueError, TypeError, KeyError):
                pass
            self.download = dict(peer=peer, key=key, transfer=secrets.token_hex(8),
                                 data=bytearray(), due=0., tries=0, recovery=0, total=None)
        download = self.download
        now = time.monotonic()
        if now < download["due"]:
            return
        if download["tries"] >= REQUEST_ATTEMPTS:
            recovery = download["recovery"]
            if recovery < len(RETRY_DELAYS):
                download["recovery"] = recovery + 1
                download["tries"] = 0
                download["due"] = now + RETRY_DELAYS[recovery]
                self.events.put(("retry", (download["key"], "Связь прервалась. Продолжаем загрузку модели друга…")))
            else:
                self.events.put(("error", (download["key"], "Друг не ответил на запрос модели. Переподключитесь к комнате.")))
                self.download = None
            return
        self.client.send_asset(download["peer"], dict(op="get", key=download["key"], t=download["transfer"],
                                                      i=len(download["data"]) // self.chunk))
        download["tries"] += 1
        # Stagger retries when several friends request the same model together.
        download["due"] = now + .65 + secrets.randbelow(401) / 1000

    def _message(self, source, message):
        op, key, transfer, index = (message.get(k) for k in ("op", "key", "t", "i"))
        if (not isinstance(transfer, str) or not re.fullmatch(r"[a-f0-9]{16}", transfer)
                or type(index) is not int or not 0 <= index < (MAX_PACKAGE + self.chunk - 1) // self.chunk):
            return
        if op == "get":
            self._serve(source, key, transfer, index)
            return
        download = self.download
        if (not download or source != download["peer"] or key != download["key"]
                or transfer != download["transfer"] or index != len(download["data"]) // self.chunk):
            return
        if op == "error":
            self.events.put(("error", (key, "Модель друга недоступна для передачи.")))
            self.download = None
            return
        if op != "data":
            return
        total, encoded = message.get("size"), message.get("data")
        if (type(total) is not int or not len(download["data"]) < total <= MAX_PACKAGE
                or (download["total"] is not None and total != download["total"])
                or not isinstance(encoded, str) or len(encoded) > ((self.chunk + 2) // 3) * 4):
            return
        chunk = base64.b64decode(encoded, validate=True)
        if len(chunk) != min(self.chunk, total - len(download["data"])):
            return
        download["data"].extend(chunk)
        download["total"] = total
        download["due"] = time.monotonic() + self.next_chunk_delay
        download["tries"] = 0
        download["recovery"] = 0
        if len(download["data"]) == total:
            path = _unpack(download["data"], self.cache, key)
            self.events.put(("ready", (key, path)))
            self.download = None

    def _serve(self, source, key, transfer, index):
        if not self.own_path or key != self.own_key or time.monotonic() < self.next_reply:
            return
        self.next_reply = time.monotonic() + self.reply_interval
        self.package_expires = self.next_reply + 60.
        reply = dict(op="data", key=key, t=transfer, i=index)
        try:
            if self.package is None:
                if model_key(self.own_path) != self.own_key:
                    raise ValueError("Модель была изменена.")
                self.package = _pack(self.own_path)
            start = index * self.chunk
            if start >= len(self.package):
                return
            reply.update(size=len(self.package),
                         data=base64.b64encode(self.package[start:start + self.chunk]).decode("ascii"))
        except (OSError, ValueError, KeyError, TypeError):
            reply["op"] = "error"
        self.client.send_asset(source, reply)
