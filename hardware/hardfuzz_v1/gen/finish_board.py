"""Last stage of route_board.py: ground pours, stitching vias, silkscreen, stackup."""
import math, re
import pcbnew
from pcbnew import F_Cu, B_Cu, F_SilkS, B_SilkS
from board_layout import PCB, W, H, OX, OY, HOLES, INDUCTORS, V, Copper, _lset
from levelshift_sheet import INPUTS, OUTPUTS

MM, mm = pcbnew.FromMM, pcbnew.ToMM

# text, x, y, height, angle, justify (-1 left, 0 centre, 1 right)[, letter width: narrow
# where full-width text would run into its neighbours, such as pin names 2.54 mm apart]
LABELS = [
    ("HardFuzz v1 rev B", 47, 11, 1.8, 0, -1),
    ("SPI / UART / I2C / CAN fault injector", 47, 13.4, 1.0, 0, -1),
    ("ESP32 USB", 1.6, 22.9, 1.0, 0, -1), ("FPGA USB", 1.6, 49.4, 1.0, 0, -1),
    ("PWR", 50, 1.3, 1.0, 0, 0), ("BEAT", 55, 1.3, 1.0, 0, 0), ("ARM", 60, 1.3, 1.0, 0, 0),
    ("DONE", 65, 1.3, 1.0, 0, 0), ("BLE", 33.8, 4.4, 1.0, 0, 0),
    ("ESP RST", 33.5, 8.2, 1.0, 0, 0), ("ESP BOOT", 33.5, 14.2, 1.0, 0, 0),
    ("FPGA RESET", 36.5, 72.7, 1.0, 0, 0),
    ("DUT UART", 79.4, 3.0, 1.0, 0, 1),
    ("TX", 82, 5.6, 1.0, 0, 0, 0.8), ("RX", 84.5, 5.6, 1.0, 0, 0, 0.8),
    ("GND", 87.1, 5.6, 1.0, 0, 0, 0.8), ("VREF", 90.3, 5.6, 1.0, 0, 0, 0.8),
    ("TARGET", 88.3, 36, 1.0, 90, 0), ("J4", 88.3, 32.2, 1.0, 0, 0), ("BUS TAP", 91.4, 48.9, 1.0, 90, 0),
    ("VREF 9", 92.2, 55.46, 1.0, 0, 1),
    ("QWIIC=VREF", 70.4, 73.0, 1.0, 0, 0, 0.8),
    ("CAN", 75.3, 71.6, 1.0, 0, 0), ("H", 78.3, 71.6, 1.0, 0, 0), ("L", 80.84, 71.6, 1.0, 0, 0),
    ("G", 83.38, 71.6, 1.0, 0, 0),
    ("H", 85.3, 67.0, 1.0, 0, 0), ("L", 85.3, 69.54, 1.0, 0, 0),          # JP1 shunt rows
    ("120R TERM:", 89.2, 71.8, 1.0, 0, 0, 0.8), ("H-H, L-L", 89.2, 73.2, 1.0, 0, 0, 0.8),
    ("3V3", 46, 74.4, 1.0, 0, 0, 0.8), ("G", 48.54, 74.4, 1.0, 0, 0, 0.8),
    ("SCK", 51.08, 74.4, 1.0, 0, 0, 0.8), ("SI", 53.62, 74.4, 1.0, 0, 0, 0.8),
    ("SO", 56.16, 74.4, 1.0, 0, 0, 0.8), ("CS", 58.7, 74.4, 1.0, 0, 0, 0.8),
    ("RST", 61.24, 74.4, 1.0, 0, 0, 0.8), ("DONE", 62.9, 74.4, 1.0, 0, -1, 0.8),
    ("5V", 20.6, 25.7, 1.0, 0, 0), ("3V3", 36, 30.5, 1.0, 0, 0), ("1V2", 39.6, 26.85, 1.0, 0, 0),
    ("PG", 32.4, 30.5, 1.0, 0, 0), ("GND", 36, 43, 1.0, 0, 0), ("GND", 80, 16, 1.0, 0, 0),
]
# these references are replaced by the labels above
RELABELLED = {"TP1", "TP2", "TP3", "TP4", "TP5", "TP6", "D1", "D40", "D42", "D43", "D50", "J4"}
# No label may be under 1.0 mm high: JLCPCB says smaller text may not be readable. These parts have
# no room for one beside them, or only where it would read as another part's number or a pin name.
NO_ROOM = {"C33", "C43", "C60", "C73", "C96", "C97", "R22", "R34", "R45", "R46"}
PIN_ROW = (74, 70.8, 84.2, 72.4)                  # a part number here would read as a CAN pin name
PAD_GAP, LINE_GAP, TEXT_GAP = 0.15, 0.15, 0.3     # part number to solder pads, printed lines, other text
WORD_GAP = 0.6                                   # between two numbers on one line: "C52 C74", not "C52C74"
NO_POUR = ((91.4, 11.35, 97.2, 37.85), (92.4, 43.6, 98.1, 69.8))   # J4 and J3 pin fields

