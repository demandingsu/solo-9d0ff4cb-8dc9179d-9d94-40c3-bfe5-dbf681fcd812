"""实测：共用灯令推算把核查的 Bellman-Ford 求解次数降了多少、快了多少。

用法（在仓库根目录）：
    .venv/bin/python scripts/measure_shared_solves.py
    .venv/bin/python scripts/measure_shared_solves.py --sizes 5,20,50

内容：
1. examples/sheet_shared_lights.json（5 景共用 1 条 LO + 1 条 ON）：
   用计数包装器统计 ``app.solver.longest_path_solve`` 的真实调用次数，
   并与“旧法”（基础 1 + 暗场参考 1 + 每景 A/B 各一次追加边整图重解）
   的真实调用次数/耗时对照。
2. 合成 k 个换景全部共用一对灯令的口令表，给出 k=… 时新法恒为 4 次 BF、
   旧法为 2+2k 次的实测/公式对照与耗时。
3. 逐项校验新法每个露景见证都通过全表复核且确实露景。

退出码非 0 表示计数/校验不符。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app.solver as solver_mod  # noqa: E402
from app.schemas import SheetIn, normalize_sheet  # noqa: E402
from app.solver import (  # noqa: E402
    analyze,
    build_graph,
    longest_path_solve,
    validate_assignment,
    _solve_with_extra,
)


class BfCounter:
    """包装 longest_path_solve，统计真实调用次数（含 source 共用推算）。"""

    def __init__(self) -> None:
        self.calls = 0
        self._orig = solver_mod.longest_path_solve

    def __call__(self, n, edges, source=None):
        self.calls += 1
        return self._orig(n, edges, source=source)

    def __enter__(self):
        solver_mod.longest_path_solve = self  # type: ignore[assignment]
        return self

    def __exit__(self, *exc):
        solver_mod.longest_path_solve = self._orig  # type: ignore[assignment]


def load_shared() -> dict:
    return json.loads((ROOT / "examples" / "sheet_shared_lights.json").read_text(encoding="utf-8"))


def shared_scale_sheet(k: int) -> dict:
    """k 个换景，各自独立开工/收工，全部共用同一条 LO 与 ON。"""
    cues = [
        {"code": "LO", "name": "共用熄灯", "earliest": 80, "latest": 100},
        {"code": "ON", "name": "共用亮灯", "earliest": 200, "latest": 220},
        {"code": "EXIT", "name": "散场", "earliest": 260, "latest": 280},
    ]
    scenes = []
    for i in range(1, k + 1):
        # 让约一半景的开工窗口可能早于 LO（A 露景），其余被窗口/间接链锁暗；
        # 收工窗口整体早于 ON，B 分支保持不可行，聚焦“共用灯令”计数。
        cues.append({"code": f"S{i}", "earliest": 40 + (i % 5) * 6, "latest": 70 + (i % 5) * 6})
        cues.append({"code": f"F{i}", "earliest": 120 + i, "latest": 170 + i})
        scenes.append({"code": f"SC{i}", "start": f"S{i}", "finish": f"F{i}",
                        "lights_out": "LO", "lights_on": "ON"})
    return {"title": f"scale-k{k}", "cues": cues, "constraints": [], "scene_changes": scenes}


def legacy_full_check(sheet) -> tuple[int, float]:
    """复刻旧版 analyze 的求解结构并返回 (BF 调用数, 耗时秒)。

    旧版：基础 BF 1 次 + 暗场参考 BF 1 次 + 每个换景 A/B 各一次
    ``base_edges + 违规边`` 的整图 BF（共 2k 次）。
    """
    base_edges, index, labels, zero = build_graph(sheet)
    n = len(labels)
    t0 = time.perf_counter()
    longest_path_solve(n, base_edges)  # 基础
    dark_edges = list(base_edges)
    for sc in sheet.scene_changes:
        dark_edges.append((index[sc.lights_out], index[sc.start], 0))
        dark_edges.append((index[sc.finish], index[sc.lights_on], 0))
    longest_path_solve(n, dark_edges)  # 暗场参考
    for sc in sheet.scene_changes:
        _solve_with_extra(base_edges, n, labels, zero,
                          [(index[sc.start], index[sc.lights_out], 1)], sheet)
        _solve_with_extra(base_edges, n, labels, zero,
                          [(index[sc.lights_on], index[sc.finish], 1)], sheet)
    dt = time.perf_counter() - t0
    return 2 + 2 * len(sheet.scene_changes), dt


def new_check_timed(sheet) -> tuple[object, int, float]:
    counter = BfCounter()
    t0 = time.perf_counter()
    with counter:
        analysis = analyze(sheet)
    dt = time.perf_counter() - t0
    return analysis, counter.calls, dt


def verify_witnesses(sheet, analysis) -> list[str]:
    problems = []
    for sc in analysis.scenes:
        if sc.exposed:
            w = sc.witness
            if w is None:
                problems.append(f"{sc.code} 声称露景但无见证")
                continue
            if validate_assignment(w, sheet) is not None:
                problems.append(f"{sc.code} 见证未通过全表复核：{validate_assignment(w, sheet)}")
            if sc.violation == "start_before_lights_out" and not (w[sc.start] < w[sc.lights_out]):
                problems.append(f"{sc.code} A 见证未真正开工过早")
            if sc.violation == "finish_after_lights_on" and not (w[sc.finish] > w[sc.lights_on]):
                problems.append(f"{sc.code} B 见证未真正收工过晚")
            if len(w) != len(sheet.cues):
                problems.append(f"{sc.code} 见证未覆盖全部口令")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="5,20,50", help="合成共用灯令表的换景数列表")
    args = parser.parse_args()
    sizes = [int(x) for x in args.sizes.split(",") if x.strip()]

    failures: list[str] = []
    print("=" * 78)
    print("共用灯令求解次数实测（Python %s）" % sys.version.split()[0])
    print("=" * 78)

    # ---- 1. 交付示例：5 景共用 LO/ON ----
    payload = load_shared()
    sheet = normalize_sheet(SheetIn.model_validate(payload))
    analysis, new_calls, new_dt = new_check_timed(sheet)
    st = analysis.stats.to_dict()
    legacy_calls, legacy_dt = legacy_full_check(sheet)
    problems = verify_witnesses(sheet, analysis)

    print("\n[1] examples/sheet_shared_lights.json（5 换景 / 1 条共用熄灯 LO / 1 条共用亮灯 ON）")
    print(f"    新法实际 BF 调用 = {new_calls} 次（统计字段 bf_runs_total={st['bf_runs_total']}）")
    print(f"      明细：基础 {st['breakdown']['base_feasibility']} + 暗场参考 "
          f"{st['breakdown']['dark_reference_schedule']} + 共用LO推算 "
          f"{st['breakdown']['shared_lights_out_derivation']} + 共用ON推算 "
          f"{st['breakdown']['shared_lights_on_derivation']} + 回退 "
          f"{st['breakdown']['defensive_per_scene_fallback']}")
    print(f"    旧法实际 BF 调用 = {legacy_calls} 次（基础1+暗场1+2×{len(sheet.scene_changes)}景）")
    print(f"    调用次数降幅 = {legacy_calls - new_calls} 次 "
          f"({(1 - new_calls / legacy_calls) * 100:.0f}%)")
    print(f"    耗时：新法 {new_dt * 1000:.2f} ms / 旧法 {legacy_dt * 1000:.2f} ms "
          f"（{legacy_dt / max(new_dt, 1e-9):.1f}×）")
    print("    逐景结论：")
    for sc in analysis.scenes:
        print(f"      - {sc.code}: A(开工过早)={int(sc.branch_start_before_off)} "
              f"B(收工过晚)={int(sc.branch_finish_after_on)} "
              f"=> {sc.violation or '全暗'}  见证来源={sc.witness_source}")
    if new_calls != 4:
        failures.append(f"示例表新法 BF 次数应为 4，实际 {new_calls}")
    if legacy_calls != 12:
        failures.append(f"示例表旧法 BF 次数应为 12，实际 {legacy_calls}")
    if st["bf_runs_total"] != new_calls:
        failures.append("solver_stats 与真实计数不一致")
    if problems:
        failures.extend(problems)

    # ---- 2. 规模扩展：k 景共用一对灯令 ----
    print("\n[2] 合成表：k 个换景全部共用同一对熄灯/亮灯口令")
    print(f"    {'k':>4} | {'新法BF':>6} {'统计':>6} | {'旧法BF':>6} | "
          f"{'新法ms':>9} {'旧法ms':>9} | 露景数")
    for k in sizes:
        sk = normalize_sheet(SheetIn.model_validate(shared_scale_sheet(k)))
        ak, nk_calls, nk_dt = new_check_timed(sk)
        lk_calls, lk_dt = legacy_full_check(sk)
        pk = verify_witnesses(sk, ak)
        exp_new = 4
        exp_legacy = 2 + 2 * k
        flag = "OK" if (nk_calls == exp_new and lk_calls == exp_legacy and not pk) else "MISMATCH"
        print(f"    {k:>4} | {nk_calls:>6} {ak.stats.bf_runs_total:>6} | {lk_calls:>6} | "
              f"{nk_dt * 1000:>9.2f} {lk_dt * 1000:>9.2f} | {len(ak.exposures):>4}  {flag}")
        if nk_calls != exp_new:
            failures.append(f"k={k} 新法 BF 应为 {exp_new}，实际 {nk_calls}")
        if lk_calls != exp_legacy:
            failures.append(f"k={k} 旧法 BF 应为 {exp_legacy}，实际 {lk_calls}")
        if pk:
            failures.extend(f"k={k}: {p}" for p in pk)

    print("\n" + "=" * 78)
    if failures:
        print("测量校验失败：")
        for f in failures:
            print("  -", f)
        return 1
    print("全部计数与见证校验通过 ✅  （共用灯令下新法 BF 次数与换景数解耦，恒为 4）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
