# Burst Mode

## Burst Mode Enabled
If enabled by setting the parameter `allow_burst=True`, up to `calls` calls
fire immediately per window.

Each window opens with the limiter's **first call** and releases exactly
`period` seconds later; further calls wait for the next window. Because
every window is anchored to its own first call, back-to-back bursts cannot
overlap: a new window can never open before the previous window's calls
have aged out of any rolling `period`-length interval.

> **Edge case:** a caller that deliberately saves its quota until the
> *end* of a window (calling once early to open the window, then the rest
> just before release) can still place up to 2x `calls` within one rolling
> `period`. If you need a strict "never more than `calls` in any
> `period`-length interval" guarantee, use drip mode instead.

![Burst](assets/call-limiter-burst.gif)

## Burst Mode Disabled (Drip)
If disabled by setting the parameter `allow_burst=False`, calls are spaced
evenly `period / calls` apart throughout the period.

The rate never exceeds the configured rate in any window. Scheduler jitter
or stalled threads only delay calls — nothing is dropped — but sustained
lateness reduces the effective rate proportionally to the lateness. Lost
throughput is not repaid, so bursts are never manufactured.

![Drip](assets/call-limiter-drip.gif)