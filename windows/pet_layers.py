"""Data and rendering primitives for the independent layered pet editor."""
import math
from PIL import Image
from layers import LAYER_FILE, image_path

MAX_LAYERS = 32
TRIGGERS = {'always', 'blink', 'cursor', 'key', 'mouse', 'mic'}
MODES = {'show', 'replace', 'move', 'toggle'}


def number(value, lower, upper, name):
    if type(value) not in (int, float) or not math.isfinite(value) or not lower <= value <= upper:
        raise ValueError(f'Некорректное значение: {name}')
    return float(value)


def validate(document):
    if not isinstance(document, dict) or type(document.get('version')) is not int or document.get('version') != 1:
        raise ValueError('Неизвестный формат модели')
    layers = document.get('layers')
    if not isinstance(layers, list) or not 1 <= len(layers) <= MAX_LAYERS:
        raise ValueError('Добавьте от 1 до 32 слоёв')
    result = []
    for layer in layers:
        if not isinstance(layer, dict):
            raise ValueError('Некорректный слой')
        name = layer.get('name', '')
        trigger = layer.get('trigger', 'always')
        mode = layer.get('mode', 'show')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or not isinstance(trigger, str) or not isinstance(mode, str) or trigger not in TRIGGERS or mode not in MODES:
            raise ValueError('Проверьте название и действие слоя')
        def path(key, required=False):
            value = layer.get(key)
            if value is None and not required:
                return None
            if not isinstance(value, str) or not LAYER_FILE.fullmatch(value):
                raise ValueError('Некорректная картинка слоя')
            return value
        image = path('image', True)
        alternate = path('alternate')
        if mode == 'replace' and alternate is None:
            raise ValueError('Для замены нужен второй кадр')
        if mode == 'toggle' and trigger not in ('key', 'mouse'):
            raise ValueError('Переключатель работает с клавиатурой или кнопкой мыши')
        code = layer.get('code', 'any')
        if not isinstance(code, str) or len(code) > 24 or not code:
            raise ValueError('Некорректная кнопка')
        result.append(dict(name=name.strip(), image=image, alternate=alternate, trigger=trigger,
            mode=mode, code=code, x=number(layer.get('x', .5), 0, 1, 'x'),
            y=number(layer.get('y', .5), 0, 1, 'y'),
            scale=number(layer.get('scale', .35), .05, 2, 'масштаб'),
            dx=number(layer.get('dx', 0), -1, 1, 'траектория X'),
            dy=number(layer.get('dy', 0), -1, 1, 'траектория Y'),
            bend=number(layer.get('bend', 0), -1, 1, 'изгиб'),
            sensitivity=number(layer.get('sensitivity', 1), 0, 3, 'чувствительность'),
            duration=number(layer.get('duration', .2), .03, 5, 'длительность')))
    afk = document.get('afk')
    if afk is not None:
        if not isinstance(afk, dict) or not isinstance(afk.get('frames'), list) or not 1 <= len(afk['frames']) <= 24:
            raise ValueError('Добавьте от 1 до 24 кадров АФК')
        if any(not isinstance(f, str) or not LAYER_FILE.fullmatch(f) for f in afk['frames']):
            raise ValueError('Некорректный кадр АФК')
        afk = dict(
            frames=afk['frames'],
            interval=number(afk.get('interval', .5), .05, 60, 'скорость АФК'),
            enabled=afk.get('enabled', True) is True,
            delay=number(afk.get('delay', 15), 1, 60, 'задержка АФК'),
        )
    return {'version': 1, 'layers': result, 'afk': afk}


def has_mic_layer(document):
    return isinstance(document, dict) and any(
        isinstance(layer, dict) and layer.get('trigger') == 'mic'
        for layer in document.get('layers', [])
    )


def matching(layer, kind, code):
    return layer['trigger'] == kind and (layer['code'] == 'any' or layer['code'] == code)


