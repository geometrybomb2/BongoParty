import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
import bongoparty as bp
from network import Client
from model_share import ModelShare
from PIL import Image, ImageChops

app = bp.Party(SimpleNamespace(input_device=[], no_browser=True))
guest = share = None
def wait(check, timeout=15):
    end = time.monotonic() + timeout
    context = bp.GLib.MainContext.default()
    while time.monotonic() < end:
        while context.pending():
            context.iteration(False)
        if check():
            return
        time.sleep(.025)
    raise RuntimeError(app.status)

try:
    app.start_room(True, {"mode":bp.MODES[1],"nick":"Wayland","model":app.model})
    wait(lambda: app.client is not None and len(app.pets)==1)
    guest = Client("127.0.0.1",app.relay.port,app.relay.code,"Друг",app.share.own_key)
    wait(lambda: len(app.pets)==2 and all(p["anim"] for p in app.pets.values()))
    pets = list(app.pets.values())
    assert all(bp.GtkLayerShell.is_layer_window(p["surface"].window) for p in pets)
    app.inputs.put(("key","vk:65","left"))
    wait(lambda: app.pets[app.client.id]["player"]["count"]==1)
    app.dispatch({"action":"desktop-options","gameMode":True,"scale":125,"opacity":75})
    assert pets[0]["surface"].window.get_window().get_pass_through()
    target = os.environ.get("BONGO_SCREENSHOT")
    if target:
        subprocess.run(["grim",target],check=True)
        im=Image.open(target).convert("RGB")
        assert ImageChops.difference(im,Image.new("RGB",im.size,im.getpixel((0,0)))).getbbox()
    app.disconnect()
    assert bp.read_json(bp.DATA/"count.json",0)==1
    print("PASS: native Wayland, two overlay pets, click-through, count persistence")
finally:
    if guest:
        guest.close()
    app.close()
