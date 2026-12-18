// SPDX-License-Identifier: GPL-2.0-only
#include "core.h"

enum {
    HDMI_DTS = 4, PUBLIC_DTS = 48, HDMI1_PORT = 3, ADEC_HDMI1 = 8,
    EARC_ONLY = 0x20, DSP_DTS = 5, ES_MODE = 1, DTS_TYPE_I = 11,
    RATE = 48000,
    /* Renderer to mixer, mixer to eARC, owned gain to bypass, no PCM feed
     * to that sink, HDMI to decoder and decoder to renderer. */
    VERIFIED_GRAPH = 63
};

/* Little-endian IEC 61937. The core payload is byte-swapped within each word.
 * Narrow to 512 samples, 1024 payload bytes and 48 kHz.
 * This checks framing. The test harness separately pins the entire payload.
 */
word c5_core_packet(const unsigned char *b, word len)
{
    if (!b || len != 2048 || b[0] != 0x72 || b[1] != 0xf8 ||
        b[2] != 0x1f || b[3] != 0x4e || b[4] != DTS_TYPE_I || b[5] ||
        b[6] || b[7] != 0x20 || b[8] != 0xfe || b[9] != 0x7f ||
        b[10] != 0x01 || b[11] != 0x80)
        return 0;
    if (((b[13] & 1u) << 6 | b[12] >> 2) != 15 ||
        ((b[12] & 3u) << 12 | (word)b[15] << 4 | b[14] >> 4) != 1023 ||
        ((b[17] >> 2) & 15u) != 13)
        return 0;
    for (word i = 1032; i != len; ++i)
        if (b[i]) return 0;
    return 1;
}

/* While testing, do not forward a DTS-session event to the stock format
 * handler. Its label table contains no DTS, and it can unmute internally.
 * No guessed mapping to AC-3, PCM, DTS-HD or the placeholder label. */
word c5_status_allowed(const struct session *s, word output, word event)
{
    if (output != 3) return 1; /* leave unrelated outputs alone */
    return s->phase == IDLE && event <= 4;
}

static word expired(const struct session *s, word now)
{
    return (s->event_seq && (now < s->event_ms || now-s->event_ms > MAX_AGE_MS)) ||
           now < s->checked_ms || now - s->begin_ms >= WINDOW_MS ||
           now - s->last_ms > MAX_GAP_MS;
}

/* Poll independently of audio events. A polling loop is simulated in the
 * offline tests. There is no TV timer or watchdog installed by this code. */
word c5_poll(struct session *s, word now)
{
    if (s->phase == IDLE || s->phase == CLOSED) return STOCK;
    if (!expired(s, now)) {
        s->checked_ms = now;
        return HOLD_MUTED;
    }
    s->phase = CLOSED;
    return RESTORE;
}

static word reject(struct session *s, struct plan *p, word why)
{
    p->reason = why;
    if (s->phase != IDLE && s->phase != CLOSED) {
        s->phase = CLOSED;
        return p->action = RESTORE;
    }
    return p->action = STOCK;
}

/* The status packet itself carries no graph, stream identity or current
 * transmitter information. The separate input sample must still match. */
word c5_active_path(const struct session *s, const struct sample *v)
{
    return (s->phase==CONFIGURED || s->phase==MEASURING) &&
        v->epoch==s->epoch && v->flags==REQUIRED_FLAGS &&
        v->adec==s->adec && v->dsp_owner==s->adec && v->selected_adec==s->adec &&
        v->dsp_uid==s->uid && v->decoder_uid==s->decoder_uid &&
        v->adec_open==1 && v->adec_started==1 && v->connection==ADEC_HDMI1 &&
        v->port==HDMI1_PORT && v->public_codec==PUBLIC_DTS &&
        v->hdmi_type==HDMI_DTS && v->hz==RATE && v->channels==2 &&
        v->output_mask==EARC_ONLY && v->speed==1000 && v->mix<=1 &&
        v->graph==VERIFIED_GRAPH && v->dsp_started==1 && v->dsp_codec==DSP_DTS &&
        v->dsp_mode==ES_MODE && v->data_drop_mode==1 && !v->drop && !v->output_drop &&
        v->es_type==DTS_TYPE_I && v->source_frames>=s->frames && v->source_frames<=384000 &&
        v->es_in>=s->es_in && v->irq>=s->irq;
}

