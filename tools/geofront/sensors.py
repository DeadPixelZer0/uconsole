from pathlib import Path
import platform, shutil, time

def read(path, default=''):
    try:
        return Path(path).read_text().strip().strip('\0')
    except OSError:
        return default

def wifi():
    for row in read('/proc/net/wireless').splitlines()[2:]:
        fields = row.split()
        if len(fields) >= 4:
            level = fields[3].rstrip('.')
            return fields[0].rstrip(':'), int(level) if level.startswith('-') and level[1:].isdigit() and -127 < int(level) < 0 else None
    for path in Path('/sys/class/net').glob('*/wireless'):
        return path.parent.name, None
    return 'offline', None

def cpu():
    ticks = list(map(int, read('/proc/stat').splitlines()[0].split()[1:9]))
    return sum(ticks), sum(ticks[3:5])

def sample(previous):
    total, idle = cpu()
    usage = 100 * (1 - (idle-previous[1])/max(1,total-previous[0])) if previous and total > previous[0] else None
    mem = {r.split()[0]:int(r.split()[1]) for r in read('/proc/meminfo').splitlines()}
    ram = 100*(1-mem['MemAvailable:']/mem['MemTotal:'])
    temps = []
    for zone in Path('/sys/class/thermal').glob('thermal_zone*'):
        raw = read(zone/'temp')
        if raw.isdigit():
            temps.append(('cpu' not in read(zone/'type').lower() and 'pkg' not in read(zone/'type'),int(raw)/1000))
    temp = f'{min(temps)[1]:.0f}°C' if temps else '—'
    battery = '—'
    for dev in sorted(Path('/sys/class/power_supply').glob('*')):
        if read(dev/'type') == 'Battery' and read(dev/'scope') != 'Device' and read(dev/'capacity'):
            battery = read(dev/'capacity')+'%'
            break
    iface, dbm = wifi()
    signal = f'{dbm} dBm' if dbm else '—'
    load = f'{usage:2.0f}%' if usage is not None else '—'
    return (total,idle), f'CPU {load}   RAM {ram:2.0f}%   TEMP {temp}   BAT {battery}   WIFI {signal}', iface, dbm

def system():
    disk = shutil.disk_usage(Path.home())
    model = read('/proc/device-tree/model') or read('/sys/class/dmi/id/product_name',platform.machine())
    return (f'{model}\n{platform.system()} {platform.release()}  /  {platform.machine()}\n'
            f'Uptime   {float(read("/proc/uptime").split()[0])/3600:.1f} h\n'
            f'Home     {disk.free/2**30:.1f} GiB free of {disk.total/2**30:.1f} GiB\n'
            f'Load     {read("/proc/loadavg")}')

def traffic(iface):
    root = Path('/sys/class/net') / iface / 'statistics'
    try:
        return time.monotonic(), int(read(root/'rx_bytes')), int(read(root/'tx_bytes'))
    except ValueError:
        return None

def rate(before, now):
    if not before or not now or now[0] <= before[0]:
        return 'RX —    TX —'
    def speed(i):
        delta = now[i] - before[i]
        if delta < 0:
            return '—'
        value = delta / (now[0]-before[0]) / 1024
        return f'{value:.1f} KiB/s' if value < 1024 else f'{value/1024:.1f} MiB/s'
    return f'RX {speed(1)}    TX {speed(2)}'
