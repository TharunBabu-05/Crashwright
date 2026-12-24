#include <stdio.h>
#include <string.h>

static int counter = 5;
int table[64] = {1, 2, 3};
char bufbss[1024];

static int helper(int x) { return x * counter + (int)strlen("abc"); }

int compute(int a) { return helper(a) + table[a & 63]; }

int main(int argc, char **argv) {
    (void)argv;
    bufbss[0] = (char)argc;
    printf("%d\n", compute(argc));
    return 0;
}
