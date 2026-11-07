#!/usr/bin/env python3
"""Generate an animated SVG of a pelican riding a bicycle.

Animation model
---------------
* One crank revolution = CRANK_DUR. Crank angle theta drives the whole cycle.
* The crank group rotates 0->360 deg; each pedal sits in a NESTED group that
  counter-rotates -360 deg, so the pedal stays level. (A nested group is used
  because SMIL `animateTransform` REPLACES the element's `transform` attribute
  rather than composing with it.)
* Wheels spin at WHEEL_DUR - a faster gear ratio than the crank.
* The body bobs vertically at 2x the crank frequency.
* Both legs are solved with 2-segment inverse kinematics. The IK produces two
  ABSOLUTE link angles, which drive nested rotation groups (thigh -> shank ->
  foot). The foot group counter-rotates by -(shank angle - 90 deg) so the foot
  always lands flat on the pedal.
* Legs use a 32-keyframe angular sequence; linear interpolation of the angles
  keeps the feet on the pedals to within a fraction of a pixel.
"""

import math

# ---------------------------------------------------------------- parameters
W, H = 960, 560
CRANK_DUR = "1.2s"
WHEEL_DUR = "0.72s"
FRAMES = 32

REAR_HUB = (188.0, 398.0)
FRONT_HUB = (478.0, 398.0)
WHEEL_R = 68.0
BB = (332.0, 392.0)          # bottom bracket
CRANK_R = 26.0
CHAIN_RING_R = 22.0
COG_R = 9.0

HIP_NEAR = (309.0, 288.0)
HIP_FAR = (337.0, 288.0)
L_THIGH = 74.0
L_SHANK = 74.0
BOB_AMP = 3.2

BODY_C = (322.0, 248.0)
BODY_RX, BODY_RY = 88.0, 55.0

PAL = dict(
    sky1="#d7ecf6", sky2="#eef8fb",
    sun="#ffe9b0",
    cloud="#ffffff",
    hill1="#cfe0d4", hill2="#bcd3c4",
    grass="#9ec49a",
    road="#b7bfc4", road_dash="#eef2f4",
    frame="#2b7a8c", frame2="#1d5b69", accent="#e2703a",
    tire="#2f3437", rim="#cfd8dc", spoke="#aebbc0", hub="#8d979b",
    chain="#6f7a7f",
    body="#f7f2e4", belly="#fffdf6", wing="#6d6357", wingtip="#4b443a",
    tail="#d9d2c2",
    beak="#f2a326", beak_dark="#d9861a", pouch="#eaa64f", pouch_shade="#d28c3c",
    leg="#7d7164", leg_dark="#655a4e", foot="#8d8073",
    eye_ring="#f6d67a", eye="#141414", glint="#ffffff",
)


def n(v):
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def vals(seq):
    return ";".join(n(v) for v in seq)


def ik_angles(hip, foot, l1, l2):
    """2-link IK -> (knee_pos, thigh_angle_deg, shank_angle_deg).

    The knee is placed on the BACKWARD side of the hip->foot line, which is
    how a bird's (apparently) backwards-bending ankle reads on screen.
    Angles are measured in SVG space (y grows downward).
    """
    vx, vy = foot[0] - hip[0], foot[1] - hip[1]
    d = math.hypot(vx, vy)
    d = max(abs(l1 - l2) + 1e-3, min(d, l1 + l2 - 1e-3))
    a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    ux, uy = vx / d, vy / d
    mx, my = hip[0] + a * ux, hip[1] + a * uy
    px, py = -uy, ux            # perpendicular (left-hand side of the hip->foot dir)
    # choose the solution whose knee sits further back (smaller x)
    k1 = (mx + h * px, my + h * py)
    k2 = (mx - h * px, my - h * py)
    knee = k1 if k1[0] <= k2[0] else k2
    t1 = math.degrees(math.atan2(knee[1] - hip[1], knee[0] - hip[0]))
    t2 = math.degrees(math.atan2(foot[1] - knee[1], foot[0] - knee[0]))
    return knee, t1, t2


# ---------------------------------------------------------------- keyframes
frames = []
for k in range(FRAMES):
    th = 2 * math.pi * k / FRAMES
    bob = BOB_AMP * math.sin(2 * th)

    pedal_near = (BB[0] + CRANK_R * math.cos(th), BB[1] + CRANK_R * math.sin(th))
    pedal_far = (BB[0] - CRANK_R * math.cos(th), BB[1] - CRANK_R * math.sin(th))

    legs = {}
    for tag, hip_xy, pedal in (("near", HIP_NEAR, pedal_near), ("far", HIP_FAR, pedal_far)):
        hip = (hip_xy[0], hip_xy[1] + bob)      # the hip rides with the body bob
        knee, t1, t2 = ik_angles(hip, pedal, L_THIGH, L_SHANK)
        legs[tag] = dict(t1=t1, t2=t2)

    frames.append(dict(bob=bob, **legs))


