# swresample-float-clip

Two numeric correctness issues in FFmpeg's `libswresample/audioconvert.c`, found while reviewing the float and double sample format conversions.

- **F1:** float and double to S16 and U8 conversions truncate out-of-range samples before clipping, so they wrap instead of saturating. Reproduced on FFmpeg 6.1.1 and on FFmpeg 9.0.2.
- **F2:** float and double to S64 conversions have no clipping, so a full-scale positive sample overflows `int64_t`. Reproduced on FFmpeg 6.1.1. **Not reproduced on 9.0.2**, so it appears to be fixed in that release.

## Severity and scope

| ID | Summary | Severity | Security impact | 6.1.1 | 9.0.2 |
|----|---------|----------|-----------------|-------|-------|
| F1 | Out-of-range float/double to S16/U8 wraps instead of saturating | Low | None demonstrated | Reproduced | Reproduced |
| F2 | Float/double to S64 overflows at full scale (undefined behaviour in C) | Low | None demonstrated | Reproduced | Not reproduced |

**This is not a security vulnerability.** No out-of-bounds write or read, crash, memory corruption, or code execution was observed. The observable effect is incorrect sample values when the input is far outside the nominal range [-1.0, 1.0]. The severity is Low because the trigger requires inputs outside the documented range of normalized float audio.

Related weakness categories, if a classification is ever needed: CWE-197 (Numeric Truncation Error) for F1, and CWE-190 / CWE-681 for F2. These describe the error type, not a vulnerability.

## Background

The conversion macros in `audioconvert.c` have this shape for float input and S16 output:

```c
CONV_FUNC(AV_SAMPLE_FMT_S16, int16_t, AV_SAMPLE_FMT_FLT,
          av_clip_int16(lrintf(*(const float*)pi * (1<<15))))
```

`lrintf()` returns `long`. On LP64 platforms (Linux x86_64, macOS) that is 64 bits. `av_clip_int16()` takes an `int`. The scaled value is narrowed to `int` before the clip runs. When the product exceeds the 32-bit range, the high bits are discarded, and the clip then operates on a wrapped value.

The S32 destinations already avoid this by using `av_clipl_int32()` on the `long` value. In the 6.1.1 source, the S64 destinations have no clip at all.

## F1: truncation before clipping

### Root cause

For a float sample `x`, the product `x * 2^15` reaches `2^31` when `|x| >= 65536`, and `2^32` when `|x| >= 131072`. At those magnitudes the narrowing to `int` discards bits, so the clip sees a wrong value.

### Reproduction (FFmpeg 6.1.1 and 9.0.2)

Input: 7 float32 mono samples at 48 kHz. Output: S16 mono. The seven samples are shorter than the 16-sample SIMD block, so they all go through the scalar path that contains the bug.

| Input (float) | Expected S16 | Observed S16 | Explanation |
|---------------|--------------|--------------|-------------|
| 0.5 | 16384 | 16384 | in range |
| 2.0 | 32767 | 32767 | clipped correctly |
| 131072.0 | 32767 | 0 | 2^17 * 2^15 = 2^32, wraps to 0 |
| -131072.0 | -32768 | 0 | wraps to 0 |
| 65536.0 | 32767 | -32768 | 2^16 * 2^15 = 2^31, overflows `int` to a negative value |
| 1000000.0 | 32767 | -32768 | wraps, wrong sign |

```
cd poc
python3 poc_swresample_clip.py
```

Expected on 6.1.1 and 9.0.2: four of seven samples wrong, exit code 1. The 9.0.2 result was confirmed by the reporter.

### Harness

`harness/harness.c` compiles the original and fixed expressions with stand-ins for the libavutil helpers, using the same signatures (`av_clip_int16(int)`, `av_clip_uint8` returning `uint8_t`). It prints a comparison table and runs a dense sweep from -4.0 to 4.0 to check that the fixed path stays in range and is monotonic.

```
gcc -O2 -Wall -o harness harness/harness.c -lm && ./harness
```

