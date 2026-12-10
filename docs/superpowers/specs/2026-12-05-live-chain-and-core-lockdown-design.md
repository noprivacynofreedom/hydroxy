# Live chain monitor, core lockdown and proof: design (draft for approval)

Status: draft, revised 2026-12-07 to passive-first. Nothing on the owner's PC has changed. Not committed.

## Intent
1. Show every step of the route, live: connection, encryption, health and leaks, in plain words.
2. If the route drops, cut the internet until the whole chain is confirmed safe again.
3. Prove encryption per hop, and end to end as far as this PC can prove it.
4. Force the core's own traffic through the tunnel, with nothing it can use to reach the internet directly.
5. Monitor by default without adding any traffic. Any check that sends traffic is off until the owner starts it, and shows a red warning first (section E).

## What was checked (2026-12-05)
- **Core allowed out to any address.** `tun/src/runner.rs:90`: the core program is added to `plan.programs`, and `wfp.rs:192` permits each listed program with no destination condition. So a core bug, or any direct connection the core makes, can leave by the normal route, bypassing the tunnel. This is the leak path behind your question.
- **Direct-list programs are also allowed to any address.** That is intended (they bypass the tunnel), but the map should say so.
- **Tunnel adapter allowed.** `wfp.rs:197`: traffic into the adapter is permitted. That is correct: the adapter feeds the route.
- **DNS blocked outside the tunnel** (`wfp.rs:202`).
- **Route down keeps blocking** (`runner.rs:232`). Good.
- **Kill switch in the app is state only** (`killswitch.py`). The enforcement is the TUN service's WFP rules.
- **No per-hop health or handshake check** feeds the map yet. "Encryption not proven" is hard-coded for the first hop.
- **Existing active checks.** The Hop test buttons (Ping, Handshake), the MTU check, the Strict Mode node pre-flight, and the roadmap's per-route "auto ping every 5 s" all send traffic. They must follow section E.

## Changes proposed

### A. Restrict the core (first, highest value)
- Replace "core may talk to any address" with: core may reach only the route's endpoint addresses and ports (the WireGuard/Shadowsocks server of the first hop), plus loopback to the app.
- Everything else from the core is blocked by the catch-all rule.
- Test: with the route up, the core connects to its endpoint. Attempt a direct connection from the core to a public address: must fail.

### B. Passive chain monitor in the TUN service (no added traffic)
- Reads local state only, about every 1–2 s. Sends nothing.
- Sources: WireGuard latest-handshake time (`wg show`, may need admin; to verify), tunnel adapter up/down, WFP block state, byte counters on the tunnel adapter, open TCP connection to the Pi or Oracle (SSH or Shadowsocks).
- Per-hop states:
  - `up`: adapter and socket present.
  - `keyed`: handshake within 3 minutes.
  - `stale`: handshake older than 3 minutes. Ambiguous: the tunnel may be idle or dead. WireGuard only handshakes when there is traffic.
  - `down`: adapter or socket gone, or service fault.
- Kill the internet (keep the catch-all block, state `route-down`) when:
  - the adapter or service goes `down`, or
  - the app tries to send and the handshake stays `stale`. The app's own attempt is the signal, so no probe is needed.
- Reopen only after 3 consecutive good readings (hysteresis).
- An idle tunnel shows `stale (idle)`, not `dead`. A hop that dies while idle is detected at the next real attempt, not sooner.

### C. Proof of encryption (passive)
- Per hop: WireGuard handshake fresh within 3 minutes (`keyed`), and the endpoint connection is the tunnel's UDP port only (checked from the connection table, not the payload).
- What passive proof covers: a recent key exchange with the endpoint. It does not prove the exit identity.
- Exit identity: shown as `not verified (passive)` until the owner runs the on-demand exit check (section E), which carries a red warning.
- The app must say exactly what each proof covers. It will not say "encrypted end to end" unless every hop is `keyed` and the exit has been verified by an on-demand check in this session.

