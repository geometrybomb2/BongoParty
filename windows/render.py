"""Transparent Windows Live2D pet. Invoke with model3.json, x, y, optional width/height."""
import ctypes as C
from ctypes import wintypes as W
import json
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame
import live2d
from OpenGL import GL
from PIL import Image
from layers import image_path, load_layers


class Header(C.Structure):
    _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG),
                ("planes", W.WORD), ("depth", W.WORD), ("compression", W.DWORD),
                ("image_size", W.DWORD), ("xppm", W.LONG), ("yppm", W.LONG),
                ("colors", W.DWORD), ("important", W.DWORD)]


class Blend(C.Structure):
    _fields_ = [(name, C.c_ubyte) for name in ("operation", "flags", "opacity", "alpha")]


class Overlay:
    def __init__(self, x, y, width, height):
        self.user = C.windll.user32
        self.gdi = C.windll.gdi32
        self.user.CreateWindowExW.restype = W.HWND
        self.user.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
            C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
        self.gdi.CreateCompatibleDC.restype = W.HDC
        self.gdi.CreateDIBSection.restype = W.HBITMAP
        self.gdi.SelectObject.restype = W.HGDIOBJ
        style = 0x80000 | 0x20 | 0x80 | 0x08000000 | 0x8  # layered, click-through, tool, no activate, topmost
        self.window = W.HWND(self.user.CreateWindowExW(style, "STATIC", "Bongo Party Pet",
            0x80000000, x, y, width, height, None, None, None, None))
        self.dc = W.HDC(self.gdi.CreateCompatibleDC(None))
        self.data = C.c_void_p()
        header = Header(C.sizeof(Header), width, height, 1, 32)
        self.bitmap = W.HBITMAP(self.gdi.CreateDIBSection(self.dc, C.byref(header), 0,
            C.byref(self.data), None, 0))
        if not self.window or not self.data.value:
            raise C.WinError()
        self.previous = W.HGDIOBJ(self.gdi.SelectObject(self.dc, self.bitmap))
        self.position = W.POINT(x, y)
        self.size = W.SIZE(width, height)
        self.origin = W.POINT(0, 0)
        self.blend = Blend(0, 0, 255, 1)
        self.next_topmost = 0.0
        self.user.ShowWindow(self.window, 4)

    def present(self, pixels):
        now = time.monotonic()
        if now >= self.next_topmost:
            from topmost import ensure_topmost
            ensure_topmost(self.window)
            self.next_topmost = now + .25
        C.memmove(self.data, pixels, len(pixels))
        if not self.user.UpdateLayeredWindow(self.window, None, C.byref(self.position),
                C.byref(self.size), self.dc, C.byref(self.origin), 0, C.byref(self.blend), 2):
            raise C.WinError()

    def close(self):
        self.user.DestroyWindow(self.window)
        self.gdi.SelectObject(self.dc, self.previous)
        self.gdi.DeleteObject(self.bitmap)
        self.gdi.DeleteDC(self.dc)