Result on the test machine: zero range or monotonicity violations in the fixed path. The stand-ins are not the real libavutil code, so this harness checks the arithmetic, not the FFmpeg build.

### F1 fix

The patch clamps the sample to [-1.0, 1.0] before scaling and converting. The four affected lines use `av_clipf()` for float and `av_clipd()` for double. The patch also adds an explicit `#include "libavutil/common.h"`.

```c
av_clip_int16(lrintf(av_clipf(*(const float*)pi, -1.0f, 1.0f) * (1<<15)))
av_clip_uint8(lrintf(av_clipf(*(const float*)pi, -1.0f, 1.0f) * (1<<7)) + 0x80)
av_clip_int16(lrint(av_clipd(*(const double*)pi, -1.0, 1.0) * (1<<15)))
av_clip_uint8(lrint(av_clipd(*(const double*)pi, -1.0, 1.0) * (1<<7)) + 0x80)
```

The patch is in `patch/audioconvert-f1.patch` and applies cleanly to the original file with `git apply`. It was generated against an excerpt, so it needs to be re-applied to a real FFmpeg checkout before submission. Because F1 still reproduces on 9.0.2, the fix should be rebased onto the current master and tested there, not only against 6.1.1.

NaN handling is unchanged. `av_clipf()` passes NaN through, and `lrintf()` on NaN is unspecified, as before.

## F2: missing clip on S64 output

### Root cause

In FFmpeg 6.1.1 the S64 destinations scale by `2^63` and convert without clipping:

```c
CONV_FUNC(AV_SAMPLE_FMT_S64, int64_t, AV_SAMPLE_FMT_FLT,
          llrintf(*(const float*)pi * (UINT64_C(1)<<63)))
CONV_FUNC(AV_SAMPLE_FMT_S64, int64_t, AV_SAMPLE_FMT_DBL,
          llrint(*(const double*)pi * (UINT64_C(1)<<63)))
```

A sample of exactly `1.0` produces `2^63`, which is not representable in `int64_t`. Converting an out-of-range floating-point value to an integer type is undefined behaviour in C.

### Reproduction (FFmpeg 6.1.1)

ffmpeg CLI, float32 input, S64 output via WAV (`pcm_s64le`, since there is no `s64le` muxer). Reproduce with `poc/poc_swresample_s64.py`:

| Input (float) | Output (S64) | Note |
|---------------|--------------|------|
| 0.5 | 4611686018427387904 | correct (2^62) |
| 0.99999994 | 9223371487098961920 | correct, just below the limit |
| 1.0 | -9223372036854775808 | wrong: sign inverted |
| -1.0 | -9223372036854775808 | correct (-2^63) |
| 2.0 | -9223372036854775808 | wrong |
| -2.0 | -9223372036854775808 | saturated to the minimum, for the wrong reason |

```
cd poc
python3 poc_swresample_s64.py
```

Expected on 6.1.1: two of six samples wrong, exit code 1.

A standalone C test (`harness/f2_s64_overflow.c`) using the same expression gives the same result at `-O0` and `-O2` on x86_64. On x86, the conversion instruction returns the "indefinite integer" `0x8000000000000000`, which explains the observed INT64_MIN. That is typical behaviour, not something the C standard guarantees, so other architectures may differ.

```
gcc -O2 -Wall -o f2_test harness/f2_s64_overflow.c -lm && ./f2_test
```

### Reproduction (FFmpeg 9.0.2)

`poc/poc_swresample_s64.py` passed all six cases, including `1.0` and `2.0`, which saturated to `INT64_MAX`. The upstream release therefore appears to include a fix for this behaviour. The commit that introduced it has not been identified. Until it is, this section should be read as "not reproduced on 9.0.2", not as an explanation of the fix.

### Status

F2 is not reproduced on 9.0.2 and no patch is proposed for that release. Do not submit the F2 fix upstream unless a tested reproduction on a current tree is obtained.

