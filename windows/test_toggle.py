import sys,time,tempfile
from pathlib import Path
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parent))
from pet_layers import LayerState
from network import Relay,Client
path='bongoparty-layers/'+'a'*64+'.png'
layer=dict(name='toggle',image=path,alternate=None,trigger='key',mode='toggle',code='vk:65',x=.5,y=.5,scale=1,dx=0,dy=0,bend=0,sensitivity=1,duration=.2)
doc=dict(version=1,layers=[layer])
image=Image.new('RGBA',(10,10),(255,0,0,255))
state=LayerState(doc,random_delay=lambda:99)
def visible(now):return bool(state.render({path:image},(10,10),now).getbbox())
assert not visible(0)
state.event('key','vk:65',1)
assert visible(1) and visible(500)
state.event('key','vk:65',501)
assert not visible(501)
state.set_toggles(1)
assert visible(502)
state.set_toggles(0)
assert not visible(503)
relay=Relay()
a=b=late=None
try:
 a=Client('127.0.0.1',relay.port,relay.code,'A','a'*64)
 b=Client('127.0.0.1',relay.port,relay.code,'B','b'*64)
 def wait_for(client,desired):
  end=time.monotonic()+8
  while time.monotonic()<end:
   try:kind,players=client.events.get(timeout=.5)
   except Exception:continue
   if kind=='state' and any(p['id']==a.id and p.get('toggles')==desired for p in players):return
  raise AssertionError('toggle state did not arrive')
 a.tap('left',1,1)
 wait_for(b,1)
 late=Client('127.0.0.1',relay.port,relay.code,'Late','c'*64)
 wait_for(late,1)
 a.tap('left',1,0)
 wait_for(b,0)
 wait_for(late,0)
 print('PASS: toggle visibility, repeated activation, LAN sync and late join')
finally:
 for client in (a,b,late):
  if client:client.close()
 relay.close()
