// CM4 location sources. Let the user choose when to request a position.
function cmApplyPosition(lat, lon, source) {
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) throw Error('Use latitude −90 to 90 and longitude −180 to 180.');
    Flt = Date.now();
    g.home = {
        lat,
        lon
    };
    localStorage.setItem('cmPosition', JSON.stringify({
        lat,
        lon,
        source
    }));
    yt?.setHome(g.home);
    yt?.recenter(lat, lon);
    ct?.postMessage({
        type: 'geo',
        lat,
        lon
    });
    if (g.app === 'adsb') Fi();
    T('cmWhere').textContent = 'Location ✓';
}

function cmLocation() {
    const b = document.createElement('button');
    b.className = 'tnb';
    b.id = 'cmWhere';
    b.textContent = 'Location';
    T('topnav').appendChild(b);
    const dialog = document.createElement('dialog');
    dialog.id = 'cmLocation';
    dialog.innerHTML = '<form><h3>Receiver location</h3><p>Use a current fix or enter decimal degrees. Saved on this device for offline use. Online maps can request nearby tiles.</p><label>Latitude<input type="number" step="any" min="-90" max="90" required></label><label>Longitude<input type="number" step="any" min="-180" max="180" required></label><p role="status"></p><div><button type="button">GPS</button><button type="button">Browser</button><button type="button">Cancel</button><button>Save</button></div></form>';
    document.body.appendChild(dialog);
    const [lat, lon] = dialog.querySelectorAll('input'), [gps, web, cancel] = dialog.querySelectorAll('button'), status = dialog.querySelector('[role=status]');
    let source = 'Manual';

    function fill(p, label) {
        if (!dialog.open) return;
        if (p.error) {
            status.textContent = p.error;
            return
        }
        lat.value = p.lat;
        lon.value = p.lon;
        source = label;
        status.textContent = label + ' • Save to use this position.';
    }
    b.onclick = () => {
        dialog.showModal();
        status.textContent = '';
        if (g.home) fill(g.home, 'Saved position')
    };
    gps.onclick = async () => {
        status.textContent = 'Checking local gpsd…';
        try {
            fill(await cmPost({
                gps: true
            }), 'GPS')
        } catch {
            status.textContent = 'GPS service unavailable'
        }
    };
    web.onclick = () => {
        status.textContent = 'Waiting for location permission…';
        navigator.geolocation.getCurrentPosition(p => fill({
            lat: p.coords.latitude,
            lon: p.coords.longitude
        }, 'Browser ±' + Math.round(p.coords.accuracy) + ' m'), () => {
            status.textContent = 'No browser fix. Use GPS or enter coordinates.'
        }, {
            enableHighAccuracy: true,
            timeout: 12000
        })
    };
    cancel.onclick = () => dialog.close();
    dialog.oninput = () => {
        source = 'Manual';
        status.textContent = ''
    };
    dialog.querySelector('form').onsubmit = e => {
        e.preventDefault();
        try {
            cmApplyPosition(+lat.value, +lon.value, source);
            dialog.close()
        } catch (err) {
            status.textContent = err.message
        }
    };
    const saved = JSON.parse(localStorage.getItem('cmPosition') || 'null');
    if (saved) cmApplyPosition(saved.lat, saved.lon, saved.source);
}

function cmFlightStatus() {
    const row = F('#adsb-count')?.parentElement;
    if (!row) return;
    let btn = T('cmFlight');
    if (!btn) {
        btn = document.createElement('button');
        btn.id = 'cmFlight';
        btn.className = 'chip';
        row.appendChild(btn);
        btn.onclick = () => {
            if (!$?.running) yp();
            else T('cmWhere').click()
        };
    }
    const msg = !$?.running ? 'Connect USB' : performance.now() - cmFrameTime < 4000 ? '1090 MHz • RX live' : 'Waiting for samples';
    if (btn.textContent !== msg) btn.textContent = msg;
}
let cmFrameTime = -Infinity,
    cmSeek = null;

function cmEndSeek(msg) {
    cmSeek = null;
    if (T('scan')) {
        T('scan').textContent = 'SCAN';
        T('scan').classList.remove('on')
    }
    if (msg) cmStatus(msg);
}

function cmScan() {
    if (cmSeek) {
        cmEndSeek('Stopped');
        return
    }
    if (g.scanning) {
        Kx(false);
        return
    }
    if (cmPause || $?.kind === 'rtlsdr') {
        if (Vn.length > 1) Kx(true);
        else be('search');
        return
    }
    const dialog = document.createElement('dialog');
    dialog.className = 'cmScan';
    dialog.innerHTML = '<h3>Scan</h3><p>Seek the next signal, or cycle through saved frequencies.</p><label>Step (kHz)<input type="number" min="0.1" max="1000" step="any"></label><div><button>Seek up</button><button>Favorites</button><button>Range search</button><button>Cancel</button></div>';
    document.body.appendChild(dialog);
    let [seek, fav, range, cancel] = dialog.querySelectorAll('button'), step = dialog.querySelector('input');
    step.value = ({
        WFM: 100,
        NFM: 12.5,
        AM: 8.33333,
        USB: 1,
        LSB: 1
    })[g.mode] || 10;
    fav.disabled = Vn.length < 2;
    fav.textContent = 'Favorites (' + Vn.length + ')';
    if (fav.disabled) dialog.querySelector('p').textContent = 'Save two favorites with the star to enable Favorites. Seek and Range search work immediately.';
    const begin = favorites => {
        if (!favorites && (!step.checkValidity() || !step.value)) return step.reportValidity();
        cmSeek = {
            favorites,
            step: Math.round(+step.value * 1000),
            index: Math.max(0, Vn.findIndex(v => v.hz === g.freq)),
            next: 0,
            first: true,
            remaining: 200
        };
        dialog.close();
        T('scan').textContent = 'STOP';
        T('scan').classList.add('on');
    };
    seek.onclick = () => begin(false);
    fav.onclick = () => begin(true);
    range.onclick = () => {
        dialog.close();
        be('search')
    };
    cancel.onclick = () => dialog.close();
    dialog.onclose = () => dialog.remove();
    dialog.showModal();
}

function cmAdvance(sn, db) {
    const scan = cmSeek;
    if (!scan || performance.now() < scan.next) return;
    const signal = sn >= Math.max(12, g.squelch);
    if (!scan.first && !scan.favorites && (signal || scan.remaining <= 0)) {
        cmEndSeek(signal ? 'Signal found' : 'Scan complete');
        return
    }
    scan.first = false;
    if (scan.favorites) {
        if (Vn.length < 2) {
            cmEndSeek('Save two favorites');
            return
        }
        scan.index = (scan.index + 1) % Vn.length;
        ULt(Vn[scan.index]);
        scan.next = performance.now() + 2500;
    } else {
        // Check the current FFT before reopening USB for each step.
        const noise = [...db].sort((a, b) => a - b)[384];
        let count = 1,
            limit = Math.min(scan.remaining, Math.floor(800000 / scan.step));
        for (; count < limit; count++) {
            const offset = count * scan.step;
            if (Math.abs(offset - 300000) < 7000) break;
            const center = 384 + Math.round(offset * 768 / 1800000);
            const width = g.mode === 'WFM' ? 19 : 3;
            if (Math.max(...db.slice(center - width, center + width + 1)) >= noise + Math.max(10, g.squelch - 2)) break;
        }
        const f = g.freq + count * scan.step;
        if (f > 5999700000) {
            cmEndSeek('Band limit');
            return
        }
        Ot(f);
        scan.remaining -= count;
        scan.next = performance.now() + 600;
    }
}