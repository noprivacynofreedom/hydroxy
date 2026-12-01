# Design: traffic record and bypass watch (then TUN)

2 December 2026. Status: **approved by the owner on 2 December 2026 (A + B, then C with its own design).
Nothing in it is built.** Later the same day the owner moved **C (TUN) first**; A + B follow it, and this
design and its plan must be updated for Droxy's TUN before building (the bypass watch above assumes no TUN).
Build plan: [../plans/2026-12-02-traffic-record-and-bypass-watch.md](../plans/2026-12-02-traffic-record-and-bypass-watch.md).

## Intent

The owner is building their own private proxy app with, over time, the capabilities of mihomo and Clash Verge.
What matters most, in their words: privacy, confidence in the connection, seeing exactly how much goes exactly
where, and what metadata they leave behind.

## Goals

- Show how much each program sent and received, to which destination, by which route and rule, including
  connections that have already closed.
- Say how complete that picture is, with numbers where they exist.
- Show connections that go around Droxy.
- For any destination, say who can learn what, and how Droxy knows.

**Not goals now:** feature parity with Clash Verge (later work), measuring bytes for traffic outside the core,
reading inside traffic, browser fingerprint testing (a separate later feature), and anything meant to hide
activity from investigators or get past legal process.

**Failure even if it works:** a screen that looks complete when it is not; a history that becomes a new privacy
leak; any lookup sent to an outside service to describe a destination; a noticeable cost while gaming.

## Constraints

Standard library only. No admin rights for A and B. Nothing leaves the PC for these features. Loopback core
and controller as today. Slow work off the window's thread. Claims follow evidence.

## Approaches

| | Gets | Costs |
|---|---|---|
| A. Record from the core | Amounts per program, destination, route | Blind to traffic that skips the core |
| B. A + watch Windows connections | Also shows what goes around Droxy | No amounts for it; misses short connections and most UDP |
| C. B + TUN | Captures and measures much more | Needs admin and a protected design |

**Chosen:** A and B together first, then C. B makes the gaps visible without adding admin rights.

## What exists today

- `GET /connections` on the core lists **open** connections with byte counts, and overall totals.
- `home.poll` asks once a second while the window is open, on any tab, but not when minimised or in the tray.
  Closed connections are forgotten.
- `system.established()` lists connections for the Diagnostics per-app view, on demand or every 30 s.
- `exposure.py` describes who can see what for the route as a whole.
- `data/core.log` already lists sites and programs in plain text and is never trimmed.

## A. Traffic record

**Collector.** A new module with its own thread, running whenever the core runs, **including in the tray**. It
asks `/connections` once a second. It never touches widgets; screens read a copy of its totals.

**Per connection it keeps:** program name, destination name (or address when there is no name), destination
port, TCP or UDP, matched rule, route chain, first and last time seen, bytes up and down. Nothing else: no
paths, queries, headers or contents.

**Counting.** Add the increase since the previous sample, per connection id. A new core run starts a new
baseline; totals that go backwards mean a restart.

**Honesty about gaps.** A connection that opens and closes between samples is not listed, and bytes after the
last sample are lost. The core's overall totals should still include them, so the screen shows
**unattributed = core total - sum recorded**, up and down. Time when the collector was not running is shown as a
gap, not as zero.

**Check the arithmetic against the bundled core first**, including with a chain. Some core versions may list a
chain's inner connections separately without adding them to the totals; any such entries must be left out. If
recorded still exceeds the total, the screen says **totals do not match**. It never hides this by showing zero.

**What the numbers mean.** They are the data the core carried, not bytes on the cable: tunnel and protocol
overhead, and probably the core's own lookups and tests, are not in them. The screen says "through Droxy",
never "everything sent".

**Chains.** The core's list may name only the exit of a chain. Keep a copy, without secrets, of the setup the
core was started with (`core.applied`) and store which copy each record used. When the core was started from a
Clash profile, earlier hops are **unknown**.

