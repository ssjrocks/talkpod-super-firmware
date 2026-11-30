#!/usr/bin/env python3
"""What the tone generator played in an emulator run, as a WAV, and checked against a tune's data.

  .venv/bin/python tools/emu.py build/a36se-fw.elf --bk --ms 9000 --keys 1500:7:900,3000:MENU:40 > run.bk
  tools/bk2wav.py run.bk out.wav [--check "Boing"]

Reads the BK4819 writes of an emulator --bk log: REG_70 (tones 1 and 2 on, gains), REG_71 and REG_72 (their
pitch, Hz x 10.3244). Only REG_70 writes with both gains equal at a tune's level (40 for two voices, 66 for
one) count, so key beeps and the modem are left out. --check NAME compares every note of that tune in
src/tune.c with what was played: start, pitch, length, and the pitch along each glide.
"""

import argparse
import math
import re
import struct
import wave

CYCLES_PER_MS = 48000
WORD_PER_HZ = 10.3244
GAP_MS = 20
TOP4 = [16744, 17740, 18795, 19912, 21096, 22351, 23680, 25088, 26580, 28160, 29834, 31609]


def note_hz(n):
    sh = 11 - n // 12
    return (TOP4[n % 12] + (1 << (sh - 1))) >> sh


def word(hz):
    return (hz * 103244 + 5000) // 10000


def read_log(path):
    """[(ms, reg, value)] of the BK4819 writes to REG_70-72, timed from the cycle count."""
    out = []
    for line in open(path, errors="replace"):
        m = re.match(r"\s*(\d+) ms\s+BK W 0x(70|71|72) = 0x([0-9A-F]{4})(?:\s+@(\d+))?", line)
        if m:
            ms = int(m.group(4)) / CYCLES_PER_MS if m.group(4) else float(m.group(1))
            out.append((ms, int(m.group(2), 16), int(m.group(3), 16)))
    return out


def tune_segments(writes):
    """Per voice: [(on ms, off ms, [(ms, word)...])] while the tune's keying had it on."""
    regs = {0x71: 0, 0x72: 0}
    cur, segs = [None, None], [[], []]
    for ms, r, v in writes:
        if r in regs:
            regs[r] = v
            k = 0 if r == 0x71 else 1
            if cur[k] is not None:
                cur[k][2].append((ms, v))
            continue
        g1, g2 = v >> 8 & 0x7F, v & 0x7F
        if g1 != g2 or g1 not in (40, 66):
            continue
        for k, bit in ((0, 0x8000), (1, 0x0080)):
            reg = regs[0x71 if k == 0 else 0x72]
            if v & bit and cur[k] is None:
                cur[k] = [ms, None, [(ms, reg)]]
            elif not v & bit and cur[k] is not None:
                cur[k][1] = ms
                if ms - cur[k][0] >= 5:             # the beep set-up's moment of tone 1 isn't a note
                    segs[k].append(tuple(cur[k]))
                cur[k] = None
    return segs


def render(segs, path, rate=22050):
    end = max((s[1] for v in segs for s in v), default=0)
    t0 = min((s[0] for v in segs for s in v), default=0)
    total = int((end - t0 + 100) * rate / 1000)
    mix = [0.0] * total
    nvoices = sum(1 for v in segs if v)
    for v in segs:
        phase = 0.0
        for on, off, words in v:
            a, b = int((on - t0) * rate / 1000), int((off - t0) * rate / 1000)
            j = 0
            for i in range(a, min(b, total)):
                ms = t0 + i * 1000 / rate
                while j + 1 < len(words) and words[j + 1][0] <= ms:
                    j += 1
                phase += 2 * math.pi * words[j][1] / WORD_PER_HZ / rate
                mix[i] += math.sin(phase)
    scale = 12000 / max(nvoices, 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{total}h", *(int(x * scale) for x in mix)))
    return (end - t0) / 1000


def read_tunes(src="src/tune.c"):
    text = open(src).read()
    arrays = {}
    for name, body in re.findall(r"static const uint8_t (t_\w+)\[\] = \{(.*?)\};", text, re.S):
        body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
        arrays[name] = [eval(x, {"G": 0x80}) for x in body.replace("\n", " ").split(",") if x.strip()]
    tunes = {}
    for name, a, b in re.findall(r'T2?\("([^"]+)", (t_\w+)(?:, (t_\w+))?\)', text):
        tunes[name] = (arrays[a], arrays[b] if b else None)
    return tunes


def expected(notes):
    """What the player sounds: [(start ms, length ms, [(from hz, to hz, ms)...])], a glide chain as one."""
    out, t, chain = [], 0, None
    pairs = list(zip(notes[0::2], notes[1::2]))
    for i, (p, c) in enumerate(pairs):
        n, ms = p & 0x7F, c * 10
        if not n:
            t += ms
            continue
        nxt = pairs[i + 1][0] & 0x7F if i + 1 < len(pairs) else 0
        if chain is None:
            chain = [t, 0, []]
        if p & 0x80 and nxt:
            chain[2].append((note_hz(n), note_hz(nxt), ms))
            chain[1] += ms
            t += ms
            continue
        gap = GAP_MS if ms > 2 * GAP_MS else ms // 2
        chain[2].append((note_hz(n), note_hz(n), ms - gap))
        chain[1] += ms - gap
        out.append(tuple(chain))
        chain = None
        t += ms
    return out


def check(segs, tune):
    base = min(s[0] for v in segs for s in v)
    ok = True
    for k, (label, notes) in enumerate((("melody (tone 1)", tune[0]), ("bass (tone 2)", tune[1]))):
        if not notes:
            continue
        exp, got = expected(notes), segs[k]
        dt = dd = dp = 0
        for (es, el, parts), (on, off, words) in zip(exp, got):
            dt = max(dt, abs(on - base - es))
            dd = max(dd, abs(off - on - el))
            t = on
            for f0, f1, ms in parts:                # the pitch along the note: each write against the line
                for wt, wv in words:
                    if t <= wt < t + ms:
                        want = word(int(f0 + (f1 - f0) * (wt - t) / ms)) if f0 != f1 else word(f0)
                        dp = max(dp, abs(wv - want) / WORD_PER_HZ)
                t += ms
        n_ok = len(exp) == len(got)
        ok &= n_ok and dt < 2 and dd < 2 and dp < 30
        print(f"{label}: expected {len(exp)} sounds, played {len(got)}; start {dt:.1f} ms, length {dd:.1f} ms, "
              f"pitch {dp:.0f} Hz off at most")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log")
    ap.add_argument("wav")
    ap.add_argument("--check", metavar="NAME", help="a tune's name in src/tune.c")
    a = ap.parse_args()
    segs = tune_segments(read_log(a.log))
    if not any(segs):
        raise SystemExit("no tune in this log")
    print(f"{a.wav}: {render(segs, a.wav):.2f} s, {len(segs[0])} + {len(segs[1])} sounds")
    if a.check:
        raise SystemExit(0 if check(segs, read_tunes()[a.check]) else 1)


if __name__ == "__main__":
    main()