If F2 needs a fix for an older release, a clamp to [-1.0, 1.0] alone is **not enough**: `1.0 * 2^63` still overflows `int64_t`. The upper bound must stay strictly below 1.0 (for float, the largest value below 1.0 is `0x1.fffffep-1`, and for double, `1.0 - 2^-53`), or the sample must be checked against 1.0 explicitly and saturated to `INT64_MAX`. The lower bound -1.0 maps exactly to `INT64_MIN`, so it needs no special case.

## Limitations

- **Tested builds:** FFmpeg 6.1.1 (Ubuntu package, Linux x86_64) for F1 and F2, and FFmpeg 9.0.2 for F1 (reproduced) and F2 (not reproduced). The reviewed source excerpt is from a later tree (libswresample major version 7). Results on other versions or platforms are not known.
- **F1 on 9.0.2:** reproduced by the reporter with `poc_swresample_clip.py`. The patch has not been applied or compiled on a 9.0.2 tree.
- **Code path:** the CLI tests used only 6 or 7 samples, which all went through the scalar tail path. The SIMD paths in `swri_audio_convert_init_x86`, `_arm`, and `_aarch64` were not reviewed or tested. Those paths may behave differently, especially for buffers of 16 or more samples.
- **FATE:** the FFmpeg test suite was not run. A FATE test covering out-of-range input is needed before the F1 patch is submitted.
- **Harness fidelity:** the C harness uses stand-ins for the libavutil helpers. It checks the arithmetic, not the compiled FFmpeg library.
- **Build:** the F1 patch was not compiled inside an FFmpeg source tree. Only the balance of parentheses in the changed lines was checked.
- **`av_clipd`:** the F1 patch assumes `av_clipd()` exists in `libavutil/common.h`. This was not confirmed against headers in this environment.

## Reproducing everything

1. Install `ffmpeg` and `python3`. A C compiler is needed for the harnesses.
2. Run the F1 PoC: `cd poc && python3 poc_swresample_clip.py`.
3. Run the F2 PoC: `cd poc && python3 poc_swresample_s64.py`.
4. Run the harness: `gcc -O2 -Wall -o harness harness/harness.c -lm && ./harness`.
5. Run the F2 standalone test: `gcc -O2 -Wall -o f2_test harness/f2_s64_overflow.c -lm && ./f2_test`.
6. Apply the F1 patch to an FFmpeg checkout: `git apply patch/audioconvert-f1.patch`.

Record your own environment before reporting results:

```
which ffmpeg
ffmpeg -version | head -1
uname -m
```

Environments used so far:

| Build | Platform | F1 PoC | F2 PoC |
|-------|----------|--------|--------|
| FFmpeg 6.1.1 (Ubuntu package) | Linux x86_64 | reproduced | reproduced |
| FFmpeg 9.0.2 | (fill in platform) | reproduced | not reproduced |

## Files

| Path | Purpose |
|------|---------|
| `poc/poc_swresample_clip.py` | Reproduces F1 with the ffmpeg CLI and compares against expected values |
| `poc/poc_swresample_s64.py` | Reproduces F2 with the ffmpeg CLI (WAV `pcm_s64le`) and compares against saturated values |
| `harness/harness.c` | Before/after comparison of the F1 expressions and a range/monotonicity sweep |
| `harness/f2_s64_overflow.c` | Standalone test of the F2 expression |
| `patch/audioconvert-f1.patch` | F1 fix, as a unified diff against the excerpt of `audioconvert.c` |

## Disclosure

Both issues are correctness bugs, not security vulnerabilities, so there is no coordinated-disclosure restriction. The F1 patch is intended for the FFmpeg developer mailing list (`ffmpeg-devel`). Please let the list see the patch before publicising the details further, so that review happens in one place.

FFmpeg's contribution guidelines are at https://ffmpeg.org/developer.html.

## License

No license file is included yet. Choose a license for the PoC scripts and harnesses, and add a `LICENSE` file, before publishing. The FFmpeg code excerpts, and the patch derived from them, are covered by FFmpeg's license (LGPL 2.1 or later).

