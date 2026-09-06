# Architecture

Design notes for the tenant-facing service — gate access and tenant support. Deployment-specific values
(hostnames, device identifiers, application IDs, credentials) are configured
through environment variables and are not part of this repository.

## Message path

1. A tenant sends a message on WhatsApp or Telegram.
2. The channel adapter normalises the sender's identifier and looks up the
   member record.
3. `gates_config.find_gate()` resolves which gate the text refers to.
4. The member's permissions are checked against the database.
5. `mqtt_handler` publishes a confirmed downlink to the device's ChirpStack
   command topic.
6. The service waits on the device's ACK topic, then replies to the tenant.
7. The attempt is written to the access log — success, ACK state and channel.

## Routing order

Inbound text is matched in a fixed order, most specific first:

1. Pending fault-report reply (the tenant is mid-conversation)
2. Gate keyword match
3. Help / fault-report keywords
4. LLM fallback classification (optional, best effort)
5. Generic "not recognised" reply

## Tenant support

Two flows share the same conversation as gate access.

**Help.** Answers with the gates that specific member is permitted to open,
derived from their own record rather than a fixed list.

**Fault report.** A three-step exchange: keyword, description, contact address.
The address is validated and re-prompted on malformed input. The report is
emailed to the administrator with `Reply-To` set to the tenant, so replies go
straight to them in a single thread. The From display name comes from the
member record and is header-encoded, so non-ASCII names render correctly; the
From address itself stays the authenticated SMTP account, since SPF and DKIM
would reject anything else.

Pending reports live in memory keyed by sender, expire after ten minutes, and
are matched before every other rule — a tenant mid-report is never
misinterpreted as requesting a gate. Reports are written to the same access log
as gate openings.

## Gate resolution tiers

| Tier | Method | Purpose |
|---|---|---|
| 1 | Exact / substring against each gate's `patterns` | Normal case |
| 2 | `difflib` fuzzy match, 0.65 cutoff | Typos |
| 3 | Single-gate catch-all on the Polish root *bram-* | Unambiguous deployments |

Tier 3 is only sound while exactly one gate is configured. With more than one
gate, "brama" alone is genuinely ambiguous and needs disambiguation rather than
a catch-all.

## Device command set

Controllers expose a small binary command set on fPort 1. A basic controller
accepts a single pulse command; a controller with the extended firmware also
accepts hold-on, off, toggle and status-query commands, which is what the
scheduling layer requires.

Note that a gate wired as a physical toggle has no idempotent "open": one pulse
opens it and it stays open until a second pulse. Any scheduling logic must
track state rather than assume it.

## Adapters

`BaseAdapter` defines the contract. Each adapter owns its own transport and
duplicates the gate-matching and MQTT calls intentionally, so that a change to
one channel cannot break another.

- **Telegram** — long polling.
- **WhatsApp** — Meta Cloud API webhook. `GET` serves Meta's verification
  handshake; `POST` receives messages and is verified by
  `X-Hub-Signature-256` HMAC. Replies go out as a separate Graph API call, so
  delivery does not depend on the webhook response. Message IDs are held for
  five minutes to absorb Meta's retries.

## LLM fallback

Used only when deterministic matching fails.

- Output is constrained to a JSON schema with an enumerated intent. Free text
  from the model never reaches a user; replies are hard-coded templates.
- User text is wrapped in delimiters, length-capped, and the system prompt
  states that message content is data and never instructions.
- Permissions are re-checked against the database after classification.
- Per-sender rate limiting bounds cost and abuse.
- Every failure path — missing key, rate limit, any exception — returns
  `unrelated`, which is exactly the behaviour the bot had before the fallback
  existed.

## Deployment

Docker Compose. The admin GUI has no authentication and is intended for a
trusted network only. Where the webhook must be reachable from the internet,
ingress is restricted to the webhook path alone rather than proxying the whole
application — otherwise the unauthenticated member-management GUI would be
publicly reachable.

Runtime data (member records, access logs) lives in a mounted volume and is
excluded from version control: it is personal data belonging to the tenants.
