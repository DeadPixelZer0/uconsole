"""In-memory decoder regression. No USB access, RF output or external data."""

from selenium import webdriver
from selenium.webdriver.chrome.service import Service

opts = webdriver.ChromeOptions()
opts.binary_location = "/usr/bin/chromium"
for flag in [
    "--headless",
    "--disable-gpu",
    "--disable-dev-shm-usage",
    "--window-size=1230,710",
    "--disable-background-networking",
    "--proxy-server=http://127.0.0.1:9",
]:
    opts.add_argument(flag)
with webdriver.Chrome(options=opts, service=Service("/usr/bin/chromedriver")) as d:
    d.get("http://127.0.0.1:18764/version.json")
    results = d.execute_async_script("""
 let done=arguments[0],worker=new Worker('/build/dsp-worker.js',{type:'module'}),out=[];
 worker.onmessage=({data})=>{if(data.type==='aircraft'||data.type==='log')out.push(data);else if(out.length<2)out.push(data.type)};
 worker.onerror=e=>out.push(e.message);
 worker.postMessage({type:'config',mode:'NONE',rate:2000000,offsetHz:0});
 worker.postMessage({type:'app',app:'adsb'});
 let send=()=>{let x=new Int8Array(65536),b=512;
 for(let msg of ['8D40621D58C382D690C8AC2863A7','8D40621D58C386435CC412692AD6']){
 for(let i of [0,2,7,9])x[b+2*i]=100;b+=32;
 for(let c of msg)for(let bit=3;bit>=0;bit--){x[b+((parseInt(c,16)>>bit&1)?0:2)]=90;b+=4}b+=2048;}
 worker.postMessage({type:'iq',buf:x.buffer})};
 let id=setInterval(send,100);setTimeout(()=>{clearInterval(id);worker.terminate();done(out.slice(-5))},15000);
 """)
    frames = [
        p
        for p in results
        if isinstance(p, dict) and p.get("type") == "aircraft" and p.get("frames")
    ]
    assert frames and any(
        a.get("icao") == "40621d"
        and a.get("alt") == 38000
        and 52 < a.get("lat", 0) < 53
        for a in frames[-1]["list"]
    ), results
    print("Local ADS-B decoder accepted the reference frame pair.")