def draw_layer(canvas, image, layer, cursor=(0, 0), progress=0, active=False, cache=None, key=None):
    width, height = canvas.size
    if layer['mode'] in ('show', 'toggle') and layer['trigger'] not in ('always', 'cursor') and not active:
        return
    target_width = max(1, round(width * layer['scale']))
    target_height = max(1, round(target_width * image.height / image.width))
    if target_height > height * 8:
        target_width = max(1, round(target_width * height * 8 / target_height))
        target_height = height * 8
    dimensions = target_width, target_height
    cache_key = key, dimensions
    picture = cache.get(cache_key) if cache is not None else None
    if picture is None:
        picture = image.resize(dimensions, Image.Resampling.LANCZOS)
        if cache is not None:
            cache[cache_key] = picture
    x, y = layer['x'], layer['y']
    if layer['trigger'] == 'cursor':
        x += layer['dx'] * max(-1, min(1, cursor[0] * layer['sensitivity']))
        y += layer['dy'] * max(-1, min(1, cursor[1] * layer['sensitivity']))
        y += layer['bend'] * min(1, abs(cursor[0] * layer['sensitivity'])) ** 2
    elif layer['mode'] == 'move':
        x += layer['dx'] * progress
        y += layer['dy'] * progress + layer['bend'] * 4 * progress * (1 - progress)
    canvas.alpha_composite(picture, (round(width*x-target_width/2), round(height*y-target_height/2)))


def _load_scaled_png(path, error_message):
    with Image.open(path, formats=('PNG',)) as image:
        if max(image.size) > 1024:
            raise ValueError(error_message)
        rgba = image.convert('RGBA')
        if max(rgba.size) > 640:
            rgba.thumbnail((640, 640), Image.Resampling.LANCZOS)
        return rgba


def load_images(model_path, document):
    images = {}
    parsed = validate(document)
    for layer in parsed['layers']:
        for name in (layer['image'], layer['alternate']):
            if name and name not in images:
                images[name] = _load_scaled_png(
                    image_path(model_path, name),
                    'Изображение слоя слишком большое',
                )
    for name in (parsed.get('afk') or {}).get('frames', []):
        if name not in images:
            images[name] = _load_scaled_png(
                image_path(model_path, name),
                'Изображение кадра АФК слишком большое',
            )
    return images


