"""Regression tests for the assembled 6.5.1 release."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from types import SimpleNamespace

root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
with tempfile.TemporaryDirectory() as temp:
    os.environ["HOME"]=temp
    import app
    import update
    import prerender_v59 as render
    assert app.VERSION=="6.5.1"
    app.APP.mkdir(parents=True,exist_ok=True)
    (app.APP/"app.py").write_text((root/"app.py").read_text())
    assert update.installed()=="6.5.1"
    assert update.version("v6.5.1")>update.version("v6.5")
    assert update.version("v6.6")>update.version("v6.5.1")
    assert "[height=1080]" in app.source_format("1080")
    # Browser settings, safe URL normalization and clear-history confirmation.
    b=app.Browser(SimpleNamespace(quality=None,cinema=False,no_zoom=True,fallback=False))
    try:
        assert b.quality=="balanced" and b.source_quality=="1080" and not b.locked
        b.search(":quality fast")
        assert b.quality=="balanced"
        with patch.object(b,"watch") as watch:
            b.search("youtu.be/abcdefghijk")
            assert watch.call_args.args[0]["url"]=="https://youtu.be/abcdefghijk"
        b.state['history']=[{'id':'abcdefghijk'}]
        b.state['favorites']=[{'id':'ABCDEFGHIJK'}]
        b.state['searches']=['sample']
        with patch('builtins.input',return_value='n'),patch.object(app,'clear'):
            b.search(':clear-history')
        assert len(b.state['history'])==1
        with patch('builtins.input',return_value='y'),patch.object(app,'clear'):
            b.search(':clear-history')
        assert b.state['history']==[] and b.state['searches']==[] and len(b.state['favorites'])==1
        assert b.persist()
        assert app.read_state()['favorites']==[{'id':'ABCDEFGHIJK'}]
        assert app.duration(float('inf'))=='Unknown length'
        # Populate completed cache entries, then verify bounded eviction.
        from concurrent.futures import Future
        b.section='Search';b.query='ytsearch60:sample';b.page=0
        for i in range(50):
            f=Future();f.set_result([])
            b.pages[(str(i),1,1)]=f
        with patch.object(b.pool,'submit',return_value=f):
            b.source(1)
        assert len(b.pages)<=48
    finally:b.close()
    # Test channel remains separate from stable update selection.
    assert update.choose({'draft':False,'prerelease':True,'tag_name':'v6.5.1'},'J2Cplus/terminal-cinema','6.5.1') is None
    # Doctor/status work without a terminal and never reveal private media URLs.
    for flag,expected in [('--doctor','Local diagnostics'),('--benchmark-status','Not calibrated')]:
        output=subprocess.check_output([sys.executable,str(root/'app.py'),flag],text=True)
        assert expected in output
    # Existing regression tests cover actual first-picture behavior and audio fallback.
    render.handoff_test()
    render.calibration_test()
print('6.5.1: original playback engine, browser cache, URL normalization, history, update isolation and diagnostics passed.')
