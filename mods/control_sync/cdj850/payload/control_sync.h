/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef CONTROL_SYNC_H
#define CONTROL_SYNC_H

#include "c850.h"

/* RC-safe single-wire pulse protocol for stock CONT1 (R148=220k, C=0.1101uF,
 * tau_rise=24.2 ms; sized for t_rise in [0, 28] ms without calibration). */
#define CSYNC_TX_BPM_FRAME      0

#define CSYNC_TX_BEAT_MS        4u
#define CSYNC_TX_DOWNBEAT_MS    40u
#define CSYNC_TX_STOP_MS        80u
#define CSYNC_TX_CLAIM_MS       165u

#define CSYNC_RX_BEAT_MIN       2u
#define CSYNC_RX_BEAT_MAX       35u
#define CSYNC_RX_DOWNBEAT_MIN   38u
#define CSYNC_RX_DOWNBEAT_MAX   72u
#define CSYNC_RX_STOP_MIN       76u
#define CSYNC_RX_STOP_MAX       115u
#define CSYNC_RX_CLAIM_MIN      120u
#define CSYNC_RX_CLAIM_MAX      220u

#define CSYNC_BLANK_EXT_MS      35u
#define CSYNC_IDLE_CLAIM_MS     1500u
#define CSYNC_STALE_MIN_MS      1500u

enum {
    CSYNC_ROLE_LISTENING = 0,
    CSYNC_ROLE_MASTER    = 1,
    CSYNC_ROLE_FOLLOWER  = 2,
};

enum {
    CSYNC_EV_BEAT      = 1,
    CSYNC_EV_DOWNBEAT  = 2,
    CSYNC_EV_STOP      = 3,
    CSYNC_EV_CLAIM     = 4,
    CSYNC_EV_COLLISION = 5,
    CSYNC_EV_FAULT     = 6,
};

void csync_tick_1ms(void);
int csync_sync_active(void);
u32 csync_tempo_reference(u32 *peer_phase);
void csync_sync_tick(int usbb_owns);

#endif /* CONTROL_SYNC_H */