STACKUP = '''\t\t(stackup
\t\t\t(layer "F.SilkS" (type "Top Silk Screen"))
\t\t\t(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
\t\t\t(layer "F.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "dielectric 1" (type "prepreg") (thickness 0.2104) (material "FR4 7628") (epsilon_r 4.4) (loss_tangent 0.02))
\t\t\t(layer "In1.Cu" (type "copper") (thickness 0.0152))
\t\t\t(layer "dielectric 2" (type "core") (thickness 1.065) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
\t\t\t(layer "In2.Cu" (type "copper") (thickness 0.0152))
\t\t\t(layer "dielectric 3" (type "prepreg") (thickness 0.2104) (material "FR4 7628") (epsilon_r 4.4) (loss_tangent 0.02))
\t\t\t(layer "B.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen"))
\t\t\t(copper_finish "ENIG")
\t\t\t(dielectric_constraints no)
\t\t)
'''


def pour(board, net, layer, pts, prio=0, name="", solid=False):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer); z.SetNet(net); z.SetAssignedPriority(prio); z.SetZoneName(name)
    o = z.Outline(); o.NewOutline()
    for x, y in pts:
        p = V(x, y); o.Append(p.x, p.y)
    z.SetLocalClearance(MM(0.2)); z.SetMinThickness(MM(0.2))
    z.SetThermalReliefGap(MM(0.25)); z.SetThermalReliefSpokeWidth(MM(0.3))
    if solid:
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    board.Add(z)


def stitch_ground(c, pitch=4.0):
    """Tie the outer ground pours to the ground plane across the whole board."""
    n = 0
    y = 1.4
    while y < H - 1:
        x = 1.4
        while x < W - 1:
            best = None
            for dx in (0, .5, -.5, 1, -1):
                for dy in (0, .5, -.5, 1, -1):
                    px, py = x + dx, y + dy
                    d = math.hypot(dx, dy)
                    if best and d >= best[0]:
                        continue
                    if any(v[2] == "GND" and math.hypot(px - v[0], py - v[1]) < 2.5 for v in c.vias):
                        continue
                    if any(a - .5 < px < b2 + .5 and b - .5 < py < d2 + .5 for a, b, b2, d2 in NO_POUR):
                        continue
                    if c.via_ok(px, py, "GND"):
                        best = (d, px, py)
            if best:
                c.via("GND", best[1], best[2]); n += 1
            x += pitch
        y += pitch
    return n


def box(item):
    b = item.GetBoundingBox()
    return (mm(b.GetLeft()) - OX, mm(b.GetTop()) - OY, mm(b.GetRight()) - OX, mm(b.GetBottom()) - OY)


def strokes(t):
    p = pcbnew.SHAPE_POLY_SET()
    t.TransformTextToPolySet(p, 0, MM(0.005), pcbnew.ERROR_OUTSIDE)
    return p


def ink(t):
    """Box around the printed strokes. KiCad's own box for a text is about 0.5 mm taller."""
    b = strokes(t).BBox()
    return (mm(b.GetLeft()) - OX, mm(b.GetTop()) - OY, mm(b.GetRight()) - OX, mm(b.GetBottom()) - OY)


def hit(a, b, g=0.0):
    return a[0] < b[2] + g and b[0] < a[2] + g and a[1] < b[3] + g and b[1] < a[3] + g


def gap(a, b):
    return math.hypot(max(a[0] - b[2], b[0] - a[2], 0), max(a[1] - b[3], b[1] - a[3], 0))


def apart(a, b):
    """Distance between the middles of two boxes."""
    return math.hypot(a[0] + a[2] - b[0] - b[2], a[1] + a[3] - b[1] - b[3]) / 2


def alike(a, b):
    """Same size, so one part could be soldered in the other's place."""
    size = [sorted((r[2] - r[0], r[3] - r[1])) for r in (a, b)]
    return all(abs(x - y) < 0.25 for x, y in zip(*size))


def union(r):
    return (min(q[0] for q in r), min(q[1] for q in r), max(q[2] for q in r), max(q[3] for q in r))


def kind(ref):
    return ref.rstrip("0123456789")


