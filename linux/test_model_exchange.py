import os
from pathlib import Path
import queue
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"windows"))
from internet_room import InternetClient
from network import Client, Relay
from model_share import ModelShare, model_key, REQUEST_ATTEMPTS
from pet_layers import LayerState, load_images, read_document

lan = "--lan" in sys.argv
first, second = map(lambda value: Path(value).resolve(), [arg for arg in sys.argv[1:] if arg != "--lan"])
key_a,key_b=model_key(first),model_key(second)
assert key_a!=key_b
root=Path(tempfile.mkdtemp())
host=guest=host_share=guest_share=relay=None
try:
    if lan:
        relay=Relay()
        host=Client("127.0.0.1",relay.port,relay.code,"Host",key_a)
        guest=Client("127.0.0.1",relay.port,relay.code,"Guest",key_b)
    else:
        host=InternetClient("Host",key_a)
        guest=InternetClient("Guest",key_b,invite=host.invite)
    end=time.monotonic()+35
    for client in (host,guest):
        while time.monotonic()<end:
            try: kind,members=client.events.get(timeout=1)
            except queue.Empty: continue
            if kind=="state" and len(members)==2: break
        else: raise RuntimeError("Two-player room did not form")
    host_share=ModelShare(host,key_a,first,root/"host")
    guest_share=ModelShare(guest,key_b,second,root/"guest")
    send=guest.send_asset
    requests=[]
    def intermittent(target,packet):
        if packet.get("op")=="get":
            index=packet["i"]
            requests.append(index)
            if index==1 and requests.count(1)<=REQUEST_ATTEMPTS:
                return
        send(target,packet)
    guest.send_asset=intermittent
    guest_share.want(host.id,key_a)
    host_share.want(guest.id,key_b)
    def verify(share,key):
        retries=0
        while True:
            kind,(actual,result)=share.events.get(timeout=45)
            assert actual==key
            if kind=="retry":
                retries+=1
                continue
            assert kind=="ready",result
            assert model_key(result)==key
            doc=read_document(result)
            assert LayerState(doc).render(load_images(result,doc),(200,160),0).getbbox()
            return retries
    assert verify(host_share,key_b)==0
    assert verify(guest_share,key_a)==1
    first_second=requests.index(1)
    assert 0 not in requests[first_second:],"already received chunk was downloaded again"
    print("PASS: two different custom models exchanged via "+("LAN" if lan else "internet")+"; interrupted transfer resumed at next chunk")
finally:
    for resource in (guest_share,host_share,guest,host,relay):
        if resource:resource.close()
