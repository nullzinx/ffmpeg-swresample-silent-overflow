#include <math.h>
#include <stdio.h>
#include <stdint.h>
/* Stand-ins with the same signatures as libavutil (int parameter for clip_int16/uint8). */
static int av_clip_int16(int a){ return a < -32768 ? -32768 : a > 32767 ? 32767 : a; }
static uint8_t av_clip_uint8(int a){ return (a & ~0xFF) ? (uint8_t)((-a) >> 31) : (uint8_t)a; }
static float av_clipf(float a, float lo, float hi){ return a < lo ? lo : a > hi ? hi : a; }
static double av_clipd(double a, double lo, double hi){ return a < lo ? lo : a > hi ? hi : a; }

static int s16_orig(float x){ return av_clip_int16(lrintf(x * (1<<15))); }
static int s16_fix (float x){ return av_clip_int16(lrintf(av_clipf(x,-1.0f,1.0f) * (1<<15))); }
static int u8_orig (float x){ return av_clip_uint8(lrintf(x * (1<<7)) + 0x80); }
static int u8_fix  (float x){ return av_clip_uint8(lrintf(av_clipf(x,-1.0f,1.0f) * (1<<7)) + 0x80); }
static int s16d_fix(double x){ return av_clip_int16(lrint(av_clipd(x,-1.0,1.0) * (1<<15))); }

int main(void){
    float v[] = {0.5f, 1.0f, -1.0f, 2.0f, -2.0f, 65536.0f, 131072.0f, 1e6f, 1e30f, -1e30f, 1e-3f};
    int n = sizeof v / sizeof v[0];
    int bad = 0;
    printf("%12s | S16 orig | S16 fix | U8 orig | U8 fix\n", "input");
    for (int i = 0; i < n; i++)
        printf("%12g | %8d | %7d | %7d | %6d\n", v[i], s16_orig(v[i]), s16_fix(v[i]), u8_orig(v[i]), u8_fix(v[i]));
    /* property check: fixed output must stay in range and be monotonic for a dense sweep */
    int prev = -40000; 
    for (double x = -4.0; x <= 4.0; x += 1e-4) {
        int s = s16d_fix(x);
        float xf = (float)x; int f = s16_fix(xf);
        if (s < -32768 || s > 32767 || f < -32768 || f > 32767) bad++;
        (void)prev;
    }
    /* monotonic check on the fixed float path over the same sweep */
    int last = -40000;
    for (double x = -4.0; x <= 4.0; x += 1e-4) {
        int f = s16_fix((float)x);
        if (f < last) bad++;
        last = f;
    }
    printf("range/monotonic violations in fixed path: %d\n", bad);
    return bad != 0;
}