### D. Live UI
- One row per hop: VPN ENTRY NODE, intermediate hops, VPN EXIT NODE (generic names, done).
- Each row shows, from passive data only: connection (`up`/`down`), last handshake age (for example "12 s ago"), encryption (`keyed`/`stale`), exit (`not verified`), and what it means in plain words.
- No latency or loss figures by default. Those need a probe (section E). The row says "not measured (passive mode)".
- A "Points of weakness" list: unverified exit, direct-list apps, DNS not tested, core bypass if A is not built, stale handshake while idle.
- Mode text fixed to match the mode actually selected (the "Neither" text bug).

### E. On-demand active checks (behind red warnings)
Nothing in this section runs on a timer, on startup, or in the background. Each check runs only when the owner presses its button, once per press.

Every button that sends traffic shows a red warning under the button, or in a popup opened by it, before anything is sent. The warning must name the action and its consequences, and the owner must confirm each press.

Warning text by check (red, shown before the confirm button):

- **Exit IP check** (sends a request to an outside web service):
  - Sends: one web request to a third-party site.
  - Consequences: the site, and anyone who can read its logs, learns that your exit address made a request at this time, and that the request came from a Hydroxy route.
  - Vectors: the site logs your exit address; it can be correlated with other traffic at the same time; if the core is not yet restricted (step A), a failed or misrouted request can go out from your home address.
  - Action label: "Send one exit check to [site]".

- **Hop ping / RTT** (sends packets to a hop's address, for example the Pi or Oracle):
  - Sends: a few packets to each hop, per press.
  - Consequences: the hop operator (you, for Pi and Oracle) can log the time and count. Your ISP sees extra traffic to the same address.
  - Vectors: a repeated pattern of packets can be fingerprinted over time; this is why there is no timer.
  - Action label: "Send [N] pings to [hop]".

- **Handshake test** (forces a WireGuard handshake with the endpoint):
  - Sends: a handshake packet to the endpoint.
  - Consequences: the endpoint operator sees a connection attempt at this time. A wrong or stale key can fail visibly in its logs.
  - Vectors: repeated presses create a timing pattern; a failed handshake can be seen by the path.
  - Action label: "Send one handshake to [endpoint]".

- **DNS test** (looks up a name):
  - Sends: a DNS lookup.
  - Consequences: if the lookup leaves outside the tunnel, your ISP and the resolver see the name you looked up, in clear text. Inside the tunnel, only the exit sees it.
  - Vectors: this is a leak test. It must be run only with the route up and the core restricted (step A). Without step A, the result cannot prove there is no leak.
  - Action label: "Look up [name] through the route".

- **MTU check** (large packets to the Pi):
  - Sends: several large test packets to the Pi.
  - Consequences: the Pi operator can log the sizes and times. Packets that fit or do not fit show the path's size limit, which is a fingerprint of the path.
  - Action label: "Send [N] test packets of [size] bytes to the Pi".

- **Strict Mode node pre-flight** (TCP and UDP check of every node):
  - Sends: a connection attempt to every node in the chain.
  - Consequences: every hop operator sees a connection attempt at the same time. If a node is down, Strict Mode refuses to start.
  - Vectors: all hops show the same burst at the same moment, which links them to one session.
  - Action label: "Test all [N] nodes now".

Rules for all of section E:
- No automatic repeat. Each press sends once.
- Results stay in memory. They are not written to the log file, and they are cleared when Hydroxy closes.
- The warning is the same whether the check was pressed by the owner or started by a script.
- If the owner cancels, nothing is sent.

## What the owner must accept
- Turning the internet off until the chain is proven can cut you off if the Pi or the route is down. The app shows why, and offers a one-click "allow this PC only" that is logged in the app.
- Passive monitoring cannot measure latency, loss, or exit identity. Those need an on-demand check with the warning above.
- Stronger proof needs admin rights to change firewall rules. Those prompts stay the owner's.
- No check can leave zero evidence. The tunnel's own handshakes and the Pi and Oracle connections already exist and are visible to the ISP and endpoint operators. Passive monitoring adds nothing to that; each on-demand check adds more.

## Order (smallest safe first)
1. A: restrict the core (firewall change; test with the real service).
2. B and C (passive): handshake and connection state, shown in the Hop test.
3. B: block-until-safe on the passive signals.
4. D: live UI rows and weakness list.
5. E: on-demand checks, each with its red warning, after the passive layer works.

## Not in scope today
Payload inspection. Changing the Mullvad app's own settings. Building the nested Mullvad tunnel.
