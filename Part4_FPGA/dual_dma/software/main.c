/* Bare-metal test of dual_dma_top on the ALINX AX7020, SDK 2018.3 standalone.
 *
 * Workload: features.30, sample 0, 512 output channels. Cluster 0 computes
 * channels 0..255 and cluster 1 channels 256..511, each through its own AXI DMA.
 * RUNS cold runs load all weights every time, then RUNS warm runs send only the
 * 144-byte input and reuse the weights. There is no reset in between. Every run
 * compares all 8,192 values with the reference.
 *
 * Nothing is printed. The debugger reads struct record from RECORD_BASE.
 * With CORRUPT_WEIGHT the sign bit of one weight is inverted in DDR and the
 * verdict must be a failure.
 */
#include <stdint.h>
#include <string.h>
#include "xil_cache.h"
#include "xil_io.h"
#include "xparameters.h"
#include "xtime_l.h"
#include "vectors.h"

#define RUNS            100u
#define RECORD_BASE     0x01000000u
#define RECORD_MAGIC    0x44444d42u
#define TIMEOUT_TICKS   (COUNTS_PER_SECOND / 100u)

#define ACCEL           0x43c00000u
#define ACCEL_ID        0x00u
#define ACCEL_CONFIG    0x04u
#define ACCEL_CONTROL   0x08u
#define ACCEL_RESIDENT  0x0cu
#define ACCEL_TILES     0x10u
#define ACCEL_STATUS    0x14u
#define ACCEL_RELEASE   0x18u
#define ACCEL_OUTPUT    0x1cu
#define ACCEL_CLUSTER   0x20u
#define ACCEL_WAITS     0x30u
#define BOTH_DONE       0x0202u

static const uint32_t dma[2] = {0x40400000u, 0x40410000u};
#define MM2S            0x00u
#define S2MM            0x30u
#define DMA_CONTROL     0x00u
#define DMA_STATUS      0x04u
#define DMA_ADDRESS     0x18u
#define DMA_LENGTH      0x28u
#define DMA_RUN         0x1u
#define DMA_RESET       0x4u
#define DMA_IDLE        0x2u

enum {STATE_RUNNING = 1, STATE_PASSED = 2, STATE_FAILED = 3};

struct run {
    uint32_t warm;
    uint32_t status;            /* accelerator STATUS, bit 31 set after a timeout */
    uint32_t release, output;   /* hardware cycles of both clusters */
    uint32_t cluster[4];        /* release 0, output 0, release 1, output 1 */
    uint32_t waits[4];          /* cluster 0: no input beat, refused output beat; cluster 1 */
    uint32_t flush_ticks;       /* cleaning the input buffers, before the start */
    uint32_t start_ticks;       /* first DMA register write to the start command */
    uint32_t stored_ticks;      /* first DMA register write to both S2MM idle */
    uint32_t total_ticks;       /* the same, until the results are readable */
    uint32_t received[2];       /* bytes counted by the S2MM channels */
    uint32_t dma_status[4];     /* MM2S 0, S2MM 0, MM2S 1, S2MM 1 */
    uint32_t mismatches;
    uint32_t first_mismatch;    /* value index, 0xffffffff if none */
};

struct record {
    uint32_t magic, state, runs, run_words;
    uint32_t id, config, ticks_per_second, corrupt_weight;
    uint32_t failed_runs, values_compared, total_mismatches, reserved;
    uint32_t slcr[4];           /* ARM_PLL_CTRL, IO_PLL_CTRL, ARM_CLK_CTRL, FPGA0_CLK_CTRL */
    struct run run[2*RUNS];
};

static uint32_t packet[2][PACKET_WORDS] __attribute__((aligned(64)));
static uint32_t result[2][RESULT_WORDS] __attribute__((aligned(64)));
static struct record *const record = (struct record *)RECORD_BASE;

static uint64_t ticks(void)
{
    XTime now;
    XTime_GetTime(&now);
    return now;
}

static int dma_start(unsigned n)
{
    uint64_t begin = ticks();
    Xil_Out32(dma[n]+MM2S+DMA_CONTROL, DMA_RESET);      /* resets both channels */
    while ((Xil_In32(dma[n]+MM2S+DMA_CONTROL) | Xil_In32(dma[n]+S2MM+DMA_CONTROL)) & DMA_RESET)
        if (ticks()-begin > TIMEOUT_TICKS)
            return 0;
    Xil_Out32(dma[n]+S2MM+DMA_CONTROL, DMA_RUN);
    Xil_Out32(dma[n]+MM2S+DMA_CONTROL, DMA_RUN);
    return 1;
}

