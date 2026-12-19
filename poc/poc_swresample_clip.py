#!/usr/bin/env python3
"""
PoC for F1: float -> S16 conversion in libswresample wraps instead of saturating
for input far outside [-1.0, 1.0].

Requires: ffmpeg on PATH. No other dependencies.
Usage:    python3 poc_swresample_clip.py

The script writes raw float32 samples, converts them to signed 16-bit with the
ffmpeg CLI (which uses swresample), and compares each output sample with the
saturated value a correct implementation must produce.
"""
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

# (input float value, expected S16 output)
CASES = [
    (0.5,         16384),   # in range: must scale correctly
    (2.0,         32767),   # above full scale: must saturate to +max
    (-2.0,       -32768),   # below full scale: must saturate to -min
    (131072.0,    32767),   # 2^17 * 2^15 = 2^32, wraps to 0 when truncated to int
    (-131072.0,  -32768),   # same wrap, negative side
    (65536.0,     32767),   # 2^16 * 2^15 = 2^31, overflows int to a negative value
    (1000000.0,   32767),   # large value, wraps to a wrong sign
]


def run_conversion(values, workdir):
    workdir = Path(workdir)
    in_path = workdir / "in.f32"
    out_path = workdir / "out.s16"

    with in_path.open("wb") as f:
        f.write(b"".join(struct.pack("<f", v) for v in values))

    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "f32le", "-ar", "48000", "-ac", "1", "-i", in_path,
        "-f", "s16le", "-ar", "48000", "-ac", "1", out_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()}")

    with out_path.open("rb") as f:
        data = f.read()
    return list(struct.unpack("<%dh" % (len(data) // 2), data))


def main():
    if shutil.which("ffmpeg") is None:
        print("ERROR: ffmpeg not found on PATH", file=sys.stderr)
        return 2

    values = [v for v, _ in CASES]
    expected = [e for _, e in CASES]

    with tempfile.TemporaryDirectory() as workdir:
        observed = run_conversion(values, workdir)

    print(f"{'input':>14}  {'expected':>9}  {'observed':>9}  result")
    failures = 0
    for v, exp, obs in zip(values, expected, observed):
        ok = exp == obs
        failures += 0 if ok else 1
        print(f"{v:>14.1f}  {exp:>9}  {obs:>9}  {'PASS' if ok else 'FAIL (wrong sample)'}")

    print()
    if failures:
        print(f"{failures} of {len(CASES)} samples are wrong: the out-of-range conversion "
              "wraps instead of saturating (F1 reproduced).")
        return 1
    print("All samples saturate correctly: F1 not reproduced on this build.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
