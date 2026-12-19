import base64
import io
import tempfile
from pathlib import Path
from PIL import Image
import webui

webui.DATA = Path(tempfile.mkdtemp())
assert webui.bubble_style() == 'cream'
for style in ('cream', 'lavender', 'night'):
    webui.set_bubble_style(style)
    assert webui.bubble_style() == style
    path, color = webui.bubble_image_path()
    assert path.is_file() and color.startswith('#')
image = io.BytesIO()
Image.new('RGBA', (10, 10), 'red').save(image, 'PNG')
webui.save_bubble_image('data:image/png;base64,' + base64.b64encode(image.getvalue()).decode())
assert webui.bubble_style() == 'custom'
webui.set_bubble_style('night')
assert (webui.DATA / 'bubble.png').is_file()
webui.set_bubble_style('custom')
assert webui.bubble_image_path()[0] == webui.DATA / 'bubble.png'

# Constructed bubbles: vector + 9-slice + anchored stickers + chroma compositing
from bubble_render import DEFAULT_BUBBLE_SPEC, render_bubble_background, sanitize_bubble_spec
spec = sanitize_bubble_spec({
    **DEFAULT_BUBBLE_SPEC,
    'frame': 'vector',
    'layers': [
        {'id': 'a', 'name': 'Back', 'kind': 'paw', 'color': '#ff00aa', 'anchor': 'bl', 'zIndex': 'back', 'visible': True},
        {'id': 'b', 'name': 'Front', 'kind': 'star', 'color': '#facc15', 'anchor': 'tr', 'zIndex': 'front', 'visible': True},
    ],
})
img_rgba, rect = render_bubble_background(spec, 140, 48)
assert img_rgba.width > 140 and img_rgba.height > 48 and rect[2] > 0 and rect[3] > 0
img_chroma, _ = render_bubble_background(spec, 140, 48, opaque_chroma='#010203')
assert img_chroma.getpixel((0, 0))[:3] == (1, 2, 3)

nine_img = io.BytesIO()
Image.new('RGBA', (64, 64), (40, 90, 200, 255)).save(nine_img, 'PNG')
saved_spec = webui.save_bubble_design({
    **spec,
    'frame': '9slice',
    'sliceInset': 16,
    'frameImage': 'data:image/png;base64,' + base64.b64encode(nine_img.getvalue()).decode(),
})
assert webui.bubble_style() == 'constructed'
assert saved_spec['frame'] == '9slice' and saved_spec.get('frameImage')
rendered_9, _ = render_bubble_background(saved_spec, 160, 60)
assert rendered_9.width > 160 and rendered_9.height > 60
payload = webui.bubble_payload()
assert payload['style'] == 'constructed' and payload['spec']['frame'] == '9slice'
kind, resolved_spec = webui.resolve_bubble_render(None)
assert kind == 'spec' and resolved_spec['frame'] == '9slice'

# Multiple saved bubbles + auto-migration + select + update + preset preserve + delete
lib = webui.saved_bubbles()
first_id = lib['activeId']
assert len(lib['items']) == 1 and first_id and first_id.startswith('b_')
webui.save_bubble_design({**DEFAULT_BUBBLE_SPEC, 'bg': '#112233'}, name='Второй', save_to_library=True)
lib = webui.saved_bubbles()
assert len(lib['items']) == 2
second_id = lib['activeId']
assert lib['items'][1]['name'] == 'Второй' and lib['items'][1]['spec']['bg'] == '#112233'
webui.save_bubble_design({**DEFAULT_BUBBLE_SPEC, 'bg': '#445566'}, name='Второй апдейт', bubble_id=second_id, save_to_library=True)
lib = webui.saved_bubbles()
assert len(lib['items']) == 2 and lib['items'][1]['name'] == 'Второй апдейт' and lib['items'][1]['spec']['bg'] == '#445566'
webui.save_bubble_design(DEFAULT_BUBBLE_SPEC, save_to_library=False)
lib = webui.saved_bubbles()
assert len(lib['items']) == 2 and lib['activeId'] is None
webui.select_saved_bubble(second_id)
assert webui.saved_bubbles()['activeId'] == second_id and webui.bubble_design()['bg'] == '#445566'
webui.delete_saved_bubble(second_id)
lib = webui.saved_bubbles()
assert len(lib['items']) == 1 and lib['activeId'] == first_id
webui.delete_saved_bubble(first_id)
lib = webui.saved_bubbles()
assert len(lib['items']) == 0 and lib['activeId'] is None

# Legacy migration check when bubble-designs.json is absent
(webui.DATA / 'bubble-designs.json').unlink()
migrated = webui.saved_bubbles()
assert len(migrated['items']) == 1 and migrated['items'][0]['id'] == 'b_initial' and migrated['activeId'] == 'b_initial'
print('PASS: three built-in styles, constructed vector/9-slice specs, multi-bubble library, persistence and custom image')
