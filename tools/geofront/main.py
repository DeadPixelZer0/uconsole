from pathlib import Path
import os, subprocess, time, asyncio
from collections import deque
from textual.app import App, ComposeResult
from textual.widgets import Static, Button, Input
from textual.containers import Grid, VerticalScroll
import sensors
from modules import HOME, PANELS, remote
from plugins import EXTRA
PANELS = PANELS + EXTRA

class Deck(App):
    CSS = """
    Screen { background: #090f10; color: #cbded7; padding: 0 2; }
    #brand { color: #ff8035; text-style: bold; height: 2; padding-top: 1; }
    #stats { color: #67e9ae; height: 2; padding-top: 1; }
    Grid { grid-size: 2 5; grid-gutter: 0 1; height: 15; margin-top: 1; }
    Button { width: 100%; background: #112021; color: #a5d8c6; border: tall #193130; content-align: left middle; }
    Button:focus { background: #462313; color: #ffad65; border: tall #ff8035; text-style: bold; }
    #panel { height: 1fr; margin-top: 1; border: round #367765; padding: 0 1; }
    #help { dock: bottom; color: #e69157; height: 1; }
    Screen.compact #brand, Screen.compact #stats { height: 1; padding-top: 0; }
    Screen.compact Button { height: 1; min-height: 1; border: none; }
    Screen.compact Grid { grid-gutter: 1 1; }
    #detail { height: auto; color: #67e9ae; margin-top: 1; }
    Input { border: tall #367765; }
    """
    BINDINGS = [('escape','home','Home'),('ctrl+q','quit','Quit')] + [(f'f{i}',f'open({i})',title) for i,(title,*_) in enumerate(PANELS,1)]
    current = 0
    previous = None
    last = 0

    def compose(self) -> ComposeResult:
        yield Static(id='brand')
        yield Static(id='stats')
        with VerticalScroll(id="menu"):
            with Grid():
                for i,(title,*_) in enumerate(PANELS,1):
                    yield Button(f' F{i:<2}   {title.upper()}',id=f'b{i}')
            yield Static(id="detail",markup=False)
        with VerticalScroll(id='panel'):
            yield Static(markup=False,id='body')
        yield Input()
        yield Static(' TAB / arrows  Select    ENTER  Open    ESC  Home    CTRL+Q  Quit',id='help')

    def on_mount(self):
        (HOME/'docs').mkdir(parents=True,exist_ok=True)
        self.layout_menu()
        self.previous = None
        self.history = deque(maxlen=42)
        self.iface = self.counters = None
        self.drafts = {}
        self.pending = None
        self.action_home()
        self.refresh_data()
        self.set_interval(2,self.refresh_data)

    def on_resize(self):
        if self.is_mounted and len(self.query(Grid)):
            self.layout_menu()

    def layout_menu(self):
        compact = self.size.height < 24
        self.screen.set_class(compact, 'compact')
        grid = self.query_one(Grid)
        rows = (len(PANELS)+1)//2
        grid.styles.grid_size_rows = rows
        grid.styles.height = 2*rows-1 if compact else 3*rows
        self.query_one('#detail').display = self.size.height >= 18

    def refresh_data(self):
        eco = (HOME/'slow').exists()
        if time.monotonic()-self.last < (9 if eco else 1):
            return
        self.last = time.monotonic()
        self.previous, stats, iface, level = sensors.sample(self.previous)
        self.query_one('#stats').update(stats.replace('   ',' ') if self.size.width < 68 else stats)
        if iface != self.iface:
            self.iface, self.counters = iface, None
            self.history.clear()
        counters = sensors.traffic(iface)
        self.speed = sensors.rate(self.counters,counters)
        self.counters = counters
        self.history.append(level)
        self.graph = ''.join('▁▂▃▄▅▆▇█'[max(0,min(7,(v+95)//8))] if v is not None else '·' for v in self.history)
        mode = 'ECO' if eco else 'LIVE'
        self.query_one('#detail').update(f'{mode}   {iface}   {self.speed}')
        if self.current==2:
            self.signal()

    def signal(self):
        level = self.history[-1]
        valid = [v for v in self.history if v is not None]
        summary = f'{level} dBm' if level is not None else 'No signal reading'
        if valid:
            summary += f'   /   min {min(valid)}   avg {sum(valid)/len(valid):.0f}   max {max(valid)}'
        self.show_text(f'{self.iface}    {summary}\n{self.speed}\n\n{self.graph}\n\nWeak  ▁▂▃▄▅▆▇█  Strong    · missing    newest at right')

    def leave_panel(self):
        if self.current:
            self.drafts[self.current] = self.query_one(Input).value
        self.pending = None
        self.workers.cancel_all()

    def show_text(self,text):
        self.query_one('#body').update(text)

    def action_home(self):
        self.leave_panel()
        self.query_one('#help').update(' ↑↓←→ Select   Enter Open   1–9 / 0 Jump   Ctrl+Q Quit')
        old,self.current = self.current,0
        self.query_one('#brand').update('GEOFRONT   //   FIELD CONSOLE     +     LOCAL')
        self.query_one("#menu").display = True
        self.query_one('#panel').display = self.query_one(Input).display = False
        self.query_one(f'#b{old or 1}').focus()

    def on_key(self,event):
        if self.current:
            return
        if event.key in ('up','down','left','right') and isinstance(self.focused,Button):
            event.prevent_default()
            event.stop()
            pos = int(self.focused.id[1:])-1
            pos = (pos+(2 if event.key=='down' else -2))%len(PANELS) if event.key in ('up','down') else pos^1
            if pos >= len(PANELS):
                return
            self.query_one(f'#b{pos+1}').focus()
        elif event.character and event.character in "1234567890":
            self.action_open(int(event.character) or 10)

    def on_button_pressed(self,event):
        self.action_open(int(event.button.id[1:]))

    def action_open(self,i):
        self.leave_panel()
        self.current = i
        title,hint,_ = PANELS[i-1]
        self.query_one('#brand').update('GEOFRONT   //   '+title.upper())
        self.query_one("#menu").display = False
        panel = self.query_one('#panel')
        panel.display = True
        panel.scroll_home(animate=False)
        entry = self.query_one(Input)
        entry.display = bool(hint)
        entry.placeholder,entry.value = hint,self.drafts.get(i,'')
        self.query_one('#help').update(' Enter Submit   Tab Scroll   Esc Home   Ctrl+Q Quit' if hint else ' ↑↓ Scroll   Esc Home   Ctrl+Q Quit')
        (entry if hint else panel).focus()
        examples = {3:'Enter a local HAR path, up to 32 MiB.',4:'Use an OpenSSH alias or user@host.',5:'Capture metadata via capinfos.',6:'Example: pi@deck "~/field notes.txt"\nReview the destination before sending.',8:f'Search notes and text files in {HOME}/docs'}
        self.show_text(examples.get(i,hint))
        if i==2:
            self.signal()
        elif not hint or i in (7,10):
            self.execute(i,'')

    def on_input_submitted(self,event):
        value = event.value.strip()
        if not value:
            return
        if self.current==6:
            try:
                cmd = remote(6,value)
                info = Path(cmd[1]).stat()
                signature = (cmd,info.st_ino,info.st_size,info.st_mtime_ns)
            except (OSError,ValueError) as error:
                self.pending = None
                self.show_text(str(error))
                return
            if self.pending != signature:
                self.pending = signature
                self.show_text(f'Send {cmd[1]} ({info.st_size:,} bytes)\nto {cmd[2]}~/ via SCP?\n\nA same-name file may be overwritten.\nPress Enter again to send or Esc to cancel.')
                return
            self.pending = None
        self.execute(self.current,value)

    def execute(self,i,value):
        self.show_text('Working…')
        self.run_worker(self.process_panel(i,value),exclusive=True)

    async def process_panel(self,i,value):
        try:
            if i in (4,6):
                cmd = remote(i,value)
                with self.suspend():
                    result = subprocess.run(cmd)
                output = f'{cmd[0]} exited with status {result.returncode}'
            else:
                output = await asyncio.to_thread(PANELS[i-1][2],value)
        except Exception as exc:
            if self.current == i:
                self.show_text(f'Unable to complete request. {exc}\nCheck the input and try again.')
            return
        if self.current==i:
            entry = self.query_one(Input)
            if value and entry.value.strip()==value:
                entry.value = ''
            self.show_text(output)
            if i==10:
                self.last = 0
                self.refresh_data()
            if i==7:
                self.call_after_refresh(self.query_one('#panel').scroll_end,animate=False)

if __name__=='__main__':
    os.umask(0o077)
    Deck().run()
