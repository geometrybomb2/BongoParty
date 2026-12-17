"""Shared schema validation, compact serialization, and Pillow renderer for constructed chat bubbles."""
import base64
from io import BytesIO
import json
import math
import re
from PIL import Image, ImageDraw

VALID_ANCHORS = ('tl', 'tc', 'tr', 'ml', 'c', 'mr', 'bl', 'bc', 'br')
VALID_STICKERS = (
    'glare', 'dot', 'star', 'heart', 'sparkle',
    'crown', 'paw', 'corner', 'bolt', 'burst', 'custom',
)
VALID_TAILS = ('triangle', 'rounded', 'thought', 'none')
VALID_TAIL_POS = ('left', 'center', 'right')
VALID_FRAMES = ('vector', '9slice')
MAX_LAYERS = 12
MAX_DESIGN_JSON = 24000
HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}$')

DEFAULT_BUBBLE_SPEC = {
    'v': 1,
    'frame': 'vector',
    'bg': '#282d4d',
    'alpha': 96,
    'borderColor': '#8b95d6',
    'borderWidth': 2,
    'radius': 18,
    'shadow': True,
    'sliceInset': 24,
    'tailStyle': 'triangle',
    'tailPos': 'left',
    'textColor': '#f3efff',
    'fontSize': 14,
    'padX': 16,
    'padY': 11,
    'maxWidth': 260,
    'layers': [
        {
            'id': 'l1', 'name': 'Блик-дуга', 'kind': 'glare', 'color': '#9da8ec',
            'anchor': 'tl', 'offsetX': 8, 'offsetY': 6, 'size': 28,
            'rotation': 0, 'opacity': 85, 'zIndex': 'front', 'visible': True,
        },
        {
            'id': 'l2', 'name': 'Точка', 'kind': 'dot', 'color': '#9da8ec',
            'anchor': 'tr', 'offsetX': -12, 'offsetY': 14, 'size': 16,
            'rotation': 0, 'opacity': 80, 'zIndex': 'front', 'visible': True,
        },
    ],
}


def _hex(value, fallback):
    if isinstance(value, str) and HEX_RE.fullmatch(value.strip()):
        return value.strip().lower()
    return fallback


def _clamp_int(value, low, high, fallback):
    if isinstance(value, bool):
        return fallback
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, num))


def _hex_rgba(color, alpha_pct=100):
    clean = _hex(color, '#282d4d').lstrip('#')
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    a = max(0, min(255, round(alpha_pct * 255 / 100)))
    return (r, g, b, a)


