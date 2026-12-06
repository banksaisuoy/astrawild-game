#!/usr/bin/env python3
"""
ASTRAWILD world map overhead view — assembles the 12 REAL exported .r16
zone heightmaps (seed 1337, Scripts/export_landscape_heightmaps.py) into
one 3.2 x 2.4 km overhead map with REAL gameplay coordinates.

Data sources (all real, no mock — WMP-1 session 2026-12-03):
  Content/Heightmaps/Zone_*_505.r16  (uint16 LE, 505x505, 0..65535 -> -256m..+256m)
  Design/DataTable/pois.json        (17 POIs, offset from zone center)
  Design/DataTable/work_sites.json  (14 work sites, offset from zone center)
  Zone grid mirrors export_landscape_heightmaps.py ZONES (Batch 8 4x3)
  Sea level -450 cm   (UAstrawildZoneSubsystem::GetSeaLevelZ)
  Camp = Dawn Fields zone center (WorldBootstrapper::GetCampCenterXY)

Usage:
  python3 Scripts/render_world_map.py [--out astrawild_world_map_seed1337.png]

Deps: numpy, matplotlib (pip install numpy matplotlib). Thai labels need a
Thai-capable font (Loma/Noto Sans Thai on Linux, Tahoma/Leelawadee on
Windows); falls back gracefully to the default sans font otherwise.

Fresh clone note: the .r16 files are LFS objects — if this script exits with
the pointer warning, run:  git lfs pull --include "Content/Heightmaps/*"
"""

import argparse
import math
import sys
from pathlib import Path

import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
import matplotlib.patheffects as pe

RES = 505
R16_HALF = 51200.0  # cm
SEA_LEVEL = -450.0  # cm

# ── Fonts: prefer a Thai-capable font, fall back to default sans ────────────
def pick_font():
    available = {f.name for f in fm.fontManager.ttflist}
    for cand in ("Loma", "Noto Sans Thai", "Leelawadee UI", "Tahoma"):
        if cand in available:
            return [cand, "DejaVu Sans"]
    return ["DejaVu Sans"]

plt.rcParams.update({
    "font.sans-serif": pick_font(),
    "axes.unicode_minus": False,
    "figure.facecolor": "#FFFFFF",
    "axes.facecolor": "#FFFFFF",
    "axes.edgecolor": "#E5E7EB",
    "axes.linewidth": 0.8,
    "xtick.major.size": 0, "ytick.major.size": 0,
    "xtick.labelsize": 9, "ytick.labelsize": 9,
    "axes.labelsize": 10,
    "figure.dpi": 200, "savefig.dpi": 200,
    "savefig.facecolor": "#FFFFFF",
})

# ── Zone table: (enum, id, display, row_block, col_block, tint RGB) ─────────
# row_block: 0=north (Y 40k..120k), 1=middle, 2=south. col_block: 0=W..3=E.
ZONES = [
    ("FrostveilExpanse",    "Zone_Frostveil",       "FROSTVEIL EXPANSE", 0, 0, (0.863, 0.910, 0.933)),
    ("Glimmerwood",         "Zone_Glimmerwood",     "GLIMMERWOOD",       0, 1, (0.751, 0.847, 0.808)),
    ("EmberRidge",          "Zone_EmberRidge",      "EMBER RIDGE",       0, 2, (0.847, 0.702, 0.639)),
    ("SunscarDesert",       "Zone_Sunscar",         "SUNSCAR DESERT",    0, 3, (0.890, 0.827, 0.659)),
    ("DuskMarsh",           "Zone_DuskMarsh",       "DUSK MARSH",        1, 0, (0.686, 0.741, 0.655)),
    ("DawnFields",          "Zone_DawnFields",      "DAWN FIELDS",       1, 1, (0.784, 0.851, 0.655)),
    ("HollowApproach",      "Zone_HollowApproach",  "HOLLOW APPROACH",   1, 2, (0.769, 0.757, 0.784)),
    ("AzureShallows",       "Zone_AzureShallows",   "AZURE SHALLOWS",    1, 3, (0.722, 0.831, 0.851)),
    ("TidebreakerIsles",    "Zone_TidebreakerIsles","TIDEBREAKER ISLES", 2, 0, (0.655, 0.733, 0.792)),
    ("StormcrestHighlands", "Zone_Stormcrest",      "STORMCREST HIGHLANDS", 2, 1, (0.757, 0.769, 0.784)),
    ("VerdantReach",        "Zone_VerdantReach",    "VERDANT REACH",     2, 2, (0.686, 0.812, 0.620)),
    ("PearlseaReef",        "Zone_PearlseaReef",    "PEARLSEA REEF",     2, 3, (0.751, 0.859, 0.816)),
]
ZONE_BY_ENUM = {z[0]: z for z in ZONES}


