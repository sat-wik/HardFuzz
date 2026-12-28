# HardFuzz — finishing the last GND connections (interactive routing)

> **Obsolete.** This is about the previous layout; its coordinates and layer notes do not match
> the current board. The rev B board is routed by script, see
> [gen/README.md](../hardware/hardfuzz_v1/gen/README.md).

The board is fully placed, planed, and ~96% routed with **0 electrical DRC violations**. What
remains are a handful of **GND** airwires in congested spots that the autorouter and
auto-stitch left for a human. This guide has verified, coordinate-by-coordinate steps for
each one.

**Current status: 8 unrouted, all GND.** (The 7 iCE40 escapes, J3/J6 clusters, and the
ESP_CC1 signal trace are already done.)

---

## 0. Setup (once)

1. Open `hardware/hardfuzz_v1/hardfuzz_v1.kicad_pro` → **PCB Editor**.
2. **Appearance panel (right) → Nets tab.** Click **`GND`** to highlight it — the white
   **airwires** show exactly what still needs connecting.
3. **Grid:** top-toolbar grid dropdown → **0.1 mm** (drop to **0.05 mm** near chip pins).
4. **Layers:** the **GND plane is on `In1.Cu`**, the **+3V3 plane on `In2.Cu`**. You route on
   **`F.Cu`** (top); GND reaches its plane through a **through-via** — you never draw on the
   plane layers themselves.

### Track & via widths — set these before you route
The router defaults to the *net-class* width (Power class = 0.4 mm track / 0.8 mm via),
which is **too fat for these spots**. Use **0.25–0.3 mm track, 0.6/0.3 mm via**:

1. Top-toolbar **Track Width dropdown** → **"Edit Pre-defined Sizes…"** → under **Tracks**
   add `0.25` (and `0.3`), under **Vias** add `0.6 / 0.3` → **OK**.
2. Pick **0.25 mm** from the track dropdown and **0.6/0.3 mm** from the via dropdown.
3. Mid-route you can also step widths with **`W`** (bigger) / **`Shift`+`W`** (smaller).
4. When you're done with these escapes, switch both dropdowns back to **"Use net class"**.