def _decode_image_b64(raw_value):
    if not isinstance(raw_value, str) or not raw_value:
        raise ValueError('Отсутствует изображение')
    payload = raw_value.split(',', 1)[1] if raw_value.startswith('data:') and ',' in raw_value else raw_value
    if len(payload) > 4 * 1024 * 1024:
        raise ValueError('Изображение слишком большое')
    try:
        raw_bytes = base64.b64decode(payload, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError('Некорректные данные изображения') from exc
    if len(raw_bytes) > 2 * 1024 * 1024:
        raise ValueError('Изображение превышает 2 МБ')
    try:
        img = Image.open(BytesIO(raw_bytes))
        if img.width > 4096 or img.height > 4096 or img.width * img.height > 4_000_000:
            raise ValueError('Слишком большое разрешение изображения')
        img.load()
        return img.convert('RGBA')
    except OSError as exc:
        raise ValueError('Не удалось прочитать изображение') from exc


def _encode_compact_image(img, max_side, budget_chars=8000):
    work = img.convert('RGBA')
    work.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    for fmt, kw in (('WEBP', {'quality': 80, 'method': 4}), ('PNG', {'optimize': True})):
        buf = BytesIO()
        work.save(buf, format=fmt, **kw)
        b64 = base64.b64encode(buf.getvalue()).decode('ascii')
        if len(b64) <= budget_chars:
            return b64
    small = work.copy()
    small.thumbnail((max(32, max_side // 2), max(32, max_side // 2)), Image.Resampling.LANCZOS)
    buf = BytesIO()
    small.quantize(colors=64).save(buf, format='PNG', optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode('ascii')
    if len(b64) <= budget_chars:
        return b64
    raise ValueError('Картинка слишком тяжёлая для синхронизации по комнате')


def sanitize_bubble_spec(raw, *, compact_images=False):
    """Validate, normalize, and optionally compact a constructed bubble specification."""
    if not isinstance(raw, dict):
        raise ValueError('Ожидался объект настроек пузырька')

    frame = raw.get('frame', 'vector')
    if frame not in VALID_FRAMES:
        frame = 'vector'

    tail_style = raw.get('tailStyle', 'triangle')
    if tail_style not in VALID_TAILS:
        tail_style = 'triangle'

    tail_pos = raw.get('tailPos', 'left')
    if tail_pos not in VALID_TAIL_POS:
        tail_pos = 'left'

    spec = {
        'v': 1,
        'frame': frame,
        'bg': _hex(raw.get('bg'), DEFAULT_BUBBLE_SPEC['bg']),
        'alpha': _clamp_int(raw.get('alpha'), 15, 100, DEFAULT_BUBBLE_SPEC['alpha']),
        'borderColor': _hex(raw.get('borderColor'), DEFAULT_BUBBLE_SPEC['borderColor']),
        'borderWidth': _clamp_int(raw.get('borderWidth'), 0, 6, DEFAULT_BUBBLE_SPEC['borderWidth']),
        'radius': _clamp_int(raw.get('radius'), 0, 28, DEFAULT_BUBBLE_SPEC['radius']),
        'shadow': bool(raw.get('shadow', True)),
        'sliceInset': _clamp_int(raw.get('sliceInset'), 6, 40, DEFAULT_BUBBLE_SPEC['sliceInset']),
        'tailStyle': tail_style,
        'tailPos': tail_pos,
        'textColor': _hex(raw.get('textColor'), DEFAULT_BUBBLE_SPEC['textColor']),
        'fontSize': _clamp_int(raw.get('fontSize'), 12, 18, DEFAULT_BUBBLE_SPEC['fontSize']),
        'padX': _clamp_int(raw.get('padX'), 8, 28, DEFAULT_BUBBLE_SPEC['padX']),
        'padY': _clamp_int(raw.get('padY'), 6, 24, DEFAULT_BUBBLE_SPEC['padY']),
        'maxWidth': _clamp_int(raw.get('maxWidth'), 180, 320, DEFAULT_BUBBLE_SPEC['maxWidth']),
        'layers': [],
    }

    frame_img_raw = raw.get('frameImage')
    if frame == '9slice' and isinstance(frame_img_raw, str) and frame_img_raw:
        img = _decode_image_b64(frame_img_raw)
        if compact_images or frame_img_raw.startswith('data:') or len(frame_img_raw) > 10000:
            spec['frameImage'] = _encode_compact_image(img, 160, 9000)
        else:
            spec['frameImage'] = frame_img_raw

    raw_layers = raw.get('layers', [])
    if not isinstance(raw_layers, list):
        raise ValueError('Список слоёв пузырька должен быть массивом')

    for idx, item in enumerate(raw_layers[:MAX_LAYERS]):
        if not isinstance(item, dict):
            continue
        kind = item.get('kind', 'star')
        if kind not in VALID_STICKERS:
            continue
        anchor = item.get('anchor', 'tr')
        if anchor not in VALID_ANCHORS:
            anchor = 'tr'
        z_index = item.get('zIndex', 'front')
        if z_index not in ('front', 'back'):
            z_index = 'front'
        raw_name = item.get('name')
        name = (raw_name.strip()[:24] if isinstance(raw_name, str) and raw_name.strip() else f'Слой {idx + 1}')
        raw_id = item.get('id')
        layer_id = raw_id[:16] if isinstance(raw_id, str) and raw_id else f'l{idx + 1}'

        layer = {
            'id': layer_id,
            'name': name,
            'kind': kind,
            'color': _hex(item.get('color'), '#ffffff'),
            'anchor': anchor,
            'offsetX': _clamp_int(item.get('offsetX'), -40, 40, 0),
            'offsetY': _clamp_int(item.get('offsetY'), -40, 40, 0),
            'size': _clamp_int(item.get('size'), 12, 56, 24),
            'rotation': _clamp_int(item.get('rotation'), -180, 180, 0),
            'opacity': _clamp_int(item.get('opacity'), 10, 100, 95),
            'zIndex': z_index,
            'visible': bool(item.get('visible', True)),
        }

        if kind == 'custom':
            data_raw = item.get('data') or item.get('dataUrl')
            if not isinstance(data_raw, str) or not data_raw:
                continue
            img = _decode_image_b64(data_raw)
            if compact_images or data_raw.startswith('data:') or len(data_raw) > 6000:
                layer['data'] = _encode_compact_image(img, 96, 5500)
            else:
                layer['data'] = data_raw

        spec['layers'].append(layer)

    serialized = json.dumps(spec, ensure_ascii=True, separators=(',', ':'))
    if len(serialized) > MAX_DESIGN_JSON:
        if compact_images:
            # Retry shrinking custom images more aggressively to fit room payload budget
            if 'frameImage' in spec:
                spec['frameImage'] = _encode_compact_image(_decode_image_b64(spec['frameImage']), 96, 4500)
            for layer in spec['layers']:
                if layer['kind'] == 'custom' and 'data' in layer:
                    layer['data'] = _encode_compact_image(_decode_image_b64(layer['data']), 64, 2400)
            serialized = json.dumps(spec, ensure_ascii=True, separators=(',', ':'))
        if len(serialized) > MAX_DESIGN_JSON:
            raise ValueError('Размер пузырька превышает лимит 24 КБ; удалите часть PNG-стикеров')

    return spec


def _demo_9slice_frame():
    img = Image.new('RGBA', (96, 96), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((6, 6, 89, 89), radius=18, fill=(38, 43, 78, 240), outline=(156, 168, 240, 255), width=3)
    draw.rounded_rectangle((10, 10, 85, 85), radius=14, outline=(255, 255, 255, 58), width=2)
    for px, py in ((15, 15), (80, 15), (15, 80), (80, 80)):
        draw.ellipse((px - 3, py - 3, px + 3, py + 3), fill=(244, 194, 247, 255))
    return img


def _render_9slice(source, target_w, target_h, inset):
    sw, sh = source.size
    sx = max(2, min(inset, (sw - 2) // 2))
    sy = max(2, min(inset, (sh - 2) // 2))
    dx = max(2, min(sx, target_w // 2 - 1))
    dy = max(2, min(sy, target_h // 2 - 1))

    out = Image.new('RGBA', (target_w, target_h), (0, 0, 0, 0))
    src_xs = (0, sx, sw - sx, sw)
    src_ys = (0, sy, sh - sy, sh)
    dst_xs = (0, dx, target_w - dx, target_w)
    dst_ys = (0, dy, target_h - dy, target_h)

    for row in range(3):
        for col in range(3):
            dw = dst_xs[col + 1] - dst_xs[col]
            dh = dst_ys[row + 1] - dst_ys[row]
            if dw <= 0 or dh <= 0:
                continue
            patch = source.crop((src_xs[col], src_ys[row], src_xs[col + 1], src_ys[row + 1]))
            if patch.size != (dw, dh):
                patch = patch.resize((dw, dh), Image.Resampling.BILINEAR)
            out.paste(patch, (dst_xs[col], dst_ys[row]))
    return out


def _draw_sticker_image(layer, scale):
    px_size = max(16, round(layer['size'] * scale))
    kind = layer['kind']
    if kind == 'custom' and layer.get('data'):
        try:
            src = _decode_image_b64(layer['data'])
            src.thumbnail((px_size, px_size), Image.Resampling.LANCZOS)
            canvas = Image.new('RGBA', (px_size, px_size), (0, 0, 0, 0))
            canvas.paste(src, ((px_size - src.width) // 2, (px_size - src.height) // 2), src)
        except ValueError:
            canvas = Image.new('RGBA', (px_size, px_size), (0, 0, 0, 0))
    else:
        canvas = Image.new('RGBA', (px_size, px_size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        fill = _hex_rgba(layer['color'], 100)
        outline = (26, 26, 40, 255)
        u = px_size / 36.0

        def pt(x, y):
            return (x * u, y * u)

        if kind == 'glare':
            draw.arc([8 * u, 7 * u, 38 * u, 37 * u], start=180, end=270, fill=fill, width=max(2, round(3.2 * u)))
            draw.ellipse([26 * u, 6 * u, 30 * u, 10 * u], fill=fill)
        elif kind == 'dot':
            draw.ellipse([14.8 * u, 12.5 * u, 21.2 * u, 23.5 * u], fill=fill)
        elif kind == 'star':
            pts = []
            for i in range(10):
                ang = math.radians(-90 + i * 36)
                rad = 15 * u if i % 2 == 0 else 6.5 * u
                pts.append((18 * u + math.cos(ang) * rad, 18 * u + math.sin(ang) * rad))
            draw.polygon(pts, fill=fill, outline=outline)
        elif kind == 'heart':
            draw.ellipse([5.5 * u, 6 * u, 19 * u, 19.5 * u], fill=fill)
            draw.ellipse([17 * u, 6 * u, 30.5 * u, 19.5 * u], fill=fill)
            draw.polygon([pt(6.3, 14.8), pt(18, 31), pt(29.7, 14.8), pt(18, 12)], fill=fill)
        elif kind == 'sparkle':
            draw.polygon([
                pt(18, 3), pt(21, 15), pt(33, 18), pt(21, 21),
                pt(18, 33), pt(15, 21), pt(3, 18), pt(15, 15),
            ], fill=fill)
        elif kind == 'crown':
            draw.polygon([
                pt(5, 27), pt(7, 12), pt(13.5, 18), pt(18, 8),
                pt(22.5, 18), pt(29, 12), pt(31, 27),
            ], fill=fill, outline=outline)
            draw.rounded_rectangle([6 * u, 27 * u, 30 * u, 31 * u], radius=max(1, round(1.5 * u)), fill=fill, outline=outline)
        elif kind == 'paw':
            draw.ellipse([10.5 * u, 17 * u, 25.5 * u, 29 * u], fill=fill)
            for cx, cy in ((9.5, 14), (15, 10), (21, 10), (26.5, 14)):
                draw.ellipse([(cx - 3) * u, (cy - 3) * u, (cx + 3) * u, (cy + 3) * u], fill=fill)
        elif kind == 'corner':
            w = max(2, round(4 * u))
            draw.line([pt(6, 26), pt(6, 10), pt(10, 6), pt(26, 6)], fill=fill, width=w, joint='curve')
            draw.ellipse([26.8 * u, 3.8 * u, 31.2 * u, 8.2 * u], fill=fill)
        elif kind == 'bolt':
            draw.polygon([
                pt(20, 3), pt(8, 20), pt(17, 20), pt(15, 33), pt(28, 15), pt(19, 15),
            ], fill=fill, outline=outline)
        elif kind == 'burst':
            pts = []
            for i in range(14):
                ang = math.radians(-90 + i * (360 / 14))
                rad = 15.5 * u if i % 2 == 0 else 8.5 * u
                pts.append((18 * u + math.cos(ang) * rad, 18 * u + math.sin(ang) * rad))
            draw.polygon(pts, fill=fill, outline=outline)

    if layer['opacity'] < 100:
        alpha = canvas.getchannel('A').point(lambda a: round(a * layer['opacity'] / 100))
        canvas.putalpha(alpha)

    if layer['rotation'] != 0:
        canvas = canvas.rotate(-layer['rotation'], resample=Image.Resampling.BICUBIC, expand=True)

    return canvas


def _anchor_point(box_x, box_y, box_w, box_h, anchor):
    ax_map = {'tl': 0.0, 'ml': 0.0, 'bl': 0.0, 'tc': 0.5, 'c': 0.5, 'bc': 0.5, 'tr': 1.0, 'mr': 1.0, 'br': 1.0}
    ay_map = {'tl': 0.0, 'tc': 0.0, 'tr': 0.0, 'ml': 0.5, 'c': 0.5, 'mr': 0.5, 'bl': 1.0, 'bc': 1.0, 'br': 1.0}
    return box_x + box_w * ax_map[anchor], box_y + box_h * ay_map[anchor]


def render_bubble_background(raw_spec, content_w, content_h, *, opaque_chroma=None):
    """Render a constructed speech bubble background with frame, tail, and anchored layers.

    Returns ``(image, (text_x, text_y, text_w, text_h))`` in 1x logical pixel coordinates.
    """
    spec = sanitize_bubble_spec(raw_spec)
    pad_x = spec['padX']
    pad_y = spec['padY']
    max_w = spec['maxWidth']

    box_w = max(96, min(max_w, round(content_w + 2 * pad_x)))
    box_h = max(44, round(content_h + 2 * pad_y))
    margin = 22
    tail_h = 14 if spec['tailStyle'] != 'none' else 0

    total_w = box_w + 2 * margin
    total_h = box_h + 2 * margin + tail_h

    s = 2  # 2x supersampling for crisp edges
    canvas = Image.new('RGBA', (total_w * s, total_h * s), (0, 0, 0, 0))
    bx, by, bw, bh = margin * s, margin * s, box_w * s, box_h * s

    def paste_layers(z_target):
        for layer in spec['layers']:
            if not layer.get('visible', True) or layer.get('zIndex', 'front') != z_target:
                continue
            sticker = _draw_sticker_image(layer, s)
            ax, ay = _anchor_point(bx, by, bw, bh, layer['anchor'])
            cx = round(ax + layer['offsetX'] * s - sticker.width / 2)
            cy = round(ay + layer['offsetY'] * s - sticker.height / 2)
            canvas.alpha_composite(sticker, (cx, cy))

    paste_layers('back')

    # Drop shadow (only for alpha-composited platforms; Tkinter chroma key skips fuzzy alpha shadows)
    if spec['shadow'] and opaque_chroma is None:
        shadow_layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow_layer)
        rad = min(spec['radius'] * s, bw // 2, bh // 2)
        if spec['borderColor'] == '#18181b' and spec['borderWidth'] >= 3:
            sdraw.rounded_rectangle((bx + 4 * s, by + 4 * s, bx + bw + 4 * s, by + bh + 4 * s), radius=rad, fill=(24, 24, 27, 255))
        else:
            sdraw.rounded_rectangle((bx, by + 4 * s, bx + bw, by + bh + 4 * s), radius=rad, fill=(0, 0, 0, 82))
        canvas = Image.alpha_composite(canvas, shadow_layer)

    # Frame
    frame_layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    if spec['frame'] == '9slice':
        src = _decode_image_b64(spec['frameImage']) if spec.get('frameImage') else _demo_9slice_frame()
        framed = _render_9slice(src, bw, bh, spec['sliceInset'] * s)
        frame_layer.paste(framed, (bx, by), framed)
        tail_fill = (38, 43, 78, 240)
        tail_border = (156, 168, 240, 255)
        tail_bw = 2 * s
    else:
        fdraw = ImageDraw.Draw(frame_layer)
        fill_rgba = _hex_rgba(spec['bg'], spec['alpha'])
        border_rgba = _hex_rgba(spec['borderColor'], 100)
        bw_px = spec['borderWidth'] * s
        rad = min(spec['radius'] * s, bw // 2, bh // 2)
        fdraw.rounded_rectangle(
            (bx, by, bx + bw - 1, by + bh - 1),
            radius=rad,
            fill=fill_rgba,
            outline=border_rgba if bw_px > 0 else None,
            width=bw_px,
        )
        tail_fill = fill_rgba
        tail_border = border_rgba
        tail_bw = bw_px

    canvas = Image.alpha_composite(canvas, frame_layer)

    # Tail
    if spec['tailStyle'] != 'none':
        tdraw = ImageDraw.Draw(canvas)
        anchor_offset = max(24 * s, min(bw - 24 * s, 28 * s))
        if spec['tailPos'] == 'left':
            tx = bx + anchor_offset
        elif spec['tailPos'] == 'right':
            tx = bx + bw - anchor_offset
        else:
            tx = bx + bw // 2
        ty = by + bh - max(1, tail_bw // 2)

        if spec['tailStyle'] == 'triangle':
            pts = [(tx - 10 * s, ty - 2 * s), (tx, ty + 11 * s), (tx + 10 * s, ty - 2 * s)]
            tdraw.polygon(pts, fill=tail_fill)
            if tail_bw > 0:
                tdraw.line(pts, fill=tail_border, width=tail_bw, joint='curve')
        elif spec['tailStyle'] == 'rounded':
            pts = [
                (tx - 11 * s, ty - 2 * s),
                (tx - 5 * s, ty + 6 * s),
                (tx, ty + 11 * s),
                (tx + 5 * s, ty + 6 * s),
                (tx + 11 * s, ty - 2 * s),
            ]
            tdraw.polygon(pts, fill=tail_fill)
            if tail_bw > 0:
                tdraw.line(pts, fill=tail_border, width=tail_bw, joint='curve')
        elif spec['tailStyle'] == 'thought':
            outline = tail_border if tail_bw > 0 else None
            w = max(1, min(2 * s, tail_bw or s))
            tdraw.ellipse((tx - 4 * s, ty + 1 * s, tx + 4 * s, ty + 9 * s), fill=tail_fill, outline=outline, width=w)
            tdraw.ellipse((tx - 6 * s, ty + 10 * s, tx - 1 * s, ty + 15 * s), fill=tail_fill, outline=outline, width=w)

    paste_layers('front')

    out = canvas.resize((total_w, total_h), Image.Resampling.LANCZOS)

    if opaque_chroma is not None:
        cr, cg, cb, _ = _hex_rgba(opaque_chroma, 100)
        pixels = out.load()
        for py in range(out.height):
            for px in range(out.width):
                r, g, b, a = pixels[px, py]
                if a < 112:
                    pixels[px, py] = (cr, cg, cb, 255)
                else:
                    pixels[px, py] = (r, g, b, 255)

    text_rect = (margin + pad_x, margin + pad_y, box_w - 2 * pad_x, box_h - 2 * pad_y)
    return out, text_rect