def zone_center(enum):
    """World center (cm): cols at X -120k,-40k,40k,120k; rows Y 80k,0,-80k."""
    z = ZONE_BY_ENUM[enum]
    return (-120000 + z[4] * 80000, 80000 - z[3] * 80000)


def load_heightmaps(repo):
    """Return the assembled (height_cm, hillshade) mosaic; row 0 = north."""
    H = np.zeros((3 * RES, 4 * RES))
    S = np.zeros_like(H)
    CELL = 80000.0 / (RES - 1)
    # Sun from NW, 45 deg altitude (lambertian)
    k = math.cos(math.radians(45)) * math.cos(math.radians(45))
    uE, uN, uZ = -k, k, math.sin(math.radians(45))
    stats = {}
    for enum, zid, disp, rb, cb, tint in ZONES:
        path = repo / "Content" / "Heightmaps" / f"{zid}_{RES}.r16"
        if not path.exists():
            sys.exit(f"[render] MISSING {path} — run Scripts/export_landscape_heightmaps.py first")
        raw = np.fromfile(path, dtype="<u2")
        if raw.size < 1000:
            sys.exit(f"[render] {path.name} is an LFS pointer ({raw.size} B) — run: "
                     f"git lfs pull --include \"Content/Heightmaps/*\"")
        if raw.size != RES * RES:
            sys.exit(f"[render] {path.name}: expected {RES*RES} samples, got {raw.size}")
        h_raw = (raw.reshape(RES, RES).astype(np.float64) / 65535.0 - 0.5) * 2.0 * R16_HALF

        gN = np.gradient(h_raw, CELL, axis=0)   # raw row j: y = minY + j*step (+N)
        gE = np.gradient(h_raw, CELL, axis=1)
        norm = np.sqrt(gE * gE + gN * gN + 1.0)
        lam = (-gE * uE - gN * uN + uZ) / norm
        shade = np.clip(0.5 + (np.clip(lam, 0.0, 1.0) - 0.5) * 1.6, 0.15, 1.0)

        r0, c0 = rb * RES, cb * RES
        H[r0:r0 + RES, c0:c0 + RES] = np.flipud(h_raw)   # image row 0 = north
        S[r0:r0 + RES, c0:c0 + RES] = np.flipud(shade)
        stats[disp] = (h_raw.min(), h_raw.max(), h_raw.mean(),
                       float((h_raw < SEA_LEVEL).mean() * 100.0))
    return H, S, stats