**Names.** Set `find-process-mode: always` in the generated config so programs are named. Where the core has
only an address, show the address. Do not look names up. Turning on the core's traffic sniffer to recover more
names is a later, separate switch.

**Saving.** The live totals are in memory. Saving to disk is **off until the owner switches it on** (my call:
the record is sensitive in itself). When on:
- one file per day under `data/record/`, encrypted with Windows DPAPI, replaced in one step, at most once a
  minute and on exit;
- kept 7 days by default, choice of 1, 7 or 30; older files deleted at start and daily;
- **Delete record** removes all of it after a confirmation;
- totals are grouped by hour, program, destination name, destination address, port, TCP or UDP, rule, route,
  setup copy and evidence labels, so individual connections are not saved;
- each hour also saves the core's totals, unattributed bytes, gaps with their reason, and bypass sightings
  (program, address, port, first and last seen), so an older view cannot look more complete than it was. All of
  it is encrypted, expires and is deleted together.

DPAPI (the owner's Windows account, no extra secret) protects a copy of the file on its own. It does **not**
protect against programs running as the owner, an administrator who can run code as them or capture their
sign-in, or someone who has both their Windows key files and password. The screen says it does not protect
against programs running as them.

**Old log.** `core.log` gets a size cap (two files of 2 MB) and a **Delete log** button, or the record's privacy
promise would be hollow.

## B. Bypass watch

**Source.** The Windows TCP connection table, IPv4 and IPv6, with owning process, read through `ctypes`
(`GetExtendedTcpTable`) every 2 seconds on the collector thread. This avoids starting `netstat` repeatedly.

**Sorting each established connection,** first match wins:

| Case | Shown as |
|---|---|
| Owned by Droxy's core | Not listed |
| To this PC, on the core's own port | Going **into** Droxy; not listed |
| To this PC, on an SSH tunnel port (`socks_port`, `warp_forward_port`) | **Outside Droxy**: straight into the tunnel |
| Any other connection to this PC | Not listed |
| From the `ssh.exe` that owns the tunnel ports to `pi_host`, port 22 | **Tunnel link**, wherever the Pi is |
| Local port is one this PC is listening on | **Incoming**, listed separately (the table gives no direction) |
| Remote address on a home network | **Home network**, listed separately |
| Everything else | **Outside Droxy** |

**Home network** means: an address inside a subnet directly attached to a physical adapter (IPv4 and IPv6, from
the adapter table), or link-local or multicast. VPN and tunnel adapters do not count. A private-looking address
that is not on such a subnet is outside Droxy.

**Stated limit:** another program on this PC that relays for others (a second proxy) hides which program is
behind it. Its own outgoing connection appears under its name. Programs using the tunnel ports show as
themselves; what then leaves through `ssh.exe` is not credited to them twice.

**Shown:** program, destination address and port, first and last seen. The amount is always **unknown**.
The label is "outside Droxy", never "unprotected": the VPN may still carry it.

**Stated on screen:** short connections can be missed; UDP destinations are not visible this way, so much voice
and game traffic does not appear.

**A proxy TUN running** (Clash Verge's or another proxy's): the table no longer says whether a connection was
captured, and may show made-up addresses (often in `198.18.0.0/15`). The watch then stops judging, says so, and
records the time as a gap. It counts as running when the adapter Windows would use for a public address is a
proxy adapter (for the mihomo core, expected to be named `Meta` or `Mihomo`; the builder must confirm this on
this PC), or when a connection to `198.18.0.0/15` appears. **A VPN adapter does not count:** the watch keeps
working with the VPN on, because "outside Droxy" says nothing about the VPN. An unrecognised proxy TUN could be
missed, and the screen says detection is limited.

**Programs the owner sends direct on purpose** (games) will appear when they ignore the proxy. That is correct.
The owner can mark a program as expected; it moves to a collapsed group and is still counted.

## Metadata view

A pure function: facts about one destination (route chain, rule, port, TCP/UDP, VPN state, bypass) in, rows out:
**observer, what they can learn, why Droxy says so**.

Observers: this PC's DNS resolver, home router, internet provider, VPN provider, the Pi, Cloudflare (WARP), a
remote proxy server, the website.

Every row carries one label:
- **Measured:** a test or the system showed it (for example `ssh.exe` owns the tunnel port; Cloudflare answered
  `warp=on`).
- **Expected:** follows from how this route works.
- **Unknown:** Droxy cannot tell (for example which resolver a program used).

**Evidence belongs to its time.** Past traffic is never labelled using today's state. Each record stores which
labels were true when it happened. Local facts (`ssh.exe` owning the tunnel port, VPN state) must have been
checked within the last minute. A web test (`warp=on`, exit address) counts only if it ran through the same
route within the previous 10 minutes; only the yes or no is saved, not the owner's exit address. Otherwise the
row is **Expected**, or **Unknown**. A test of one connection shows how the route behaved, not another
connection's path, and the wording says so.

**Routes the owner named.** The name proves nothing. A server on this PC at a port `ssh.exe` owns is shown as
the SSH tunnel to the Pi (measured). That WARP follows is **Expected** only after a `warp=on` test through that
route has succeeded since the core started; otherwise what happens after the Pi is **Unknown**.

Kinds of metadata covered: addresses, DNS lookups, site names visible during encrypted connection setup,
timing, and data sizes. Droxy never claims what an observer actually stores. A port number is only a guess
about encryption, and is labelled as one.

## Screen

A new **Traffic** tab. Top: time range (this session, today, 7 days if saved), totals, **unattributed** amount,
and gaps. Then a list grouped by program or by destination:

```
firefox.exe -> youtube.com            down 412 MB  up 8 MB
Route: PI-WARP

Who can learn what                    Why Droxy says this
ISP:        WARP use, timing, size    expected
Cloudflare: destination, timing, size expected
Website:    exit IP, what you send    exit IP measured

Outside Droxy:  steam.exe -> [address]:443   amount unknown
```

(Example numbers.) The window lists update in place so rows do not jump under the pointer. In the tray no screen
work happens.

## Cost limit

In the tray, collector plus watch should stay under 0.5% of one CPU core on this PC with 200 open connections,
measured, and memory for the record under 50 MB. If a day has more than 5,000 distinct groups, the smallest are
merged into "other", with the byte count kept.

## Done means

- Unit tests for counting, restarts, unattributed bytes, expiry, delete, encryption round trip, the "outside
  Droxy" rules (IPv4, IPv6, IPv4-mapped), TUN detection, and every metadata label.
- A throwaway real-core run, direct and through a chain: one long download of at least 100 MB appears under
  the right program and destination, at least 95% of its size is recorded, and unattributed never goes
  negative. (Adding recorded and unattributed proves nothing: it always equals the total.)
- A real bypass test: a program that ignores the proxy appears as outside Droxy.
- The cost limit measured, with the numbers written into the documentation.

## C. TUN (next stage, needs its own design)

Starts after A + B work. It needs its own design and approval, because it needs admin rights. That design must
solve: Python and Droxy's folder are writable by the normal user, so neither may run as admin as they are; an
admin core must not trust a user-writable config or program; control from the normal user must be narrow; UDP
must not fall back to direct when a route cannot carry it; DNS and IPv6 must be tested for leaks; a failed start
or crash must not leave the PC without internet or silently unprotected. C also replaces the bypass test, which
stops working under an adapter. No design will be described as 100% secure.

The owner's note (2 December 2026): C may use Clash Verge's service for now, and it may later be rebuilt
better. C's design must weigh that against a service of Droxy's own. Whether Droxy can safely drive Clash
Verge's service has not been checked.

## After C

The end goal is only Droxy, with Clash Verge uninstalled. The steps are listed in the documentation, section 0.

Feature parity work: more server types, groups, all rule types and rule lists, profiles and subscriptions,
network settings. Each gets its own design.

## Left to the builder

Module names, file format inside the encrypted blob, table widgets, colours (use `ui.py`), and the exact
wording of notes.
