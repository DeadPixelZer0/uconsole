"""Fetch verified upstream files and assemble a local Mayhem Mobile 0.9.113 build."""

import concurrent.futures
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

BASE = Path(__file__).resolve().parent
REV = "e0b88c870d8561d2e4c3dfd3bfa8cae08d5d587b"
URL = "https://raw.githubusercontent.com/RocketGod-git/mayhem-mobile/" + REV + "/"


def get(item):
    digest, name = item.split("  ./", 1)
    p = out / name
    p.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "curl",
            "-fsSL",
            "--retry",
            "3",
            "--max-time",
            "120",
            URL + name,
            "-o",
            str(p),
        ],
        check=True,
    )
    if sha256(p.read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected file contents: " + name)


def replace(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError("Unexpected upstream build at " + old)
    return text.replace(old, new)


def patch():
    path = out / "build/app.js"
    js = path.read_text().rstrip()
    js = replace(js, "ho[Math.min(Vx(),ho.length-1)]", "ho[0]", 3)
    js = replace(
        js, 'cushion",sec:document.hidden?.6:.2', 'cushion",sec:document.hidden?.65:.4'
    )
    js = replace(
        js, "async function yp(e){", "async function yp(e){if(cmActive||cmBoot)return;"
    )
    js = replace(
        js,
        "bc.connect(Je.destination)",
        """(()=>{
        const limiter=Je.createDynamicsCompressor();
        limiter.threshold.value=-5; limiter.knee.value=4; limiter.ratio.value=16;
        limiter.attack.value=.002; limiter.release.value=.14;
        bc.connect(limiter); limiter.connect(Je.destination);
    })()""",
    )
    if not js.endswith("fzt();"):
        raise ValueError("Missing entrypoint")
    js = replace(
        js,
        "function Nn(e=!1){",
        'function Nn(e=!1){if(e){T("cmWhere")?.click();return}if(localStorage.getItem("cmPosition"))return;',
    )
    js = replace(
        js,
        'case"spectrum":if(g.app==="audio")',
        'case"spectrum":if(g.app==="adsb")cmFrameTime=performance.now();if(g.app==="audio")',
    )
    js = replace(
        js,
        "function be(e){",
        'function be(e){if(e!=="audio")cmSeek=null;if(e==="adsb")cmFrameTime=-Infinity;',
    )
    js = replace(
        js,
        'case"adsb":jt("NONE",109e7,2e6,32,32,!0,"adsb"),Nn();',
        'case"adsb":jt("NONE",109e7,2e6,32,32,!1,"adsb"),Nn();',
    )
    js = replace(
        js,
        "await r.open(),Ax=n",
        'await r.open(),g.app==="adsb"&&ct?.postMessage({type:"app",app:"adsb"}),Ax=n',
    )
    js = replace(
        js,
        "function Es(e){let t=e??ss();",
        "function Es(e){if(!e&&cmApprox)return {...cmApprox,zoom:8,standIn:true};let t=e??ss();",
    )
    js = replace(
        js,
        'case"log":mt(t.line);break;case"packet":',
        'case"log":if(t.line?.startsWith("ADSB decode:"))cmDecodeTime=performance.now();mt(t.line);break;case"packet":',
    )
    js = replace(
        js,
        'if(e==="adsb")cmFrameTime=-Infinity;',
        'if(e==="adsb")cmFrameTime=cmDecodeTime=-Infinity;',
    )
    js = replace(
        js,
        'Y7("aircraft appear here once each one sends its position")',
        'g.frames?"Reports received. Waiting for a position.":cmApprox?"Approximate area. Waiting for local broadcasts.":"Waiting for 1090 MHz broadcasts. GPS is optional."',
    )
    js = js[:-6] + "\n" + (BASE / "controls.js").read_text() + "\nfzt();"
    path.write_text(js[:-6] + "\n" + (BASE / "integration.js").read_text())
    css = out / "styles.css"
    css.write_text(css.read_text() + "\n" + (BASE / "cm4.css").read_text())
    audio = out / "audio-worklet.js"
    audio.write_text(
        replace(
            audio.read_text(),
            "this.preroll = 48000 * 0.2;",
            "this.preroll = 48000 * 0.4;",
        )
    )
    sw = out / "sw.js"
    sw.write_text(replace(sw.read_text(), "mayhem-mobile-v3", "mayhem-mobile-cm4-v8"))
    for name in ["build/app.js", "audio-worklet.js", "styles.css", "sw.js"]:
        file = out / name
        file.write_text(
            "/* Modified 2027-01-01 for uConsole CM4. Mayhem Mobile by RocketGod, GPL-3.0. */\n"
            + file.read_text()
        )


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    out.mkdir(exist_ok=False)
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        list(pool.map(get, (BASE / "upstream.sha256").read_text().splitlines()))
    patch()
    print("Verified and patched Mayhem Mobile 0.9.113")
