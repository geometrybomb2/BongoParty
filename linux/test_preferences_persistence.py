import os,sys,tempfile
from pathlib import Path
os.environ['XDG_DATA_HOME']=tempfile.mkdtemp()
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parent))
import bongoparty as bp
class Client:
    id='my-id'
    def close(self): pass
options=SimpleNamespace(input_device=[],no_browser=True)
a=bp.Party(options)
try:
    model=next(iter(a.by_key))
    a.dispatch(dict(action='preferences', nick='Линукс друг',mode=a.mode,model=a.model,address='',code=''))
    a.dispatch(dict(action='desktop-options',visible=True,locked=True,gameMode=False,opacity=75,scale=125))
    a.client=Client()
    players=[dict(id='my-id',nick='Me',model=model,count=1,pose='idle',cursor=[0,0]),dict(id='friend-id',nick='Friend',model=model,count=2,pose='idle',cursor=[0,0])]
    a.update_pets(players,0)
    a.locked=False
    pet=a.pets['my-id']['surface']
    pet.press(None,SimpleNamespace(button=1,x=10,y=10))
    pet.drag(None,SimpleNamespace(x=10+pet.right-150,y=10+pet.bottom-140))
    pet.release()
    friend=a.pets['friend-id']['surface']
    friend.press(None,SimpleNamespace(button=1,x=10,y=10))
    friend.drag(None,SimpleNamespace(x=10+friend.right-440,y=10+friend.bottom-200))
    friend.release()
    a.locked=True
    a.save_settings()
finally:
    a.close()
b=bp.Party(options)
try:
    assert b.nick=='Линукс друг'
    assert (b.opacity,b.scale,b.locked)==(75,125,True)
    b.client=Client()
    b.update_pets(list(reversed(players)),0)
    assert (b.pets['my-id']['surface'].right,b.pets['my-id']['surface'].bottom)==(150,140)
    assert (b.pets['friend-id']['surface'].right,b.pets['friend-id']['surface'].bottom)==(440,200)
    print('PASS: Wayland settings and both positions survive restart and reordered peers')
finally:
    b.close()
