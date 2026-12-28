"""Last stage of route_board.py: ground pours, stitching vias, silkscreen, stackup."""
import math, re
import pcbnew
from pcbnew import F_Cu, B_Cu, F_SilkS, B_SilkS
from board_layout import PCB, W, H, OX, OY, HOLES, INDUCTORS, V, Copper, _lset
from levelshift_sheet import INPUTS, OUTPUTS

MM, mm = pcbnew.FromMM, pcbnew.ToMM

# text, x, y, height, angle, justify (-1 left, 0 centre, 1 right)
LABELS = [
    ("HardFuzz v1 rev B", 47, 11, 1.8, 0, -1),
    ("SPI / UART / I2C / CAN fault injector", 47, 13.4, 1.0, 0, -1),
    ("ESP32 USB", 1.6, 22.9, 1.0, 0, -1), ("FPGA USB", 1.6, 49.4, 1.0, 0, -1),
    ("PWR", 50, 1.3, 1.0, 0, 0), ("BEAT", 55, 1.3, 1.0, 0, 0), ("ARM", 60, 1.3, 1.0, 0, 0),
    ("DONE", 65, 1.3, 1.0, 0, 0), ("BLE", 33.8, 4.4, 1.0, 0, 0),
    ("ESP RST", 33.5, 8.2, 1.0, 0, 0), ("ESP BOOT", 33.5, 14.0, 1.0, 0, 0),
    ("FPGA RESET", 36.5, 72.7, 1.0, 0, 0),
    ("DUT UART", 79.4, 3.0, 1.0, 0, 1),
    ("TX", 82, 5.6, 0.8, 0, 0), ("RX", 84.5, 5.6, 0.8, 0, 0),
    ("GND", 87.1, 5.6, 0.8, 0, 0), ("VREF", 90.2, 5.6, 0.8, 0, 0),
    ("TARGET", 88.3, 36, 1.0, 90, 0), ("BUS TAP", 91.4, 48.9, 1.0, 90, 0),
    ("VREF 9", 92.2, 55.46, 1.0, 0, 1),
    ("QWIIC (VREF)", 70.6, 72.9, 0.8, 0, 0),
    ("CAN", 75.3, 71.6, 1.0, 0, 0), ("H", 78.3, 71.6, 1.0, 0, 0), ("L", 80.84, 71.6, 1.0, 0, 0),
    ("G", 83.38, 71.6, 1.0, 0, 0),
    ("H", 85.3, 67.0, 1.0, 0, 0), ("L", 85.3, 69.54, 1.0, 0, 0),          # JP1 shunt rows
    ("120R TERM:", 89.2, 71.8, 0.8, 0, 0), ("H-H, L-L", 89.4, 73.0, 0.8, 0, 0),
    ("3V3", 46, 74.4, 0.8, 0, 0), ("G", 48.54, 74.4, 0.8, 0, 0), ("SCK", 51.08, 74.4, 0.8, 0, 0),
    ("SI", 53.62, 74.4, 0.8, 0, 0), ("SO", 56.16, 74.4, 0.8, 0, 0), ("CS", 58.7, 74.4, 0.8, 0, 0),
    ("RST", 61.24, 74.4, 0.8, 0, 0), ("DONE", 62.75, 74.4, 0.8, 0, -1),
    ("5V", 20.6, 25.7, 1.0, 0, 0), ("3V3", 36, 30.35, 0.9, 0, 0), ("1V2", 39.6, 26.85, 0.9, 0, 0),
    ("PG", 32.4, 30.35, 0.9, 0, 0), ("GND", 36, 43, 1.0, 0, 0), ("GND", 80, 16, 1.0, 0, 0),
]
# these references are replaced by the labels above
RELABELLED = {"TP1", "TP2", "TP3", "TP4", "TP5", "TP6", "D1", "D40", "D42", "D43", "D50"}
# x, y, angle[, height] where the automatic spot would be ambiguous
REF_AT = {"J5": (87.4, 77.2, 0), "J2": (66.3, 78.2, 90), "JP2": (80.1, 64.25, 90, 0.8)}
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


def hit(a, b, g=0.0):
    return a[0] < b[2] + g and b[0] < a[2] + g and a[1] < b[3] + g and b[1] < a[3] + g


def text_size(t, h):
    t.SetTextSize(pcbnew.VECTOR2I(MM(h), MM(h))); t.SetTextThickness(MM(max(0.15, round(h * 0.15, 3))))


