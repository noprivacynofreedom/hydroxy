# Action view (short design)

Owner chose this on 2 December 2026 ("Action view only"). Packet capture with Wireshark is **not** being built.

**Why:** the owner wants to see, and learn from, what the PC really does when a button is pressed.

**Approaches:** (1) envelopes for the requests Droxy itself makes, **chosen**; (2) real captured packets via
Wireshark; (3) both. The owner chose 1.

## Rules
- One envelope out for each request Droxy really makes, started when that request really starts. A reply
  envelope only when a reply really arrives. No reply: the envelope disappears and the list says "no reply".
- Counts come from the code: Ping 1 per route; Compare 5 per route one after another; Measure delay 7 on one
  connection; Test all 8 (one per site; a site that redirects causes more, which Droxy does not count); Exit IP 1.
  Auto ping and Run full check use the same requests.
- These are **requests, not network packets**. The flight is slowed down and the position on the way is an
  illustration: Droxy knows only when it sent, whether a reply came, and the measured time. It never says where
  a request got lost.
- Envelopes fly on the map only along the path the map is drawing. A request for another route, or one whose
  path a domain rule decides, appears in the list only, which says so.
- The list under the map explains each request in plain words: what, to which host, which route, how it
  travels (web request over TCP; HTTPS is encrypted), and the result. It keeps the latest four.
- Animations off: no envelopes; the list still works. Names and hosts only: no addresses, no contents, nothing saved.

## Not covered
Droxy's automatic 30-second local check (it asks Cloudflare through the Pi tunnel whether WARP is on), traffic
from other programs, and anything the VPN tool does.