# ---------------------------------------------------------------- SVG parts
def leg_group(tag):
    """Nested rotation groups: thigh -> shank -> foot."""
    th_deg = [fr[f"{tag}_t1"] for fr in frames]
    sh_deg = [fr[f"{tag}_t2"] for fr in frames]

    # absolute rotation of each link (the segment itself is drawn pointing down)
    thigh_rot = [t - 90.0 for t in th_deg]
    # shank rotation is RELATIVE to the thigh
    shank_rot = [s - t for s, t in zip(sh_deg, th_deg)]
    # foot counter-rotation makes the foot horizontal again
    foot_rot = [-(s - 90.0) for s in sh_deg]

    c, dark = PAL["leg"], PAL["leg_dark"]
    out = [f'<g class="leg leg-{tag}">']
    out.append(
        f'<g transform="translate({n(HIP_NEAR[0] if tag == "near" else HIP_FAR[0])},'
        f'{n(HIP_NEAR[1] if tag == "near" else HIP_FAR[1])})">'
    )

    # --- thigh
    out.append('<g>')
    out.append(
        f'<animateTransform attributeName="transform" type="rotate" dur="{CRANK_DUR}" '
        f'repeatCount="indefinite" values="{";".join(f"{n(v)} 0 0" for v in thigh_rot)}" />'
    )
    out.append(
        f'<line x1="0" y1="0" x2="0" y2="{n(L_THIGH)}" stroke="{c}" stroke-width="13" '
        f'stroke-linecap="round" fill="none" />'
    )
    # --- knee joint marker
    out.append(f'<g transform="translate(0,{n(L_THIGH)})">')
    out.append(f'<circle cx="0" cy="0" r="6" fill="{dark}" />')

    # --- shank
    out.append('<g>')
    out.append(
        f'<animateTransform attributeName="transform" type="rotate" dur="{CRANK_DUR}" '
        f'repeatCount="indefinite" values="{";".join(f"{n(v)} 0 0" for v in shank_rot)}" />'
    )
    out.append(
        f'<line x1="0" y1="0" x2="0" y2="{n(L_SHANK)}" stroke="{c}" stroke-width="10" '
        f'stroke-linecap="round" fill="none" />'
    )
    # --- foot, counter-rotated to stay level
    out.append(f'<g transform="translate(0,{n(L_SHANK)})">')
    out.append('<g>')
    out.append(
        f'<animateTransform attributeName="transform" type="rotate" dur="{CRANK_DUR}" '
        f'repeatCount="indefinite" values="{";".join(f"{n(v)} 0 0" for v in foot_rot)}" />'
    )
    out.append(
        f'<path d="M -11,-3 C -6,-11 3,-13 12,-9 L 21,-4 C 15,0 6,3 -1,2 L -9,0 Z" '
        f'fill="{PAL["foot"]}" stroke="{dark}" stroke-width="1.3" stroke-linejoin="round" />'
        f'<path d="M -2,-9 L 13,-4 M -3,-4 L 16,-1" stroke="{dark}" stroke-width="1" '
        f'opacity="0.5" fill="none" />'
    )
    out.append("</g></g>")   # foot
    out.append("</g></g>")   # shank + knee
    out.append("</g>")       # thigh
    out.append("</g>")       # hip translate
    out.append("</g>")       # leg
    return "\n".join(out)


def wheel(cx, cy, r, spokes=14):
    parts = [f'<g transform="translate({n(cx)},{n(cy)})">', "<g>"]
    parts.append(
        f'<animateTransform attributeName="transform" type="rotate" from="0 0 0" to="360 0 0" '
        f'dur="{WHEEL_DUR}" repeatCount="indefinite" />'
    )
    for i in range(spokes):
        a = 2 * math.pi * i / spokes
        x, y = (r - 9) * math.cos(a), (r - 9) * math.sin(a)
        parts.append(f'<line x1="0" y1="0" x2="{n(x)}" y2="{n(y)}" stroke="{PAL["spoke"]}" stroke-width="1.6" />')
    parts.append(f'<circle cx="0" cy="0" r="{n(r - 7)}" fill="none" stroke="{PAL["rim"]}" stroke-width="4" />')
    parts.append(f'<circle cx="0" cy="0" r="5" fill="{PAL["hub"]}" />')
    parts.append(f'<rect x="-1.6" y="{n(-r + 5)}" width="3.2" height="9" fill="{PAL["accent"]}" rx="1.4" />')
    parts.append("</g>")
    parts.append(f'<circle cx="0" cy="0" r="{n(r)}" fill="none" stroke="{PAL["tire"]}" stroke-width="9" />')
    parts.append(f'<circle cx="0" cy="0" r="{n(r - 4.5)}" fill="none" stroke="#454b4f" stroke-width="1.2" opacity="0.7" />')
    parts.append("</g>")
    return "\n".join(parts)


