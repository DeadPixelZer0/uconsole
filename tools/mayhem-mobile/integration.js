let cmBoot = true,
    cmActive = false,
    cmJob = false,
    cmLast = '',
    cmSince = 0,
    cmDevice = null,
    cmPause = false;
const cmPost = async data => (await fetch('/native', {
    method: 'POST',
    body: JSON.stringify(data)
})).json();

function cmStatus(text) {
    const node = document.getElementById('cmStatus');
    if (node && node.textContent !== text) node.textContent = text;
}

function cmControls() {
    const area = document.querySelector('#view.audio .controls');
    if (!area || document.getElementById('cmStatus')) return;
    const row = document.createElement('div');
    row.className = 'ctlrow';
    row.innerHTML = '<button id="cmRoute" class="chip"></button><span id="cmStatus" style="font:11px monospace;color:#8bdecd"></span>';
    area.appendChild(row);
    T("scan").onclick = cmScan;
    const btn = document.getElementById('cmRoute');
    btn.textContent = cmPause ? 'Use native audio' : 'Use WebUSB';
    btn.onclick = () => {
        cmPause = !cmPause;
        row.remove();
        cmControls()
    };
}
async function cmTick() {
    if (cmJob) return;
    cmJob = true;
    try {
        if (g.app === 'audio') cmControls();
        if (g.app === 'adsb') cmFlightStatus();
        const want = g.app === 'audio' && !cmPause && (!$ || $.kind === 'hackrf') && !g.scanning;
        if (!want) {
            if (cmActive) {
                await cmPost({
                    stop: true
                });
                cmActive = false;
                cmLast = '';
                Tn('Switching receiver', false);
                let dev = cmDevice || await Jft();
                if (dev && !$ && !FC) yp(dev).catch(() => {});
            }
            return;
        }
        if (!cmActive) {
            cmActive = true;
            cmDevice = Hr || await Jft();
            if (cmDevice && !cu(cmDevice)) {
                cmActive = false;
                cmPause = true;
                return
            }
            if ($ || FC) await r$();
            if (g.app !== 'audio') return;
            Tt.armedAt = 0;
            Ac = false;
            Up = true;
            Vd(false);
            ps(16, 24, false);
            g.rate = 1800000;
            g.viewLo = g.freq;
            bi();
            gi();
        }
        if ($ || FC || !Rt) {
            cmStatus("Waiting for USB");
            if ($) await r$();
            return;
        }
        const f = Math.round(g.freq),
            vol = Pd.audio;
        const config = [f, g.mode, g.lna, g.vga, g.muted || vol.muted ? 0 : Math.min(100, Math.round(vol.vol * 100))];
        const key = config.slice(0, 4).join();
        if (cmLast !== key) {
            cmLast = key;
            cmSince = performance.now();
            cmStatus('Tuning…');
            return
        }
        if (performance.now() - cmSince < 135) return;
        if (f < 1e6 || f > 5999700000) {
            await cmPost({
                stop: true
            });
            cmStatus('Outside HackRF range');
            return
        }
        let a = await cmPost({
            config,
            sql: g.squelch
        });
        if (g.app !== 'audio' || !Rt || f !== Math.round(g.freq)) return;
        if (a.error) {
            cmStatus(a.error);
            return
        }
        if (!a.db) {
            if (!a.blocks) cmStatus("Connecting…");
            return;
        }
        if (!g.connected) Tn('HackRF • native audio', true);
        if (g.viewLo !== f || g.rate !== 1800000) {
            g.viewLo = f;
            g.rate = 1800000;
            gi();
            bi()
        }
        if (Rt.cmFreq !== f) {
            Rt.cmFreq = f;
            CH();
            Rt.setLabels(kw(f, g.rate));
            Rt.clear()
        }
        const bins = Float32Array.from(a.db, d => Math.max(0, Math.min(1, (d + 78) / 48)));
        Rt.setScale(-78, 48);
        Rt.push(bins);
        let sn = a.sn;
        g.sqOpen = !g.squelch || sn >= g.squelch;
        R5();
        cmAdvance(sn, a.db);
        po(Math.min(1, sn / 40), '+' + sn + ' dB over noise', g.squelch ? g.squelch / 40 : null);
        cmStatus('48 kHz  •  ' + (a.dry ? a.dry + (a.dry===1?' buffer gap':' buffer gaps') : 'Live'));
    } catch (err) {
        cmStatus('Receiver: ' + err.message)
    } finally {
        cmJob = false
    }
}
window.addEventListener('pagehide', () => {
    if (cmActive) navigator.sendBeacon('/native', '{"stop":true}')
});
fzt();
setTimeout(() => {
    const saved = Number(localStorage.getItem('cmDial')) || 98100000;
    cmLocation();
    cmBoot = false;
    be('audio');
    const savedMode = localStorage.getItem('cmMode');
    if (['AM', 'WFM', 'NFM', 'USB', 'LSB'].includes(savedMode)) ka(savedMode);
    else if (saved >= 118000000 && saved <= 137000000) ka('AM');
    Ot(saved);
    cmTick();
    setInterval(() => {
        if (cmActive && g.app === 'audio' && g.freq > 0 && !cmSeek && (localStorage.cmDial !== String(g.freq) || localStorage.cmMode !== g.mode)) {
            localStorage.setItem('cmDial', String(g.freq));
            localStorage.setItem('cmMode', g.mode);
        }
        cmTick()
    }, 185);
}, 200);