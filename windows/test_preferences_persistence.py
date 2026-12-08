import os,sys,tempfile,types,time
from pathlib import Path
rootdir=Path(tempfile.mkdtemp()).resolve()
os.environ['LOCALAPPDATA']=str(rootdir)
sys.path.insert(0,str(Path(__file__).resolve().parent))
import tkinter as tk
import app
class Client:
    id='my-id'
    def close(self): pass
players=[dict(id='my-id',nick='Me',model='missing',count=1,pose='idle',cursor=[0,0]),dict(id='friend-id',nick='Friend',model='missing',count=2,pose='idle',cursor=[0,0])]
def start():
    root=tk.Tk()
    root.withdraw()
    instance=app.App(root)
    instance.client=Client()
    return root,instance
root,first=start()
try:
    first.nick.set('Сохрани имя')
    first.code.set('AABBCCDD')
    first.set_opacity(75)
    first.set_scale(125)
    first.set_game_mode(True)
    first.set_game_mode(False)
    first.display(players)
    first.set_scale(150)
    first.set_scale(125)
    pet=first.pets['my-id']
    pet.start_drag(types.SimpleNamespace(x_root=pet.x + 10, y_root=pet.y + 10))
    pet.drag(types.SimpleNamespace(x_root=160, y_root=150))
    pet.finish_drag(None)
    friend=first.pets['friend-id']
    friend.start_drag(types.SimpleNamespace(x_root=friend.x + 10, y_root=friend.y + 10))
    friend.drag(types.SimpleNamespace(x_root=450, y_root=210))
    friend.finish_drag(None)
    first.drag_enabled=False
    first.save_settings()
finally:
    first.quit()
root,second=start()
try:
    assert second.nick.get()=='Сохрани имя'
    assert second.code.get()=='AABBCCDD'
    assert (second.opacity,second.pet_scale,second.drag_enabled)==(75,125,False)
    second.display(list(reversed(players)))
    assert (second.pets['my-id'].x,second.pets['my-id'].y)==(150,140)
    assert (second.pets['friend-id'].x,second.pets['friend-id'].y)==(440,200)
    print('PASS: Windows settings and both positions survive restart and reordered peers')
finally:
    second.quit()
