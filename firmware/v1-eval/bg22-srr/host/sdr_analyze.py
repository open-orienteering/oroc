#!/usr/bin/env python3
"""Analyse an SDR capture (HackRF cs8) of SPORTident SRR frames.

Goal: find out what the CC2500 "250 kBaud MSK, DEVIATN=0x01" signal actually
looks like on air, so an EFR32/CC2340-class radio can be configured to match.

For every RF burst found it reports
  * duration, level, carrier offset,
  * the shape of the modulation: instantaneous-frequency histogram (textbook
    MSK = levels at +-62.5 kHz; CC2500 stepped phase = short pulses at ~+-250 kHz),
    and the per-symbol phase-step histogram (+-90 deg = MSK-like,
    0/+-90/180 = QPSK-like direct I/Q mapping),
  * whether the preamble is a 1010 pattern or an unmodulated carrier,
  * the MSK-domain bit stream and which sync-word hypothesis it contains
    (plain, inverted, differentially coded ...), then the decoded payload and
    CRC-16/CMS check.

    sdr_analyze.py capture.cs8 --fs 8e6 --offset 1e6 [--plot out.png]
    sdr_analyze.py capture.cs8 --fs 16e6 --dual        # red+blue capture (sdr_capture.sh both):
                                                       # one timeline of all frames on both colours
    sdr_analyze.py --selftest          # synthetic textbook / stepped / OQPSK signals
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy import signal

BITRATE = 249_940.0
SYNC = 0xD391D391
PRE = 0xAAAAAAAA


# --------------------------------------------------------------------- helpers
def crc16_cms(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x8005) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def bits_to_str(bits: np.ndarray) -> str:
    return "".join("1" if b else "0" for b in bits)


def int_to_bits(v: int, n: int) -> str:
    return format(v, f"0{n}b")


def diff_decode(bits: str, init: str = "0") -> str:
    """d_k = b_k xor b_{k-1}  (inverse of differential encoding)."""
    prev = init
    out = []
    for b in bits:
        out.append("1" if b != prev else "0")
        prev = b
    return "".join(out)


def diff_encode(bits: str, init: str = "0") -> str:
    prev = init
    out = []
    for b in bits:
        prev = "1" if b != prev else "0"
        out.append(prev)
    return "".join(out)


def invert(bits: str) -> str:
    return bits.translate(str.maketrans("01", "10"))


def alt_xor(bits: str, phase: int) -> str:
    """xor with 0101.. (phase 0) or 1010.. (phase 1) — the (-1)^k term of the OQPSK<->MSK map."""
    return "".join(b if (i + phase) % 2 == 0 else ("1" if b == "0" else "0") for i, b in enumerate(bits))


# Hypotheses: how the CC2500's data bits appear in the MSK domain (1 = +90 deg step).
HYPOTHESES = {
    "plain":            lambda data: data,
    "inverted":         lambda data: invert(data),
    "diff(RR0)":        lambda data: diff_encode(data, "0"),
    "diff(RR1)":        lambda data: diff_encode(data, "1"),
    "inv+diff":         lambda data: invert(diff_encode(data, "0")),
    "diff+alt0":        lambda data: alt_xor(diff_encode(data, "0"), 0),
    "diff+alt1":        lambda data: alt_xor(diff_encode(data, "0"), 1),
    "inv+diff+alt0":    lambda data: invert(alt_xor(diff_encode(data, "0"), 0)),
    "inv+diff+alt1":    lambda data: invert(alt_xor(diff_encode(data, "0"), 1)),
}
INVERSE = {   # MSK-domain bits -> data bits
    "plain":            lambda m: m,
    "inverted":         lambda m: invert(m),
    "diff(RR0)":        lambda m: diff_decode(m, "0"),
    "diff(RR1)":        lambda m: diff_decode(m, "1"),
    "inv+diff":         lambda m: diff_decode(invert(m), "0"),
    "diff+alt0":        lambda m: diff_decode(alt_xor(m, 0), "0"),
    "diff+alt1":        lambda m: diff_decode(alt_xor(m, 1), "0"),
    "inv+diff+alt0":    lambda m: diff_decode(alt_xor(invert(m), 0), "0"),
    "inv+diff+alt1":    lambda m: diff_decode(alt_xor(invert(m), 1), "0"),
}


# ------------------------------------------------------------------ processing
def load_cs8(path: str) -> np.ndarray:
    raw = np.fromfile(path, dtype=np.int8)
    return (raw[0::2].astype(np.float32) + 1j * raw[1::2].astype(np.float32)) / 128.0


def channelize(x: np.ndarray, fs: float, offset: float, bw: float = 1.4e6, out_fs: float = 4e6,
               chunk: int = 1 << 22):
    """Mix the channel at `offset` to DC, low-pass, decimate to out_fs.

    Streams through the input in chunks (a 16 MS/s dual capture is 1.3 GB as
    complex64) with phase-continuous mixing and filter state carried over."""
    dec = int(round(fs / out_fs))
    taps = signal.firwin(129, bw / 2, fs=fs).astype(np.float32)
    zi = np.zeros(len(taps) - 1, dtype=np.complex64)
    out = []
    phase_step = -2j * np.pi * offset / fs
    keep = 0                                    # decimation phase carried between chunks
    for start in range(0, len(x), chunk):
        seg = x[start:start + chunk]
        if offset:
            n = np.arange(start, start + len(seg), dtype=np.float64)
            seg = (seg * np.exp(phase_step * n)).astype(np.complex64)
        y, zi = signal.lfilter(taps, 1.0, seg, zi=zi)
        out.append(y[keep::dec].astype(np.complex64))
        keep = (keep - len(seg)) % dec
    return np.concatenate(out), fs / dec


def find_bursts(y: np.ndarray, fs: float, min_us: float = 150, max_us: float = 4000):
    p = np.abs(y) ** 2
    win = max(1, int(fs * 20e-6))
    env = np.convolve(p, np.ones(win) / win, mode="same")
    floor = np.percentile(env, 10)                     # robust even if bursts dominate the file
    thr = floor * 10 ** (12 / 10)                      # 12 dB over noise floor
    on = env > thr
    edges = np.diff(on.astype(np.int8))
    starts = np.where(edges == 1)[0]
    ends = np.where(edges == -1)[0]
    if on[0]:
        starts = np.r_[0, starts]
    if on[-1]:
        ends = np.r_[ends, len(on) - 1]
    bursts = []
    for s, e in zip(starts, ends):
        dur = (e - s) / fs * 1e6
        if min_us <= dur <= max_us:
            pad = int(fs * 20e-6)
            bursts.append((max(0, s - pad), min(len(y), e + pad)))
    return bursts, 10 * np.log10(floor + 1e-12)


def analyse_burst(z: np.ndarray, fs: float, label: str, plot_path: str | None = None) -> dict:
    sps = fs / BITRATE
    res = {"label": label, "dur_us": len(z) / fs * 1e6, "level_db": 10 * np.log10(np.mean(np.abs(z) ** 2) + 1e-12)}

    # carrier offset from the preamble (1010 -> truly balanced). Using the whole
    # burst biases the estimate by the data (long runs of 0x00 pull it towards
    # -deviation; seen as a bogus -20 kHz / low-h result on the BG22 TX test).
    ph = np.unwrap(np.angle(z))
    inst_f = np.diff(ph) * fs / (2 * np.pi)
    core = inst_f[np.abs(inst_f) < 400e3]          # drop noise at the burst edges
    pre_a = int(fs * 100e-6)                       # skip PA ramp
    pre_b = pre_a + int(sps * 24)                  # ~24 preamble symbols
    pre = inst_f[pre_a:pre_b]
    pre = pre[np.abs(pre) < 400e3]
    if len(pre) > sps * 8:
        cfo = float(np.mean(pre))
    else:
        cfo = float(np.mean(core)) if len(core) else 0.0
    res["cfo_hz"] = cfo
    z = z * np.exp(-2j * np.pi * cfo / fs * np.arange(len(z)))
    ph = np.unwrap(np.angle(z))
    inst_f = np.diff(ph) * fs / (2 * np.pi)
    inst_f_s = np.convolve(inst_f, np.ones(3) / 3, mode="same")

    # modulation shape: where does |f| spend its time?
    af = np.abs(inst_f_s[int(fs * 30e-6):-int(fs * 30e-6)])   # skip the padded edges
    res["f_p50_khz"] = np.percentile(af, 50) / 1e3
    res["f_p90_khz"] = np.percentile(af, 90) / 1e3
    res["f_p99_khz"] = np.percentile(af, 99) / 1e3

    # symbol timing: maximise consistency of per-symbol phase steps
    best = None
    for off in np.linspace(0, sps, 16, endpoint=False):
        idx = np.arange(off, len(ph) - 1, sps)
        idx_i = idx.astype(int)
        steps = np.diff(ph[idx_i])
        score = np.mean(np.abs(np.abs(np.rad2deg(steps)) - 90))   # MSK: every step +-90
        if best is None or score < best[0]:
            best = (score, off, steps, idx_i)
    score, off, steps, idx_i = best
    deg = np.rad2deg(steps)
    res["timing_score"] = score
    hist, _ = np.histogram(((deg + 180) % 360) - 180, bins=[-180, -135, -45, 45, 135, 180])
    res["step_hist"] = {"-180": int(hist[0] + hist[4]), "-90": int(hist[1]), "0": int(hist[2]), "+90": int(hist[3])}

    # MSK-domain bits (1 = positive phase step)
    msk_bits = bits_to_str(steps > 0)
    res["msk_bits"] = msk_bits
    # preamble check in the first 40 symbols: alternating vs constant phase
    head = steps[:40]
    alt = np.mean(np.sign(head[1:]) != np.sign(head[:-1])) if len(head) > 2 else 0
    flat = np.mean(np.abs(np.rad2deg(head)) < 30) if len(head) else 0
    res["preamble"] = "1010 (alternating steps)" if alt > 0.8 else ("carrier (no phase steps)" if flat > 0.7 else "unclear")

    # sync-word hypotheses
    res["sync_hits"] = []
    sync_bits = int_to_bits(SYNC, 32)
    pre_bits = int_to_bits(PRE, 32)
    for name, fwd in HYPOTHESES.items():
        pattern = fwd(pre_bits[-8:] + sync_bits)[8:]    # encode with some preamble context, keep sync part
        for stream_name, stream in (("msk", msk_bits), ("msk-inv", invert(msk_bits))):
            pos = stream.find(pattern)
            if pos >= 0:
                tail = stream[pos + 32:]
                data = INVERSE[name](tail) if name != "plain" else tail
                if stream_name == "msk-inv" and name == "plain":
                    name_eff = "inverted"
                else:
                    name_eff = name + ("" if stream_name == "msk" else " (+inv)")
                nbytes = len(data) // 8
                payload = bytes(int(data[i * 8:(i + 1) * 8], 2) for i in range(nbytes))
                hit = {"hypothesis": name_eff, "pos": pos, "bytes": payload.hex(" ").upper()}
                if nbytes >= 3:
                    ln = payload[0]
                    if 1 + ln + 2 <= nbytes:
                        frame = payload[:1 + ln]
                        crc_rx = (payload[1 + ln] << 8) | payload[2 + ln]
                        hit["len"] = ln
                        hit["crc_ok"] = crc16_cms(frame) == crc_rx
                        hit["siok"] = payload[1:5] == b"siok"
                if not any(h["pos"] == hit["pos"] and h["bytes"] == hit["bytes"] for h in res["sync_hits"]):
                    res["sync_hits"].append(hit)

    if plot_path:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            t = np.arange(len(inst_f)) / fs * 1e6
            fig, ax = plt.subplots(2, 1, figsize=(14, 7), sharex=True)
            ax[0].plot(t, inst_f / 1e3, lw=0.6)
            ax[0].set_ylabel("inst. freq [kHz]"); ax[0].set_ylim(-400, 400); ax[0].grid(True)
            ax[0].axhline(62.5, color="r", ls="--", lw=0.5); ax[0].axhline(-62.5, color="r", ls="--", lw=0.5)
            ax[1].plot(t, np.rad2deg(ph[:-1]), lw=0.6)
            ax[1].plot(t[idx_i[:-1]], np.rad2deg(ph[idx_i[:-1]]), ".", ms=3)
            ax[1].set_ylabel("phase [deg]"); ax[1].set_xlabel("us"); ax[1].grid(True)
            fig.suptitle(f"{label}: {res['dur_us']:.0f} us, cfo {cfo/1e3:.1f} kHz, preamble {res['preamble']}")
            fig.tight_layout(); fig.savefig(plot_path, dpi=110); plt.close(fig)
            res["plot"] = plot_path
        except Exception as e:  # pragma: no cover
            res["plot_error"] = str(e)
    return res


def report(res: dict) -> None:
    print(f"\n=== {res['label']}: {res['dur_us']:.0f} us, {res['level_db']:.1f} dBFS, CFO {res['cfo_hz']/1e3:+.1f} kHz")
    print(f"  |inst freq| p50/p90/p99 = {res['f_p50_khz']:.0f}/{res['f_p90_khz']:.0f}/{res['f_p99_khz']:.0f} kHz "
          f"(textbook MSK ~62/62/70; CC2500 2/8 step: p50 small, p99 ~250)")
    h = res["step_hist"]
    print(f"  per-symbol phase steps: -180:{h['-180']} -90:{h['-90']} 0:{h['0']} +90:{h['+90']}  "
          f"(MSK: only +-90; QPSK-like: also 0/180)   timing score {res['timing_score']:.1f}")
    print(f"  preamble: {res['preamble']}")
    print(f"  msk bits: {res['msk_bits'][:96]}{'...' if len(res['msk_bits']) > 96 else ''}")
    if not res["sync_hits"]:
        print("  sync: no hypothesis matched D391D391")
    for hit in res["sync_hits"]:
        extra = ""
        if "len" in hit:
            extra = f" len={hit['len']} siok={hit['siok']} crc={'OK' if hit['crc_ok'] else 'BAD'}"
        print(f"  SYNC HIT [{hit['hypothesis']}] @bit {hit['pos']}{extra}\n    {hit['bytes']}")
    if "plot" in res:
        print(f"  plot: {res['plot']}")


# --------------------------------------------------------------------- synth
def synth(kind: str, fs: float, data: bytes, cfo: float = 15e3, snr_db: float = 25) -> np.ndarray:
    """Generate preamble+sync+data at BITRATE. kind: msk | stepped | oqpsk."""
    bits = int_to_bits(PRE, 32) + int_to_bits(SYNC, 32) + "".join(int_to_bits(b, 8) for b in data)
    sps = fs / BITRATE
    n = int(len(bits) * sps)
    t = np.arange(n) / fs
    ph = np.zeros(n)
    if kind in ("msk", "stepped"):
        frac = 1.0 if kind == "msk" else 2 / 8        # DEVIATN.DEVIATION_M=1 -> 2/8 of the symbol
        acc = 0.0
        for k, b in enumerate(bits):
            s = int(k * sps); e = int((k + 1) * sps)
            step = np.pi / 2 if b == "0" else -np.pi / 2    # CC2500: "inverts data vs signal generators"
            seg = np.arange(e - s) / max(1, (e - s))
            ramp = np.clip(seg / frac, 0, 1)
            ph[s:e] = acc + step * ramp
            acc += step
    elif kind == "oqpsk":
        # direct I/Q mapping, constant-time transitions over 2/8 symbol
        I, Q = 1.0, 1.0
        acc = np.arctan2(Q, I)
        for k, b in enumerate(bits):
            s = int(k * sps); e = int((k + 1) * sps)
            v = 1.0 if b == "1" else -1.0
            if k % 2 == 0:
                I = v
            else:
                Q = v
            target = np.arctan2(Q, I)
            d = (target - acc + np.pi) % (2 * np.pi) - np.pi
            seg = np.arange(e - s) / max(1, (e - s))
            ph[s:e] = acc + d * np.clip(seg / 0.25, 0, 1)
            acc = target
    x = np.exp(1j * (ph + 2 * np.pi * cfo * t))
    x = np.r_[np.zeros(int(fs * 200e-6)), x, np.zeros(int(fs * 200e-6))]
    noise = (np.random.randn(len(x)) + 1j * np.random.randn(len(x))) / np.sqrt(2) * 10 ** (-snr_db / 20)
    return (x + noise).astype(np.complex64)


def selftest() -> int:
    np.random.seed(1)                       # deterministic noise (occasional bit flip at 25 dB otherwise)
    fs = 4e6
    payload = bytes.fromhex("73696F6B0081CE53000000000000B7") + bytes.fromhex("0081CE53B2000012340A")
    frame = bytes([len(payload)]) + payload
    frame += crc16_cms(frame).to_bytes(2, "big")
    ok = True
    for kind in ("msk", "stepped", "oqpsk"):
        x = synth(kind, fs, frame)
        bursts, _ = find_bursts(x, fs)
        if not bursts:
            print(f"{kind}: no burst found"); ok = False; continue
        s, e = bursts[0]
        res = analyse_burst(x[s:e], fs, f"synthetic {kind}")
        report(res)
        good = [h for h in res["sync_hits"] if h.get("crc_ok")]
        if kind in ("msk", "stepped") and not good:
            ok = False
    print("\nselftest", "OK" if ok else "FAILED")
    return 0 if ok else 1


def summarize(res: dict) -> str:
    """One-line decode summary for the timeline: frame type, counters, card."""
    good = [h for h in res["sync_hits"] if h.get("crc_ok")] or res["sync_hits"]
    if not good:
        return "no sync"
    h = good[0]
    b = bytes.fromhex(h["bytes"].replace(" ", ""))
    s = f"len={h.get('len', '?')} crc={'OK' if h.get('crc_ok') else 'BAD'}"
    if len(b) >= 16 and b[1:5] == b"siok":
        p = b[1:]                                   # payload (after the length byte)
        s += f" type={p[14]:02X} link={int.from_bytes(p[4:8], 'big')} txcnt={p[10]:02X} rec={p[11]:02X}"
        if p[14] == 0xB6 and len(p) >= 27:
            s += f" cn={p[19]} card={int.from_bytes(p[20:23], 'big')}"
        elif p[14] == 0xB7 and len(p) >= 25:
            s += f" card={int.from_bytes(p[15:19], 'big')} mode={p[19]:02X}"
    elif len(b) >= 14 and h.get("len") == 13:
        s += f" ACK link={int.from_bytes(b[1:5], 'big')} seq={b[11]:02X}"
    return s


def dual_timeline(x: np.ndarray, fs_in: float, offsets: dict[str, float], max_bursts: int,
                  verbose: bool, show_all: bool) -> None:
    """Channelize every colour, find bursts, print one chronological timeline.

    Only bursts that decode as SRR frames (sync word found) are listed unless
    show_all is set: both SRR channels sit on Wi-Fi channel centres, and a
    Wi-Fi beacon (2.7 ms every 102.4 ms) or BLE packets would otherwise
    swamp the table."""
    events = []
    for colour, off in offsets.items():
        y, fs = channelize(x, fs_in, off)
        bursts, floor = find_bursts(y, fs)
        other = []
        for s, e in bursts[:max_bursts]:
            res = analyse_burst(y[s:e], fs, f"{colour} @ {s/fs:.3f} s")
            if res["sync_hits"] or show_all:
                events.append((s / fs, e / fs, colour, res))
            if not res["sync_hits"]:
                other.append((s / fs, res["dur_us"]))
        hint = ""
        if len(other) >= 3:
            d = np.diff([t for t, _ in other])
            per = np.median(d) * 1e3
            hint = (f" — e.g. {np.median([u for _, u in other]):.0f} us bursts every {per:.1f} ms"
                    + (" (Wi-Fi beacon)" if 95 < per < 110 else ""))
        print(f"{colour:5s}: LO offset {off/1e6:+.1f} MHz, noise floor {floor:.1f} dBFS, "
              f"{len(bursts)} burst(s), {len(bursts) - len(other)} SRR, {len(other)} other{hint}")
    events.sort(key=lambda ev: ev[0])
    print(f"\n{'t_start[s]':>10s} {'colour':6s} {'dur':>6s} {'dBFS':>6s} {'CFO':>7s} "
          f"{'gap prev any':>12s} {'gap prev same':>13s}  decode")
    prev_end_any = None
    prev_end_same: dict[str, float] = {}
    for t0, t1, colour, res in events:
        g_any = f"{(t0 - prev_end_any) * 1e3:+9.2f} ms" if prev_end_any is not None else f"{'':>12s}"
        g_same = (f"{(t0 - prev_end_same[colour]) * 1e3:+10.2f} ms" if colour in prev_end_same
                  else f"{'':>13s}")
        print(f"{t0:10.4f} {colour:6s} {res['dur_us']:5.0f}u {res['level_db']:6.1f} {res['cfo_hz']/1e3:+6.1f}k "
              f"{g_any} {g_same}  {summarize(res)}")
        if verbose:
            report(res)
        prev_end_any = t1
        prev_end_same[colour] = t1
    # group SRR frames into punches: a new punch starts after >1 s of silence
    print("\nper-punch schedule (SRR frame start times relative to the first frame of the punch):")
    srr = [ev for ev in events if ev[3]["sync_hits"]]
    group: list = []
    for ev in srr + [(None, None, None, None)]:
        if group and (ev[0] is None or ev[0] - group[-1][1] > 1.0):
            t_first = group[0][0]
            line = "  ".join(f"{c}@{(t0 - t_first) * 1e3:6.1f}ms" for t0, _, c, _ in group)
            print(f"  {len(group)} frames: {line}")
            group = []
        if ev[0] is not None:
            group.append(ev)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?")
    ap.add_argument("--fs", type=float, default=8e6, help="capture sample rate")
    ap.add_argument("--offset", type=float, default=1e6, help="signal offset from LO (sdr_capture.sh uses +1 MHz)")
    ap.add_argument("--dual", action="store_true",
                    help="red+blue capture from 'sdr_capture.sh both' (LO 2465.49 MHz): timeline of both colours")
    ap.add_argument("--red-offset", type=float, default=-4e6, help="--dual: red channel offset from LO")
    ap.add_argument("--blue-offset", type=float, default=6e6, help="--dual: blue channel offset from LO")
    ap.add_argument("--plot", help="PNG of the first burst(s)")
    ap.add_argument("--max-bursts", type=int, default=12)
    ap.add_argument("-v", "--verbose", action="store_true", help="--dual: full per-burst report as well")
    ap.add_argument("--all", action="store_true", help="--dual: list non-SRR bursts (Wi-Fi, BLE) too")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.file:
        ap.error("capture file required")
    x = load_cs8(args.file)
    print(f"{args.file}: {len(x)/args.fs:.2f} s at {args.fs/1e6:.1f} MS/s")
    if args.dual:
        dual_timeline(x, args.fs, {"red": args.red_offset, "blue": args.blue_offset},
                      args.max_bursts if args.max_bursts != 12 else 200, args.verbose, args.all)
        return 0
    y, fs = channelize(x, args.fs, args.offset)
    bursts, floor = find_bursts(y, fs)
    print(f"noise floor {floor:.1f} dBFS, {len(bursts)} burst(s) of 150-4000 us")
    prev_end = None
    for i, (s, e) in enumerate(bursts[: args.max_bursts]):
        plot = None
        if args.plot:
            p = Path(args.plot)
            plot = str(p.with_name(f"{p.stem}_{i}{p.suffix}")) if len(bursts) > 1 else args.plot
        # gap since the end of the previous burst: an SRR ACK should start
        # ~0.9-3 ms after the end of the punch it answers
        gap = f", +{(s - prev_end) / fs * 1e3:.2f} ms after prev end" if prev_end is not None else ""
        report(analyse_burst(y[s:e], fs, f"burst {i} @ {s/fs:.3f} s{gap}", plot))
        prev_end = e
    return 0


if __name__ == "__main__":
    sys.exit(main())
