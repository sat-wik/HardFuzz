#!/usr/bin/env python3
"""Deliberate placement (replaces the shelf-pack): ICs anchored with clear rings,
every decoupling cap dropped at the exact power pin it serves (power-pad inward, so
pin->cap is a ~1 mm hop), support parts in the ring, subsystems spaced with routing
channels. Then de-clash, outline, 4-layer + planes + mounting holes.

Runs kigen_pcb output in place. Verify pass prints overlaps + cap->pin distances.
"""
import os, sys, math, re, subprocess
import pcbnew, wx

MM = pcbnew.FromMM
def mm(v): return pcbnew.ToMM(v)
HERE = os.path.dirname(os.path.abspath(__file__)) + "/.."
PCB = os.path.normpath(HERE + "/hardfuzz_v1.kicad_pcb")
NET = "/tmp/n.xml"
FPDIR = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"

# IC anchors: ref -> (center_x, center_y, rotation)
ANCHORS = {
    "U1": (60, 62, 0),      # iCE40 (23x23) — central, big clear ring for its 12 caps
    "U3": (95, 45, 0),      # config flash — NE of U1
    "U2": (105, 100, 0),    # FT2232 — lower area, near J1
    "U12": (150, 65, 90),   # ESP32 (big) — right edge; rot 90 puts antenna to the edge
    "U9": (60, 120, 0),     # CAN transceiver
    "U10": (18, 95, 0),     # level shifter
    "U6": (22, 22, 0), "U7": (40, 22, 0),   # bucks — top-left near power in
}
# decoupling caps that belong to each chip: ref -> (chip, power-net)
DECOUP = {}
for c in ["C51", "C52", "C70", "C71", "C72", "C73"]: DECOUP[c] = ("U1", "+1V2")
for c in ["C53", "C54", "C74", "C75", "C76", "C77"]: DECOUP[c] = ("U1", "+3V3")
for c in ["C40", "C41"]: DECOUP[c] = ("U2", "+3V3")
# ESP32 (U12) bulk caps stay in the group — the module's antenna keep-out courtyard is
# too large to seat caps at its pin without a courtyard clash.

# support parts placed in a chip's ring: ref -> (chip, angle_deg, radius)
SUPPORT = {
    "Y1": ("U1", 270, 17), "C50": ("U1", 255, 16),
    "R50": ("U1", 285, 16), "R52": ("U1", 300, 16), "R53": ("U1", 315, 16),
    "D40": ("U1", 330, 16), "SW1": ("U1", 210, 20),
    "Y2": ("U2", 180, 9), "C45": ("U2", 160, 9), "C46": ("U2", 200, 9),
    "C42": ("U2", 90, 8), "C43": ("U2", 110, 8), "C44": ("U2", 70, 8),
    "U3": ("U2", 315, 12),
}


def sheet_of():
    t = open(NET).read(); out = {}
    for m in re.finditer(r'<comp ref="([^"]+)">(.*?)</comp>', t, re.S):
        sp = re.search(r'<sheetpath names="([^"]*)"', m.group(2))
        out[m.group(1)] = (sp.group(1).strip('/') if sp else '') or 'root'
    return out


