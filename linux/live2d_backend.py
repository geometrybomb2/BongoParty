"""Render standard Live2D packages into Wayland-composited GTK images."""
import os

from PIL import Image


class Live2D:
    def __init__(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "offscreen")
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
        import pygame
        import live2d
        from OpenGL import GL
        from render import make_artwork, SpriteArtwork
        self.pygame, self.lib, self.gl, self.artwork_type = pygame, live2d, GL, make_artwork
        self.sprite_type = SpriteArtwork
        pygame.display.init()
        pygame.display.gl_set_attribute(pygame.GL_ALPHA_SIZE, 8)
        pygame.display.set_mode((400, 320), pygame.OPENGL | pygame.HIDDEN)
        live2d.init()
        live2d.glInit()

    def model(self, path, size):
        return LiveModel(self, path, size)

    def close(self):
        self.lib.dispose()
        self.pygame.display.quit()


class LiveModel:
    def __init__(self, engine, path, size):
        self.engine = engine
        self.model = model = engine.lib.Model()
        model.LoadModelJson(str(path))
        self.params = set(model.GetParamIds())
        self.hands = {}
        for pose, candidates in {
            "left": ("CatParamLeftHandDown", "ParamHandL"),
            "right": ("ParamMouseLeftDown", "CatParamRightHandDown", "ParamHandR"),
            "mouse2": ("ParamMouseRightDown",),
        }.items():
            for parameter in candidates:
                if parameter in self.params:
                    self.hands[pose] = (parameter, model.GetParamDefaultById(parameter),
                                         model.GetParamMaxById(parameter))
                    break
        self.axes = []
        for axis, candidates in enumerate((("ParamMouseX", "ParamAngleX", "ParamEyeBallX"),
                                           ("ParamMouseY", "ParamAngleY", "ParamEyeBallY"))):
            for parameter in candidates:
                if parameter in self.params:
                    self.axes.append((axis, parameter, model.GetParamMinById(parameter),
                                      model.GetParamDefaultById(parameter), model.GetParamMaxById(parameter)))
        self.resize(path, size)

    def resize(self, path, size):
        self.size = size
        self.model.Resize(*size)
        self.artwork = self.engine.artwork_type(path, self.model.GetCanvasSizePixel(), size)

    def image(self, pose, cursor, pressing=False, moving=False):
        gl = self.engine.gl
        gl.glViewport(0, 0, *self.size)
        self.engine.lib.clearBuffer()
        for event, (parameter, rest, down) in self.hands.items():
            self.model.SetSaveParamById(parameter, down if pressing and pose == event else rest)
        for axis, parameter, low, rest, high in self.axes:
            value = cursor[axis]
            span = high - rest if value >= 0 else rest - low
            self.model.SetSaveParamById(parameter, rest + value * span)
        self.model.Update()
        self.model.Draw()
        pixels = gl.glReadPixels(0, 0, *self.size, gl.GL_BGRA, gl.GL_UNSIGNED_BYTE)
        if isinstance(self.artwork, self.engine.sprite_type):
            pixels = self.artwork.compose(pixels, pressing and pose == "left", moving, pressing, cursor,
                                          pressing and pose in ("right", "mouse2"))
        else:
            pixels = self.artwork.compose(pixels, pressing and pose == "left", moving, pressing)
        return Image.frombytes("RGBa", self.size, pixels, "raw", "BGRa", 0, -1).convert("RGBA")
