#!/usr/bin/env python3
"""Full M1–M10 Unown vs Z3 Wall/CPU/RSS & Soundness Benchmark Dashboard."""

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench_vs_z3 as bz
import vapor_diff as vd


def gen_suite(name: str, gen_fn, count: int, seed: int, strip_get_obj: bool = False):
    rng = random.Random(seed)
    items = []
    for i in range(count):
        tup = gen_fn(rng, i)
        nm, sc = tup[0], tup[1]
        if strip_get_obj:
            sc = sc.replace("(get-objectives)\n", "")
        items.append((nm, sc.encode()))
    return name, items


def main() -> int:
    unown = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "build/unown")
    z3 = vd.find_z3(None)
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    repeats = int(sys.argv[3]) if len(sys.argv) > 3 else 3

    suites = [
        gen_suite("QF_BOOL", vd.gen_bool_script, count, 1001),
        gen_suite("QF_UF", vd.gen_uf_script, count, 1002),
        gen_suite("QF_BV", vd.gen_bv_script, count, 1003),
        gen_suite("QF_ABV", vd.gen_abv_script, count, 1004),
        gen_suite("QF_LRA", lambda r, i: vd.gen_arith_script(r, i, "lra"), count, 1005),
        gen_suite("QF_LIA", lambda r, i: vd.gen_arith_script(r, i, "lia"), count, 1006),
        gen_suite("QF_NRA", lambda r, i: vd.gen_nla_script(r, i, "nra"), count, 1013),
        gen_suite("QF_NIA", lambda r, i: vd.gen_nla_script(r, i, "nia"), count, 1014),
        gen_suite("QF_FP", vd.gen_fp_script, count, 1007),
        gen_suite("QF_DT", vd.gen_dt_script, count, 1008),
        gen_suite("QF_SLIA", vd.gen_str_script, count, 1009),
        gen_suite("OMT/MaxSMT", vd.gen_omt_script, count, 1010, strip_get_obj=True),
        gen_suite("Quantifiers", vd.gen_quant_script, count, 1011),
        gen_suite("CHC/HORN", vd.gen_chc_script, count, 1012),
    ]

    print(f"# Unown vs Z3 — Full Cross-Theory Benchmark Dashboard ({count} scripts/theory, median of {repeats})")
    print(f"| Theory | Queries | Disagreements | Unown Wall (ms) | Z3 Wall (ms) | Wall Speedup | CPU Speedup | Peak RSS Unown / Z3 (MiB) |")
    print(f"|---|---:|---:|---:|---:|---:|---:|---:|")

    total_u_wall = total_z_wall = 0.0
    total_u_cpu = total_z_cpu = 0.0
    total_q = total_dis = 0
    for nm, items in suites:
        st, _ = bz.bench_corpus(nm, items, unown, z3, repeats, 15.0)
        uw = st["u_wall_tot"]
        zw = st["z_wall_tot"]
        uc = st["u_cpu_tot"]
        zc = st["z_cpu_tot"]
        ur = st["u_rss_max"] / 1024.0
        zr = st["z_rss_max"] / 1024.0
        dis = st["disagreements"]
        total_u_wall += uw
        total_z_wall += zw
        total_u_cpu += uc
        total_z_cpu += zc
        total_q += len(items)
        total_dis += dis
        ws = zw / max(uw, 1e-6)
        cs = zc / max(uc, 1e-6)
        print(f"| {nm} | {len(items)} | {dis} | {uw:.2f} | {zw:.2f} | **{ws:.2f}x** | **{cs:.2f}x** | {ur:.1f} / {zr:.1f} |")

    ows = total_z_wall / max(total_u_wall, 1e-6)
    ocs = total_z_cpu / max(total_u_cpu, 1e-6)
    print(f"| **TOTAL** | **{total_q}** | **{total_dis}** | **{total_u_wall:.2f}** | **{total_z_wall:.2f}** | **{ows:.2f}x** | **{ocs:.2f}x** | — |")
    return 1 if total_dis > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