def text_size(t, h, w=None):
    t.SetTextSize(pcbnew.VECTOR2I(MM(w or h), MM(h))); t.SetTextThickness(MM(max(0.15, round(h * 0.15, 3))))


def spots(own, sizes, blocked, others, vias, far):
    """Every free place for a label beside its part, as (cost, box, style), cheapest first.
    Cheap means close, centred and well away from other parts. A place that reads as the number
    of another part is left out: as near to a part of the same kind, much nearer to any part, or
    (for parts up to 0805) centred on a neighbour."""
    out = []
    longest = max(own[2] - own[0], own[3] - own[1])
    step = 0.05 if longest < 2.5 else 0.1 if longest < 5 else 0.3
    for style, (dx0, dy0, dx1, dy1) in sizes.items():
        tw, th = dx1 - dx0, dy1 - dy0
        extra = (0.3 if style[0] else 0) + (0.4 if style[1] < 1 else 0)
        for side in range(4):
            across = side < 2                                     # above or below the part
            span, mid = (tw, (own[0] + own[2]) / 2) if across else (th, (own[1] + own[3]) / 2)
            reach = ((own[2] - own[0]) if across else (own[3] - own[1])) / 2 + span / 2
            n = int(reach / step)
            for k in range(-n, n + 1):
                for g in range(int((far - PAD_GAP) / 0.1) + 1):
                    d = PAD_GAP + g * 0.1
                    if across:
                        x0, y0 = mid + k * step - tw / 2, own[1] - d - th if side == 0 else own[3] + d
                    else:
                        x0, y0 = own[0] - d - tw if side == 2 else own[2] + d, mid + k * step - th / 2
                    q = (x0, y0, x0 + tw, y0 + th)
                    if q[0] < .6 or q[1] < .6 or q[2] > W - .6 or q[3] > H - .6:
                        continue
                    if any(hit(q, r, m) for r, m in blocked):
                        continue
                    mine = gap(q, own)
                    rival = min((gap(q, r) for r, _, _ in others), default=9)
                    if rival < mine - 0.4 or any(same and gap(q, r) < mine + 0.02 for r, same, _ in others):
                        continue
                    if longest < 3 and any(apart(q, r) < apart(q, own) * (0.9 if twin else 0.5)
                                           for r, _, twin in others):
                        continue
                    cost = mine + 0.25 * abs(k * step) + extra + 2 * max(0, 0.5 - rival)
                    if rival < mine + 0.1:
                        cost += 1.5 + 3 * max(0, mine - rival)
                    cost += 0.1 * sum(q[0] < x < q[2] and q[1] < y < q[3] for x, y in vias)
                    out.append((round(cost, 4), q, style))
    out.sort()
    return out


def crowd(s, t):
    """Whether two chosen spots are too close to read as two numbers."""
    a, b, turn = s[1], t[1], s[2][0]
    if turn != t[2][0]:
        return hit(a, b, TEXT_GAP)
    gx, gy = (TEXT_GAP, WORD_GAP) if turn else (WORD_GAP, TEXT_GAP)
    return a[0] < b[2] + gx and b[0] < a[2] + gx and a[1] < b[3] + gy and b[1] < a[3] + gy


def settle(options, turns=2000):
    """Choose one spot per label so that no two touch. A label may push others out of its spot;
    they look for a new one, and labels that are often pushed become harder to push. The best
    arrangement seen is kept."""
    refs = sorted((r for r in options if options[r]), key=lambda r: (len(options[r]), r))
    zone = {r: union([s[1] for s in options[r]]) for r in refs}
    close = {r: [o for o in refs if o != r and hit(zone[r], zone[o], WORD_GAP)] for r in refs}
    at, weight, best, todo = {}, dict.fromkeys(refs, 1.0), None, list(refs)

    def rivals(r, spot):
        return [o for o in close[r] if o in at and crowd(spot, at[o])]
    for _ in range(turns):
        score = (len(todo), sum(s[0] for s in at.values()))
        if best is None or score < best[0]:
            best = (score, dict(at))
        if not todo:
            break
        r, pick = todo.pop(0), None
        for s in options[r]:
            if pick and s[0] >= pick[0]:
                break
            push = rivals(r, s)
            cost = s[0] + sum(weight[o] for o in push)
            if pick is None or cost < pick[0]:
                pick = (cost, s, push)
        for o in pick[2]:
            del at[o]; weight[o] += 1; todo.append(o)
        at[r] = pick[1]
    at = best[1]
    moved = True
    while moved:                                                  # then move each to its best free spot
        moved = False
        for r in refs:
            for s in options[r]:
                if r in at and s[0] >= at[r][0]:
                    break
                if not rivals(r, s):
                    at[r] = s; moved = True
                    break
    return at


