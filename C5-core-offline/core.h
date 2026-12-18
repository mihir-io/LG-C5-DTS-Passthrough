/* SPDX-License-Identifier: GPL-2.0-only */
/* Offline decision engine for OLED77C5PUA.DUSQLJR 33.31.69.
 * Fixed-width value records only. No live pointers, IO, global gate or unmute.
 * The caller supplies a coherent, validated snapshot for each decision.
 */
#ifndef C5_CORE_H
#define C5_CORE_H
typedef unsigned int word;
_Static_assert(sizeof(word) == 4, "32 bit words required");

enum phase { IDLE, ACCEPTED, ROUTED, CONFIGURED, MEASURING, CLOSED };
enum event { DECODER, OUTPUT, GRAPH, PROGRESS, END };
enum action { STOCK, ACCEPT_CORE, REQUEST_BYPASS, PREPARE_DSP, HOLD_MUTED, RESTORE };
enum limits { WINDOW_MS = 8000, MAX_AGE_MS = 250, MAX_GAP_MS = 1500 };
enum reason { OK, SCOPE, SIGNAL, EXPIRED, OWNER, ORDER, GRAPH_INVALID, DSP_INVALID, STALL, STOP, CORE_OBSERVED };
enum flags {
    PROFILE_VALID = 1, SELECTED_HDMI1 = 2, INPUT_BITSTREAM = 4, LINK_UP = 8,
    AUDIO_DATA = 16, EARC2_ACTIVE = 32, SINK_DTS = 64, PASS_THROUGH_SELECTED = 128,
    ISOLATED_OUTPUT = 256, RECEIVER_MUTED = 512, RENDERER_MUTED = 1024,
    FRESH_SOURCE = 2048, /* Independent running transmitter, not just retained HDMI status. */
    OWNED = 4096, RECOVERY_ARMED = 8192,
    REQUIRED_FLAGS = PROFILE_VALID | SELECTED_HDMI1 | INPUT_BITSTREAM |
        LINK_UP | AUDIO_DATA | EARC2_ACTIVE | SINK_DTS | PASS_THROUGH_SELECTED |
        ISOLATED_OUTPUT | RECEIVER_MUTED | RENDERER_MUTED | FRESH_SOURCE |
        OWNED | RECOVERY_ARMED
};

/* The only source fixture is the verified Stage 2 DTS type-I test. */
struct sample {
    word event, flags, clock_ms, observed_ms, epoch, source_frames;
    word selected_adec, adec, adec_open, adec_started, connection, public_codec;
    word hdmi_type, hz, channels, port, dsp_owner, dsp_uid, output_mask, mix;
    word graph, dsp_started, dsp_codec, dsp_mode, drop, es_type, es_in, irq;
    word speed, original_format, original_bypass;
    word decoder_uid, data_drop_mode, output_drop;
};
struct session {
    word phase, epoch, adec, uid, begin_ms, last_ms, frames, es_in, irq, decoder_uid;
    word event_seq, event_ms, last_observed, candidate, checked_ms;
};
struct plan {
    word action, reason, route_codec, bypass, mix, dsp_codec, dsp_mode, data_drop_mode;
};
word c5_core_packet(const unsigned char *b, word len);
word c5_active_path(const struct session *s, const struct sample *v);
word c5_poll(struct session *s, word now);
word c5_status_allowed(const struct session *s, word output, word event);
word c5_step(struct session *s, const struct sample *v, struct plan *p,
             const unsigned char *packet, word length);
#endif