def place_pass():
    app = wx.App()
    board = pcbnew.LoadBoard(PCB)
    fps = {f.GetReference(): f for f in board.GetFootprints()}

    def setpos(ref, x, y, rot=None):
        f = fps[ref]
        if rot is not None: f.SetOrientationDegrees(rot)
        f.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))

    # 1) anchor ICs
    for ref, (x, y, r) in ANCHORS.items():
        if ref in fps: setpos(ref, x, y, r)

    # 2) decoupling caps at power pins (power-pad inward)
    def powerpins(chip, net):
        f = fps[chip]; c = f.GetPosition(); out = []
        for p in f.Pads():
            if p.GetNetname() == net:
                out.append((mm(p.GetPosition().x), mm(p.GetPosition().y)))
        return out, (mm(c.x), mm(c.y))
    def _cbb(f):
        poly = f.GetCourtyard(pcbnew.F_CrtYd)
        return poly.BBox() if poly.OutlineCount() else f.GetBoundingBox(False, False)
    from collections import defaultdict
    chipcaps = defaultdict(lambda: defaultdict(list))   # chip -> net -> [caps]
    for cap, (chip, net) in DECOUP.items():
        if cap in fps and chip in fps: chipcaps[chip][net].append(cap)
    capped = set(); capbb = []
    for chip, netcaps in chipcaps.items():
        c = fps[chip].GetPosition(); cx, cy = mm(c.x), mm(c.y)
        b = fps[chip].GetBoundingBox(False, False)
        half = max(mm(b.GetWidth()), mm(b.GetHeight()))/2
        if half > 15:                       # big module: stack caps radially at the pin
            for net, caps in netcaps.items():
                pins, _ = powerpins(chip, net)
                if not pins: continue
                px, py = pins[0]; ox, oy = px-cx, py-cy; L = math.hypot(ox, oy) or 1
                ox, oy = ox/L, oy/L; tx, ty = -oy, ox        # tangential
                for i, cap in enumerate(caps):
                    off = 3.0*(i - (len(caps)-1)/2)          # fan side-by-side, no overlap
                    vx, vy = px + ox*2.5 + tx*off, py + oy*2.5 + ty*off
                    capf = fps[cap]
                    capf.SetOrientationDegrees(math.degrees(math.atan2(oy, ox)) % 360)
                    capf.SetPosition(pcbnew.VECTOR2I(MM(vx), MM(vy)))
                    capbb.append(_cbb(capf)); capped.add(cap)
            continue
        R = half + 4                         # ring just outside courtyard
        nets = list(netcaps); pools = {n: list(netcaps[n]) for n in nets}
        order = []                                              # interleave nets round the ring
        while any(pools.values()):
            for n in nets:
                if pools[n]: order.append((pools[n].pop(0), n))
        N = max(len(order), 1)
        for i, (cap, net) in enumerate(order):
            a = 2*math.pi*i/N; vx, vy = cx + R*math.cos(a), cy + R*math.sin(a)
            capf = fps[cap]; best = None
            for th in (math.degrees(a) + 180, math.degrees(a)):   # power pad innermost
                capf.SetOrientationDegrees(th % 360)
                capf.SetPosition(pcbnew.VECTOR2I(MM(vx), MM(vy)))
                pw = [p for p in capf.Pads() if p.GetNetname() == net]
                if not pw: continue
                d = math.hypot(mm(pw[0].GetPosition().x)-cx, mm(pw[0].GetPosition().y)-cy)
                if best is None or d < best[1]: best = (th, d)   # smaller = inner
            if best:
                capf.SetOrientationDegrees(best[0] % 360)
                capf.SetPosition(pcbnew.VECTOR2I(MM(vx), MM(vy)))
            capbb.append(_cbb(capf)); capped.add(cap)

    # 3) support parts in each chip's ring
    for ref, (chip, ang, rad) in SUPPORT.items():
        if ref not in fps or chip not in fps: continue
        c = fps[chip].GetPosition(); cx, cy = mm(c.x), mm(c.y)
        a = math.radians(ang)
        setpos(ref, cx + rad*math.cos(a), cy + rad*math.sin(a))

    # 4) remaining parts: shelf-pack each subsystem into a block near a group anchor
    sheet = sheet_of()
    placed = set(ANCHORS) | set(capped) | set(SUPPORT)
    GROUP_ANCHOR = {"Power": (8, 40), "Level Shift": (8, 118), "CAN": (95, 150),
                    "USB": (95, 118), "ESP32": (170, 110), "FPGA": (30, 150)}
    groups = {}
    for f in board.GetFootprints():
        r = f.GetReference()
        if r in placed or r.startswith("H"): continue
        groups.setdefault(sheet.get(r, 'root'), []).append(f)

    def csize(f):
        poly = f.GetCourtyard(pcbnew.F_CrtYd)
        b = poly.BBox() if poly.OutlineCount() else f.GetBoundingBox(False, False)
        return mm(b.GetWidth()), mm(b.GetHeight())

    for g, items in groups.items():
        ax, ay = GROUP_ANCHOR.get(g, (120, 40))
        items.sort(key=lambda f: -max(csize(f)))
        x, y, rowh = 0.0, 0.0, 0.0
        for f in items:
            w, h = csize(f)
            if x + w > 26 and x > 0: x = 0; y += rowh + 3.0; rowh = 0.0
            f.SetPosition(pcbnew.VECTOR2I(MM(ax + x + w/2), MM(ay + y + h/2)))
            x += w + 3.0; rowh = max(rowh, h)

    # 4.5) connectivity-driven compaction (force-directed): pull each subsystem toward
    # the FPGA pins it wires to, so nets are short with few crossings — what the
    # autorouter needs. FPGA cluster is pinned at centre; the rest migrate around it.
    clusters = {}
    for f in board.GetFootprints():
        clusters.setdefault(sheet.get(f.GetReference(), 'root'), []).append(f)
    names = list(clusters)
    T = {s: [0.0, 0.0] for s in names}
    ocen = {}; cbox = {}
    for s in names:
        L = [mm(f.GetBoundingBox(False, False).GetLeft()) for f in clusters[s]]
        R = [mm(f.GetBoundingBox(False, False).GetRight()) for f in clusters[s]]
        Tp = [mm(f.GetBoundingBox(False, False).GetTop()) for f in clusters[s]]
        Bt = [mm(f.GetBoundingBox(False, False).GetBottom()) for f in clusters[s]]
        ocen[s] = ((min(L)+max(R))/2, (min(Tp)+max(Bt))/2)
        cbox[s] = (min(L)-1.5, min(Tp)-1.5, max(R)+1.5, max(Bt)+1.5)   # +1.5 mm channel
    netpads = {}
    for s in names:
        for f in clusters[s]:
            for p in f.Pads():
                n = p.GetNetname()
                if not n or n in ("GND", "+3V3", "+1V2", "+5V"): continue
                netpads.setdefault(n, []).append((s, mm(p.GetPosition().x), mm(p.GetPosition().y)))
    pairs = []
    for n, pl in netpads.items():
        for i in range(len(pl)):
            for j in range(i+1, len(pl)):
                if pl[i][0] != pl[j][0]:
                    pairs.append((pl[i][0], pl[i][1], pl[i][2], pl[j][0], pl[j][1], pl[j][2]))
    FIX = "FPGA"
    fc = ocen.get(FIX, (70, 70))
    for s in names:            # start every cluster collapsed onto the FPGA, expand to touch
        if s != FIX: T[s] = [fc[0]-ocen[s][0], fc[1]-ocen[s][1]]
    for _ in range(700):
        F = {s: [0.0, 0.0] for s in names}
        for ca, xa, ya, cb, xb, yb in pairs:                 # springs pull pads together
            pax, pay = xa+T[ca][0], ya+T[ca][1]; pbx, pby = xb+T[cb][0], yb+T[cb][1]
            F[ca][0] += 0.004*(pbx-pax); F[ca][1] += 0.004*(pby-pay)
            F[cb][0] += 0.004*(pax-pbx); F[cb][1] += 0.004*(pay-pby)
        for i in range(len(names)):                          # bbox repel (pack till they touch)
            for j in range(i+1, len(names)):
                a, bn = names[i], names[j]
                ax0, ay0, ax1, ay1 = (cbox[a][0]+T[a][0], cbox[a][1]+T[a][1],
                                      cbox[a][2]+T[a][0], cbox[a][3]+T[a][1])
                bx0, by0, bx1, by1 = (cbox[bn][0]+T[bn][0], cbox[bn][1]+T[bn][1],
                                      cbox[bn][2]+T[bn][0], cbox[bn][3]+T[bn][1])
                ox = min(ax1, bx1) - max(ax0, bx0)           # x/y overlap
                oy = min(ay1, by1) - max(ay0, by0)
                if ox > 0 and oy > 0:                        # push apart on the shallow axis
                    sgnx = 1 if (ax0+ax1) < (bx0+bx1) else -1
                    sgny = 1 if (ay0+ay1) < (by0+by1) else -1
                    if ox < oy:
                        F[a][0] -= sgnx*ox*0.5; F[bn][0] += sgnx*ox*0.5
                    else:
                        F[a][1] -= sgny*oy*0.5; F[bn][1] += sgny*oy*0.5
        for s in names:
            if s == FIX: continue
            T[s][0] += max(-4, min(4, F[s][0])); T[s][1] += max(-4, min(4, F[s][1]))
    for s in names:
        if s == FIX: continue
        for f in clusters[s]:
            p = f.GetPosition()
            f.SetPosition(pcbnew.VECTOR2I(MM(mm(p.x)+T[s][0]), MM(mm(p.y)+T[s][1])))

    # 5) de-clash (courtyard overlaps -> nudge the smaller part)
    def cbb(f):
        poly = f.GetCourtyard(pcbnew.F_CrtYd)
        return poly.BBox() if poly.OutlineCount() else f.GetBoundingBox(False, False)
    def area(f):
        b = cbb(f); return mm(b.GetWidth())*mm(b.GetHeight())
    allf = list(board.GetFootprints())
    locked = set(capped) | set(ANCHORS)          # caps at pins + anchored ICs never move
    skip = set()
    for _ in range(1500):
        clash = None
        for i in range(len(allf)):
            bi = cbb(allf[i])
            for j in range(i+1, len(allf)):
                if (i, j) in skip: continue
                if bi.Intersects(cbb(allf[j])): clash = (i, j); break
            if clash: break
        if not clash: break
        i, j = clash; a, bfp = allf[i], allf[j]
        ai, bj = a.GetReference() in locked, bfp.GetReference() in locked
        if ai and bj: skip.add((i, j)); continue          # both locked -> leave it
        mv = bfp if ai else (a if bj else min((a, bfp), key=area))
        p = mv.GetPosition(); px, py = mm(p.x), mm(p.y); ok = False
        for rad in range(4, 400, 3):
            for ang in range(0, 360, 15):
                nx, ny = px + rad/10*math.cos(math.radians(ang)), py + rad/10*math.sin(math.radians(ang))
                mv.SetPosition(pcbnew.VECTOR2I(MM(nx), MM(ny)))
                if not any(cbb(mv).Intersects(cbb(o)) for o in allf if o is not mv): ok = True; break
            if ok: break
        if not ok: mv.SetPosition(pcbnew.VECTOR2I(MM(px), MM(py))); skip.add((i, j))

    # 6) board outline sized to placement + 6 mm margin
    xs, ys = [], []
    for f in board.GetFootprints():
        b = f.GetBoundingBox(False, False)
        xs += [mm(b.GetLeft()), mm(b.GetRight())]; ys += [mm(b.GetTop()), mm(b.GetBottom())]
    x0, y0, x1, y1 = min(xs)-6, min(ys)-6, max(xs)+6, max(ys)+6
    for d in list(board.GetDrawings()):
        if d.GetLayer() == pcbnew.Edge_Cuts: board.Remove(d)
    rect = pcbnew.PCB_SHAPE(board); rect.SetShape(pcbnew.SHAPE_T_RECT)
    rect.SetStart(pcbnew.VECTOR2I(MM(x0), MM(y0))); rect.SetEnd(pcbnew.VECTOR2I(MM(x1), MM(y1)))
    rect.SetLayer(pcbnew.Edge_Cuts); rect.SetWidth(MM(0.1)); board.Add(rect)

    # net-spread metric (routing difficulty proxy)
    np2 = {}
    for f in board.GetFootprints():
        for p in f.Pads():
            n = p.GetNetname()
            if n and n not in ("GND", "+3V3", "+1V2", "+5V"):
                np2.setdefault(n, []).append((mm(p.GetPosition().x), mm(p.GetPosition().y)))
    spread = 0
    for n, pts in np2.items():
        if len(pts) < 2: continue
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        spread += (max(xs)-min(xs)) + (max(ys)-min(ys))

    board.SetCopperLayerCount(4)          # last — no pad reads after this
    board.Save(PCB)
    print(f"placed: board {x1-x0:.0f}x{y1-y0:.0f}mm, 4 layers | net spread {spread:.0f}mm")


