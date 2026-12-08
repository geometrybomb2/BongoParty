"""Run under test-wayland.sh with an isolated settings directory."""
import os
import tempfile
from types import SimpleNamespace

os.environ['XDG_DATA_HOME'] = tempfile.mkdtemp()
import bongoparty as bp

app = bp.Party(SimpleNamespace(input_device=[], no_browser=True))
try:
    app.client = SimpleNamespace(id='local', close=lambda: None)
    model = next(iter(app.by_key))
    players = [dict(id=uid, nick=uid, model=model, count=0, pose='idle', cursor=[0, 0])
               for uid in ('local', 'friend')]
    app.update_pets(players, 0)
    app.saved_positions['absent'] = [99999, 99999]
    for pet in app.pets.values():
        pet['surface'].right = pet['surface'].bottom = 99999
        pet['surface'].place()
    app.reset_positions()
    assert 'absent' not in app.saved_positions
    assert len(app.saved_positions) == 2
    for pet in app.pets.values():
        surface = pet['surface']
        assert 0 <= surface.right < bp.Gdk.Screen.get_default().get_width()
        assert 0 <= surface.bottom < bp.Gdk.Screen.get_default().get_height()
        assert app.saved_positions[surface.position_key] == [surface.right, surface.bottom]
    print('PASS: Wayland pets restored and saved positions reset')
finally:
    app.close()
