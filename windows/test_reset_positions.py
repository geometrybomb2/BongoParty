from ctypes import wintypes as W
from types import SimpleNamespace
from unittest.mock import patch

import app

def pet(width, height):
    return SimpleNamespace(width=width, height=height, x=9999, y=9999,
                           position_key=str(width), drag_origin=True,
                           position_windows=lambda: None, render=lambda command: None)

area = W.RECT(-1920, 0, 0, 1040)
pets = {'local': pet(400, 320), 'friend': pet(100, 80)}
controller = SimpleNamespace(saved_positions={'absent': [9999, 9999]}, pets=pets,
                             slots={'local': 0, 'friend': 1}, save_settings=lambda: None)
with patch.object(app, 'cursor_monitor_work_area', return_value=area):
    app.App.reset_positions(controller)
assert 'absent' not in controller.saved_positions
for item in pets.values():
    assert item.x - max(0, (172 - item.width) // 2) >= area.left
    assert item.x + item.width <= area.right
    assert area.top <= item.y and item.y + item.height + 28 <= area.bottom
    assert controller.saved_positions[item.position_key] == [item.x, item.y]
    assert item.drag_origin is None
print('PASS: scaled pets and badges return to the selected monitor')
