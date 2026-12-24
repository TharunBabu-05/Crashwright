#include <stdio.h>
#include <string.h>

static int counter = 5;
int table[64] = {1, 2, 3};
char bufbss[4096];
unsigned short crc_lut[256];

static int helper(int x) { return x * counter + (int)strlen("abc"); }

int compute(int a) { return helper(a) + table[a & 63]; }

unsigned short checksum(const unsigned char *p, int n) {
    unsigned short c = 0xffff;
    for (int i = 0; i < n; i++) {
        c = (unsigned short)((c >> 8) ^ crc_lut[(c ^ p[i]) & 0xff]);
    }
    return c;
}

int main(int argc, char **argv) {
    (void)argv;
    bufbss[0] = (char)argc;
    printf("%d %u\n", compute(argc), checksum((const unsigned char *)bufbss, 16));
    return 0;
}
