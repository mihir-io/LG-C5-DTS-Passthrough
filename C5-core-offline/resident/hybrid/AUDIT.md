# C5 audio module review

**Recommendation.** Keep the hardware-tested C module as the reference. The [offline comparison](README.md) demonstrates that six audio decisions can run entirely in safe Rust with integer inputs. The larger reliability questions concern who owns an input, how long that observation stays valid and when outstanding work finishes. Rewriting arithmetic alone cannot settle those questions.

## Scope and evidence

This review covers the [pinned upstream source](../../../upstream/README.md), the [C5 changes](../driver.patch), [output rules](../c5_output.h), and their interface with the [driver controller](../../supervisor/src/device/driver.rs) and [output verification](../../supervisor/src/output.rs). The reference project revision was `d1cdae7`. The recorded C5 uses a 64-bit ARM kernel `5.4.268-329.ptl4tv.5` and 32-bit ARM userspace. The host tests exercise a native C process and an emulated 64-bit ARM Linux process. They use no TV files, devices or kernel callbacks.

Three kinds of evidence have different limits.

* **Compared at runtime.** Pure C decisions, Rust decisions, the host ABI, the existing rules suite, selected captured statuses and concurrent calls on immutable data.
* **Read in the source.** Callback ordering, decoder lifetime checks, deferred work, registration cleanup, lease handling and the supervisor's ownership checks.
* **Still unmeasured.** Timing and completion of LG operations, overlap during a route change, callback draining on removal, kernel stack usage and live compatibility. The hybrid experiment has no loadable module.

## Decisions that can move

| Decision | What must be preserved | What the caller still owns |
| --- | --- | --- |
| Slot | HDMI words 0 and 1 and Optical words 4 and 5 identify slots 0 and 1. Other values return the no-slot sentinel. | Lifetime of the actual decoder |
| Route | A valid slot must be open and started. HDMI return accepts core and HD. Optical accepts only core. Reject mixed masks. | Determining the current output and selecting a supported source profile |
| Status | Event 5 pairs with core and event 7 with HD. The output and slot must agree. The initial HDMI state alone allows provisional selection. | Sampling both decoders and the event as one coherent observation |
| Unmute | Require the matching input class, port, mute request, open and started flags, owner and codec. | Whether any action is still appropriate when issued |
| Start | Retain full-width input values and require a recognized, open decoder. | Input identity and session validity |
| Property | Preserve known values. Apply the original mode and format rules only to the expected defaults. Test both sides of 192 kHz. | Supplying the current type, carrier and original property |

The first four functions are in [c5_output.h](../c5_output.h) and reuse [earc_probe.h](../../../upstream/kmod/target/aud-hal/earc_probe.h). The last two come directly from that upstream header. The [Rust policy](policy.rs) treats unrecognized owners as retired. The wire values remain private to the test ABI.

**Output capability is a separate decision.** The C rules see the same single HDMI return mask for direct ARC and eARC. Their decision alone cannot authorize HD on a particular receiver. The supervisor and EDID policy must continue to constrain direct ARC and Optical to DTS core. An accepted decoder event also does not establish that sound reached the receiver.

## Ownership and timing review

The [route source](../../../upstream/kmod/target/aud-hal/earc_route.c) is read together with the C5 diff. The diagram identifies where a snapshot is useful and where live state must still be managed.

```mermaid
flowchart TD
    A[Route observation] --> B[Owner and transport]
    B --> C[Status decision]
    D[Decoder state] --> C
    C --> E[Immediate result]
    A --> F[Pending work by slot]
    F --> G[Worker checks current input]
    D --> G
    G --> H[Format subscription or mute request]
    H --> I[Completion or later callback]
    J[Session cleanup] --> K[Stop producers and worker]
    K --> L[Release subscriptions and registrations]
    I -. lifetime must be known .-> L
```

### 1. Distinguish a decoder slot from a session

The C5 diff stores transport and slot together in one atomic route word. A route change on the selected slot can retire ownership. A change concerning a different slot should leave the current owner intact. The initial value 2 and the retired value 3 both have no slot, but only the initial state permits a provisional HDMI status. The matrix tests these distinctions and both decoder orders.

The atomic word keeps the two fields together. The route and LG's separate codec and started fields are sampled at different times. The same numeric slot can later belong to a different stream. No comparison over fixed values can establish that those observations came from one stream. A future integration should carry an input identity or generation through delayed work and discard decisions when ownership has changed. A stale event immediately after a slot is reused is the most useful next test.

### 2. Keep immediate decisions bounded

