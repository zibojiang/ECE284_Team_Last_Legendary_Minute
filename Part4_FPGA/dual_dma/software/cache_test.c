/* Compares ways to make DMA results readable by the CPU. Same bitstream,
 * layer and vectors as main.c: features.30, sample 0, 512 output channels.
 *
 * Per strategy, RUNS runs load all weights and RUNS runs reuse them:
 *   NONE      no maintenance; must show stale data
 *   BSP       Xil_DCacheInvalidateRange after the DMA, as in main.c
 *   UNCACHED  results never cached, no maintenance
 *   OVERLAP   lines are invalidated while the hardware computes (cache.h), and
 *             the results are read with L2 prefetching for sequential reads
 *
 * Before every run the CPU writes a pattern to the results and loads it into
 * both caches. A result word that still shows the pattern was read from a
 * stale line. The inputs are first garbage in DDR and then the real words in
 * the caches, so a missing write-back gives wrong results. Every run compares
 * all 8,192 values.
 *
 * Times start with the first DMA register write, as in main.c. "Readable" ends
 * after the maintenance, "consumed" after the CPU has read all 32 KB with NEON
 * loads.
 */
#include <stdint.h>
#include <string.h>
#include "xil_cache.h"
#include "xil_io.h"
#include "xparameters.h"
#include "xtime_l.h"
#include "vectors.h"
#include "cache.h"

#define RUNS            100u
#define SAMPLES         16u
#define READ_AHEAD      128u            /* bytes, PLD distance of the fast read */
#define RECORD_BASE     0x01000000u
#define RESULT_BASE     0x02000000u     /* a 1 MB section of its own */
#define RESULT_BYTES    (2u*RESULT_WORDS*4u)
#define RECORD_MAGIC    0x44444d43u
#define PATTERN         0xa5000000u     /* never a result, results are >= 0 */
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
enum {NONE, BSP, UNCACHED, OVERLAP, STRATEGIES};

/* Single costs for 32 KB, SAMPLES measurements each. */
enum {
    MICRO_BSP_INVALIDATE,       /* Xil_DCacheInvalidateRange */
    MICRO_DROP,                 /* cache_drop, section is Device memory */
    MICRO_MAP,                  /* one section_map */
    MICRO_READ_PLAIN,           /* data in DDR, L2 prefetch as the BSP sets it */
    MICRO_READ_AHEAD,           /* the same with PLD */
    MICRO_READ_FAST,            /* PLD and L2 prefetch for sequential reads */
    MICRO_READ_L2,              /* PLD, data already in L2, as after a write through ACP */
    MICRO_READ_UNCACHED,        /* results never cached */
    MICROS
};

struct run {
    uint32_t strategy, warm;
    uint32_t status;            /* accelerator STATUS, bit 31 set after a timeout */
    uint32_t release, output;   /* hardware cycles of both clusters */
    uint32_t waits[4];          /* cluster 0: no input beat, refused output beat; cluster 1 */
    uint32_t clean_ticks;       /* inputs back to DDR, before the start */
    uint32_t start_ticks;       /* first DMA register write to the start command */
    uint32_t mapped_ticks;      /* the same, until the section is Device memory (OVERLAP) */
    uint32_t dropped_ticks;     /* until the lines are invalidated (OVERLAP) */
    uint32_t stored_ticks;      /* until both S2MM channels are idle */
    uint32_t readable_ticks;    /* until the maintenance is done */
    uint32_t consumed_ticks;    /* until all results are read */
    uint32_t received[2];       /* bytes counted by the S2MM channels */
    uint32_t dma_status[4];     /* MM2S 0, S2MM 0, MM2S 1, S2MM 1 */
    uint32_t mismatches;        /* words different from the reference */
    uint32_t stale;             /* words still showing the pattern of this run */
    uint32_t sum;               /* of the words that the timed read returned */
};

