#!/usr/bin/env python3
"""
PoC for F2: float -> S64 conversion in libswresample has no clipping, so a
full-scale positive sample overflows int64_t and comes out with the wrong sign.

Requires: ffmpeg on PATH. No other dependencies.
Usage:    python3 poc_swresample_s64.py

The ffmpeg CLI has no raw s64le muxer, so the output is written as WAV with
pcm_s64le. The script reads the samples back from the WAV data chunk.
"""
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

INT64_MAX = 2**63 - 1
INT64_MIN = -2**63

# (input float value, expected S64 output for a correct, saturating conversion)
CASES = [
    (0.5,        4611686018427387904),   # 2^62, in range
    (0.99999994, 9223371487098961920),   # largest float below 1.0, in range
    (1.0,        INT64_MAX),             # full scale: must saturate to +max
    (-1.0,       INT64_MIN),             # negative full scale: exactly -2^63
    (2.0,        INT64_MAX),             # above full scale: must saturate to +max
    (-2.0,       INT64_MIN),             # below full scale: must saturate to min
]


def read_wav_samples_s64(path):
    with path.open("rb") as f:
        data = f.read()
    idx = data.index(b"data")
    size = struct.unpack("<I", data[idx + 4:idx + 8])[0]
    payload = data[idx + 8:idx + 8 + size]
    return list(struct.unpack("<%dq" % (len(payload) // 8), payload))


def run_conversion(values, workdir):
    workdir = Path(workdir)
    in_path = workdir / "in.f32"
    out_path = workdir / "out.wav"

    with in_path.open("wb") as f:
        f.write(b"".join(struct.pack("<f", v) for v in values))

    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "f32le", "-ar", "48000", "-ac", "1", "-i", in_path,
        "-c:a", "pcm_s64le", "-f", "wav", out_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()}")
    return read_wav_samples_s64(out_path)


def main():
    if shutil.which("ffmpeg") is None:
        print("ERROR: ffmpeg not found on PATH", file=sys.stderr)
        return 2

    values = [v for v, _ in CASES]
    expected = [e for _, e in CASES]

    with tempfile.TemporaryDirectory() as workdir:
        observed = run_conversion(values, workdir)

    print(f"{'input':>12}  {'expected':>22}  {'observed':>22}  result")
    failures = 0
    for v, exp, obs in zip(values, expected, observed):
        ok = exp == obs
        failures += 0 if ok else 1
        print(f"{v:>12.8f}  {exp:>22}  {obs:>22}  {'PASS' if ok else 'FAIL (wrong sample)'}")

    print()
    if failures:
        print(f"{failures} of {len(CASES)} samples are wrong: full-scale input overflows "
              "int64_t and flips sign (F2 reproduced).")
        return 1
    print("All samples saturate correctly: F2 not reproduced on this build.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
