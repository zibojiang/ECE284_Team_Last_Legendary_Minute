/* Cache handling for results written by a DMA. Zynq-7000: Cortex-A9, PL310 r3p2.
 *
 * Xil_DCacheInvalidateRange works after the DMA, line by line with an L2 sync
 * after each: 31 us for 32 KB, longer than the computation. Here the lines are
 * invalidated while the hardware computes:
 *   1. start the DMAs and the accelerator
 *   2. section_map(results, SECTION_DEVICE)
 *   3. cache_drop(results, bytes)
 *   4. wait until the DMA has finished
 *   5. section_map(results, SECTION_CACHED)      results are readable
 * Step 3 removes all lines loaded before. From step 2 on the CPU may not read
 * the section speculatively (Device memory), so no old value can return.
 *
 * Conditions: the results have a 1 MB section of their own, the CPU does not
 * touch them between steps 1 and 5, and no line of them is dirty in step 1 (it
 * could be written back over the results). cache_test.c tests this sequence on
 * the board.
 */
#ifndef CACHE_H
#define CACHE_H
#include <stdint.h>
#include "xpseudo_asm.h"                /* dsb(), isb() */

#define CACHE_LINE          32u
#define L2CC                0xf8f02000u
#define L2_CACHE_ID         0x000u
#define L2_SYNC             0x730u
#define L2_INVALIDATE_LINE  0x770u
#define L2_CLEAN_LINE       0x7b0u
#define L2_PREFETCH         0xf60u

/* 1 MB section descriptors, domain 15, full access, shareable. */
#define SECTION_CACHED      0x15de6u    /* L1 and L2 write-back, as the BSP maps DDR */
#define SECTION_UNCACHED    0x14de2u    /* Normal, non-cacheable */
#define SECTION_DEVICE      0x10de6u    /* Device, no speculative data access */

/* L2 prefetch settings for l2_prefetch(). Sequential: linefills of two lines,
 * and a read miss prefetches the line 8 ahead. PL310 errata: double linefill
 * is unsafe from r3p0 to r3p1-50rel0 (752271), prefetch offset 23 can cross a
 * 4 KB boundary (765569). The Zynq-7000 has r3p2 (L2_CACHE_ID 0x410000c8). */
#define L2_PREFETCH_BSP         0x00000000u
#define L2_PREFETCH_SEQUENTIAL  0x40000007u
#define L2_PREFETCH_MASK        0x4000001fu

extern uint32_t MMUTable[];             /* BSP translation table, 1 MB sections */

static inline void l2_write(uint32_t offset, uint32_t value)
{
    *(volatile uint32_t *)(L2CC+offset) = value;
}

/* PL310 line operations are atomic: one sync after the last is enough. */
static inline void l2_sync(void)
{
    l2_write(L2_SYNC, 0);
    while (*(volatile uint32_t *)(L2CC+L2_SYNC) & 1u)
        ;
    dsb();
}

/* Remove clean lines from L2 and L1. The section must be Device memory, or
 * nothing may read it meanwhile. The L1 operation of a line runs while its
 * slower L2 operation is in progress, so 32 KB take 25 us, not 48 us. */
static inline void cache_drop(uint32_t address, uint32_t bytes)
{
    uint32_t end = address+bytes;
    dsb();
    for (address &= ~(CACHE_LINE-1u); address < end; address += CACHE_LINE) {
        l2_write(L2_INVALIDATE_LINE, address);
        __asm__ volatile ("mcr p15, 0, %0, c7, c6, 1" : : "r" (address));   /* DCIMVAC */
    }
    l2_sync();
}

static inline void section_store(volatile uint32_t *entry, uint32_t value)
{
    *entry = value;
    dsb();
    __asm__ volatile ("mcr p15, 0, %0, c7, c10, 1" : : "r" (entry));        /* DCCMVAC */
    dsb();
    l2_write(L2_CLEAN_LINE, (uint32_t)entry & ~(CACHE_LINE-1u));
    l2_sync();
}

/* Change the attributes of the 1 MB section at address. The old entry leaves
 * the TLB before the new one becomes valid; nothing may access the section
 * meanwhile. */
static inline void section_map(uint32_t address, uint32_t attributes)
{
    volatile uint32_t *const entry = &MMUTable[address >> 20];
    uint32_t section = address & 0xfff00000u;
    section_store(entry, 0);
    __asm__ volatile ("mcr p15, 0, %0, c8, c7, 3" : : "r" (section));       /* TLBIMVAA */
    dsb();
    isb();
    section_store(entry, section | attributes);
    isb();
}

/* Global, performance only. */
static inline void l2_prefetch(uint32_t setting)
{
    volatile uint32_t *const control = (volatile uint32_t *)(L2CC+L2_PREFETCH);
    dsb();
    *control = (*control & ~L2_PREFETCH_MASK) | setting;
    l2_sync();
}

#endif
