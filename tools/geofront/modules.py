from pathlib import Path
import json, re, subprocess, time, shlex, shutil
from collections import Counter
from urllib.parse import urlsplit
import sensors

HOME = Path.home()/'.local/share/geofront'
NOTES = HOME/'notes.txt'

def network(_):
    return subprocess.check_output(['ip','-brief','address'],text=True,timeout=3) + '\n' + subprocess.check_output(['ip','route','show','default'],text=True,timeout=3)

def notes(value):
    if value:
        with NOTES.open('a') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M  ')+value+'\n')
    if not NOTES.exists():
        return 'No entries yet.'
    with NOTES.open('rb') as f:
        f.seek(max(0, NOTES.stat().st_size - 24000))
        return f.read().decode(errors='replace')[-6000:] or 'No entries yet.'

def search(value):
    hits = []
    for file in sorted((HOME/'docs').glob('*.txt')) + [NOTES]:
        if file.is_file():
            with file.open(errors='replace') as f:
                for n,line in enumerate(f,1):
                    if value.casefold() in line.casefold():
                        hits.append(f'{file.name}:{n}  {line.strip()[:140]}')
                        if len(hits)==80:
                            break
        if len(hits)==80:
            break
    return '\n'.join(hits) or f'No matches. Add .txt files to {HOME}/docs'

def har(value):
    path = Path(value).expanduser()
    if not path.is_file():
        raise ValueError('Choose a regular HAR file.')
    if path.stat().st_size > 32*1024**2:
        raise ValueError('HAR exceeds 32 MiB')
    entries = json.loads(path.read_bytes())['log']['entries']
    hosts = Counter(urlsplit(e['request']['url']).hostname or 'local' for e in entries)
    codes = Counter(e['response']['status'] for e in entries)
    return f'{len(entries)} requests   HTTP {dict(codes)}\n\n'+'\n'.join(f'{n:5}  {h}' for h,n in hosts.most_common(100))

def packet(value):
    if not shutil.which('capinfos'):
        return 'Install Debian package wireshark-common for capinfos.'
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise ValueError('Choose a regular capture file.')
    return subprocess.check_output(['capinfos',str(path)],text=True,timeout=15,stderr=subprocess.STDOUT)

def remote(index,value):
    args = shlex.split(value)
    if len(args)!=(1 if index==4 else 2) or not re.fullmatch(r'[\w][\w.@-]*',args[0]):
        raise ValueError('Enter a host alias or user@host, followed by a filename for SCP.')
    if index==4:
        return ['ssh',args[0]]
    file = Path(args[1]).expanduser().resolve(strict=True)
    if not file.is_file():
        raise ValueError('Choose a regular file.')
    return ['scp',str(file),args[0]+':']

def settings(value):
    file = HOME/'slow'
    if value=='eco':
        file.touch()
    elif value=='normal':
        file.unlink(missing_ok=True)
    elif value:
        raise ValueError('Choose eco or normal.')
    return 'Refresh every '+('10 seconds' if file.exists() else '2 seconds')+'\nEnter eco or normal to change.'

# Built-in panels keep stable numeric shortcuts.
PANELS = [
 ('Network','',network),
 ('WiFi signal','',None),
 ('HAR summary','Local .har file',har),
 ('SSH deck','Host alias or user@host',None),
 ('Packet lab','Local .pcap or .pcapng file',packet),
 ('Send file','user@host "local file"  →  remote home via SCP',None),
 ('Field notes','Write a note and press Enter to save',notes),
 ('Offline search','Search notes and local .txt documents',search),
 ('System','',lambda _: sensors.system()),
 ('Settings','eco / normal',settings)]
