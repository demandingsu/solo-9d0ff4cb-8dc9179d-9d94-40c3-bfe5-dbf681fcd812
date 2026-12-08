"""共用灯令推算的专项断言与随机差分测试（无第三方依赖）。

运行：.venv/bin/python tests/test_shared_cues.py

覆盖：
1. examples/sheet_shared_lights.json：5 景共用 1 条熄灯/1 条亮灯，
   BF 次数 4（基础+暗场+两条共用推算）对旧法等价 12；
   SC1/SC2/SC5 的 A 见证同取自 LO 共用排法，SC4 的 B 见证取自 ON 共用排法；
   SC5 两分支都可行时沿用开工过早反例。
2. 用 monkeypatch 计数 ``longest_path_solve`` 真实调用次数，与 solver_stats 对账。
3. 随机口令表上把新 analyze 的逐景 A/B 结论与旧口径“每景追加边整图重解”
   （``_solve_with_extra``）做差分，要求布尔结论、优先口径完全一致，
   且每份新见证都通过全表独立复核并确实露出该景。
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app.solver as solver_mod  # noqa: E402
from app.demo_data import RISK_PAYLOAD, SAFE_PAYLOAD  # noqa: E402
from app.schemas import SheetIn, normalize_sheet  # noqa: E402
from app.solver import (  # noqa: E402
    build_graph,
    analyze,
    validate_assignment,
    longest_path_solve,
    _solve_with_extra,
)

PASS = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if not cond:
        raise AssertionError(f"FAIL: {name} {detail}")
    PASS += 1
    print(f"  ✓ {name}")


def load_example(name: str) -> dict:
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


def sheet(payload: dict):
    return normalize_sheet(SheetIn.model_validate(payload))


# ---------------------------------------------------------------------------
# 1. 固定共用灯令演示表
# ---------------------------------------------------------------------------

def test_shared_example_counts_and_witnesses() -> None:
    print("test_shared_example_counts_and_witnesses")
    s = sheet(load_example("sheet_shared_lights.json"))

    calls = {"n": 0}
    orig = solver_mod.longest_path_solve

    def counting(n, edges, source=None):
        calls["n"] += 1
        return orig(n, edges, source=source)

    solver_mod.longest_path_solve = counting  # type: ignore[assignment]
    try:
        a = analyze(s)
    finally:
        solver_mod.longest_path_solve = orig  # type: ignore[assignment]

    st = a.stats.to_dict()
    check("演示表基础可行", a.solvable, str(a.conflict))
    check("真实 BF 调用次数与统计总数一致", calls["n"] == st["bf_runs_total"],
          f"calls={calls['n']} stats={st['bf_runs_total']}")
    check("5 次换景", st["scene_count"] == 5)
    check("不同熄灯口令=1（共用）", st["distinct_lights_out_cues"] == 1, str(st))
    check("不同亮灯口令=1（共用）", st["distinct_lights_on_cues"] == 1, str(st))
    check("共用熄灯推算只跑 1 次", st["breakdown"]["shared_lights_out_derivation"] == 1)
    check("共用亮灯推算只跑 1 次", st["breakdown"]["shared_lights_on_derivation"] == 1)
    check("BF 总次数=4（基础/暗场/LO/ON）", st["bf_runs_total"] == 4, str(st))
    check("旧法等价次数=12（2+2*5）", st["legacy_per_scene_equivalent_bf_runs"] == 12, str(st))
    check("相比旧法少跑 8 次", st["bf_runs_saved_vs_per_scene"] == 8, str(st))
    check("无防御性回退", st["breakdown"]["defensive_per_scene_fallback"] == 0)

    by_code = {sc.code: sc for sc in a.scenes}
    check("五个换景齐全", set(by_code) == {"SC1", "SC2", "SC3", "SC4", "SC5"})
    check("SC1 仅 A 可行", by_code["SC1"].branch_start_before_off
          and not by_code["SC1"].branch_finish_after_on)
    check("SC2 仅 A 可行", by_code["SC2"].branch_start_before_off
          and not by_code["SC2"].branch_finish_after_on)
    check("SC3 两分支都不可行（全暗）", not by_code["SC3"].exposed)
    check("SC4 仅 B 可行", not by_code["SC4"].branch_start_before_off
          and by_code["SC4"].branch_finish_after_on)
    check("SC5 两分支都可行", by_code["SC5"].branch_start_before_off
          and by_code["SC5"].branch_finish_after_on)
    check("SC5 双分支时沿用开工过早反例",
          by_code["SC5"].violation == "start_before_lights_out",
          str(by_code["SC5"].violation))

    lo_witness = by_code["SC1"].witness
    check("SC1 见证来自 LO 共用推算",
          by_code["SC1"].witness_source == "shared_lights_out:LO",
          str(by_code["SC1"].witness_source))
    check("SC2 见证与 SC1 同一份共用排法",
          by_code["SC2"].witness is lo_witness)
    check("SC5 见证也取自 LO 共用推算（优先 A）",
          by_code["SC5"].witness is lo_witness
          and by_code["SC5"].witness_source == "shared_lights_out:LO")
    check("SC4 见证来自 ON 共用推算",
          by_code["SC4"].witness_source == "shared_lights_on:ON",
          str(by_code["SC4"].witness_source))

    for code in ("SC1", "SC2", "SC5"):
        sc = by_code[code]
        w = sc.witness
        check(f"{code} 见证覆盖全部 {len(s.cues)} 条口令", w is not None and len(w) == len(s.cues))
        check(f"{code} 见证通过全表独立复核", validate_assignment(w, s) is None,
              str(validate_assignment(w, s)))
        check(f"{code} 见证确实开工早于共用熄灯",
              w[sc.start] < w[sc.lights_out], f"{w[sc.start]} vs {w[sc.lights_out]}")
        check(f"{code} 见证时刻全为整数", all(isinstance(v, int) for v in w.values()))

    sc4 = by_code["SC4"]
    check("SC4 见证通过全表独立复核", validate_assignment(sc4.witness, s) is None)
    check("SC4 见证确实收工晚于共用亮灯",
          sc4.witness[sc4.finish] > sc4.witness[sc4.lights_on],
          f"{sc4.witness[sc4.finish]} vs {sc4.witness[sc4.lights_on]}")

    # 同一份 LO 共用排法必须同时露出 SC1 与 SC2（共用推算的核心收益）。
    check("LO 共用排法同时露出 SC1 与 SC2",
          lo_witness["S1"] < lo_witness["LO"] and lo_witness["S2"] < lo_witness["LO"],
          str({k: lo_witness[k] for k in ("S1", "S2", "LO")}))
    print("    LO 共用见证：", {k: lo_witness[k] for k in ("S1", "S2", "S5", "LO", "ON")})
    print("    ON 共用见证：", {k: sc4.witness[k] for k in ("S4", "F4", "LO", "ON")})


def test_shared_count_scales_with_scenes() -> None:
    """k 个景全部共用一对灯令时，生产 BF 次数恒为 4，与 k 无关。"""
    print("test_shared_count_scales_with_scenes")
    for k in (1, 2, 4, 8):
        cues = [{"code": "LO", "earliest": 80, "latest": 100},
                {"code": "ON", "earliest": 200, "latest": 220}]
        scenes = []
        for i in range(1, k + 1):
            cues += [
                {"code": f"S{i}", "earliest": 40 + i, "latest": 70 + i},
                {"code": f"F{i}", "earliest": 120 + i, "latest": 180 + i},
            ]
            scenes.append({"code": f"SC{i}", "start": f"S{i}", "finish": f"F{i}",
                            "lights_out": "LO", "lights_on": "ON"})
        s = sheet({"cues": cues, "constraints": [], "scene_changes": scenes})
        a = analyze(s)
        st = a.stats.to_dict()
        check(f"k={k} 可行", a.solvable, str(a.conflict))
        check(f"k={k} 共用灯令 BF 总次数=4", st["bf_runs_total"] == 4, str(st))
        check(f"k={k} 旧法等价次数=2+2k={2 + 2 * k}",
              st["legacy_per_scene_equivalent_bf_runs"] == 2 + 2 * k)
        check(f"k={k} 每个露景见证仍合法", all(
            not sc.exposed or validate_assignment(sc.witness, s) is None
            for sc in a.scenes))


# ---------------------------------------------------------------------------
# 2. 与旧口径逐景重解做随机差分
# ---------------------------------------------------------------------------

def _legacy_flags(s, scene):
    base_edges, index, _labels, zero = build_graph(s)
    n = len(_labels)
    wa, _ = _solve_with_extra(
        base_edges, n, _labels, zero,
        [(index[scene.start], index[scene.lights_out], 1)], s)
    wb, _ = _solve_with_extra(
        base_edges, n, _labels, zero,
        [(index[scene.lights_on], index[scene.finish], 1)], s)
    return wa is not None, wb is not None, wa, wb


def _random_sheet(rng: random.Random) -> dict:
    n_cues = rng.randint(4, 12)
    codes = [f"C{i}" for i in range(n_cues)]
    cues = []
    for code in codes:
        lo = rng.randint(0, 60)
        hi = lo + rng.randint(0, 40)
        cues.append({"code": code, "earliest": lo, "latest": hi})

    constraints = []
    for _ in range(rng.randint(0, 4)):
        b, a = rng.sample(codes, 2)
        constraints.append({"before": b, "after": a,
                            "min_interval": rng.choice([0, 0, 1, 2, 5, 10])})

    # 灯令从一个小池中抽取，制造大量“多景共用灯令”。
    out_pool = rng.sample(codes, min(rng.randint(1, 3), n_cues))
    on_pool = rng.sample(codes, min(rng.randint(1, 3), n_cues))
    n_scenes = rng.randint(1, 6)
    scenes = []
    for i in range(n_scenes):
        s_code, f_code = rng.sample(codes, 2)
        scenes.append({
            "code": f"SC{i}",
            "start": s_code,
            "finish": f_code,
            "lights_out": rng.choice(out_pool),
            "lights_on": rng.choice(on_pool),
        })
    return {"title": "random-diff", "cues": cues,
            "constraints": constraints, "scene_changes": scenes}


def test_random_differential() -> None:
    print("test_random_differential (300 sheets)")
    rng = random.Random(20261207)
    compared = 0
    infeasible_cases = 0
    for trial in range(300):
        payload = _random_sheet(rng)
        s = sheet(payload)
        a = analyze(s)

        # 先用独立基础 BF 侧证可行性结论。
        base_edges, _index, labels, _zero = build_graph(s)
        base_dist, _cycle = longest_path_solve(len(labels), base_edges)
        if not a.solvable:
            infeasible_cases += 1
            check(f"trial{trial} 无解结论与基础 BF 一致",
                  base_dist is None and a.conflict is not None)
            continue
        check(f"trial{trial} 可行结论与基础 BF 一致", base_dist is not None)

        for scene in s.scene_changes:
            la, lb, wa, wb = _legacy_flags(s, scene)
            rep = next(r for r in a.scenes if r.code == scene.code)
            check(f"trial{trial}/{scene.code} A 结论一致",
                  rep.branch_start_before_off == la,
                  f"new={rep.branch_start_before_off} legacy={la} payload={payload}")
            check(f"trial{trial}/{scene.code} B 结论一致",
                  rep.branch_finish_after_on == lb,
                  f"new={rep.branch_finish_after_on} legacy={lb} payload={payload}")
            # 优先口径：两分支都可行 -> A；仅 B -> B；都不可行 -> None。
            if la:
                expect_violation = "start_before_lights_out"
                expect_witness = rep.witness
                check(f"trial{trial}/{scene.code} 优先 A 且有见证",
                      rep.violation == expect_violation and expect_witness is not None,
                      f"violation={rep.violation}")
                check(f"trial{trial}/{scene.code} A 见证合法且露景",
                      validate_assignment(expect_witness, s) is None
                      and expect_witness[scene.start] < expect_witness[scene.lights_out],
                      str(validate_assignment(expect_witness, s)))
            elif lb:
                check(f"trial{trial}/{scene.code} 仅 B 取 B",
                      rep.violation == "finish_after_lights_on" and rep.witness is not None)
                check(f"trial{trial}/{scene.code} B 见证合法且露景",
                      validate_assignment(rep.witness, s) is None
                      and rep.witness[scene.finish] > rep.witness[scene.lights_on],
                      str(validate_assignment(rep.witness, s)))
            else:
                check(f"trial{trial}/{scene.code} 全暗无见证",
                      rep.violation is None and rep.witness is None)
            compared += 1
    print(f"    随机差分覆盖换景分支 {compared} 个；其中无解表 {infeasible_cases} 份")
    check("随机样本中确有无解表被覆盖", infeasible_cases > 0, f"infeasible={infeasible_cases}")
    check("随机样本中确有共用灯令表", compared > 0)


def _random_feasible_sheet(rng: random.Random) -> dict | None:
    """生成宽窗口、DAG 约束的口令表；由调用方用 analyze 做可行拒绝采样。"""
    n_cues = rng.randint(5, 14)
    # 按序铺时间轴，窗口宽且重叠，保证大部分结构自洽。
    positions = [i * rng.randint(12, 25) + rng.randint(0, 8) for i in range(n_cues)]
    cues = []
    for i, p in enumerate(positions):
        cues.append({
            "code": f"C{i}",
            "earliest": max(0, p - rng.randint(0, 6)),
            "latest": p + rng.randint(30, 70),
        })

    constraints = []
    for _ in range(rng.randint(0, 5)):
        i, j = sorted(rng.sample(range(n_cues), 2))
        constraints.append({"before": f"C{i}", "after": f"C{j}",
                            "min_interval": rng.choice([0, 0, 1, 2, 5, 10])})

    # 灯令池很小，强制大量共用；灯令本身也在时间轴上有先后。
    out_pool_idx = rng.sample(range(n_cues), min(rng.randint(1, 2), n_cues))
    on_pool_idx = rng.sample(range(n_cues), min(rng.randint(1, 2), n_cues))
    n_scenes = rng.randint(2, 7)
    scenes = []
    for k in range(n_scenes):
        si, fi = rng.sample(range(n_cues), 2)
        scenes.append({
            "code": f"SC{k}",
            "start": f"C{si}",
            "finish": f"C{fi}",
            "lights_out": f"C{rng.choice(out_pool_idx)}",
            "lights_on": f"C{rng.choice(on_pool_idx)}",
        })
    return {"title": "random-feasible", "cues": cues,
            "constraints": constraints, "scene_changes": scenes}


def test_random_feasible_differential() -> None:
    print("test_random_feasible_differential (200 feasible sheets)")
    rng = random.Random(77123)
    accepted = 0
    attempts = 0
    branch_total = 0
    a_true = b_true = dual = exposed_witnesses = 0
    while accepted < 200 and attempts < 20000:
        attempts += 1
        payload = _random_feasible_sheet(rng)
        s = sheet(payload)
        a = analyze(s)
        if not a.solvable:
            continue
        accepted += 1
        for scene in s.scene_changes:
            la, lb, wa, wb = _legacy_flags(s, scene)
            rep = next(r for r in a.scenes if r.code == scene.code)
            branch_total += 1
            check(f"feasible#{accepted}/{scene.code} A 一致",
                  rep.branch_start_before_off == la,
                  f"new={rep.branch_start_before_off} legacy={la} payload={payload}")
            check(f"feasible#{accepted}/{scene.code} B 一致",
                  rep.branch_finish_after_on == lb,
                  f"new={rep.branch_finish_after_on} legacy={lb} payload={payload}")
            a_true += int(la)
            b_true += int(lb)
            dual += int(la and lb)
            if la:
                check(f"feasible#{accepted}/{scene.code} A 见证合法露景",
                      rep.witness is not None
                      and validate_assignment(rep.witness, s) is None
                      and rep.witness[scene.start] < rep.witness[scene.lights_out]
                      and rep.violation == "start_before_lights_out",
                      f"rep={rep.to_dict()}")
                exposed_witnesses += 1
            elif lb:
                check(f"feasible#{accepted}/{scene.code} B 见证合法露景",
                      rep.witness is not None
                      and validate_assignment(rep.witness, s) is None
                      and rep.witness[scene.finish] > rep.witness[scene.lights_on]
                      and rep.violation == "finish_after_lights_on",
                      f"rep={rep.to_dict()}")
                exposed_witnesses += 1
            else:
                check(f"feasible#{accepted}/{scene.code} 全暗",
                      rep.violation is None and rep.witness is None
                      and not rep.exposed)
    check("成功采样 200 份可行表", accepted == 200, f"accepted={accepted} attempts={attempts}")
    print(f"    可行表换景分支 {branch_total} 个：A可行 {a_true}，B可行 {b_true}，"
          f"双分支 {dual}，取到露景见证 {exposed_witnesses}")
    check("语料覆盖到 A 可行分支", a_true > 0)
    check("语料覆盖到 B 可行分支", b_true > 0)
    check("语料覆盖到双分支场景（优先 A 已逐例校验）", dual > 0)


def test_builtin_payloads_match_legacy() -> None:
    print("test_builtin_payloads_match_legacy")
    for name, payload in (("risk", RISK_PAYLOAD), ("safe", SAFE_PAYLOAD),
                          ("shared", load_example("sheet_shared_lights.json"))):
        s = sheet(payload)
        a = analyze(s)
        check(f"{name} 可行", a.solvable, str(a.conflict))
        for scene in s.scene_changes:
            la, lb, _, _ = _legacy_flags(s, scene)
            rep = next(r for r in a.scenes if r.code == scene.code)
            check(f"{name}/{scene.code} A 与旧法一致",
                  rep.branch_start_before_off == la,
                  f"new={rep.branch_start_before_off} legacy={la}")
            check(f"{name}/{scene.code} B 与旧法一致",
                  rep.branch_finish_after_on == lb,
                  f"new={rep.branch_finish_after_on} legacy={lb}")


if __name__ == "__main__":
    test_shared_example_counts_and_witnesses()
    test_shared_count_scales_with_scenes()
    test_builtin_payloads_match_legacy()
    test_random_differential()
    test_random_feasible_differential()
    print(f"\n共用灯令专项断言全部通过：{PASS} 项")
