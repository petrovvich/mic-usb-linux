#!/usr/bin/env python3
"""Record N seconds from the PodMic USB (PulseAudio) and print level statistics of the quiet part.
usage: tools/measure.py SECONDS [label]
Uses the quietest 30 % of 100 ms blocks, so speech or clicks in the room do not skew the noise floor."""
import subprocess
import sys

import numpy as np



def find_source():
    out = subprocess.run(['pactl', 'list', 'sources', 'short'], capture_output=True, text=True).stdout
    for line in out.splitlines():
        name = line.split('\t')[1]
        if 'PodMic_USB' in name and not name.endswith('.monitor'):
            return name
    raise SystemExit('PodMic USB input not found in PulseAudio/PipeWire')
FS, BLK = 48000, 4800


def record(sec):
    raw = subprocess.run(['timeout', str(sec + 0.5), 'parecord', '-d', find_source(), '--raw', '--format=s16le',
                          f'--rate={FS}', '--channels=1'], capture_output=True).stdout
    x = np.frombuffer(raw, dtype='<i2').astype(np.float64) / 32768
    return x[int(0.3 * FS):]


def stats(x):
    blk = x[: len(x) // BLK * BLK].reshape(-1, BLK)
    rms = 20 * np.log10(np.sqrt((blk ** 2).mean(axis=1)) + 1e-12)
    quiet = blk[np.argsort(rms)[: max(1, len(rms) * 3 // 10)]]
    win = np.hanning(BLK)
    spec = (np.abs(np.fft.rfft(quiet * win, axis=1)) ** 2).mean(axis=0)
    f = np.fft.rfftfreq(BLK, 1 / FS)
    norm = (win ** 2).sum() * BLK / 2

    def band(a, b):
        return 10 * np.log10(spec[(f >= a) & (f < b)].sum() / norm + 1e-15)
    return dict(floor=np.percentile(rms, 15), median=np.median(rms), loud=np.percentile(rms, 95),
                b_low=band(20, 45), b_low2=band(45, 80), b_mid=band(300, 3000), b_high=band(3000, 12000))


if __name__ == '__main__':
    sec = float(sys.argv[1])
    label = sys.argv[2] if len(sys.argv) > 2 else ''
    s = stats(record(sec))
    print(f"{label:<12} noise floor {s['floor']:6.1f} dBFS | median {s['median']:6.1f} | loud(95%) {s['loud']:6.1f} "
          f"| quiet-part bands: 20-45Hz {s['b_low']:6.1f}  45-80 {s['b_low2']:6.1f}  300-3k {s['b_mid']:6.1f}  3k-12k {s['b_high']:6.1f} dB")
