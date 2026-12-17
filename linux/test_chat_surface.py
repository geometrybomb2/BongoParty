import os
import tempfile
import time
from types import SimpleNamespace

os.environ['XDG_DATA_HOME'] = tempfile.mkdtemp()
import bongoparty as bp

app = bp.Party(SimpleNamespace(input_device=[], no_browser=True))
try:
    app.client = SimpleNamespace(id='local', close=lambda: None)
    model = next(iter(app.by_key))
    app.update_pets([dict(id='local', nick='local', model=model, count=0, pose='idle', cursor=[0, 0])], 0)
    surface = app.pets['local']['surface']
    calls = []
    app.ask_chat = lambda: calls.append('chat')
    surface.press(None, SimpleNamespace(button=1, x=10, y=10))
    surface.release()
    assert calls == ['chat']
    surface.press(None, SimpleNamespace(button=1, x=10, y=10))
    surface.drag(None, SimpleNamespace(x=20, y=20))
    surface.release()
    assert calls == ['chat']
    bp.DATA.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    Image.new('RGBA', (30, 20), 'red').save(bp.DATA / 'bubble.png')
    surface.update_chat([dict(id='a' * 32, text='Привет!', time=time.time())], 1)
    assert len(surface.chat_entries) == 1
    from bubble_render import DEFAULT_BUBBLE_SPEC
    surface.update_chat([dict(id='b' * 32, text='Строка 1\nСтрока 2', time=time.time(), bubble=dict(style='constructed', spec=DEFAULT_BUBBLE_SPEC))], 2)
    assert len(surface.chat_entries) == 2
    submitted = []
    surface.open_chat_input(submitted.append)
    assert isinstance(surface.input_bubble._textview, bp.Gtk.TextView)
    surface.input_bubble._textview.get_buffer().set_text('Первая\nВторая')
    surface.close_chat_input()
    assert surface.input_bubble is None
    surface.update_chat([], 18)
    assert not surface.chat_entries
    app.offer_update('v999.0.0')
    dialogs = [window for window in bp.Gtk.Window.list_toplevels() if isinstance(window, bp.Gtk.MessageDialog)]
    assert dialogs and dialogs[-1].get_visible()
    dialogs[-1].response(bp.Gtk.ResponseType.NO)
    print('PASS: Wayland chat appears and expires')
finally:
    app.close()
