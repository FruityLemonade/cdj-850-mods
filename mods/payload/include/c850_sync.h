/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef C850_SYNC_H
#define C850_SYNC_H

#include "c850.h"

#define PHASE_BEAT         1024u
#define PHASE_BAR          (4u * PHASE_BEAT)
#define PHASE_MASK         (PHASE_BAR - 1u)
#define PHASE_MAX_AGE_MS   160u

#define TEMPO_REF_BPM_MASK     0x3FFFu /* BPM x 25 */
#define TEMPO_REF_BUSY         0x4000u
#define TEMPO_REF_GRANTED      0x8000u
#define TEMPO_REF_ROLE         (TEMPO_REF_BUSY | TEMPO_REF_GRANTED)
#define TEMPO_REF_MASTER       TEMPO_REF_ROLE /* the 24-byte exchange */
#define TEMPO_REF_SUPPORTED    0x10000u /* local flag, never sent on the wire */
#define TEMPO_REF_BEAT_CONTROL 0x20000u
#define TEMPO_REF_REVISION     0x40000u

#define TEMPO_FLAGS_REQUESTED  1u
#define TEMPO_FLAGS_BEAT_SYNC  2u
#define TEMPO_FLAGS_FOLLOWING  4u
#define TEMPO_FLAGS_PLAYING    8u
#define USBB_LOADED_TRACK      C850_U16(0x0C7F6484) /* USB track number */

/* Shared phase meter (mods/payload/common/c850_phase_meter.c). */
u32 usbb_phase_sample(u32 *bpm100);
u32 usbb_beat_clock(void);
u32 usbb_grid_clock(void);
u32 usbb_grid_bpm100(void);
int usbb_grid_snap_delta(u32 pos, u32 phase, s32 *delta);
int c850_grid_next_beat(u32 cur_ms, u32 *next_ms, int *is_downbeat, u32 *duration_ms);
int c850_grid_beat_at_or_after(u32 ms, u32 *beat_ms, int *is_downbeat);
int usbb_phase_active(void);
void usbb_phase_display(u32 *regs, u32 *sp);
void usbb_phase_tx(void);
void c850_phase_pass_reset(void);

/* Shared tempo/beat sync engine (mods/payload/common/c850_tempo_sync.c). */
void usbb_tempo_tick(int mounted, u32 reference, u32 peer_phase);
void usbb_quantized_play_tick(int source_ready);
unsigned usbb_tempo_requested(void);
unsigned usbb_tempo_flags(void);
const char *usbb_tempo_status(void);
u32 usbb_playing_bpm100(u32 base);
s32 usbb_tempo_pitch(u32 command, u32 a, u32 b);
void usbb_tempo_display(u32 *regs, u32 *sp);

/* Active transport seam (usbb_link takes priority over control_sync). */
u32 c850_sync_reference(u32 *peer_phase);
u32 c850_sync_phase_peer(void);

/* Weak provider hooks (default stubs in c850_tempo_sync.c). */
int usbb_sync_active(void);
int usbb_sync_ready(void);
u32 usbb_tempo_reference(u32 *peer_phase);
void usbb_sync_publish_local(u32 now, u32 clock, u32 bpm, u32 flags, u16 track);

int csync_sync_active(void);
u32 csync_tempo_reference(u32 *peer_phase);
void csync_sync_tick(int usbb_owns);

#endif /* C850_SYNC_H */
