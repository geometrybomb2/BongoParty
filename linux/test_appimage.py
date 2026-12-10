import json
import os
import subprocess
import time
import urllib.request

app = subprocess.Popen(["/out/BongoParty-Wayland-x86_64.AppImage","--appimage-extract-and-run"],
                       stdout=subprocess.PIPE, text=True)
try:
    url = app.stdout.readline().strip()
    assert url.startswith("http://127.0.0.1:"), url
    assert "Конструктор питомца" in urllib.request.urlopen(url,timeout=5).read().decode()
    assert b"pet-add" in urllib.request.urlopen(url+"constructor.js",timeout=5).read()
    for _ in range(100):
        tree = subprocess.check_output(["swaymsg", "-t", "get_tree"], text=True)
        if '"name": "BongoParty"' in tree:
            break
        time.sleep(.05)
    else:
        raise RuntimeError("The GTK settings window did not appear")
    origin = url.split("/",3)[0]+"//"+url.split("/",3)[2]
    def api(action, **kwargs):
        request=urllib.request.Request(url+"api",json.dumps(dict(action=action,**kwargs)).encode(),
                                        {"Content-Type":"application/json","Origin":origin})
        return json.load(urllib.request.urlopen(request,timeout=10))
    state=api("state")
    assert state['bubbleStyle'] == 'cream'
    assert api('bubble-style', style='night')['bubbleStyle'] == 'night'
    assert api('state')['bubbleStyle'] == 'night'
    for name in ('cream', 'lavender', 'night'):
        response = urllib.request.urlopen(url + 'bubbles/' + name + '.png', timeout=5)
        assert response.headers.get_content_type() == 'image/png'
        assert response.read(8) == b'\x89PNG\r\n\x1a\n'
    assert state["autostart"] is False
    assert api("autostart", enabled=True)["autostart"] is True
    assert api("autostart", enabled=False)["autostart"] is False
    jane=next(name for name in state["models"] if name.startswith("JaneDoe — конструктор ·"))
    assert len(api("pet-load",model=jane)["layers"])==9
    api("host",mode=state["modes"][1],nick="AppImage",model=jane)
    for _ in range(100):
        state=api("state")
        if state["connected"] and state["count"]==1: break
        time.sleep(.05)
    else: raise RuntimeError(state)
    if not state["layeredOnly"]:
        cat=next(name for name in state["models"] if name.startswith("cat ·"))
        api("leave")
        preview=api("preview",model=cat)
        assert preview.get("image","").startswith("data:image/png;base64,"), list(preview)
        api("host",mode=state["modes"][1],nick="Live2D",model=cat)
        for _ in range(100):
            state=api("state")
            if state["connected"] and state["count"]==1: break
            time.sleep(.05)
        else: raise RuntimeError(state)
        print("PASS: optional native Linux Live2D backend renders standard cat")
    api("quit")
    assert app.wait(10)==0
    print("PASS: actual AppImage opens on native Wayland, serves Constructor, loads Jane and hosts a room")
finally:
    if app.poll() is None: app.terminate()
