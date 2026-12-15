from pathlib import Path
from unittest.mock import patch
import tempfile,sys,json
sys.path.insert(0,str(Path(__file__).parent/'src'))
import update as u
with tempfile.TemporaryDirectory() as d:
    app=Path(d);cfg=app/'updater.json'
    with patch.object(u,'APP',app),patch.object(u,'CONFIG',cfg),patch.object(u,'installed',return_value='6.5'):
        u.save({'repo':'J2Cplus/terminal-cinema','enabled':True,'checked':0})
        with patch.object(u.time,'time',return_value=10000),patch.object(u,'read_url',side_effect=OSError('network failed')) as read:
            try:u.check()
            except OSError:pass
            else:raise AssertionError('Expected network failure')
            assert u.load()['checked']==0 and u.load()['attempted']==10000
            u.check();assert read.call_count==1
        with patch.object(u.time,'time',return_value=10061),patch.object(u,'read_url',return_value=json.dumps({'tag_name':'v6.3'}).encode()) as read:
            u.check();assert u.load()['checked']==10061 and read.call_count==1
            u.check();assert read.call_count==1
print('PASS network failure retry in 60 seconds, successful check cooldown 1 hour')