static void execute(struct run *r, uint32_t warm)
{
    uint32_t bytes = warm ? INPUT_WORDS*4u : PACKET_WORDS*4u;
    uint32_t n, i, status, idle;
    uint64_t begin, started, stored, readable;

    memset(r, 0, sizeof *r);
    r->warm = warm;
    r->first_mismatch = 0xffffffffu;
    /* Values of an earlier run must not pass as results of this one. */
    memset(result, 0xa5, sizeof result);
    Xil_DCacheFlushRange((INTPTR)result, sizeof result);
    Xil_Out32(ACCEL+ACCEL_TILES, TILES_PER_CLUSTER);
    Xil_Out32(ACCEL+ACCEL_RESIDENT, warm);
    begin = ticks();
    for (n = 0; n < 2; n++)
        Xil_DCacheFlushRange((INTPTR)packet[n], bytes);
    r->flush_ticks = (uint32_t)(ticks()-begin);

    /* Both S2MM channels, then both MM2S channels, then the clusters. */
    begin = ticks();
    for (n = 0; n < 2; n++) {
        Xil_Out32(dma[n]+S2MM+DMA_ADDRESS, (uint32_t)(UINTPTR)result[n]);
        Xil_Out32(dma[n]+S2MM+DMA_LENGTH, RESULT_WORDS*4u);
    }
    for (n = 0; n < 2; n++) {
        Xil_Out32(dma[n]+MM2S+DMA_ADDRESS, (uint32_t)(UINTPTR)packet[n]);
        Xil_Out32(dma[n]+MM2S+DMA_LENGTH, bytes);
    }
    Xil_Out32(ACCEL+ACCEL_CONTROL, 1u);
    started = ticks();
    do {
        status = Xil_In32(ACCEL+ACCEL_STATUS);
        if (ticks()-begin > TIMEOUT_TICKS)
            status |= 0x80000000u;
    } while (status != BOTH_DONE && !(status & 0x80000000u));
    do {
        idle = Xil_In32(dma[0]+S2MM+DMA_STATUS) & Xil_In32(dma[1]+S2MM+DMA_STATUS) & DMA_IDLE;
        if (ticks()-begin > TIMEOUT_TICKS)
            status |= 0x80000000u;
    } while (!idle && !(status & 0x80000000u));
    stored = ticks();
    Xil_DCacheInvalidateRange((INTPTR)result, sizeof result);
    readable = ticks();

    r->status = status;
    r->start_ticks = (uint32_t)(started-begin);
    r->stored_ticks = (uint32_t)(stored-begin);
    r->total_ticks = (uint32_t)(readable-begin);
    r->release = Xil_In32(ACCEL+ACCEL_RELEASE);
    r->output = Xil_In32(ACCEL+ACCEL_OUTPUT);
    for (i = 0; i < 4; i++) {
        r->cluster[i] = Xil_In32(ACCEL+ACCEL_CLUSTER+4u*i);
        r->waits[i] = Xil_In32(ACCEL+ACCEL_WAITS+4u*i);
    }
    for (n = 0; n < 2; n++) {
        r->received[n] = Xil_In32(dma[n]+S2MM+DMA_LENGTH);
        r->dma_status[2*n] = Xil_In32(dma[n]+MM2S+DMA_STATUS);
        r->dma_status[2*n+1] = Xil_In32(dma[n]+S2MM+DMA_STATUS);
        for (i = 0; i < RESULT_WORDS; i++)
            if (result[n][i] != reference[n][i]) {
                if (r->mismatches++ == 0)
                    r->first_mismatch = n*RESULT_WORDS+i;
            }
    }
}

int main(void)
{
    uint32_t k, n, failed = 0, mismatches = 0;

    XTime_SetTime(0);
    memset(record, 0, sizeof *record);
    record->magic = RECORD_MAGIC;
    record->state = STATE_RUNNING;
    record->runs = 2*RUNS;
    record->run_words = sizeof(struct run)/4u;
    record->ticks_per_second = COUNTS_PER_SECOND;
    record->slcr[0] = Xil_In32(0xf8000100u);
    record->slcr[1] = Xil_In32(0xf8000108u);
    record->slcr[2] = Xil_In32(0xf8000120u);
    record->slcr[3] = Xil_In32(0xf8000170u);
    record->id = Xil_In32(ACCEL+ACCEL_ID);
    record->config = Xil_In32(ACCEL+ACCEL_CONFIG);
    Xil_DCacheFlushRange(RECORD_BASE, sizeof *record);

    memcpy(packet, packet_data, sizeof packet);
#ifdef CORRUPT_WEIGHT
    record->corrupt_weight = 1;
    packet[FAULT_WORD/WEIGHT_WORDS][INPUT_WORDS+FAULT_WORD%WEIGHT_WORDS] ^= FAULT_MASK;
#endif

    /* The DMAs first, then the clusters: a stopped DMA sends no stray beat. */
    n = dma_start(0) & dma_start(1);
    Xil_Out32(ACCEL+ACCEL_CONTROL, 2u);
    if (!n || record->id != 0x44444d41u)
        failed = 2*RUNS;
    else for (k = 0; k < 2*RUNS; k++) {
        struct run *r = &record->run[k];
        execute(r, k >= RUNS);
        mismatches += r->mismatches;
        if (r->status != BOTH_DONE || r->mismatches != 0 ||
            r->received[0] != RESULT_WORDS*4u || r->received[1] != RESULT_WORDS*4u)
            failed++;
        record->values_compared += 2*RESULT_WORDS;
        if (r->status & 0x80000000u) {      /* a hang, later runs cannot work */
            failed = 2*RUNS-k;
            break;
        }
    }
    record->failed_runs = failed;
    record->total_mismatches = mismatches;
    record->state = failed ? STATE_FAILED : STATE_PASSED;
    Xil_DCacheFlushRange(RECORD_BASE, sizeof *record);
    for (;;)
        __asm__ volatile ("wfi");
}
