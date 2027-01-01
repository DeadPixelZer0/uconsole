import numpy as np

from receiver import DSP, N

for mode in ["WFM", "NFM", "AM", "USB", "LSB"]:
    t = np.arange(N) / 2400000
    tone = np.sin(2 * np.pi * 1000 * t)
    phase = {"USB": 1, "LSB": -1}.get(mode, 0) * 2 * np.pi * 1000 * t
    if mode.endswith("FM"):
        phase += tone * 2
    x = (60 + (30 * tone if mode == "AM" else 0)) * np.exp(
        1j * (phase - 2 * np.pi * 300000 * t)
    )
    d = DSP(mode)
    for i in range(5):
        a, p = d.demod(x.view("d").astype("i1").tobytes())
    freq = np.argmax(abs(np.fft.rfft(a))) * 50
    print(mode, freq, p)
    assert freq == 1000