def silkscreen(board, c):
    pads = [r for r, *_ in c.pads] + [(x - 1.7, y - 1.7, x + 1.7, y + 1.7) for x, y in HOLES]
    lines = []
    for fp in board.GetFootprints():
        for g in fp.GraphicalItems():
            if g.GetLayer() == F_SilkS and g.Type() == pcbnew.PCB_SHAPE_T:
                s, e = g.GetStart(), g.GetEnd()
                if g.GetShape() == pcbnew.SHAPE_T_SEGMENT:
                    lines.append((min(mm(s.x), mm(e.x)) - OX - .06, min(mm(s.y), mm(e.y)) - OY - .06,
                                  max(mm(s.x), mm(e.x)) - OX + .06, max(mm(s.y), mm(e.y)) - OY + .06))
                else:
                    lines.append(box(g))
    placed = []
    for s, x, y, h, ang, just in LABELS:
        t = pcbnew.PCB_TEXT(board)
        t.SetText(s); t.SetLayer(F_SilkS); text_size(t, h)
        t.SetHorizJustify({-1: pcbnew.GR_TEXT_H_ALIGN_LEFT, 0: pcbnew.GR_TEXT_H_ALIGN_CENTER,
                           1: pcbnew.GR_TEXT_H_ALIGN_RIGHT}[just])
        t.SetTextAngleDegrees(ang); t.SetPosition(V(x, y)); board.Add(t)
        b = box(t)
        clash = [r for r in pads + lines + placed if hit(b, r)]
        if clash:
            print("label", repr(s), "overlaps", len(clash), "item(s) at", x, y)
        placed.append(b)
    hidden = []
    fps = sorted(board.GetFootprints(), key=lambda f: (f.GetReference()[0] in "RC", f.GetReference()))
    for fp in fps:
        ref, r = fp.GetReference(), fp.Reference()
        text_size(fp.Value(), 0.6); fp.Value().SetLayer(pcbnew.F_Fab)
        if ref in RELABELLED or ref.startswith("H"):
            r.SetVisible(False); continue
        r.SetLayer(F_SilkS)
        cy = fp.GetCourtyard(F_Cu).BBox()
        bb = (mm(cy.GetLeft()) - OX, mm(cy.GetTop()) - OY, mm(cy.GetRight()) - OX, mm(cy.GetBottom()) - OY)
        if ref == "U12":
            bb = (6.25, 0.6, 25.75, 20.2)
        mx, my = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        done = False
        for h in REF_AT.get(ref, ())[3:] or ((1.0, 0.8) if ref[0] in "UJQYL" else (0.8,)):
            text_size(r, h)
            for ang in (0, 90):
                r.SetTextAngleDegrees(ang); r.SetKeepUpright(True); r.SetPosition(V(mx, my))
                b = box(r); tw, th = b[2] - b[0], b[3] - b[1]
                spots = []                      # never under the body, never far from a small part
                small = ref[0] in "RCF" or ref.startswith("RN")
                if ref in REF_AT:
                    r.SetTextAngleDegrees(REF_AT[ref][2]); b = box(r)
                    tw, th = b[2] - b[0], b[3] - b[1]; spots = [REF_AT[ref][:2]]
                for g in (0.05, 0.3) if small else (0.05, 0.4, 0.8, 1.2, 1.8, 2.5):
                    for f in (0, -.4, .4) if small else (0, -.5, .5, -.8, .8, -1, 1):
                        ox, oy = f * (bb[2] - bb[0]) / 2, f * (bb[3] - bb[1]) / 2
                        spots += [(mx + ox, bb[1] - th / 2 - g), (mx + ox, bb[3] + th / 2 + g),
                                  (bb[0] - tw / 2 - g, my + oy), (bb[2] + tw / 2 + g, my + oy)]
                for x, y in spots:
                    q = (x - tw / 2, y - th / 2, x + tw / 2, y + th / 2)
                    if q[0] < .6 or q[1] < .6 or q[2] > W - .6 or q[3] > H - .6:
                        continue
                    if any(hit(q, p, .05) for p in pads) or any(hit(q, p, .05) for p in lines) \
                            or any(hit(q, p, .1) for p in placed):
                        continue
                    r.SetPosition(V(x, y)); placed.append(q); done = True
                    break
                if done: break
            if done: break
        if ref in REF_AT and (not done or (x, y) != REF_AT[ref][:2]):
            print("reference", ref, "does not fit at", REF_AT[ref])
        if not done:
            r.SetPosition(V(mx, my)); r.SetVisible(False); hidden.append(ref)
    print("references left to the assembly drawing:", " ".join(hidden) or "none")


def pin_tables(board, fps):
    """Pinouts of the two target headers on the back, taken from the netlist. Rows line up
    with the pins and read outwards from the header."""
    def text(s, x, y, h=1.0):
        t = pcbnew.PCB_TEXT(board)
        t.SetText(s); t.SetLayer(B_SilkS); t.SetMirrored(True); text_size(t, h)
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT); t.SetPosition(V(x, y)); board.Add(t)

    def name(pad):
        n = pad.GetNetname().split("/")[-1].removesuffix("_B")
        way = "<" if n in INPUTS or n == "VREF_IN" else ">" if n in OUTPUTS + ["SPI_MISO"] else ""
        return f"{pad.GetNumber()} {way}{n}"
    for ref, title, moved in (("J4", "J4  1-10: MCU SIDE   11-20: PERIPHERAL SIDE", {}),
                              ("J3", "J3  BUS TAP", {10: 71.4})):              # row 10: JP1 in the way
        pads = {int(p.GetNumber()): p for p in fps[ref].Pads()}
        y1 = mm(pads[1].GetPosition().y) - OY
        text(title, 91.3, y1 - 2.1)
        for k in range(10):
            text(f"{name(pads[2 * k + 1]):<14}{name(pads[2 * k + 2])}", 91.3, moved.get(k + 1, y1 + 2.54 * k))
    text("> OUT OF HARDFUZZ   < INTO IT", 91.3, 40.2)
    text("VREF: 3.3-5 V FROM THE TARGET", 91.3, 38.4)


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