def silkscreen(board, c):
    pads = [r for r, *_ in c.pads]
    screws = [(x - 3.1, y - 3.1, x + 3.1, y + 3.1) for x, y in HOLES]      # under an M3 screw head
    fps = {f.GetReference(): f for f in board.GetFootprints()}
    lines, bodies, parts = [], [], {}
    for ref, fp in fps.items():
        shapes = [g for g in fp.GraphicalItems() if g.Type() == pcbnew.PCB_SHAPE_T]
        silk = [box(g) for g in shapes if g.GetLayer() == F_SilkS]
        body = [box(g) for g in shapes if g.GetLayer() == pcbnew.F_Fab]
        lines += silk
        if ref.startswith("H"):
            continue
        if body:                                                  # solder jumpers and test points have none
            bodies.append(union(body))
        parts[ref] = union((body or silk) + [r for r, _, _, o, _ in c.pads if o == ref])
    placed = []
    for s, x, y, h, ang, just, *wide in LABELS:
        t = pcbnew.PCB_TEXT(board)
        t.SetText(s); t.SetLayer(F_SilkS); text_size(t, h, *wide)
        t.SetHorizJustify({-1: pcbnew.GR_TEXT_H_ALIGN_LEFT, 0: pcbnew.GR_TEXT_H_ALIGN_CENTER,
                           1: pcbnew.GR_TEXT_H_ALIGN_RIGHT}[just])
        t.SetTextAngleDegrees(ang); t.SetPosition(V(x, y)); board.Add(t)
        b = ink(t)
        for what, items, g in (("pad", pads, PAD_GAP), ("line", lines, LINE_GAP), ("part", bodies, 0),
                               ("label", placed, 0.2)):
            near = [r for r in items if hit(b, r, g - 0.001)]
            if near:
                print("label", repr(s), "at", x, y, "is too close to a", what, near[0])
        placed.append(b)
    blocked = [(r, PAD_GAP) for r in pads] + [(r, LINE_GAP) for r in lines] \
        + [(r, 0.1) for r in bodies] + [(r, 0) for r in screws] + [(r, TEXT_GAP) for r in placed] + [(PIN_ROW, 0)]
    options, middle = {}, {}
    for ref, fp in fps.items():
        r = fp.Reference()
        text_size(fp.Value(), 0.6); fp.Value().SetLayer(pcbnew.F_Fab)
        r.SetVisible(ref not in RELABELLED | NO_ROOM and not ref.startswith("H"))
        if not r.IsVisible():
            continue
        r.SetLayer(F_SilkS); r.SetKeepUpright(True); r.SetPosition(V(0, 0))
        sizes = {}
        for ang, wide in ((0, 1.0), (90, 1.0), (0, 0.75), (90, 0.75)):          # narrow letters as a last resort
            text_size(r, 1.0, wide); r.SetTextAngleDegrees(ang); sizes[ang, wide] = ink(r)
        middle[ref] = sizes
        own = parts[ref]
        if ref == "U12":
            own = (6.25, 0.6, 25.75, 20.2)                        # without the antenna
        small = ref[0] in "RCF"
        far = 1.6 if small else 2.6
        zone = (own[0] - 8, own[1] - 8, own[2] + 8, own[3] + 8)
        near = [(b, g) for b, g in blocked if hit(b, zone)]
        others = [(b, kind(o) == kind(ref), alike(b, own)) for o, b in parts.items() if o != ref and hit(b, zone)]
        vias = [(x, y) for x, y, _ in c.vias if hit((x, y, x, y), zone)]
        options[ref] = spots(own, sizes, near, others, vias, far)
    at = settle(options)
    for ref in options:
        r = fps[ref].Reference()
        if ref not in at:
            r.SetPosition(fps[ref].GetPosition()); r.SetVisible(False); continue
        _, q, style = at[ref]
        zero = middle[ref][style]
        text_size(r, 1.0, style[1]); r.SetTextAngleDegrees(style[0])
        r.SetPosition(V(q[0] - zero[0], q[1] - zero[1]))
    print("numbers left to the assembly drawing:", *sorted(NO_ROOM & set(fps)))
    if set(options) - set(at):
        print("NO PLACE FOUND, add to NO_ROOM and the docs:", *sorted(set(options) - set(at)))


