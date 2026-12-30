import asyncio, tempfile, os
from pathlib import Path
tmp = tempfile.TemporaryDirectory()
os.environ['HOME'] = tmp.name
from main import Deck, HOME
from modules import search, har, remote
from textual.widgets import Input
from unittest.mock import patch
import sensors

async def test():
    async with Deck().run_test(size=(80,24)) as p:
        for i in range(1,11):
            await p.press(f'f{i}')
            assert p.app.current==i
            await p.press('escape')
        await p.press('1','escape')
        await p.press('down')
        assert p.app.focused.id=='b3'
        await p.press('enter')
        assert p.app.current==3
        await p.press('escape','7','t','e','s','t','enter')
        await p.pause()
        assert 'test' in search('test')
        await p.press('escape','0','e','c','o','enter')
        await p.pause()
        assert (HOME/'slow').exists()
        file=HOME/'demo.har'
        file.write_text('{"log":{"entries":[{"request":{"url":"https://example.org/?secret"},"response":{"status":200}}]}}')
        assert 'example.org' in har(file) and 'secret' not in har(file)
        assert remote(6,'host '+str(file))==['scp',str(file),'host:']
        await p.press('escape')
        for size in [(60,18),(80,24),(100,30)]:
            await p.resize_terminal(*size)
            await p.pause()
            screen='\n'.join(line.text for line in p.app.screen._compositor.render_strips())
            assert all(word in screen for word in ['NETWORK','SETTINGS','ECO','Quit'])
        await p.press('7','x','escape','7')
        entry = p.app.query_one(Input)
        assert entry.value == 'x'
        await p.press('escape','6')
        entry.value = 'deck '+str(file)
        with patch('main.subprocess.run') as run:
            await p.press('enter')
            assert p.app.pending
            await p.press('escape')
            assert not p.app.pending
            run.assert_not_called()
        await p.press('3')
        entry.value = str(HOME/'missing.har')
        await p.press('enter')
        await p.pause()
        assert entry.value.endswith('missing.har')
        with patch('sensors.wifi',return_value=('offline',None)):
            p.app.last=0
            p.app.refresh_data()
            await p.press('escape','2')
            assert list(p.app.history)==[None]
            assert 'No signal reading' in str(p.app.query_one('#body').render())
        assert '1.0 KiB/s' in sensors.rate((1,0,0),(3,2048,0))
        assert '—' in sensors.rate((1,500,0),(3,0,0))
        with patch('sensors.Path.glob',return_value=[]), patch('sensors.read',return_value=''):
            assert sensors.wifi()==('offline',None)
        with patch('sensors.Path.glob',return_value=[]):
            assert 'BAT —' in sensors.sample(None)[1]
        print('Passed')
asyncio.run(test())