### Hotkeys
| Key | Action |
|---|---|
| `X` | start routing a track (click a pad to begin on it) |
| `V` | (while routing) drop a **through-via** and switch layer — how you reach a plane |
| `Esc` / double-click | finish the track |
| `E` | edit a selected track/via (fix a width) |
| `Delete` | delete |
| `B` | **fill all zones** — re-pour the planes (do this after each group) |
| `PgUp` / `PgDn` | active layer F.Cu / B.Cu |
| `` ` `` | highlight the net under the cursor |
| `Home` | zoom to fit |

Navigate to a coordinate using the **cursor readout** in the bottom-right status bar (X/Y in mm).

---

## The five rules that make this easy

1. **Route on F.Cu; reach planes with a through-via.** GND → In1, +3V3 → In2. The via does
   the vertical trip; your track just gathers pads to it.
2. **Give every stranded pad its own short hop to the plane. Never route pad-to-pad across a
   jam.** The ratsnest draws the *cheapest* missing link, not the *required* path — two GND
   pads both tied to the plane are connected *through the plane*, even with no wire between
   them.
3. **Before dropping a via in "open" copper, hover the spot and check** the status bar / net
   highlight — a signal (FT_OSCI, CC1, USB_DP…) may already be routed there, including on the
   inner layers.
4. **Re-pour often (`B`).** An un-poured plane makes everything *look* disconnected.
5. **Keep it thin.** 0.25 mm track + 0.6/0.3 mm via is ~30× the current margin here; the
   plane carries the real load.

---

## GROUP A — J1 USB-C ground (4 airwires)

J1's ground pads are **through-hole**, but the pour is locally starved because Freerouting
put **USB_DP on In1.Cu** (the GND-plane layer) right in this corner, and **FLASH_CS (F.Cu, at
x≈80.35)** + **CC1 (B.Cu)** block the surface. So don't bridge across the corner — **drop two
vias, one per side**, each into clean GND plane, and let the plane join them.

**Right side** — SH tabs `(81.08, 16.11)` and `(81.08, 19.49)`:
1. Go to **(81.25, 17.0)** *(verified clear of FT_OSCI et al.; fallbacks (81.5, 17.0) /
   (81.75, 17.0))*. `X` → click → **`V`** (GND via) → `Esc`.
2. `X` **SH (81.08, 16.11)** → the via → `Esc`.
3. `X` **SH (81.08, 19.49)** → the via → `Esc`.

**Left side** — `B1 (79.73, 16.48)` and `A12 (79.73, 15.13)`:
4. Go to **(79.25, 18.0)** *(verified clear on F.Cu, lands in solid In1 GND, stays left of
   FLASH_CS)*. `X` → click → **`V`** → `Esc`.
5. `X` **B1 (79.73, 16.48)** → the via → `Esc` (≈1.6 mm, straight down-left).
6. `X` **A12 (79.73, 15.13)** → **B1 (79.73, 16.48)** → `Esc` (vertical at x=79.73; clears
   FLASH_CS at x=80.35).

`B` to re-pour. Right pads tie to In1 via one via, left pads via the other — B1↔SH↔A12 are now
connected through the plane. Clears the 3 J1-cluster airwires at once.

---

## GROUP B — J1 left shield tab (1 airwire)

`SH (72.43, 19.49)` is alone; the tab directly above it, `SH (72.43, 16.11)`, is **already on
the plane**.
- `X` **(72.43, 19.49)** → straight **up** to **(72.43, 16.11)** → `Esc`. Done.

---

## GROUP C — loose GND stubs (3 airwires)

Short GND segments the router left just shy of connecting. All on **F.Cu**.

1. **Crystal cap C45** — `X` **C45.2 (69.89, 40.41)** → route **right** to the track end at
   **(76.81, 40.41)** → `Esc` (same y-line, ≈6.9 mm).
2. **Stub → via, below U2** — `X` the track end **(83.72, 40.41)** → route **up** to the GND
   via at **(83.8, 35.25)** → `Esc`.
3. **Two U2-side gaps** (two track ends that stop short of each other — just bridge them):
   - `X` **(84.82, 11.42)** → **(84.80, 13.39)** → `Esc` (≈2 mm vertical).
   - `X` **(91.97, 11.74)** → **(93.69, 11.89)** → `Esc` (≈1.7 mm).

> If any of these airwires *survives* after `B`, the stub isn't reaching the plane anywhere —
> drop one **`V`** through-via at its far end (in verified-clear copper) and re-pour.

---

## Finish & verify

1. **`B`** — fill all zones one last time.
2. **Inspect → Design Rules Checker → Run.**
   - **Unconnected items → 0** ✅ — the board is fully routed.
   - Remaining violations should be only the **cosmetic ~8**:
     - `starved_thermal` — a via/pad tied to a plane with fewer than the required thermal
       spokes. Harmless; to clear, double-click the plane → **Pad connections → Solid** →
       `B` (best for a fab-assembled board; keeps vias solidly tied). Leave thermal relief on
       if you'll hand-solder the through-hole connectors.
     - `silk_overlap` — nudge a silkscreen reference.
     - `lib_footprint_mismatch` — Tools → Update Footprints from Library, or ignore.
3. **Save.** Then it's Gerber-ready:
   `kicad-cli pcb export gerbers` + `pcb export drill`, plus `export pos` / `export bom`.

---

## FAQ from the build

- **"After I fill, there's a ring around the vias where they overlap — problem?"** No. A
  same-net via in its plane shows a **thermal relief** (ring + 4 spokes) — that *is* the
  connection. Overlapping rings are cosmetic; only worry if DRC reports `isolated_copper`
  (a pinched-off plane island) — which it doesn't here. Switch the zone to **Solid** pad
  connections to remove the rings and the `starved_thermal` warnings in one go.
- **"Which layer?"** F.Cu for the tracks; the **through-via** carries GND down to In1. J1's
  pads are through-hole so they *look* present on every layer, but you route on top.
- **"That 'open' spot has a wire on it."** Rule 3 — always hover first. The inner layers can
  carry signals too (USB_DP is on In1 near J1), which is why the two J1 via spots above were
  scanned and verified before use.