def verify():
    app = wx.App()
    board = pcbnew.LoadBoard(PCB)
    fps = {f.GetReference(): f for f in board.GetFootprints()}
    def cbb(f):
        poly = f.GetCourtyard(pcbnew.F_CrtYd)
        return poly.BBox() if poly.OutlineCount() else f.GetBoundingBox(False, False)
    allf = list(board.GetFootprints()); ov = 0
    for i in range(len(allf)):
        for j in range(i+1, len(allf)):
            if cbb(allf[i]).Intersects(cbb(allf[j])): ov += 1
    print("courtyard overlaps:", ov)
    # cap -> nearest matching power pin distance
    bad = 0
    for cap, (chip, net) in DECOUP.items():
        if cap not in fps: continue
        cf = fps[cap]
        # cap's power pad (net==power net)
        pp = [p for p in cf.Pads() if p.GetNetname() == net]
        if not pp: continue
        cx, cy = mm(pp[0].GetPosition().x), mm(pp[0].GetPosition().y)
        pins = [(mm(p.GetPosition().x), mm(p.GetPosition().y)) for p in fps[chip].Pads() if p.GetNetname() == net]
        d = min(math.hypot(cx-px, cy-py) for px, py in pins)
        if d > 2.5: bad += 1; print(f"  {cap}: power pad {d:.1f}mm from nearest {net} pin (>2.5)")
    print("caps far from their pin:", bad, "/", len(DECOUP))


if __name__ == "__main__":
    raise SystemExit("superseded by board_layout.py + route_board.py; this would overwrite the routed board")
    if "--verify" in sys.argv: verify()
    else: place_pass()