class LayerState:
    """Transient animation state; callers provide explicit, non-text event codes."""
    def __init__(self, document, now=0.0, random_delay=None):
        import random
        self.document = validate(document)
        self.until = [0.0] * len(self.document['layers'])
        self.started = [0.0] * len(self.document['layers'])
        self.toggles = 0
        self.random_delay = random_delay or (lambda: random.uniform(2.5, 6.0))
        self.next_blink = now + self.random_delay()
        self.blink_end = 0.0
        self.scaled_images = {}
        self.last_activity = now
        self.speaking = False
        self.speak_started = 0.0
        self.remote_afk = None
        self.afk_since = now

    def activity(self, now):
        self.last_activity = now

    def set_speaking(self, speaking, now):
        flag = bool(speaking)
        if flag and not self.speaking:
            self.speak_started = now
        self.speaking = flag
        if flag:
            self.activity(now)

    def set_afk(self, is_afk, now):
        flag = bool(is_afk)
        if flag and self.remote_afk is not True:
            self.afk_since = now
        elif not flag:
            self.activity(now)
        self.remote_afk = flag

    def _afk_frame_index(self, now):
        afk = self.document.get('afk')
        if not (afk and afk['enabled'] and afk['frames']):
            return None
        if self.remote_afk is True:
            elapsed = max(0.0, now - self.afk_since)
            return int(elapsed / afk['interval']) % len(afk['frames'])
        if self.remote_afk is False:
            return None
        delay_sec = afk.get('delay', 15) * 60
        if now - self.last_activity >= delay_sec:
            return int((now - self.last_activity - delay_sec) / afk['interval']) % len(afk['frames'])
        return None

    def event(self, kind, code, now):
        self.activity(now)
        if kind not in ('key', 'mouse') or not isinstance(code, str):
            return
        for index, layer in enumerate(self.document['layers']):
            if matching(layer, kind, code):
                if layer['mode'] == 'toggle':
                    self.toggles ^= 1 << index
                self.started[index] = now
                self.until[index] = now + layer['duration']

    def activate(self, mask, now):
        self.activity(now)
        for index, layer in enumerate(self.document['layers']):
            if mask & (1 << index) and layer['trigger'] in ('key', 'mouse'):
                self.started[index] = now
                self.until[index] = now + layer['duration']

    def set_toggles(self, mask):
        if type(mask) is int and 0 <= mask < 2**32:
            self.toggles = mask

    def update_blink(self, now):
        if now >= self.next_blink:
            self.blink_end = now + .15
            self.next_blink = self.blink_end + max(.1, self.random_delay())

    def frame_signature(self, size, now, cursor=(0, 0)):
        """Return a compact hashable key representing the current rendered pet frame."""
        self.update_blink(now)
        afk_index = self._afk_frame_index(now)
        if afk_index is not None:
            return ('afk', tuple(size), afk_index)
        cx = round(float(cursor[0]), 2)
        cy = round(float(cursor[1]), 2)
        states = []
        has_cursor_layer = False
        for index, layer in enumerate(self.document['layers']):
            active = (
                bool(self.toggles & (1 << index))
                if layer['mode'] == 'toggle'
                else now < self.blink_end
                if layer['trigger'] == 'blink'
                else self.speaking
                if layer['trigger'] == 'mic'
                else now < self.until[index]
            )
            if layer['trigger'] == 'cursor':
                has_cursor_layer = True
            step = 0
            if active and layer['mode'] == 'move':
                if layer['trigger'] == 'mic':
                    phase = (now - self.speak_started) * math.pi / max(0.08, layer['duration'])
                    progress = 0.5 - 0.5 * math.cos(phase)
                    step = round(progress * 10)
                else:
                    elapsed = (now - self.started[index]) / layer['duration']
                    progress = max(0.0, 1.0 - abs(2.0 * elapsed - 1.0))
                    step = round(progress * 20)
            states.append((active, step))
        return ('layers', tuple(size), (cx, cy) if has_cursor_layer else None, tuple(states))

    def render(self, images, size, now, cursor=(0, 0)):
        self.update_blink(now)
        canvas = Image.new('RGBA', size)
        afk_index = self._afk_frame_index(now)
        if afk_index is not None:
            afk = self.document['afk']
            frame = images[afk['frames'][afk_index]]
            scale = min(size[0] / frame.width, size[1] / frame.height)
            resized = frame.resize((max(1, round(frame.width * scale)), max(1, round(frame.height * scale))), Image.Resampling.LANCZOS)
            canvas.alpha_composite(resized, ((size[0]-resized.width)//2, (size[1]-resized.height)//2))
            return canvas
        for index, layer in enumerate(self.document['layers']):
            active = (bool(self.toggles & (1 << index)) if layer['mode'] == 'toggle'
                      else now < self.blink_end if layer['trigger'] == 'blink'
                      else self.speaking if layer['trigger'] == 'mic'
                      else now < self.until[index])
            progress = 0.0
            if active and layer['mode'] == 'move':
                if layer['trigger'] == 'mic':
                    phase = (now - self.speak_started) * math.pi / max(0.08, layer['duration'])
                    progress = 0.5 - 0.5 * math.cos(phase)
                else:
                    elapsed = (now - self.started[index]) / layer['duration']
                    progress = max(0.0, 1.0 - abs(2.0 * elapsed - 1.0))
            name = layer['alternate'] if active and layer['mode'] == 'replace' else layer['image']
            draw_layer(canvas, images[name], layer, cursor, progress, active, self.scaled_images, name)
        return canvas


def read_document(model):
    import json
    from pathlib import Path
    if not model or not str(model).endswith(".model3.json"):
        return None
    path = Path(model).parent / "pet-layer-model.json"
    try:
        with path.open("rb") as stream:
            data = stream.read(65537)
    except FileNotFoundError:
        return None
    if len(data) > 65536:
        raise ValueError("Слишком большой файл модели")
    return validate(json.loads(data))
