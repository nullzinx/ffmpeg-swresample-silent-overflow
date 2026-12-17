#include <math.h>
#include <stdio.h>
#include <stdint.h>
int main(void) {
    float vals[] = {0.5f, 1.0f, -1.0f, 2.0f};
    for (int i = 0; i < 4; i++) {
        int64_t r = llrintf(vals[i] * (UINT64_C(1) << 63));
        printf("%6.2f -> %lld\n", vals[i], (long long)r);
    }
    return 0;
}