def tangent(c1, r1, c2, r2, side):
    dx, dy = c2[0] - c1[0], c2[1] - c1[1]
    d = math.hypot(dx, dy)
    nx = (r1 - r2) / d
    ny = side * math.sqrt(max(0.0, 1 - nx * nx))
    return ((c1[0] + r1 * nx, c1[1] + r1 * ny), (c2[0] + r2 * nx, c2[1] + r2 * ny))


pu1, pu2 = tangent(REAR_HUB, COG_R, BB, CHAIN_RING_R, -1)
pl1, pl2 = tangent(REAR_HUB, COG_R, BB, CHAIN_RING_R, 1)
chain_path = (
    f"M {n(pu1[0])} {n(pu1[1])} L {n(pu2[0])} {n(pu2[1])} "
    f"A {n(CHAIN_RING_R)} {n(CHAIN_RING_R)} 0 0 1 {n(pl2[0])} {n(pl2[1])} "
    f"L {n(pl1[0])} {n(pl1[1])} "
    f"A {n(COG_R)} {n(COG_R)} 0 0 1 {n(pu1[0])} {n(pu1[1])} Z"
)

svg = [
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
    f'role="img" aria-label="A pelican pedalling a bicycle">'
]
svg.append("""<defs>
  <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#%s"/><stop offset="1" stop-color="#%s"/>
  </linearGradient>
  <radialGradient id="sunGlow" cx="0.5" cy="0.5" r="0.5">
    <stop offset="0" stop-color="#%s" stop-opacity="0.95"/>
    <stop offset="1" stop-color="#%s" stop-opacity="0"/>
  </radialGradient>
  <linearGradient id="bodyG" x1="0" y1="0" x2="0.3" y2="1">
    <stop offset="0" stop-color="#%s"/><stop offset="1" stop-color="#%s"/>
  </linearGradient>
  <linearGradient id="pouchG" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#%s"/><stop offset="1" stop-color="#%s"/>
  </linearGradient>
</defs>""" % (PAL["sky1"][1:], PAL["sky2"][1:], PAL["sun"][1:], PAL["sun"][1:],
             PAL["body"][1:], PAL["belly"][1:], PAL["pouch"][1:], PAL["pouch_shade"][1:]))

# ---- background
svg.append(f'<rect width="{W}" height="{H}" fill="url(#sky)" />')
svg.append(f'<circle cx="820" cy="86" r="120" fill="url(#sunGlow)" />')
svg.append(f'<circle cx="820" cy="86" r="40" fill="{PAL["sun"]}" opacity="0.9" />')
svg.append(f'<ellipse cx="180" cy="330" rx="300" ry="120" fill="{PAL["hill1"]}" opacity="0.75" />')
svg.append(f'<ellipse cx="560" cy="352" rx="330" ry="110" fill="{PAL["hill2"]}" opacity="0.7" />')
for cx, cy, s, o in ((130, 96, 1.0, 0.9), (330, 62, 0.75, 0.8), (620, 120, 0.9, 0.7)):
    svg.append(
        f'<g opacity="{o}" transform="translate({cx},{cy}) scale({s})" fill="{PAL["cloud"]}">'
        f'<ellipse cx="0" cy="0" rx="42" ry="20"/><ellipse cx="32" cy="6" rx="30" ry="15"/>'
        f'<ellipse cx="-28" cy="7" rx="26" ry="13"/></g>'
    )

# ---- road with scrolling dashes
svg.append(f'<rect x="0" y="466" width="{W}" height="{H - 466}" fill="{PAL["grass"]}" />')
svg.append(f'<rect x="0" y="500" width="{W}" height="{H - 500}" fill="{PAL["road"]}" />')
svg.append('<g>')
svg.append(f'<animateTransform attributeName="transform" type="translate" from="0 0" to="-130 0" '
           f'dur="{CRANK_DUR}" repeatCount="indefinite" />')
