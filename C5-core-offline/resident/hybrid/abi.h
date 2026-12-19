/* SPDX-License-Identifier: GPL-2.0-only */
/* Test ABI v1. Integer snapshots only. No pointers cross into the Rust object. */
#ifndef C5_AUDIO_TEST_ABI_H
#define C5_AUDIO_TEST_ABI_H

#include <stdint.h>

uint32_t c5_audio_v1_slot(uint32_t word);
uint32_t c5_audio_v1_route(uint64_t index, uint32_t mask, uint32_t codec,
                           uint8_t open, uint8_t started);
int32_t c5_audio_v1_status(uint32_t event, uint32_t output, uint32_t word,
                           uint32_t codec0, uint32_t codec1, uint8_t started0,
                           uint8_t started1);
int32_t c5_audio_v1_unmute(uint64_t input, uint64_t port, uint64_t mute,
                           uint32_t word, uint32_t codec, uint8_t open, uint8_t started);
int32_t c5_audio_v1_start(uint64_t index, uint32_t codec, uint8_t open,
                          uint64_t input_codec);
uint32_t c5_audio_v1_property(uint32_t kind, uint32_t hz, int32_t mode_property,
                              uint32_t original);
#endif