word c5_step(struct session *s, const struct sample *v, struct plan *p,
             const unsigned char *packet, word length)
{
    *p = (struct plan){0};
    if (v->event == END || s->phase == CLOSED)
        return reject(s, p, STOP);
    /* The flags describe observations, not values to force. The runtime
     * PCM fallback tuple and the user's Pass Through preference differ. */
    if (v->flags != REQUIRED_FLAGS || !v->epoch || !v->dsp_uid || v->adec > 1 ||
        v->selected_adec != v->adec || v->dsp_owner != v->adec ||
        v->port != HDMI1_PORT || v->connection != ADEC_HDMI1 ||
        v->adec_open != 1 || v->output_mask != EARC_ONLY || v->mix > 1 ||
        v->speed != 1000)
        return reject(s, p, SCOPE);
    if (v->public_codec != PUBLIC_DTS || v->hdmi_type != HDMI_DTS ||
        v->hz != RATE || v->channels != 2 || !v->source_frames ||
        v->source_frames > 384000 || !c5_core_packet(packet, length))
        return reject(s, p, SIGNAL);
    if (v->observed_ms > v->clock_ms || v->clock_ms - v->observed_ms > MAX_AGE_MS)
        return reject(s, p, EXPIRED);
    if (s->phase == IDLE) {
        /* This is the codec request, not a poll of the last failed ADEC.
         * Do not let a remembered DTS input retry the same session. */
        if (v->event != DECODER || v->adec_started || v->dsp_started || v->decoder_uid)
            return reject(s, p, ORDER);
        *s = (struct session){.phase=ACCEPTED, .epoch=v->epoch, .adec=v->adec,
              .uid=v->dsp_uid, .begin_ms=v->clock_ms, .last_ms=v->clock_ms,
              .frames=v->source_frames, .last_observed=v->observed_ms,
              .checked_ms=v->clock_ms};
        return p->action = ACCEPT_CORE;
    }
    if (s->epoch != v->epoch || s->adec != v->adec || s->uid != v->dsp_uid)
        return reject(s, p, OWNER);
    if (expired(s, v->clock_ms) || v->source_frames < s->frames ||
        v->observed_ms < s->last_observed)
        return reject(s, p, EXPIRED);
    if (v->adec_started != 1)
        return reject(s, p, ORDER);
    if (!v->decoder_uid || v->decoder_uid == v->dsp_uid ||
        (s->decoder_uid && v->decoder_uid != s->decoder_uid))
        return reject(s, p, OWNER);
    s->checked_ms = s->last_ms = v->clock_ms;
    s->last_observed = v->observed_ms;
    if (v->event == OUTPUT && s->phase == ACCEPTED) {
        /* A new transcode or existing bypass is not the observed fallback. */
        if (v->original_format != 0 || v->original_bypass != 0)
            return reject(s, p, SCOPE);
        s->phase = ROUTED;
        s->decoder_uid = v->decoder_uid;
        s->frames = v->source_frames;
        p->route_codec = 0; /* Neutral route argument, not the DSP codec. */
        p->bypass = 1;
        p->mix = v->mix;
        return p->action = REQUEST_BYPASS;
    }
    if (v->graph != VERIFIED_GRAPH)
        return reject(s, p, GRAPH_INVALID);
    if (v->event == GRAPH && s->phase == ROUTED) {
        if (v->dsp_started || v->drop != 1 || v->output_drop != 1 ||
            v->data_drop_mode != 1 || v->dsp_codec != 0 ||
            v->dsp_mode != ES_MODE)
            return reject(s, p, DSP_INVALID);
        s->phase = CONFIGURED;
        s->frames = v->source_frames;
        /* Compare the first progress report to the handoff snapshot. */
        s->es_in = v->es_in;
        s->irq = v->irq;
        p->dsp_codec = DSP_DTS;
        p->dsp_mode = ES_MODE;
        p->data_drop_mode = 1;
        return p->action = PREPARE_DSP;
    }
    if (v->event != PROGRESS || (s->phase != CONFIGURED && s->phase != MEASURING))
        return reject(s, p, ORDER);
    if (v->source_frames <= s->frames || v->es_in <= s->es_in || v->irq <= s->irq)
        return reject(s, p, STALL);
    if (!c5_active_path(s,v)) return reject(s,p,DSP_INVALID);
    s->frames = v->source_frames;
    s->es_in = v->es_in;
    s->irq = v->irq;
    s->phase = MEASURING;
    /* A single early notification may precede the first counter sample. */
    if (s->event_seq) {
        if (v->observed_ms < s->event_ms) return reject(s,p,EXPIRED);
        s->candidate = 1;
        return reject(s,p,CORE_OBSERVED);
    }
    /* Even a progressing parser is not proof of a DTS output event. */
    return p->action = HOLD_MUTED;
}
