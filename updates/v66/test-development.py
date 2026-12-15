import contextlib, io, json, os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent/'src'))
import app, update, activate

def check(label, fn):
    fn();print('PASS',label,flush=True)

def ui():
    from types import SimpleNamespace
    b=app.Browser(SimpleNamespace(no_zoom=True,fallback=False))
    try:
        for c,r in [(34,14),(48,18),(80,24),(112,32),(160,40),(320,80)]:
            for section in ('Home','Settings','History','Favorites','Search'):
                b.section=section;b.selected=0
                g=app.grid_layout(c,r)
                items=[{'title':'Fixture title with multiple words','id':'ABCDEFGHIJK','duration':42}] if section not in ('Home','Settings') else []
                with patch.object(app,'size',return_value=(c,r)),contextlib.redirect_stdout(io.StringIO()) as output:
                    b.render(items,False,False,None,[None]*len(items),g)
                assert 'TERMINAL CINEMA' in output.getvalue(),(c,r,section)
                for y,x in __import__('re').findall(r'\x1b\[(\d+);(\d+)H',output.getvalue()):
                    assert 1<=int(y)<=r and 1<=int(x)<=c,(c,r,section,y,x)
    finally:b.close()

def exits():
    for rc in (0,2,130):
        with patch.object(app,'main',return_value=rc):assert app.cli()==rc
    with patch.object(app,'main',side_effect=KeyboardInterrupt):assert app.cli()==130
    with patch.object(app,'main',side_effect=EOFError):assert app.cli()==1

def rollback():
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);p=root/'app';p.mkdir();release=p/'releases';release.mkdir();g=release/'v6.6-abcdef';g.mkdir()
        for folder,ver in ((p,'6.3'),(g,'6.6')):
            (folder/'app.py').write_text("p=argparse.ArgumentParser(description='YouTube V"+ver+" Terminal Cinema')")
            (folder/'prerender_v59.py').touch();(folder/'prerender-v57').touch()
        (g/'previous-generation.txt').write_text('legacy\n');(p/'current').symlink_to(g.relative_to(p))
        launcher=root/'YouTube';launcher.write_text('current/update.py')
        config=p/'updater.json';config.write_text('{"repo":"J2Cplus/terminal-cinema","enabled":true,"checked":0,"attempted":0}')
        pin=p/'release-public-key.pem';pin.write_text('fixture pinned trust policy')
        with patch.multiple(update,APP=p,CONFIG=config,LAUNCH=launcher):
            update.rollback()
            assert update.installed()=='6.3' and update.controller_root()==g and (p/'current').resolve()==g
            assert launcher.read_text()=='current/update.py' and pin.read_text()=='fixture pinned trust policy'
            with patch.object(update,'read_url',side_effect=AssertionError('automatic update attempted')):
                update.check(False)
            with patch.object(update,'read_url',side_effect=RuntimeError('explicit update reached network')):
                try:update.check(True)
                except RuntimeError:pass
                else:raise AssertionError('explicit update did not bypass hold')
            assert update.rollback_target()==p
            g2=release/'v6.7-abcdef';g2.mkdir();(g2/'app.py').write_text("p=argparse.ArgumentParser(description='YouTube V6.7 Terminal Cinema')")
            (p/'current').unlink();(p/'current').symlink_to(g2.relative_to(p))
            assert update.rollback_target() is None and update.installed()=='6.7'

check('responsive browser across six terminal geometries',ui)
check('CLI return and cancellation codes',exits)
check('player-only rollback preserves updater, trust policy and automatic hold',rollback)


def sponsor_art():
    assert len(app.SPONSOR_SCENES)==20
    for i,scene in enumerate(app.SPONSOR_SCENES):
        assert scene[4] in app.AD_ART
        for c,r in ((20,5),(34,14),(80,24),(120,40)):
            lines=app.ad_lines(i,c,r,'Fixture','Preparing',1,1,None,0,preview=True)
            assert len(lines)<=r-1 and all(app.width(line)<=c-2 for line,_ in lines)
    assert 'heart' in app.AD_ART

check('all 20 sponsor scenes and ASCII artwork fit compact and wide previews',sponsor_art)


def hidden_gallery():
    from types import SimpleNamespace
    b=app.Browser(SimpleNamespace(no_zoom=True,fallback=False))
    try:
        for dims in ((34,14),(80,24),(160,40)):
            with patch.object(app,'size',return_value=dims),patch.object(app,'event_key',side_effect=['right','right','q']),patch.object(app,'raw_ui',side_effect=lambda:contextlib.nullcontext()),contextlib.redirect_stdout(io.StringIO()) as out:
                b.search(':date')
            assert all(x in out.getvalue() for x in ('A PERFECT MATCH','DATE NIGHT','LOVE AT FIRST BYTE'))
    finally:b.close()

check('hidden offline art gallery navigation',hidden_gallery)

assert {'match','date','spark'} <= {scene[4] for scene in app.SPONSOR_SCENES}
print('PASS romantic artwork appears in rotating sponsor ads')