The current callback path needs an immediate local result. The test functions take only integers, allocate nothing, and have no waits, logging, callbacks or mutable global state. An RPC to the supervisor would introduce additional scheduling and lifetime dependencies. Linux documents the concurrency and execution restrictions for [probe handlers](https://docs.kernel.org/trace/kprobes.html#kprobes-features-and-limitations).

The code that reads LG-owned memory, manages callbacks and performs kernel operations remains outside the Rust policy. A Rust declaration by itself cannot establish the validity, lifetime or alignment of an external object. Keep that boundary narrow and avoid passing live kernel references into the decision code.

### 3. Account for deferred work and callbacks

The worker `window_thread` polls pending format and mute bits on a 100 ms tick. Several requests for the same slot can collapse into one bit. This describes pending work rather than an event history. The tick is not a bound on completion time.

`format_subscribe` reads the input identity under the decoder lock and manages the subscription outside that lock. `format_changed` checks the current input identity, codec, open and started flags under the lock. The latter also invokes LG operations while holding the lock. Source inspection cannot establish a maximum wait or prove how LG handles a callback already in progress.

`input_unmute` rechecks input and route eligibility under the decoder lock, releases the lock, then issues the request. Eligibility can be established only for the observed state. Check delayed completion, a replacement input on the same slot and a route change between observation and completion before extending this into an unattended service. Preserve a distinction between an action being requested and its success being observed.

### 4. Preserve ownership during startup and shutdown

The session uses registration flags and a common `passthrough_cleanup` path for partial startup and normal release. Cleanup stops selected producers before joining the worker, deregisters the application lease, unsubscribes both decoder slots, then releases the remaining registrations and conditionally restores state owned by the session. The [lease implementation](../../../upstream/kmod/core/lease.h) also tracks a separate application owner. The Rust controller checks session identity and requires no active application route before its usual removal path.

The source shows an order of calls. It does not prove that vendor unregistration waits for every outstanding callback, that a blocked operation always returns, or that all state is restored after a failure. Keep the tested ownership checks. Before hardware integration, test partial startup, repeated release, outstanding work and an owner change during shutdown against explicit expected outcomes. Treat unknown completion as unknown.

### 5. Separate diagnostics from availability

The C5 diff increases accepted-status logging from five to 32 entries. Audio can continue after the last printed event. A bounded verifier may then lack evidence for a later transition. A permanent service needs a way to distinguish a missing observation from a failed output, including sequence, owner, output and dropped-observation information. Human-readable log formatting and policy history belong outside time-critical callbacks.

The replay illustrates this limitation. It can reconstruct a slot but cannot always tell its previous transport. Both transport candidates explain 22 of 32 unique records. Retain the full ownership state in future recordings.

## Cppcheck

[review.sh](review.sh) uses C11 and the Unix 64-bit model with style, performance and portability diagnostics. It checks the original translation unit, a temporary C5 version and three test sources. The comparison normalizes file paths and line numbers, preserving diagnostic text and counts. The pinned copy is unchanged.

| Cppcheck 2.19.0 diagnostic | Upstream | C5 | Interpretation |
| --- | ---: | ---: | --- |
| `variableScope` | 9 | 9 | Narrow local declaration scope when editing these functions. |
| `shadowVariable` | 7 | 7 | Distinct names would make nested calculations easier to follow. |
| `constParameterCallback` | 3 | 3 | Check the callback contract before changing a parameter type. |
| `clarifyCalculation` | 1 | 1 | Parentheses would make the condition in [earc_decode.h](../../../upstream/kmod/target/aud-hal/earc_decode.h#L198) clearer. |
| `unreadVariable` | 1 | 1 | The initial `next` value in [earc_hdmi.h](../../../upstream/kmod/target/aud-hal/earc_hdmi.h#L817) is overwritten before use. |

The driver messages were identical after normalization. The harness included 12 style notes from shared upstream headers. No error, performance or portability diagnostics were reported in these runs. Cppcheck used a source model and did not build the LG kernel. None of these style notes explains the earlier HDMI audio interruptions.

## Recommendation for the next iteration

Keep the tested integer boundary as an offline reference. Prioritize state identity, callback completion and lossless diagnostic evidence ahead of moving more code. The larger [decoder analysis](../../../upstream/kmod/target/aud-hal/earc_decode.h) and [HDMI analysis](../../../upstream/kmod/target/aud-hal/earc_hdmi.h) components mix calculations with target-specific assumptions. Any later migration needs independent reference data and explicit bounds for its inputs. The [platform definitions](../../../upstream/kmod/platform/linux-5.4-6.12.h) and [module interface](../../../upstream/kmod/core/module.h) remain specific to the kernel build.

The six functions are suitable for further integration work. Their equivalence does not quantify the change in crash risk. No live replacement, boot service or firmware compatibility claim follows from this audit.
