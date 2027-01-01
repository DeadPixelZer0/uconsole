"""Disposable offline browser profile with a simulated receiver and sample position."""

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait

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
    d.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {
            "source": """const old=window.fetch;window.fetch=(url,args)=>url==='/native'?Promise.resolve(new Response(JSON.stringify({blocks:30,db:Array(768).fill(-78),dry:0,sn:9}))):old(url,args)"""
        },
    )
    d.get("http://127.0.0.1:18764/")
    wait = WebDriverWait(d, 45)

    def js(s):
        return d.execute_script(s)

    wait.until(lambda d: js("return !!document.querySelector('#cmWhere')"))
    js(
        "document.querySelector('#cmWhere').click();let [a,b]=document.querySelectorAll('#cmLocation input');a.value=42;b.value=-5;document.querySelector('#cmLocation form').requestSubmit()"
    )
    print(js("return localStorage.cmPosition"))
    d.refresh()
    wait.until(
        lambda d: js(
            "return document.querySelector('#cmWhere')?.textContent.includes('✓')"
        )
    )
    print("Location persisted")
    js(
        "document.querySelector('#scan').click();document.querySelector('.cmScan button').click()"
    )
    wait.until(
        lambda d: js("return document.getElementById('scan').textContent==='STOP'")
    )
    js("document.querySelector('#scan').click()")
    print("Scan toggled", js("return document.querySelector('#scan').textContent"))
    print(d.get_log("browser")[-2:])