struct record {
    uint32_t magic, state, strategies, runs, run_words;
    uint32_t id, config, ticks_per_second, corrupt_weight;
    uint32_t reference_sum, failed_runs, unprotected_clean, micro_errors;
    uint32_t l2_id, midr, reserved;
    uint32_t slcr[4];           /* ARM_PLL_CTRL, IO_PLL_CTRL, ARM_CLK_CTRL, FPGA0_CLK_CTRL */
    uint32_t micro[MICROS][SAMPLES];
    struct run run[STRATEGIES*2*RUNS];
};

static uint32_t packet[2][PACKET_WORDS] __attribute__((aligned(64)));
static struct record *const record = (struct record *)RECORD_BASE;

static uint64_t ticks(void)
{
    XTime now;
    XTime_GetTime(&now);
    return now;
}

/* Read all results in 64-byte blocks and return their word sum. With ahead,
 * the lines that far ahead are requested early. */
#define READ_LOOP(hint)                                                                     \
    __asm__ volatile (                                                                      \
        ".fpu neon\n"                                                                       \
        "    vmov.i32 q8, #0\n"                                                             \
        "1:  " hint                                                                         \
        "    vldmia %0!, {d0-d7}\n"                                                         \
        "    vadd.i32 q8, q8, q0\n"                                                         \
        "    vadd.i32 q8, q8, q1\n"                                                         \
        "    vadd.i32 q8, q8, q2\n"                                                         \
        "    vadd.i32 q8, q8, q3\n"                                                         \
        "    subs %1, %1, #64\n"                                                            \
        "    bne 1b\n"                                                                      \
        "    vst1.32 {d16, d17}, [%2]\n"                                                    \
        : "+r" (address), "+r" (bytes) : "r" (lanes), "r" (ahead), "r" (ahead+CACHE_LINE)   \
        : "d0", "d1", "d2", "d3", "d4", "d5", "d6", "d7", "d16", "d17", "cc", "memory")

