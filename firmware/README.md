# Gate controller firmware

RUI3 sketch for the **RAK3172-T** on the relay board in `../hardware/`.
Joins as a LoRaWAN **Class C** device so it can receive downlinks at any time,
which is what makes on-demand gate opening possible.

| Pin | Function |
|---|---|
| `PB2` | Status LED — blinking while joining, steady once joined |
| `PA0` | Relay drive |

## Protocol

**Downlink commands** — byte 0 is the command:

| Byte | Command | Effect |
|---|---|---|
| `0x01` | PULSE | Relay high for `RELAY_PULSE_MS` (1 s), then low |
| `0x02` | ON | Relay high, held |
| `0x03` | OFF | Relay low, held |
| `0x04` | TOGGLE | Flips the held state |
| `0x05 <n>` | PULSE_CUSTOM | Relay high for `n × 100 ms` |
| `0x10` | STATUS | No relay action; triggers a status uplink |

**ACK uplink** (port 10), one byte, sent *after* the command has finished —
`0x01` pulse done, `0x02` ON done, `0x03` OFF done, `0xFF` unknown or
malformed command.

**Status uplink** (port 11), 7 bytes: relay state, pulse-in-progress, joined
flag, then uptime in seconds big-endian.

**Heartbeat** — a one-byte uplink on port 2 every 5 minutes, which is what the
network-side monitoring uses to decide a controller is alive.

## Design notes

**The ACK is sent when the action completes, not when the command arrives.**
A pulse is timed in `loop()` rather than with a blocking delay, and the ACK
goes out only once the relay has dropped again. The server can therefore tell a
tenant the gate actually operated, rather than merely that a packet was
received.

**Port 0 frames are ignored.** The network server sends MAC-only frames on
port 0; without the guard in `recvCallback()` those are read as application
commands and answer with a spurious `0xFF`, which looks like a malfunctioning
gate from the server side.

**Class C draws continuously**, so the board is mains-powered — see the
IRM-01-3.3 module in the hardware BOM. This is not a battery design.

## Per-device credentials

Every controller is its own ChirpStack device. Copy `secrets.h.example` to
`secrets.h`, fill in that unit's DevEUI, AppEUI and AppKey, and flash.
`secrets.h` is gitignored.

> **Generate the AppKey randomly in ChirpStack.** Do not derive it from the
> DevEUI and AppEUI — the DevEUI travels in clear in every join request, so a
> derived key can be reconstructed by anyone listening to the band.

## Building

Arduino IDE with the RAK RUI3 board package (`RAKwireless RUI STM32`), board
**WisDuo RAK3172-T Module**. No external libraries: `api.*` comes from RUI3.