x = -140.0
while x < W + 140:
    svg.append(f'<rect x="{n(x)}" y="516" width="62" height="7" rx="3.5" fill="{PAL["road_dash"]}" />')
    x += 130
svg.append("</g>")

# ---- ground shadow
bobs = [fr["bob"] for fr in frames]
svg.append(f'<ellipse cx="332" cy="474" rx="152" ry="13" fill="#000000" opacity="0.13">'
           f'<animate attributeName="rx" dur="{CRANK_DUR}" repeatCount="indefinite" '
           f'values="{vals([152 - b * 3.0 for b in bobs])}" /></ellipse>')
svg.append('<ellipse cx="332" cy="474" rx="120" ry="8" fill="#000000" opacity="0.10" />')

# ---- rear wheel
svg.append(wheel(*REAR_HUB, WHEEL_R))

# ---- frame
F, F2 = PAL["frame"], PAL["frame2"]
svg.append('<g fill="none" stroke-linecap="round" stroke-linejoin="round">')
svg.append(f'<path d="M {n(REAR_HUB[0])},{n(REAR_HUB[1])} L {n(BB[0])},{n(BB[1])}" stroke="{F}" stroke-width="8" />')
svg.append(f'<path d="M {n(REAR_HUB[0])},{n(REAR_HUB[1])} L 258,302" stroke="{F}" stroke-width="7" />')
svg.append(f'<path d="M 258,302 L {n(BB[0])},{n(BB[1])}" stroke="{F}" stroke-width="9" />')
svg.append(f'<path d="M 258,302 L 412,292" stroke="{F}" stroke-width="9" />')
svg.append(f'<path d="M {n(BB[0])},{n(BB[1])} L 402,336" stroke="{F}" stroke-width="9" />')
svg.append(f'<path d="M 412,292 L 400,338" stroke="{F2}" stroke-width="11" />')
svg.append(f'<path d="M 400,338 L {n(FRONT_HUB[0])},{n(FRONT_HUB[1])}" stroke="{F}" stroke-width="8" />')
svg.append(f'<path d="M 412,292 L 402,270" stroke="{F2}" stroke-width="7" />')
svg.append(f'<path d="M 388,264 Q 402,256 418,263" stroke="{F2}" stroke-width="7" />')
svg.append("</g>")
svg.append(f'<path d="M 236,294 Q 258,284 282,293 L 277,302 L 241,302 Z" fill="{PAL["tire"]}" />')
svg.append(f'<circle cx="{n(BB[0])}" cy="{n(BB[1])}" r="{n(CHAIN_RING_R)}" fill="none" stroke="{F2}" stroke-width="5" />')
svg.append(f'<circle cx="{n(REAR_HUB[0])}" cy="{n(REAR_HUB[1])}" r="{n(COG_R)}" fill="none" stroke="{F2}" stroke-width="4" />')

# ---- chain
svg.append(
    f'<path d="{chain_path}" fill="none" stroke="{PAL["chain"]}" stroke-width="4" '
    f'stroke-linecap="round" stroke-dasharray="6 4">'
    f'<animate attributeName="stroke-dashoffset" from="0" to="-10" dur="0.5s" repeatCount="indefinite" />'
    f"</path>"
)

# ---- front wheel
svg.append(wheel(*FRONT_HUB, WHEEL_R))

# ---- crank + pedals (nested groups so animateTransform never fights `transform`)
svg.append(f'<g transform="translate({n(BB[0])},{n(BB[1])})">')
svg.append("<g>")
svg.append(f'<animateTransform attributeName="transform" type="rotate" from="0 0 0" to="360 0 0" '
           f'dur="{CRANK_DUR}" repeatCount="indefinite" />')
for sign, col in ((-1, PAL["leg_dark"]), (1, PAL["leg_dark"])):
    svg.append(f'<line x1="0" y1="0" x2="{n(sign * CRANK_R)}" y2="0" stroke="{col}" '
               f'stroke-width="7" stroke-linecap="round" />')
    svg.append(f'<g transform="translate({n(sign * CRANK_R)},0)">')
    svg.append('<g>')
    svg.append(f'<animateTransform attributeName="transform" type="rotate" from="0 0 0" to="-360 0 0" '
               f'dur="{CRANK_DUR}" repeatCount="indefinite" />')
    svg.append(f'<rect x="-13" y="-3.5" width="26" height="7" rx="3" fill="{PAL["tire"]}" />')
    svg.append("</g></g>")
