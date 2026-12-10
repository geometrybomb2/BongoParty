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
print('PASS: three built-in styles, persistence and custom image')