def pin_tables(board, fps):
    """Pinouts of the two target headers on the back, taken from the netlist. Rows line up
    with the pins and read outwards from the header."""
    solder = pcbnew.SHAPE_POLY_SET()
    for p in (p for f in fps.values() for p in f.Pads() if p.IsOnLayer(pcbnew.B_Mask)):
        p.TransformShapeToPolygon(solder, B_Cu, MM(PAD_GAP), MM(0.005), pcbnew.ERROR_OUTSIDE)

    def text(s, x, y, h=1.0):
        t = pcbnew.PCB_TEXT(board)
        t.SetText(s); t.SetLayer(B_SilkS); t.SetMirrored(True); text_size(t, h)
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT); t.SetPosition(V(x, y)); board.Add(t)
        touch = strokes(t); touch.BooleanIntersection(solder)
        if touch.OutlineCount():
            print("back label", repr(s), "is too close to a pad")

    def name(pad):
        n = pad.GetNetname().split("/")[-1].removesuffix("_B")
        way = "<" if n in INPUTS or n == "VREF_IN" else ">" if n in OUTPUTS + ["SPI_MISO"] else ""
        return f"{pad.GetNumber()} {way}{n}"
    for ref, title, moved in (("J4", "J4  1-10: MCU SIDE   11-20: PERIPHERAL SIDE", {}),
                              ("J3", "J3  BUS TAP", {9: 65.4, 10: 71.4})):     # JP1 in the way
        pads = {int(p.GetNumber()): p for p in fps[ref].Pads()}
        y1 = mm(pads[1].GetPosition().y) - OY
        text(title, 91.3, y1 - 2.1)
        for k in range(10):
            text(f"{name(pads[2 * k + 1]):<14}{name(pads[2 * k + 2])}", 91.3, moved.get(k + 1, y1 + 2.54 * k))
    text("> OUT OF HARDFUZZ   < INTO IT", 91.3, 40.2)
    text("VREF: 3.3-5 V FROM THE TARGET", 91.3, 38.4)


def relabel():
    """Print all labels again on a finished board. Copper is not touched."""
    if '"GND top"' not in open(PCB).read():
        raise SystemExit("this board is not finished: run route_board.py first")
    board = pcbnew.LoadBoard(PCB)
    for d in list(board.GetDrawings()):
        if d.Type() == pcbnew.PCB_TEXT_T and d.GetLayer() in (F_SilkS, B_SilkS):
            board.Delete(d)
    fps = {f.GetReference(): f for f in board.GetFootprints()}
    c = Copper(board, fps, {})
    c.absorb()
    silkscreen(board, c)
    pin_tables(board, fps)
    pcbnew.SaveBoard(PCB, board, True)


def finish():
    board = pcbnew.LoadBoard(PCB)
    fps = {f.GetReference(): f for f in board.GetFootprints()}
    nets = {str(k): v for k, v in board.GetNetsByName().items()}
    c = Copper(board, fps, nets)
    c.absorb()
    c.lanes += [(r, None) for r in INDUCTORS]
    edge = [(0.5, 0.5), (W - 0.5, 0.5), (W - 0.5, H - 0.5), (0.5, H - 0.5)]
    pour(board, nets["GND"], F_Cu, edge, name="GND top")
    pour(board, nets["GND"], B_Cu, edge, name="GND bottom")
    pour(board, nets["+1V2"], F_Cu, [(46, 36), (62, 36), (62, 52), (46, 52)], 2, "core", True)
    # no outer pour among the header pins: it only leaves slivers, and those ground pins
    # reach the solid plane directly
    for x0, y0, x1, y1 in NO_POUR:
        z = pcbnew.ZONE(board)
        z.SetIsRuleArea(True); z.SetZoneName("no pour"); z.SetLayerSet(_lset(F_Cu, B_Cu))
        z.SetDoNotAllowZoneFills(True); z.SetDoNotAllowTracks(False); z.SetDoNotAllowVias(False)
        z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)
        o = z.Outline(); o.NewOutline()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            p = V(x, y); o.Append(p.x, p.y)
        board.Add(z)
    print("ground stitching vias:", stitch_ground(c))
    silkscreen(board, c)
    pin_tables(board, fps)
    tb = board.GetTitleBlock()
    tb.SetTitle("HardFuzz v1"); tb.SetRevision("B"); tb.SetDate("2026-12-27")
    tb.SetComment(0, "4 layers, 100 x 80 mm: signal / GND / +3V3 / signal, 7628 prepreg")
    for r, net, smd, ref, p in c.pads:                      # connector grounds: diagonal spokes
        if net == "GND" and not smd and ref[0] == "J":      # dodge the tracks between the rows
            p.SetThermalSpokeAngleDegrees(45)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(PCB, board, True)
    t = open(PCB).read()
    if "(stackup" not in t:
        t = re.sub(r"(\n\t\(setup\n)", lambda m: m.group(1) + STACKUP, t, count=1)
        open(PCB, "w").write(t)
