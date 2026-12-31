/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef USBB_TEMPO_SYNC_H
#define USBB_TEMPO_SYNC_H

#include "c850.h"

#define TEMPO_REF_BPM_MASK 0x3FFFu /* BPM x 25 */
#define TEMPO_REF_BUSY     0x4000u
#define TEMPO_REF_GRANTED  0x8000u
#define TEMPO_REF_ROLE     (TEMPO_REF_BUSY | TEMPO_REF_GRANTED)
#define TEMPO_REF_MASTER   TEMPO_REF_ROLE /* the 24-byte exchange */
#define TEMPO_REF_SUPPORTED 0x10000u /* local flag, never sent on the wire */
#define TEMPO_REF_BEAT_CONTROL 0x20000u
#define TEMPO_REF_REVISION 0x40000u
#define TEMPO_REF_OFFER_BEAT 0x80000u /* an offered follower role is Beat Sync */
#define TEMPO_REF_MASTER_NUDGE 0x100000u /* master nudged its jog rim: drop to Tempo Sync */

#define TEMPO_FLAGS_REQUESTED 1u
#define TEMPO_FLAGS_BEAT_SYNC 2u
#define TEMPO_FLAGS_FOLLOWING 4u
#define TEMPO_FLAGS_PLAYING 8u
#define TEMPO_FLAGS_CLAIM 16u /* BEAT SELECT + MASTER TEMPO: this deck wants to be the master */
#define TEMPO_FLAGS_YIELD 32u /* the same on the master: another deck is to be the master */
#define TEMPO_FLAGS_NUDGE 64u /* master jog rim nudged: followers drop to Tempo Sync */
#define USBB_LOADED_TRACK C850_U16(0x0C7F6484) /* USB track number */

void usbb_tempo_tick(int mounted, u32 reference, u32 peer_phase);
void usbb_quantized_play_tick(int source_ready);
unsigned usbb_tempo_requested(void);
unsigned usbb_tempo_flags(void);
u32 usbb_tempo_reference(u32 *peer_phase);
const char *usbb_tempo_status(void);
u32 usbb_sync_bpm(void);
int usbb_sync_pitch(u32 bpm100, s32 *pitch);
u32 usbb_playing_bpm100(u32 base);

#endif
