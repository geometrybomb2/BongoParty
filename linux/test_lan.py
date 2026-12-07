import time, queue
from network import Relay, Client
r=Relay(); a=b=None
try:
 a=Client('127.0.0.1',r.port,r.code,'A','model',count=4)
 b=Client('127.0.0.1',r.port,r.code,'B','model',count=9)
 a.tap('left');limit=time.monotonic()+10
 while time.monotonic()<limit:
  try: kind,state=b.events.get(timeout=1)
  except queue.Empty: continue
  if kind=='state' and len(state)==2 and any(p['nick']=='A' and p['count']==5 for p in state):
   assert any(p['nick']=='B' and p['count']==9 for p in state)
   print('Linux LAN: two clients, saved counts, keyboard press OK');break
 else:raise RuntimeError('No matching state')
finally:
 if a:a.close()
 if b:b.close()
 r.close()
