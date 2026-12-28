# HardFuzz — clean-plane re-route: procedure, state, and finish list

> **Obsolete.** This is about the previous layout. `hardfuzz_v1_cleanplane.kicad_pcb` is not in the
> repo, and `hardfuzz_v1.kicad_pcb` is now the rev B board with unbroken planes. See
> [gen/README.md](../hardware/hardfuzz_v1/gen/README.md).

This documents the **v2 layout fix**: re-routing so the inner layers are true GND/+3V3
planes (not signal layers). It's a real, bounded layout project — mostly automated here,
with a short skilled-fanout tail that remains.

## Why (the finding)
The original autoroute let Freerouting use **In1/In2 as general signal layers** — ~165
signal segments on the GND plane, ~83 on the +3V3 plane. That fragmented the ground plane
into **14 islands** and is why power/ground pins near the iCE40/FT2232 wouldn't connect.
The two board files:

- **`hardfuzz_v1.kicad_pcb`** — the original. **Shippable v1**: 0 electrical DRC, 1 unconnected
  (U2.51, grounded via thermal pad + 8 other pins). Planes fragmented but *functional at our
  speeds*. **Build this for the prototype.**
- **`hardfuzz_v1_cleanplane.kicad_pcb`** — the re-route WIP. **Clean planes, all signals on
  F.Cu/B.Cu, 117/126 power pads stitched.** Proper foundation; needs the finish below.

## The procedure that worked (reproducible)
1. Rip all routing from the placed board; keep footprints + zones + outline. Re-pour.
2. `pcbnew.ExportSpecctraDSN(board, "reroute.dsn")`.
3. **Patch the DSN** (this is the key fix KiCad doesn't do):
   - Retype the plane layers: `(layer In1.Cu (type power))`, `(layer In2.Cu (type power))`.
     → Freerouting won't route signals on them.
   - Bump routing clearance to **200 µm** (`(clearance 200)`), leaving `smd_smd` at 50.
     → Freerouting leaves ~0.15 mm actual gaps.
4. `java -jar freerouting-1.9.0.jar -de reroute.dsn -do reroute.ses -mp 20 -fo`
   → all ~30 signals route on F.Cu/B.Cu in ~1 min; **planes stay pristine**.
5. `pcbnew.ImportSpecctraSES` + re-pour.
6. **Batch-stitch power pads to planes** (Freerouting does *not* do this even with `-fo`):
   for each unconnected GND/+3V3 pad, place a via in the main plane polygon reachable by a
   clean F.Cu stub, checking against **all pad drills** (hole-to-hole), foreign copper on all
   layers, and 0.72 mm via spacing. → **117 of 126 stitched cleanly.**
7. Via the **FT2232 thermal pad (U2.65)** with a 5-via array to In1 (locks its grounding).

## What remains — the skilled-fanout tail (~14 connections)
These are fine-pitch power pins on the **iCE40 TQFP / FT2232 QFN** with no room for an
auto-placed escape via — genuine interactive fanout (via-in-pad, or drag a neighbor escape
aside). Do them in KiCad's router (see [HardFuzz_Route_Finish.md](HardFuzz_Route_Finish.md)
for technique; F.Cu tracks, 0.25 mm / 0.6-0.3 via, reach the plane with a through-via):

**+1V2 — iCE40 core rail (6):** complete the chain through the core VCC pins
`U1.27 (11.0,25.9)`, `U1.40 (14.4,32.4)`, `U1.54 (21.4,32.4)`, `U1.92 (32.4,20.9)`,
`U1.111 (29.4,11.0)`, `U1.126 (21.9,11.0)`, plus the stub at `(16.7,46.8)`.
*Tip: a small +1V2 copper pour on B.Cu under the iCE40 tying these + their decoupling caps
is cleaner than point-to-point.*

**+3V3 to plane (5):** `U2.50 (92.5,10.7)` [fine-pitch]; the rest are stub→via joins near
`R50.1 (27.8,38.9)`, `U10.2 (104.7,101.6)`, and vias at `(17.4,33.5)`, `(94.5,14.4)`.

**GND to plane (3):** `U2.5 (84.8,13.4)`, `U2.47 (93.7,11.9)` [FT2232 fine-pitch — route to
the thermal-pad copper or an escape via]; plus a stub join near `(84.8,18.4)`.

## Known config note
DRC on the cleanplane board currently reports ~112 `clearance` as **"need 0.2, have 0.15"** —
the routing is a clean 0.15 mm (fully JLCPCB-manufacturable); the 0.2 is an over-strict rule
inherited somewhere in the setup. Reconcile the enforced clearance to 0.15 mm (Board Setup →
Constraints / net classes) and they clear — it's a settings fix, not a routing fix.

## Honest status
The re-route **proved the architecture** (clean planes, signals fit on 2 layers) and is
~90% done automatically. The remaining ~14 fine-pitch fanouts + the clearance-rule
reconciliation are **skilled interactive work** — a bounded afternoon, not a re-do. For the
prototype, ship `hardfuzz_v1.kicad_pcb`; adopt the clean-plane board when doing a proper v2
layout pass.