static uint32_t consume(uint32_t ahead)
{
    uint32_t address = RESULT_BASE, bytes = RESULT_BYTES, lanes[4];
    if (ahead)
        READ_LOOP("pld [%0, %3]\n    pld [%0, %4]\n");
    else
        READ_LOOP("");
    dsb();
    return lanes[0]+lanes[1]+lanes[2]+lanes[3];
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

/* No line of the results is cached before or after the mapping changes. */
static void results_as(uint32_t section)
{
    Xil_DCacheFlushRange((INTPTR)RESULT_BASE, RESULT_BYTES);
    section_map(RESULT_BASE, section);
    Xil_DCacheFlushRange((INTPTR)RESULT_BASE, RESULT_BYTES);
}

static void prepare(uint32_t warm, uint32_t tag, uint32_t bytes)
{
    volatile uint32_t *result = (volatile uint32_t *)RESULT_BASE;
    uint32_t n, i;
    for (i = 0; i < 2u*RESULT_WORDS; i++)
        result[i] = PATTERN | tag << 13 | i;
    dsb();
    Xil_DCacheFlushRange((INTPTR)RESULT_BASE, RESULT_BYTES);    /* pattern in DDR */
    Xil_Out32(ACCEL+ACCEL_TILES, TILES_PER_CLUSTER);
    Xil_Out32(ACCEL+ACCEL_RESIDENT, warm);
    for (n = 0; n < 2; n++) {
        memset(packet[n], 0x5a, bytes);
        Xil_DCacheFlushRange((INTPTR)packet[n], bytes);
        memcpy(packet[n], packet_data[n], bytes);
    }
#ifdef CORRUPT_WEIGHT
    if (!warm)
        packet[FAULT_WORD/WEIGHT_WORDS][INPUT_WORDS+FAULT_WORD%WEIGHT_WORDS] ^= FAULT_MASK;
#endif
    consume(0);                     /* clean pattern lines fill L1 and lie in L2 */
}

static void execute(struct run *r, uint32_t strategy, uint32_t warm, uint32_t tag)
{
    volatile uint32_t *result = (volatile uint32_t *)RESULT_BASE;
    uint32_t bytes = warm ? INPUT_WORDS*4u : PACKET_WORDS*4u;
    uint32_t n, i, status, idle;
    uint64_t begin;

    memset(r, 0, sizeof *r);
    r->strategy = strategy;
    r->warm = warm;
    prepare(warm, tag, bytes);
    begin = ticks();
    for (n = 0; n < 2; n++)
        Xil_DCacheFlushRange((INTPTR)packet[n], bytes);
    r->clean_ticks = (uint32_t)(ticks()-begin);

    /* Both S2MM channels, then both MM2S channels, then the clusters. */
    begin = ticks();
    for (n = 0; n < 2; n++) {
        Xil_Out32(dma[n]+S2MM+DMA_ADDRESS, RESULT_BASE+n*RESULT_WORDS*4u);
        Xil_Out32(dma[n]+S2MM+DMA_LENGTH, RESULT_WORDS*4u);
    }
    for (n = 0; n < 2; n++) {
        Xil_Out32(dma[n]+MM2S+DMA_ADDRESS, (uint32_t)(UINTPTR)packet[n]);
        Xil_Out32(dma[n]+MM2S+DMA_LENGTH, bytes);
    }
    Xil_Out32(ACCEL+ACCEL_CONTROL, 1u);
    r->start_ticks = (uint32_t)(ticks()-begin);
    if (strategy == OVERLAP) {
        section_map(RESULT_BASE, SECTION_DEVICE);
        r->mapped_ticks = (uint32_t)(ticks()-begin);
        cache_drop(RESULT_BASE, RESULT_BYTES);
        r->dropped_ticks = (uint32_t)(ticks()-begin);
    }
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
    r->stored_ticks = (uint32_t)(ticks()-begin);
    if (strategy == BSP)
        Xil_DCacheInvalidateRange((INTPTR)RESULT_BASE, RESULT_BYTES);
    else if (strategy == OVERLAP)
        section_map(RESULT_BASE, SECTION_CACHED);
    else
        dsb();
    r->readable_ticks = (uint32_t)(ticks()-begin);
    r->sum = consume(strategy == OVERLAP ? READ_AHEAD : 0);
    r->consumed_ticks = (uint32_t)(ticks()-begin);

    r->status = status;
    r->release = Xil_In32(ACCEL+ACCEL_RELEASE);
    r->output = Xil_In32(ACCEL+ACCEL_OUTPUT);
    for (i = 0; i < 4; i++)
        r->waits[i] = Xil_In32(ACCEL+ACCEL_WAITS+4u*i);
    for (n = 0; n < 2; n++) {
        r->received[n] = Xil_In32(dma[n]+S2MM+DMA_LENGTH);
        r->dma_status[2*n] = Xil_In32(dma[n]+MM2S+DMA_STATUS);
        r->dma_status[2*n+1] = Xil_In32(dma[n]+S2MM+DMA_STATUS);
    }
    for (i = 0; i < 2u*RESULT_WORDS; i++) {
        uint32_t value = result[i];
        r->mismatches += value != reference[i/RESULT_WORDS][i%RESULT_WORDS];
        r->stale += value == (PATTERN | tag << 13 | i);
    }
}

/* Results in DDR only, or in L2 only. */
static void to_ddr(void)
{
    Xil_DCacheFlushRange((INTPTR)RESULT_BASE, RESULT_BYTES);
}

static void to_l2(void)
{
    uint32_t address;
    consume(0);
    for (address = RESULT_BASE; address < RESULT_BASE+RESULT_BYTES; address += CACHE_LINE)
        __asm__ volatile ("mcr p15, 0, %0, c7, c6, 1" : : "r" (address));
    dsb();
}

static void measure(void)
{
    uint32_t k, expected;
    uint64_t begin;
#define TIMED(slot, code) do { begin = ticks(); code; record->micro[slot][k] = (uint32_t)(ticks()-begin); } while (0)
#define READ(slot, ahead) do { uint32_t sum; TIMED(slot, sum = consume(ahead)); record->micro_errors += sum != expected; } while (0)
    results_as(SECTION_CACHED);
    expected = consume(0);
    for (k = 0; k < SAMPLES; k++) {
        TIMED(MICRO_BSP_INVALIDATE, Xil_DCacheInvalidateRange((INTPTR)RESULT_BASE, RESULT_BYTES));
        READ(MICRO_READ_PLAIN, 0);
        TIMED(MICRO_MAP, section_map(RESULT_BASE, SECTION_DEVICE));
        TIMED(MICRO_DROP, cache_drop(RESULT_BASE, RESULT_BYTES));
        section_map(RESULT_BASE, SECTION_CACHED);
        READ(MICRO_READ_AHEAD, READ_AHEAD);
        to_ddr();
        l2_prefetch(L2_PREFETCH_SEQUENTIAL);
        READ(MICRO_READ_FAST, READ_AHEAD);
        l2_prefetch(L2_PREFETCH_BSP);
        to_l2();
        READ(MICRO_READ_L2, READ_AHEAD);
    }
    results_as(SECTION_UNCACHED);
    for (k = 0; k < SAMPLES; k++)
        READ(MICRO_READ_UNCACHED, 0);
    results_as(SECTION_CACHED);
}

int main(void)
{
    uint32_t k = 0, n, strategy, warm, failed = 0, unprotected_clean = 0, sum = 0, hang = 0;

    XTime_SetTime(0);
    memset(record, 0, sizeof *record);
    record->magic = RECORD_MAGIC;
    record->state = STATE_RUNNING;
    record->strategies = STRATEGIES;
    record->runs = 2*RUNS;
    record->run_words = sizeof(struct run)/4u;
    record->ticks_per_second = COUNTS_PER_SECOND;
    record->slcr[0] = Xil_In32(0xf8000100u);
    record->slcr[1] = Xil_In32(0xf8000108u);
    record->slcr[2] = Xil_In32(0xf8000120u);
    record->slcr[3] = Xil_In32(0xf8000170u);
    record->l2_id = Xil_In32(L2CC+L2_CACHE_ID);
    __asm__ volatile ("mrc p15, 0, %0, c0, c0, 0" : "=r" (n));
    record->midr = n;
    record->id = Xil_In32(ACCEL+ACCEL_ID);
    record->config = Xil_In32(ACCEL+ACCEL_CONFIG);
#ifdef CORRUPT_WEIGHT
    record->corrupt_weight = 1;
#endif
    for (n = 0; n < 2u*RESULT_WORDS; n++) {
        uint32_t value = reference[n/RESULT_WORDS][n%RESULT_WORDS];
        sum += value;
        if (value >> 31)
            hang = 1;           /* a reference value could look like the pattern */
    }
    record->reference_sum = sum;
    Xil_DCacheFlushRange(RECORD_BASE, sizeof *record);

    n = dma_start(0) & dma_start(1);
    Xil_Out32(ACCEL+ACCEL_CONTROL, 2u);
    if (!n || record->id != 0x44444d41u)
        hang = 1;
    for (strategy = 0; strategy < STRATEGIES && !hang; strategy++) {
        results_as(strategy == UNCACHED ? SECTION_UNCACHED : SECTION_CACHED);
        if (strategy == OVERLAP)
            l2_prefetch(L2_PREFETCH_SEQUENTIAL);
        for (warm = 0; warm < 2 && !hang; warm++)
            for (n = 0; n < RUNS && !hang; n++, k++) {
                struct run *r = &record->run[k];
                execute(r, strategy, warm, k);
                hang = r->status >> 31;
                if (strategy == NONE)
                    unprotected_clean += r->stale == 0;
                else if (r->status != BOTH_DONE || r->mismatches || r->stale || r->sum != sum ||
                         r->received[0] != RESULT_WORDS*4u || r->received[1] != RESULT_WORDS*4u)
                    failed++;
            }
        l2_prefetch(L2_PREFETCH_BSP);
    }
    if (hang)
        failed += STRATEGIES*2*RUNS-k;
    else
        measure();
    record->failed_runs = failed;
    record->unprotected_clean = unprotected_clean;
    record->state = failed || unprotected_clean || record->micro_errors ? STATE_FAILED : STATE_PASSED;
    Xil_DCacheFlushRange(RECORD_BASE, sizeof *record);
    for (;;)
        __asm__ volatile ("wfi");
}