def main():
    parser = argparse.ArgumentParser(description="Render the Astrawild world overhead map")
    parser.add_argument("--out", default="astrawild_world_map_seed1337.png")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]

    H, S, stats = load_heightmaps(repo)

    # ── Colorize ────────────────────────────────────────────────────────────
    W_SHALLOW = np.array([0.639, 0.792, 0.847])
    W_DEEP = np.array([0.145, 0.263, 0.376])
    img = np.zeros((*H.shape, 3))
    water = H < SEA_LEVEL
    depth_t = np.clip((SEA_LEVEL - H) / 9000.0, 0.0, 1.0)
    elev_t = np.clip((H - SEA_LEVEL) / 28000.0, 0.0, 1.0)

    tint_img = np.zeros_like(img)
    for enum, zid, disp, rb, cb, tint in ZONES:
        r0, c0 = rb * RES, cb * RES
        tint_img[r0:r0 + RES, c0:c0 + RES] = tint

    land_col = tint_img * (0.74 + 0.46 * elev_t)[..., None]
    snow_t = np.clip((H - 2400.0) / 900.0, 0.0, 1.0) * 0.35
    land_col = land_col * (1 - snow_t)[..., None] + 0.93 * snow_t[..., None]

    img[water] = (W_SHALLOW + (W_DEEP - W_SHALLOW) * depth_t[..., None])[water] \
                 * (0.90 + 0.10 * S[..., None])[water]
    img[~water] = land_col[~water] * (0.62 + 0.38 * S[..., None])[~water]
    img = np.clip(img, 0, 1)

    # ── Real POI / work-site coordinates ────────────────────────────────────
    import json
    pois = json.load(open(repo / "Design/DataTable/pois.json"))
    sites = json.load(open(repo / "Design/DataTable/work_sites.json"))
    rows = pois if isinstance(pois, list) else pois.get("rows", pois.get("data", []))
    srows = sites if isinstance(sites, list) else sites.get("rows", sites.get("data", []))
    poi_xy, poi_names = [], []
    for r in rows:
        cx, cy = zone_center(r["zone"])
        poi_xy.append((cx + r["offset"][0], cy + r["offset"][1]))
        poi_names.append(r["name"])
    site_xy, site_names = [], []
    for r in srows:
        cx, cy = zone_center(r["zone"])
        site_xy.append((cx + r["offset"][0], cy + r["offset"][1]))
        site_names.append(r["name"])
    camp = zone_center("DawnFields")

    POI_C, SITE_C, CAMP_C = "#CC3311", "#EE7733", "#F5B301"
    stroke = [pe.withStroke(linewidth=2.2, foreground="#1F2937")]

    # ── Figure: map + legend panel ──────────────────────────────────────────
    fig = plt.figure(figsize=(18.6, 10.8), constrained_layout=True)
    gs = gridspec.GridSpec(1, 2, figure=fig, width_ratios=[1, 0.335], wspace=0.04)
    ax = fig.add_subplot(gs[0, 0])
    axl = fig.add_subplot(gs[0, 1])

    ax.imshow(img, extent=(-160000, 160000, -120000, 120000),
              origin="upper", interpolation="nearest", aspect="equal", zorder=1)
    ax.contour(H, levels=[SEA_LEVEL], extent=(-160000, 160000, -120000, 120000),
               origin="upper", colors="#FFFFFF", linewidths=0.45, alpha=0.55, zorder=2)

    for x in (-80000, 0, 80000):
        ax.axvline(x, color="white", lw=0.8, ls=(0, (5, 4)), alpha=0.5, zorder=2)
    for y in (-40000, 40000):
        ax.axhline(y, color="white", lw=0.8, ls=(0, (5, 4)), alpha=0.5, zorder=2)
    for sp in ax.spines.values():
        sp.set_visible(True); sp.set_color("#94A3B8"); sp.set_linewidth(1.0)

    for enum, zid, disp, rb, cb, tint in ZONES:
        cx, cy = zone_center(enum)
        ax.text(cx - 28500, cy + 30500, disp, fontsize=8, color="white",
                fontweight="bold", ha="left", va="top", zorder=4, path_effects=stroke)

    sx, sy = zip(*site_xy)
    ax.scatter(sx, sy, marker="^", s=40, c=SITE_C, edgecolors="white",
               linewidths=0.7, zorder=5)
    px, py = zip(*poi_xy)
    ax.scatter(px, py, marker="o", s=62, c=POI_C, edgecolors="white",
               linewidths=0.8, zorder=6)
    for i, (x, y) in enumerate(poi_xy, 1):
        ax.text(x, y, str(i), fontsize=5.6, color="white", fontweight="bold",
                ha="center", va="center", zorder=7)
    # camp star UNDER the markers (POI 1/2 + camp sites sit ~25 m from the
    # camp center in real data; markers on top stay readable)
    ax.scatter([camp[0]], [camp[1]], marker="*", s=300, c=CAMP_C,
               edgecolors="#7A5800", linewidths=1.1, zorder=4.5)
    ax.annotate("จุดเริ่มเกม (Player Start)", xy=camp, xytext=(-76000, -20500),
                fontsize=8.5, color="#1F2937", fontweight="bold", zorder=8,
                ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.28", fc="white", ec="#94A3B8", lw=0.7, alpha=0.92),
                arrowprops=dict(arrowstyle="-", color="#374151", lw=0.9,
                                shrinkA=2, shrinkB=7))

    ax.plot([-152000, -102000], [-108500, -108500], color="#1F2937", lw=2.4,
            solid_capstyle="butt", zorder=8)
    for xb in (-152000, -102000):
        ax.plot([xb, xb], [-111500, -105500], color="#1F2937", lw=1.6, zorder=8)
    ax.text(-127000, -99500, "500 เมตร", fontsize=8.5, color="#1F2937",
            ha="center", va="bottom", fontweight="bold", zorder=8,
            path_effects=[pe.withStroke(linewidth=2.4, foreground="white")])
    ax.scatter([147500], [103500], marker="^", s=130, c="#1F2937", zorder=8)
    ax.text(147500, 112500, "N", fontsize=11, color="#1F2937", ha="center",
            va="center", fontweight="bold", zorder=8,
            path_effects=[pe.withStroke(linewidth=2.4, foreground="white")])

    ax.set_xlim(-162000, 162000); ax.set_ylim(-122000, 122000)
    ax.set_xticks([-160000, -80000, 0, 80000, 160000])
    ax.set_xticklabels(["-1600", "-800", "0", "800", "1600"])
    ax.set_yticks([-120000, -40000, 40000, 120000])
    ax.set_yticklabels(["-1200", "-400", "400", "1200"])
    ax.set_xlabel("แนวตะวันออก–ตะวันตก (เมตร)", fontsize=10)
    ax.set_ylabel("แนวเหนือ–ใต้ (เมตร)", fontsize=10)
    ax.set_title("ASTRAWILD · แผนที่โลก Shattered Vale — มุมสูงจาก heightmap จริง 12 โซน",
                 loc="left", fontsize=15, fontweight="bold", pad=12)

    # ── Legend panel ────────────────────────────────────────────────────────
    axl.set_xlim(0, 1); axl.set_ylim(0, 1); axl.axis("off")
    TYPE_TH = {"Ruin": "ซากปรักหักพัง", "Watchtower": "หอสังเกตการณ์",
               "CaveEntrance": "ปากถ้ำ", "AncientTech": "เทคโนโลยีโบราณ",
               "SignalSource": "แหล่งสัญญาณ", "Landmark": "จุดสังเกต"}
    WORK_TH = {"Gathering": "เก็บเกี่ยว", "Farming": "เกษตร", "Mining": "เหมือง",
               "Cooking": "ทำอาหาร", "Transport": "ขนส่ง", "ResearchAssist": "ช่วยวิจัย",
               "PowerGeneration": "ผลิตพลังงาน", "Defense": "ป้อมป้องกัน"}

    lines = []
    lines.append(("H1", "สัญลักษณ์บนแผนที่"))
    lines.append(("star", "จุดเริ่มเกม / แคมป์หลัก (Dawn Fields)"))
    lines.append(("poi", "สถานที่สำคัญ (POI) 17 จุด — เลขกำกับบนแผนที่"))
    lines.append(("site", "จุดทำงาน 14 แห่ง (ครบทุกโซนหลัง CP-03)"))
    lines.append(("H1", "สถานที่สำคัญ (POI) 17 จุด"))
    for i, (r, nm) in enumerate(zip(rows, poi_names), 1):
        lines.append(("poi", f"{i:>2}. {nm} ({TYPE_TH.get(r['type'], r['type'])})"))
    lines.append(("H1", "จุดทำงาน 14 แห่ง"))
    for r, nm in zip(srows, site_names):
        lines.append(("site", f"• {nm} ({WORK_TH.get(r['work_type'], r['work_type'])})"))
    lines.append(("H1", "ข้อมูลแผนที่"))
    lines.append(("txt", "ขนาดโลก 3.2 × 2.4 กม. · 12 โซน 800×800 ม."))
    lines.append(("txt", "ความสูงจาก heightmap จริง .r16 12 ไฟล์ (seed 1337)"))
    lines.append(("txt", "ระดับน้ำทะเล -4.5 ม. (GetSeaLevelZ)"))
    lines.append(("txt", "เส้นประ = เขตแดนโซน · ชายฝั่ง = เส้นขาว"))
    lines.append(("txt", "แหล่งข้อมูล: Content/Heightmaps + DataTable"))
    lines.append(("txt", "(pois.json, work_sites.json — current tip)"))

    n = len(lines)
    y = 0.995
    step = 0.99 / n
    for kind, text in lines:
        if kind == "H1":
            y -= step * 0.25
            axl.text(0.02, y, text, fontsize=9.3, fontweight="bold", color="#111827",
                     ha="left", va="top", transform=axl.transAxes)
            axl.plot([0.02, 0.98], [y - step * 0.62, y - step * 0.62],
                     color="#E5E7EB", lw=0.8, transform=axl.transAxes, clip_on=False)
            y -= step * 0.85
        else:
            if kind == "star":
                axl.scatter([0.045], [y - step * 0.28], marker="*", s=110, c=CAMP_C,
                            edgecolors="#7A5800", linewidths=0.8, transform=axl.transAxes, clip_on=False)
            elif kind == "poi":
                axl.scatter([0.045], [y - step * 0.28], marker="o", s=34, c=POI_C,
                            edgecolors="white", linewidths=0.5, transform=axl.transAxes, clip_on=False)
            elif kind == "site":
                axl.scatter([0.045], [y - step * 0.28], marker="^", s=26, c=SITE_C,
                            edgecolors="white", linewidths=0.5, transform=axl.transAxes, clip_on=False)
            axl.text(0.095, y - step * 0.05, text, fontsize=7.6, color="#374151",
                     ha="left", va="top", transform=axl.transAxes)
            y -= step

    fig.savefig(args.out, dpi=200)
    plt.close(fig)

    print(f"saved: {args.out}")
    print(f"mosaic: {H.shape[1]}x{H.shape[0]} px  | world 3200x2400 m")
    print(f"height range: {H.min():.0f} .. {H.max():.0f} cm | water {(H<SEA_LEVEL).mean()*100:.1f}%")
    print(f"camp: {camp}  | POIs: {len(poi_xy)} | sites: {len(site_xy)}")
    print("\nper-zone terrain (min/max/mean cm, water%):")
    for k, (mn, mx, mean, w) in stats.items():
        print(f"  {k:<20} {mn:>8.0f} {mx:>8.0f} {mean:>8.0f}  {w:5.1f}%")


if __name__ == "__main__":
    main()