svg.append(f'<circle cx="0" cy="0" r="6" fill="{PAL["hub"]}" />')
svg.append("</g></g>")

# ---- far leg, body, near leg
svg.append(leg_group("far"))

svg.append("<g>")
svg.append(f'<animateTransform attributeName="transform" type="translate" dur="{CRANK_DUR}" '
           f'repeatCount="indefinite" values="{";".join(f"0 {n(b)}" for b in bobs)}" />')
svg.append(f'<g transform="translate({n(BODY_C[0])},{n(BODY_C[1])})">')
svg.append(f'<path d="M -62,-22 L -116,-46 L -104,-16 L -120,-4 L -66,4 Z" fill="{PAL["tail"]}" stroke="#bdb4a2" stroke-width="1.4" stroke-linejoin="round" />')
svg.append(f'<ellipse cx="0" cy="0" rx="{n(BODY_RX)}" ry="{n(BODY_RY)}" fill="url(#bodyG)" stroke="#ded5c2" stroke-width="1.6" />')
svg.append(f'<ellipse cx="14" cy="26" rx="56" ry="26" fill="{PAL["belly"]}" opacity="0.9" />')
svg.append(f'<path d="M -34,-12 Q -74,-30 -104,-24 Q -86,4 -40,14 Q -18,6 -34,-12 Z" fill="{PAL["wing"]}" />')
svg.append(f'<path d="M -62,-18 Q -88,-28 -104,-24 Q -92,-2 -60,6 Z" fill="{PAL["wingtip"]}" opacity="0.85" />')
svg.append(f'<path d="M -20,-14 Q -30,4 -14,16" fill="none" stroke="{PAL["wingtip"]}" stroke-width="1.6" opacity="0.6" />')
svg.append(f'<path d="M 34,-16 C 60,-46 44,-78 66,-104" fill="none" stroke="url(#bodyG)" stroke-width="34" stroke-linecap="round" />')
svg.append(f'<ellipse cx="74" cy="-112" rx="35" ry="29" fill="url(#bodyG)" stroke="#ded5c2" stroke-width="1.6" />')
svg.append(f'<path d="M 96,-124 C 140,-120 186,-110 226,-100 C 232,-98 232,-93 226,-92 C 180,-92 134,-100 94,-108 Z" fill="{PAL["beak"]}" stroke="{PAL["beak_dark"]}" stroke-width="1.6" stroke-linejoin="round" />')
svg.append(f'<path d="M 94,-108 C 134,-100 180,-92 226,-92 C 214,-58 158,-44 128,-52 C 106,-60 96,-84 94,-108 Z" fill="url(#pouchG)" stroke="{PAL["pouch_shade"]}" stroke-width="1.6" stroke-linejoin="round" />')
svg.append(f'<path d="M 100,-96 C 128,-80 176,-72 220,-78" fill="none" stroke="{PAL["pouch_shade"]}" stroke-width="1.4" opacity="0.6" />')
svg.append(f'<path d="M 96,-116 C 140,-112 186,-103 226,-95" fill="none" stroke="{PAL["beak_dark"]}" stroke-width="1.2" opacity="0.55" />')
svg.append(f'<circle cx="88" cy="-122" r="8.5" fill="{PAL["eye_ring"]}" />')
svg.append(f'<circle cx="88" cy="-122" r="5" fill="{PAL["eye"]}" />')
svg.append(f'<circle cx="90" cy="-124" r="1.7" fill="{PAL["glint"]}" />')
svg.append(f'<path d="M 78,-132 C 88,-138 100,-137 106,-132" fill="none" stroke="{PAL["wingtip"]}" stroke-width="2.4" stroke-linecap="round" opacity="0.75" />')
svg.append("</g></g>")

svg.append(leg_group("near"))

# ---- speed streaks
for sy, o, wdt in ((300, 0.30, 120), (332, 0.22, 90), (268, 0.18, 70)):
    svg.append(
        f'<g opacity="{o}"><rect x="0" y="{sy}" width="{wdt}" height="3.5" rx="1.75" fill="#ffffff" />'
        f'<animateTransform attributeName="transform" type="translate" from="{W} 0" to="-200 0" '
        f'dur="1.6s" repeatCount="indefinite" /></g>'
    )

svg.append("</svg>")

out = "\n".join(svg)
with open("pelican-bicycle.svg", "w", encoding="utf-8") as fh:
    fh.write(out)
print(f"wrote pelican-bicycle.svg ({len(out)} bytes, {FRAMES} keyframes)")
