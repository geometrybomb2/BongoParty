import sys,time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'windows'))
from internet_room import InternetClient

def wait(test, message):
    until=time.monotonic()+25
    while time.monotonic()<until:
        if test(): return
        time.sleep(.1)
    raise AssertionError(message)

host=InternetClient('Host','a'*64)
invite=host.invite
credentials=host.host_credentials
guest1=guest2=returned=None
try:
    guest1=InternetClient('One','b'*64,invite=invite)
    wait(lambda: len(guest1._peers)==1, 'initial peers')
    host.close()
    wait(lambda: len(guest1._peers)==0, 'host departure')
    guest2=InternetClient('Two','c'*64,invite=invite)
    wait(lambda: len(guest1._peers)==1 and len(guest2._peers)==1, 'join without host')
    guest1.send_asset(guest2.id, {'test': 'hello'})
    wait(lambda: not guest2.assets.empty(), 'guest asset')
    assert guest2.assets.get_nowait()==(guest1.id, {'test':'hello'})
    returned=InternetClient('Host','a'*64,host_credentials=credentials)
    wait(lambda: all(len(c._peers)==2 for c in (returned,guest1,guest2)), 'return')
    print('PASS: host leaves, guests exchange data, host returns')
finally:
    for c in (host,guest1,guest2,returned):
        if c: c.close()
