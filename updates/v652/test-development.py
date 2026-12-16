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
        root=Path(t);p=root/'app';p.mkdir();release=p/'releases';release.mkdir();g=release/'v6.5.1-abcdef';g.mkdir()
        for folder,ver in ((p,'6.3'),(g,'6.5.1')):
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
            g2=release/'v6.5.2-abcdef';g2.mkdir();(g2/'app.py').write_text("p=argparse.ArgumentParser(description='YouTube V6.5.2 Terminal Cinema')")
            (p/'current').unlink();(p/'current').symlink_to(g2.relative_to(p))
            assert update.rollback_target() is None and update.installed()=='6.5.2'

check('responsive browser across six terminal geometries',ui)
check('CLI return and cancellation codes',exits)
check('player-only rollback preserves updater, trust policy and automatic hold',rollback)


def community_ads():
    assert len(app.SPONSOR_SCENES)==20
    assert set(app.AD_ART)=={scene[4] for scene in app.SPONSOR_SCENES}
    assert len({scene[0] for scene in app.SPONSOR_SCENES})==20
    for i,scene in enumerate(app.SPONSOR_SCENES):
        assert all(32<=ord(ch)<=126 for row in app.AD_ART[scene[4]] for ch in row),i
        lines=app.ad_lines(i,120,40,'Fixture','Preparing',1,1,None,0,preview=True)
        plain=[line.rstrip() for line,_ in lines]
        assert scene[0] in plain and scene[1] in plain,(i,plain)
        assert any('UNPAID PROMOTION' in line for line in plain)
        assert all(row.rstrip() in plain for row in app.AD_ART[scene[4]])
        for c,r in ((10,2),(20,5),(34,14),(80,24),(120,40),(320,80)):
            for preview in (True,False):
                for progress in (None,(40,12,1.2,1000)):
                    lines=app.ad_lines(i,c,r,'Fixture','Preparing',1,1,None,0,preview,progress)
                    assert len(lines)<=r-1 and all(app.width(line)<=c-2 for line,_ in lines),(i,c,r)
                    assert lines[-1][0].startswith('Q'),(i,c,r,preview)
    assert not hasattr(app.Browser,'romance_gallery')
    from types import SimpleNamespace
    b=app.Browser(SimpleNamespace(no_zoom=True,fallback=False))
    try:
        for command in (':date',':spark'):
            b.search(command)
            assert b.notice.startswith('Unknown command')
    finally:b.close()
check('20 clean community spots, original ASCII icons, responsive layouts and retired Easter eggs',community_ads)


def responsive_grid_and_rows():
    for c in (34,48,80,100,112,150,180,320,330):
        for r in (14,18,20,24,32,40,60,80):
            left,columns,cw,top,groups,block,tw,th=app.grid_layout(c,r)
            assert 1<=columns*groups<=9
            assert left+columns*cw+2*(columns-1)<=c
            assert top+(groups-1)*block+th+3<r-3,(c,r,groups,block,th)
            if th:assert 0<tw<=cw-4
    assert app.grid_layout(180,20)[1]==2
    assert app.grid_layout(330,20)[1]==3
    assert app.grid_layout(112,40)[1]==2
    assert app.grid_layout(160,60)[4]>=2
    screen=app.Screen(40,15)
    screen.put(3,3,'old text',app.INK);screen.put(3,3,'new',app.ACCENT)
    with contextlib.redirect_stdout(io.StringIO()) as out:screen.draw()
    payload=out.getvalue()
    assert '\x1b[2J' not in payload
    assert payload.count('\x1b[2K')==15
    assert payload.index('old text')<payload.index('new')
check('responsive video grids, bounded card rows and row-local repaint',responsive_grid_and_rows)

def website_shortcut():
    from types import SimpleNamespace
    b=app.Browser(SimpleNamespace(no_zoom=True,fallback=False))
    try:
        with tempfile.TemporaryDirectory() as d,patch.object(app,'APP',Path(d)),patch.object(app.shutil,'which',return_value='/fixture/am'),patch.object(app.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='Status: ok',stderr='')) as run:
            b.open_website()
            assert 'Configure' in b.notice
            run.assert_not_called()
            config=Path(d)/'web-shortcut.txt'
            for value in ('javascript:alert(1)','file:///tmp/test.svg','https://user:pass@example.org/','https://example.org/\nsecond'):
                config.write_text(value);b.open_website();run.assert_not_called()
            config.write_text('https://example.org/index.svg?r=s')
            b.open_website()
            assert run.call_args.args[0]==['/fixture/am','start','-W','-n','org.terminalcinema.arcade.preview/.MainActivity','--es','url','https://example.org/index.svg?r=s']
            assert run.call_args.kwargs.get('shell',False) is False
            assert 'opened' in b.notice
            for c,r in ((34,14),(48,18),(80,23),(160,40)):
                b.section='Home';b.home_selected=4;b.notice=''
                with patch.object(app,'size',return_value=(c,r)),contextlib.redirect_stdout(io.StringIO()) as out:
                    b.render([],False,False,None,[],app.grid_layout(c,r))
                assert 'Games' in out.getvalue()
    finally:b.close()
check('local website shortcut, explicit external launch and safe URL handling',website_shortcut)


def arcade_checks():
    assert app.merge_tiles([2,2,2,2])==([4,4,0,0],8)
    assert app.merge_tiles([4,0,4,8])==([8,8,0,0],8)
    board=[[2,2,0,0],[0,0,0,0],[0,0,0,0],[0,0,0,0]]
    assert app.move_tiles(board,'right')[0][0]==[0,0,0,4]
    assert app.move_tiles(board,'down')[0][3]==[2,2,0,0]
    assert not app.tiles_stuck(board)
    assert app.tiles_stuck([[2,4,2,4],[4,2,4,2],[2,4,2,4],[4,2,4,2]])
    assert app.game_cpu(['X','X','','O','','','','',''])==2
    assert app.game_cpu(['O','O','','X','X','','','',''])==2
    assert app.game_winner(['X','','','X','','','X','',''])=='X'
    from types import SimpleNamespace
    b=app.Browser(SimpleNamespace(no_zoom=True,fallback=False))
    try:
        for c,r in ((34,14),(80,24),(160,40)):
            with patch.object(app,'size',return_value=(c,r)),patch.object(app,'event_key',side_effect=['down','q']),patch.object(app,'raw_ui',side_effect=lambda:contextlib.nullcontext()),contextlib.redirect_stdout(io.StringIO()) as out:
                b.arcade()
            assert 'GAMES ARCADE' in out.getvalue() and 'Tic-tac-toe' in out.getvalue()
            for fn,keys,label in ((app.play_tiles,['left','r','q'],'2048'),(app.play_grid,['1','r','q'],'TIC-TAC-TOE')):
                with patch.object(app,'size',return_value=(c,r)),patch.object(app,'event_key',side_effect=keys),patch.object(app,'raw_ui',side_effect=lambda:contextlib.nullcontext()),contextlib.redirect_stdout(io.StringIO()) as out:
                    fn()
                assert label in out.getvalue()
    finally:b.close()
check('offline arcade game rules, controls, restart and return navigation',arcade_checks)
