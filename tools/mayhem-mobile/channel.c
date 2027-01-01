#include <stdint.h>
#include <math.h>

// Shift the wanted signal up by Fs/8, low-pass and decimate 10:1.
// The caller supplies 100 previous samples before each 48,000-sample block.
void channel(const int8_t *src, int count, float *out) {
    static float c[101], s[101], cs[8], sn[8];
    if (!c[50]) {
        for (int i = 0; i < 8; i++) {
            cs[i] = cos(M_PI*i/4);
            sn[i] = sin(M_PI*i/4);
        }
        for (int i = 0; i < 101; i++) {
            double t = i-50;
            double a = (t ? sin(M_PI*.087*t)/(M_PI*t) : .087)
                     * (.54+.46*cos(M_PI*t/50))/128;
            c[i] = a*cs[i%8];
            s[i] = a*sn[i%8];
        }
    }
    // Convert each input sample once per tile instead of once per filter tap.
    for (int start = 0; start < count; start += 1000) {
        int size = count-start < 1000 ? count-start : 1000;
        float x[1100], y[1100];
        for (int i = 0; i < size+100; i++) {
            x[i] = src[2*(start+i)];
            y[i] = src[2*(start+i)+1];
        }
        for (int j = 0; j < size; j += 10) {
            float re = 0, im = 0;
            for (int i = 0; i < 101; i++) {
                re += x[j+i]*c[i]-y[j+i]*s[i];
                im += x[j+i]*s[i]+y[j+i]*c[i];
            }
            int k = (j+start)%8;
            *out++ = re*cs[k]-im*sn[k];
            *out++ = im*cs[k]+re*sn[k];
        }
    }
}