class ModelArtwork:
    """BongoCat packages store desk and pressed-key artwork outside the moc."""

    def __init__(self, path, canvas, window, preview=False):
        self.window = window
        resources = path.parent / "resources"
        scale = min(window[0] / canvas[0], window[1] / canvas[1])
        size = tuple(max(1, round(d * scale)) for d in canvas)
        position = tuple((w - s) // 2 for w, s in zip(window, size))

        def layer(path):
            if not path or not path.is_file():
                return None
            with Image.open(path) as source:
                pixels = source.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
            result = Image.new("RGBA", window)
            result.paste(pixels, position)
            return result

        self.desk = layer(resources / "background.png")
        key_dir = resources / "left-keys"
        generic = key_dir / "KeyA.png"
        self.key = layer(generic if generic.is_file() else next(iter(sorted(key_dir.glob("*.png"))), None))
        self.decor = {"back": [], "front": []}
        if preview:
            return
        for item in load_layers(path):
            try:
                with Image.open(image_path(path, item["file"]), formats=("PNG",)) as source:
                    if max(source.size) > 1024:
                        continue
                    width = max(1, round(window[0] * item["scale"]))
                    height = max(1, round(width * source.height / source.width))
                    if height > window[1] * 4:
                        # Compose only the visible rows even for a tall source.
                        center_y = window[1] * item["y"]
                        origin_y = center_y - height / 2
                        top = max(0, -origin_y) * source.height / height
                        bottom = min(height, window[1] - origin_y) * source.height / height
                        cropped = source.convert("RGBA")
                        pixels = cropped.resize((width, window[1]), Image.Resampling.LANCZOS,
                                                box=(0, top, source.width, bottom))
                        y = 0
                    else:
                        pixels = source.convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
                        y = round(window[1] * item["y"] - height / 2)
                    x = round(window[0] * item["x"] - width / 2)
                self.decor[item["side"]].append((item["trigger"], pixels, (x, y)))
            except (OSError, ValueError):
                continue

    def compose(self, pixels, keyboard=False, moving=False, pressing=False):
        key = self.key if keyboard else None
        if self.desk is None and key is None and not any(self.decor.values()):
            return pixels
        frame = Image.frombytes("RGBa", self.window, pixels, "raw", "BGRa", 0, -1).convert("RGBA")
        visible = {"always": True, "move": moving, "press": pressing}
        if self.decor["back"]:
            background = Image.new("RGBA", self.window)
            for trigger, picture, position in self.decor["back"]:
                if visible[trigger]:
                    background.alpha_composite(picture, position)
            if self.desk is not None:
                background.alpha_composite(self.desk)
            background.alpha_composite(frame)
            frame = background
        elif self.desk is not None:
            frame = Image.alpha_composite(self.desk, frame)
        if key is not None:
            frame = Image.alpha_composite(frame, key)
        for trigger, picture, position in self.decor["front"]:
            if visible[trigger]:
                frame.alpha_composite(picture, position)
        return frame.convert("RGBa").tobytes("raw", "BGRa", 0, -1)



class SpriteArtwork:
    """Draw an ordered sprite model and move its hands on input."""
    def __init__(self, path, window, preview=False):
        from layers import LAYER_FILE
        manifest = json.loads((path.parent / "bongoparty-sprite.json").read_text("utf-8"))
        files = manifest.get("layers") if manifest.get("version") == 1 else None
        if not isinstance(files, list) or len(files) != 18 or any(not isinstance(f, str) or not LAYER_FILE.fullmatch(f) for f in files):
            raise ValueError("Invalid sprite model")
        self.window = window
        self.decor = ModelArtwork(path, (1, 1), window, preview=preview)
        self.frames = None
        frame_files = manifest.get("frames")
        keys = {"upper", "desk", "keyboard", "mouse_rest", "mouse_left", "mouse_right", "hand_mouse_rest", "hand_mouse_press", "hand_mouse_left", "hand_mouse_right", "hand_key_rest", "hand_key_press", "half_R", "half_L", "closed_R", "closed_L"}
        if frame_files is not None:
            if not isinstance(frame_files, dict) or set(frame_files) != keys or any(not isinstance(f, str) or not LAYER_FILE.fullmatch(f) for f in frame_files.values()):
                raise ValueError("Invalid sprite frames")
            self.frames = {}
            for name, file in frame_files.items():
                with Image.open(image_path(path, file)) as source:
                    image = source.convert("RGBA")
                    image.thumbnail(window, Image.Resampling.LANCZOS)
                    canvas = Image.new("RGBA", window)
                    canvas.alpha_composite(image, ((window[0]-image.width)//2, window[1]-image.height))
                    self.frames[name] = canvas
        self.layers = []
        for file in files:
            with Image.open(image_path(path, file)) as source:
                image = source.convert("RGBA")
                image.thumbnail(window, Image.Resampling.LANCZOS)
                canvas = Image.new("RGBA", window)
                canvas.alpha_composite(image, ((window[0]-image.width)//2, window[1]-image.height))
                self.layers.append(canvas)
        self.base = Image.new("RGBA", window)
        for layer in self.layers[:14]:
            self.base.alpha_composite(layer)
        self.closed = None
        blink = manifest.get("blink")
        if blink is not None:
            if not isinstance(blink, str) or not LAYER_FILE.fullmatch(blink):
                raise ValueError("Invalid blink layer")
            with Image.open(image_path(path, blink)) as source:
                image = source.convert("RGBA")
                image.thumbnail(window, Image.Resampling.LANCZOS)
                overlay = Image.new("RGBA", window)
                overlay.alpha_composite(image, ((window[0]-image.width)//2, window[1]-image.height))
            self.closed = Image.new("RGBA", window)
            for i, layer in enumerate(self.layers[:14]):
                if i == 5:
                    self.closed.alpha_composite(overlay)
                if i not in (5, 6, 7, 8):
                    self.closed.alpha_composite(layer)

    def compose(self, pixels, keyboard=False, moving=False, pressing=False, pointer=(0, 0), mouse=False, blink=False):
        if self.frames is not None:
            frame = self.frames["upper"].copy()
            phase = time.monotonic() % 4.5
            eye = "half" if phase < .06 or .18 <= phase < .24 else "closed" if phase < .18 else None
            if eye:
                for side in ("R", "L"):
                    frame.alpha_composite(self.frames[f"{eye}_{side}"])
            direction = "left" if pointer[0] < -.35 else "right" if pointer[0] > .35 else "rest"
            if mouse:
                direction = "rest"
            mouse_hand = "press" if mouse else direction
            for name in ("desk", "keyboard", f"mouse_{direction}", f"hand_mouse_{mouse_hand}", "hand_key_press" if keyboard else "hand_key_rest"):
                frame.alpha_composite(self.frames[name])
            pixels = frame.convert("RGBa").tobytes("raw", "BGRa", 0, -1)
            return self.decor.compose(pixels, keyboard, moving, pressing)
        frame = (self.closed if blink and self.closed else self.base).copy()
        for index in range(14, 18):
            is_mouse = index in (14, 16)
            dx = round(pointer[0] * self.window[0] * .012) if is_mouse else 0
            dy = round(pointer[1] * self.window[1] * .008) if is_mouse else 0
            if (is_mouse and mouse) or (not is_mouse and keyboard):
                dy += max(1, round(self.window[1] * .012))
            frame.alpha_composite(self.layers[index], (dx, dy))
        pixels = frame.convert("RGBa").tobytes("raw", "BGRa", 0, -1)
        return self.decor.compose(pixels, keyboard, moving, pressing)


def make_artwork(path, canvas, window, preview=False):
    if (path.parent / "bongoparty-sprite.json").is_file():
        return SpriteArtwork(path, window, preview=preview)
    return ModelArtwork(path, canvas, window, preview=preview)

def receive(commands, shared=False):
    try:
        # Windows GUI-subsystem applications have sys.stdin=None, even with a pipe.
        stream = sys.stdin
        if stream is None:
            import msvcrt
            C.windll.kernel32.GetStdHandle.restype = W.HANDLE
            handle = C.windll.kernel32.GetStdHandle(-10)
            stream = os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY), "r", encoding="ascii")
        for line in stream:
            cmd = line.strip()
            if shared:
                commands.put(json.loads(cmd))
                continue
            if cmd in ("left", "right", "mouse2"):
                commands.put(cmd)
            elif cmd.startswith("position "):
                try:
                    x, y = map(int, cmd.split()[1:])
                    commands.put(("position", x, y))
                except ValueError:
                    continue
            elif cmd.startswith("move "):
                try:
                    x, y = map(float, cmd.split()[1:])
                except ValueError:
                    continue
                if math.isfinite(x) and math.isfinite(y):
                    commands.put((max(-1., min(1., x)), max(-1., min(1., y))))
    finally:
        commands.put("close")


def main():
    path = Path(sys.argv[1]).resolve(strict=True)
    x, y = map(int, sys.argv[2:4])
    width, height = map(int, sys.argv[4:6]) if len(sys.argv) >= 6 else (200, 160)
    preview = Path(sys.argv[7]) if len(sys.argv) == 8 and sys.argv[6] == "--preview" else None
    C.windll.user32.SetProcessDPIAware()
    pygame.display.init()
    pygame.display.gl_set_attribute(pygame.GL_ALPHA_SIZE, 8)
    pygame.display.set_mode((width, height), pygame.OPENGL | pygame.DOUBLEBUF | pygame.HIDDEN)
    live2d.init()
    live2d.glInit()
    model = live2d.Model()
    model.LoadModelJson(str(path))
    model.Resize(width, height)
    artwork = make_artwork(path, model.GetCanvasSizePixel(), (width, height), preview=preview is not None)
    if preview is not None:
        live2d.clearBuffer()
        model.Update()
        model.Draw()
        pixels = GL.glReadPixels(0, 0, width, height, GL.GL_BGRA, GL.GL_UNSIGNED_BYTE)
        frame = Image.frombytes("RGBa", (width, height), artwork.compose(pixels), "raw", "BGRa", 0, -1)
        frame.convert("RGBA").save(preview, format="PNG")
        del model
        live2d.dispose()
        pygame.quit()
        return
    pet = RenderPet(model, artwork, x, y, width, height)
    del model
    commands = queue.Queue()
    threading.Thread(target=receive, args=(commands,), daemon=True).start()
    try:
        animate(commands, {0: pet})
    finally:
        live2d.dispose()
        pygame.quit()


class LayeredPet:
    def __init__(self, path, document, x, y, width, height):
        from pet_layers import LayerState, load_images
        self.images = load_images(path, document)
        self.state = LayerState(document, time.monotonic())
        self.overlay = Overlay(x, y, width, height)
        self.size = width, height
        self.cursor = (0, 0)
        self.visible = True

    def command(self, command, now):
        if not isinstance(command, list):
            return
        if command[0] == "activity":
            self.state.activity(now)
        elif command[0] == "effects":
            self.state.activate(command[1], now)
        elif command[0] == "toggles":
            self.state.set_toggles(command[1])
        elif command[0] == "speaking":
            self.state.set_speaking(bool(command[1]), now)
        elif command[0] == "afk":
            self.state.set_afk(bool(command[1]), now)
        elif command[0] == "opacity":
            self.overlay.blend.opacity = round(command[1] * 255 / 100)
        elif command[0] == "visible":
            self.visible = command[1]
            self.overlay.user.ShowWindow(self.overlay.window, 4 if self.visible else 0)
        elif command[0] == "position":
            self.overlay.position = W.POINT(*command[1:])
        elif len(command) == 2:
            if self.cursor != command: self.state.activity(now)
            self.cursor = command

    def draw(self, now):
        if self.visible:
            image = self.state.render(self.images, self.size, now, self.cursor)
            self.overlay.present(image.convert("RGBa").tobytes("raw", "BGRa", 0, -1))

    def close(self):
        self.overlay.close()


class RenderPet:
    def __init__(self, model, artwork, x, y, width, height):
        params = set(model.GetParamIds())
        bindings = {"left": ("CatParamLeftHandDown", "ParamHandL"),
                    "right": ("ParamMouseLeftDown", "CatParamRightHandDown", "ParamHandR"),
                    "mouse2": ("ParamMouseRightDown",)}
        mapped = {}
        for pose, candidates in bindings.items():
            param = next((p for p in candidates if p in params), None)
            if param:
                mapped[pose] = (param, model.GetParamDefaultById(param), model.GetParamMaxById(param))
        tracking = []
        for axis, names in enumerate((("ParamMouseX", "ParamAngleX", "ParamEyeBallX"),
                                      ("ParamMouseY", "ParamAngleY", "ParamEyeBallY"),
                                      ("ParamAngleZ",))):
            for param in names:
                if param in params:
                    tracking.append((axis, param, model.GetParamMinById(param),
                                     model.GetParamDefaultById(param), model.GetParamMaxById(param)))
        self.overlay = Overlay(x, y, width, height)
        self.model, self.artwork = model, artwork
        self.mapped, self.tracking = mapped, tracking
        self.size = width, height
        self.until = dict.fromkeys(bindings, 0.)
        self.pointer = (0., 0., 0.)
        self.moving_until = 0.
        self.speaking = False
        self.mouth_param = "ParamMouthOpenY" if "ParamMouthOpenY" in params else None

    def command(self, command, now):
        if isinstance(command, (list, tuple)) and not command:
            return
        if isinstance(command, list) and command[0] == "speaking":
            self.speaking = bool(command[1])
            return
        if isinstance(command, list) and command[0] in ("activity", "effects", "toggles", "afk"):
            return
        if isinstance(command, (list, tuple)) and command[0] == "opacity":
            self.overlay.blend.opacity = round(command[1] * 255 / 100)
        elif isinstance(command, (list, tuple)) and command[0] == "visible":
            self.overlay.user.ShowWindow(self.overlay.window, 4 if command[1] else 0)
        elif isinstance(command, (list, tuple)) and len(command) == 3:
            _, x, y = command
            self.overlay.position = W.POINT(x, y)
        elif isinstance(command, (list, tuple)) and len(command) == 2:
            px, py = command
            if (px, py) != self.pointer[:2]:
                self.moving_until = now + .3
            self.pointer = (px, py, -px * py)
        elif not isinstance(command, (list, tuple)):
            self.until[command] = now + .16

    def draw(self, now):
        model, artwork, overlay = self.model, self.artwork, self.overlay
        mapped, tracking, until, pointer = self.mapped, self.tracking, self.until, self.pointer
        width, height = self.size
        moving_until = self.moving_until
        GL.glViewport(0, 0, width, height)
        live2d.clearBuffer()
        for pose, (param, rest, down) in mapped.items():
            model.SetSaveParamById(param, down if now < until[pose] else rest)
        for axis, param, low, rest, high in tracking:
            value = pointer[axis]
            span = high - rest if value >= 0 else rest - low
            model.SetSaveParamById(param, rest + value * span)
        # Even a custom model without BongoCat hand parameters can acknowledge a tap.
        bounce = any(now < until[p] and p not in mapped for p in until)
        model.SetOffsetY(.05 if bounce else 0)
        if self.mouth_param:
            model.SetSaveParamById(self.mouth_param, 0.85 if self.speaking else 0.0)
        model.Update()
        model.Draw()
        pixels = GL.glReadPixels(0, 0, width, height, GL.GL_BGRA, GL.GL_UNSIGNED_BYTE)
        if isinstance(artwork, SpriteArtwork):
            frame = artwork.compose(pixels, now < until["left"], now < moving_until,
                                    now < max(until.values()), pointer, now < max(until["right"], until["mouse2"]), now % 4.5 < .14)
        else:
            frame = artwork.compose(pixels, now < until["left"], now < moving_until, now < max(until.values()))
        overlay.present(frame)

    def close(self):
        self.overlay.close()
        del self.model


def animate(commands, pets, shared=False):
    clock = pygame.time.Clock()
    try:
        while True:
            pygame.event.pump()
            now = time.monotonic()
            for _ in range(256):
                try:
                    command = commands.get_nowait()
                except queue.Empty:
                    break
                if command == "close":
                    return
                if not shared:
                    pets[0].command(command, now)
                    continue
                action, key, payload = command
                if action == "open":
                    path, x, y, *options = payload
                    try:
                        path = Path(path)
                        scale = options[0] if options else 100
                        width, height = round(200 * scale / 100), round(160 * scale / 100)
                        from pet_layers import read_document
                        document = read_document(path)
                        if document:
                            pets[key] = LayeredPet(path, document, x, y, width, height)
                            continue
                        model = live2d.Model()
                        model.LoadModelJson(str(path))
                        model.Resize(width, height)
                        artwork = make_artwork(path, model.GetCanvasSizePixel(), (width, height))
                        pets[key] = RenderPet(model, artwork, x, y, width, height)
                    except (OSError, ValueError, RuntimeError) as exc:
                        print(f"BongoParty: {exc}", file=sys.stderr)
                    finally:
                        model = None
                elif action == "remove":
                    pet = pets.pop(key, None)
                    if pet:
                        pet.close()
                elif key in pets:
                    pets[key].command(payload, now)
            for pet in pets.values():
                pet.draw(now)
            clock.tick(30)
    finally:
        for pet in pets.values():
            pet.close()


def shared_main():
    C.windll.user32.SetProcessDPIAware()
    pygame.display.init()
    pygame.display.gl_set_attribute(pygame.GL_ALPHA_SIZE, 8)
    pygame.display.set_mode((400, 320), pygame.OPENGL | pygame.DOUBLEBUF | pygame.HIDDEN)
    live2d.init()
    live2d.glInit()
    commands = queue.Queue()
    threading.Thread(target=receive, args=(commands, True), daemon=True).start()
    try:
        animate(commands, {}, shared=True)
    finally:
        live2d.dispose()
        pygame.quit()


if __name__ == "__main__":
    shared_main() if sys.argv[1:] == ["--shared"] else main()


