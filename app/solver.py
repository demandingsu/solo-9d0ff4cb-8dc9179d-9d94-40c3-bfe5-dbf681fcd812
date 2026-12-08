"""整数秒口令排法的约束求解与“露景”判定（共用灯令推算版）。

建模
----
所有约束都是差分约束 ``t[v] >= t[u] + w``，在图中表现为一条有向边
``u -> v``，权为 ``w``：

* 时间窗 ``earliest <= t_i <= latest``：引入锚点节点 ``Z``（代表 0 秒基准），
  加边 ``Z -> i`` 权 ``earliest`` 与 ``i -> Z`` 权 ``-latest``。
* 两条口令的先后与最小间隔：``t[after] - t[before] >= min_interval``，
  即边 ``before -> after`` 权 ``min_interval``。
* 换景硬性次序（整数秒）：开工严格早于收工 => ``t[finish] - t[start] >= 1``；
  熄灯严格早于亮灯 => ``t[lights_on] - t[lights_out] >= 1``。

可行性判定
----------
对 ``x[v] >= x[u] + w`` 做最长路 Bellman-Ford：若存在正环则无解；
否则收敛后的距离就是一组整数解（再整体减去锚点距离，令锚点归零，
时间窗仍成立）。

露景判定与“共用灯令”推算
------------------------
换景留在暗场内的边界条件（题目允许同秒对齐）是
``t[start] >= t[lights_out]`` 且 ``t[finish] <= t[lights_on]``。
因此“存在合法排法会露景”等价于以下两个违规分支之一在基础约束下仍可行：

* 分支 A 开工过早：``t[lights_out] - t[start] >= 1``
  ⇔ 追加边 ``start -> lights_out`` 权 1；
* 分支 B 收工过晚：``t[finish] - t[lights_on] >= 1``
  ⇔ 追加边 ``lights_on -> finish`` 权 1。

若为每个换景都把追加边后的整图从头 BF 一遍，同一条熄灯/亮灯口令被多次
换景共用时就会重复求解。本版改为**按灯令分组共用一次整表时差推算**：

* 对每个不同的熄灯口令 ``O``，在**基础整图**上从 ``O`` 做一次源点最长路
  BF，得到 ``d[v] =`` 基础图中 ``O -> v`` 的最大路径权（所有间接约束、
  时间窗、次序边都在图中照算）。分支 A 追加边 ``S -> O,1`` 会与基础图中
  ``O -> S`` 的最长路构成环；整数权下该分支可行 ⇔ ``d[S] <= -1``。
  同一次推算的距离向量整体平移令锚点归零后，本身就是一份满足全表约束、
  且令组内所有 A 可行换景都确实 ``S < O`` 的整数秒排法——露景见证直接
  “从共用推算中取出”。
* 对每个不同的亮灯口令 ``N``，在**反向基础图**上从 ``N`` 做一次源点
  最长路 BF，得到 ``r[F] =`` 原图中 ``F -> N`` 的最大路径权；分支 B
  可行 ⇔ ``r[F] <= -1``。把反向距离取负再平移，即得到一份满足原全表
  约束且令组内 B 可行换景确实 ``F > N`` 的共用见证。

每个换景仍逐次给出 A/B 两个布尔结论；若同一换景两分支都可行，按既定
口径沿用**开工过早（分支 A）**的反例。共用推算若出现任何防御性异常，
会自动回退到旧的“单换景追加边重解”，并计入 ``fallback_runs``。

领单要求“所有合法排法都让换景留在暗场”，即两个违规分支对每个换景都不可行。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .schemas import NormalizedSheet

ZERO_NODE = "__ZERO__"

VIOLATION_START_BEFORE_OFF = "start_before_lights_out"
VIOLATION_FINISH_AFTER_ON = "finish_after_lights_on"

VIOLATION_DESC = {
    VIOLATION_START_BEFORE_OFF: "开工时刻早于熄灯时刻——换景开工时灯光尚未熄灭，会露景",
    VIOLATION_FINISH_AFTER_ON: "收工时刻晚于亮灯时刻——换景收工时灯光已经亮起，会露景",
}


@dataclass
class CycleInfo:
    node_indices: list[int] = field(default_factory=list)
    edges: list[dict[str, int]] = field(default_factory=list)


@dataclass
class SolveStats:
    """一次完整核查中实际发生的 Bellman-Ford 求解次数与共用情况。"""

    base_runs: int = 0
    dark_reference_runs: int = 0
    shared_lights_out_runs: int = 0
    shared_lights_on_runs: int = 0
    fallback_runs: int = 0
    scene_count: int = 0
    branch_checks: int = 0
    distinct_lights_out: int = 0
    distinct_lights_on: int = 0

    @property
    def bf_runs_total(self) -> int:
        return (
            self.base_runs
            + self.dark_reference_runs
            + self.shared_lights_out_runs
            + self.shared_lights_on_runs
            + self.fallback_runs
        )

    @property
    def legacy_equivalent_runs(self) -> int:
        """旧实现（每换景每分支从头重解）的 BF 次数：基础 1 + 暗场参考 1 + 2×换景数。"""
        return 2 + 2 * self.scene_count

    @property
    def bf_runs_saved(self) -> int:
        return max(0, self.legacy_equivalent_runs - self.bf_runs_total)

    def to_dict(self) -> dict[str, Any]:
        return {
            "algorithm": "shared_light_cue_whole_sheet_time_difference",
            "bf_runs_total": self.bf_runs_total,
            "breakdown": {
                "base_feasibility": self.base_runs,
                "dark_reference_schedule": self.dark_reference_runs,
                "shared_lights_out_derivation": self.shared_lights_out_runs,
                "shared_lights_on_derivation": self.shared_lights_on_runs,
                "defensive_per_scene_fallback": self.fallback_runs,
            },
            "scene_count": self.scene_count,
            "branch_checks": self.branch_checks,
            "distinct_lights_out_cues": self.distinct_lights_out,
            "distinct_lights_on_cues": self.distinct_lights_on,
            "legacy_per_scene_equivalent_bf_runs": self.legacy_equivalent_runs,
            "bf_runs_saved_vs_per_scene": self.bf_runs_saved,
        }


def longest_path_solve(
    n: int,
    edges: list[tuple[int, int, int]],
    source: int | None = None,
) -> tuple[list[int | None] | None, CycleInfo | None]:
    """求解差分约束系统（最长路 Bellman-Ford）。

    返回 ``(dist, cycle)``：
      * 默认 ``source=None``：所有节点距离初值 0，等价虚拟源向每个节点连权 0 边，
        收敛时 ``dist`` 为一组满足全部 ``dist[v] >= dist[u] + w`` 的整数距离；
      * 指定 ``source``：仅源点距离初值 0、其余为 ``None``（不可达），
        收敛后 ``dist[v]`` 为源点到 ``v`` 的最大路径权（用于共用灯令推算）；
      * 检测到正环时返回 ``(None, CycleInfo)``。
    """
    dist: list[int | None]
    if source is None:
        dist = [0] * n
    else:
        if not (0 <= source < n):
            raise ValueError(f"source 节点下标越界：{source}（n={n}）")
        dist = [None] * n
        dist[source] = 0

    pred: list[tuple[int, int] | None] = [None] * n
    last_changed = -1
    changed = False

    # 最多 n 轮松弛：n-1 轮足以传播任意简单路径，第 n 轮仍可松弛即正环。
    for _ in range(n):
        changed = False
        for u, v, w in edges:
            du = dist[u]
            if du is None:
                continue
            nd = du + w
            dv = dist[v]
            if dv is None or nd > dv:
                dist[v] = nd
                pred[v] = (u, w)
                changed = True
                last_changed = v
        if not changed:
            break

    if not changed:
        return dist, None
    return None, _extract_cycle(pred, last_changed)


def _extract_cycle(pred: list[tuple[int, int] | None], start: int) -> CycleInfo:
    """沿前驱指针从最后更新的节点回溯，提取正环上的节点与边。"""
    order: list[int] = []
    position: dict[int, int] = {}
    cur: int | None = start
    while cur is not None and cur not in position:
        position[cur] = len(order)
        order.append(cur)
        parent = pred[cur]
        cur = parent[0] if parent is not None else None

    if cur is not None and cur in position:
        cycle_nodes = order[position[cur]:]
    else:
        cycle_nodes = order

    cycle_edges: list[dict[str, int]] = []
    for v in cycle_nodes:
        parent = pred[v]
        if parent is not None:
            u, w = parent
            cycle_edges.append({"from_index": u, "to_index": v, "weight": w})
    return CycleInfo(node_indices=cycle_nodes, edges=cycle_edges)


def build_graph(
    sheet: "NormalizedSheet",
) -> tuple[list[tuple[int, int, int]], dict[str, int], list[str], int]:
    """构造基础约束图，返回 (边, 口令code->节点下标, 节点标签, 锚点下标)。"""
    labels = [cue.code for cue in sheet.cues] + [ZERO_NODE]
    index = {code: i for i, code in enumerate(cue.code for cue in sheet.cues)}
    zero = len(sheet.cues)

    edges: list[tuple[int, int, int]] = []

    # 时间窗（绝对整数秒），借锚点 Z 固定 0 秒基准的相对关系。
    for cue in sheet.cues:
        i = index[cue.code]
        edges.append((zero, i, int(cue.earliest)))   # t_i >= 0 + earliest
        edges.append((i, zero, -int(cue.latest)))    # 0 >= t_i - latest

    # 两条口令的先后与最小间隔。
    for constraint in sheet.constraints:
        edges.append(
            (
                index[constraint.before],
                index[constraint.after],
                int(constraint.min_interval),
            )
        )

    # 换景硬性次序：严格早于 => 整数秒差至少 1。
    for scene in sheet.scene_changes:
        edges.append((index[scene.start], index[scene.finish], 1))
        edges.append((index[scene.lights_out], index[scene.lights_on], 1))

    return edges, index, labels, zero


def normalize_assignment(
    dist: list[int], zero: int, labels: list[str]
) -> dict[str, int]:
    """把解整体平移，令锚点 Z 的时刻为 0，得到每条口令的整数秒时刻。"""
    gauge = int(dist[zero])
    return {
        labels[i]: int(dist[i] - gauge)
        for i in range(len(labels))
        if i != zero
    }


def assignment_from_source_dist(
    dist: list[int | None], zero: int, labels: list[str], negate: bool = False
) -> dict[str, int] | None:
    """把源点最长路距离向量变成锚点归零的整数秒排法。

    ``negate=True`` 用于反向图推算：反向图上的固定点距离取负后即满足
    原图差分约束（见模块文档 B 分支）。任一节点不可达则返回 ``None``。
    """
    if any(d is None for d in dist):
        return None
    values = [-int(d) if negate else int(d) for d in dist]  # type: ignore[arg-type]
    return normalize_assignment(values, zero, labels)


def validate_assignment(
    assignment: dict[str, int], sheet: "NormalizedSheet"
) -> str | None:
    """对解做一次独立复核，返回第一条违反说明；全部满足返回 None。"""
    cues = {cue.code: cue for cue in sheet.cues}
    for code, moment in assignment.items():
        cue = cues.get(code)
        if cue is None:
            return f"排法中出现未知口令 {code!r}"
        if not (int(cue.earliest) <= moment <= int(cue.latest)):
            return (
                f"口令 {code} 时刻 {moment} 秒超出允许窗口 "
                f"[{cue.earliest}, {cue.latest}]"
            )

    for constraint in sheet.constraints:
        gap = assignment[constraint.after] - assignment[constraint.before]
        if gap < int(constraint.min_interval):
            return (
                f"口令约束 {constraint.before} → {constraint.after} 要求最小间隔 "
                f"{constraint.min_interval} 秒，实际仅 {gap} 秒"
            )

    for scene in sheet.scene_changes:
        if assignment[scene.start] >= assignment[scene.finish]:
            return f"换景 {scene.code} 不满足开工严格早于收工"
        if assignment[scene.lights_out] >= assignment[scene.lights_on]:
            return f"换景 {scene.code} 不满足熄灯严格早于亮灯"

    return None


@dataclass
class SceneReport:
    code: str
    name: str
    start: str
    finish: str
    lights_out: str
    lights_on: str
    exposed: bool
    violation: str | None
    violation_desc: str | None
    branch_start_before_off: bool
    branch_finish_after_on: bool
    witness: dict[str, int] | None
    witness_source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "cues": {
                "start_work": self.start,
                "finish_work": self.finish,
                "lights_out": self.lights_out,
                "lights_on": self.lights_on,
            },
            "exposed": self.exposed,
            "violation": self.violation,
            "violation_desc": self.violation_desc,
            "branch_start_before_lights_out_feasible": self.branch_start_before_off,
            "branch_finish_after_lights_on_feasible": self.branch_finish_after_on,
            "witness_schedule": self.witness,
            "witness_source": self.witness_source,
        }


@dataclass
class Analysis:
    solvable: bool
    conflict: dict[str, Any] | None = None
    schedule: dict[str, int] | None = None
    dark_schedule: dict[str, int] | None = None
    scenes: list[SceneReport] = field(default_factory=list)
    stats: SolveStats = field(default_factory=SolveStats)

    @property
    def exposures(self) -> list[SceneReport]:
        return [scene for scene in self.scenes if scene.exposed]

    @property
    def all_dark(self) -> bool:
        """所有合法排法是否都让全部换景留在暗场内。"""
        return self.solvable and not self.exposures

    def to_report(self) -> dict[str, Any]:
        return {
            "solvable": self.solvable,
            "all_dark": self.all_dark,
            "conflict": self.conflict,
            "schedule": self.schedule,
            "dark_schedule": self.dark_schedule,
            "scene_count": len(self.scenes),
            "exposure_count": len(self.exposures),
            "solver_stats": self.stats.to_dict(),
            "exposures": [scene.to_dict() for scene in self.exposures],
            "scenes": [scene.to_dict() for scene in self.scenes],
        }


def _conflict_to_dict(cycle: CycleInfo, labels: list[str]) -> dict[str, Any]:
    cycle_edges = [
        {
            "from": labels[e["from_index"]],
            "to": labels[e["to_index"]],
            "weight": e["weight"],
        }
        for e in cycle.edges
        if 0 <= e["from_index"] < len(labels) and 0 <= e["to_index"] < len(labels)
    ]
    cycle_nodes = [
        labels[i] for i in cycle.node_indices if 0 <= i < len(labels)
    ]
    return {
        "type": "positive_cycle",
        "message": (
            "时间窗、口令先后/最小间隔与换景次序约束互相矛盾，"
            "不存在任何合法整数秒排法（差分约束检测到正环）。"
        ),
        "cycle_nodes": cycle_nodes,
        "cycle_edges": cycle_edges,
    }


def _solve_with_extra(
    base_edges: list[tuple[int, int, int]],
    n: int,
    labels: list[str],
    zero: int,
    extra_edges: list[tuple[int, int, int]],
    sheet: "NormalizedSheet",
) -> tuple[dict[str, int] | None, CycleInfo | None]:
    """旧口径单分支求解：基础图追加一条违规边后整图 BF（防御性回退/对照用）。"""
    dist, cycle = longest_path_solve(n, base_edges + extra_edges)
    if dist is None:
        return None, cycle
    assignment = normalize_assignment(dist, zero, labels)  # type: ignore[arg-type]
    problem = validate_assignment(assignment, sheet)
    if problem is not None:  # 理论上不应发生；防御性处理
        raise RuntimeError(f"求解器返回的排法未通过复核：{problem}")
    return assignment, None


def _shared_out_derivations(
    sheet: "NormalizedSheet",
    base_edges: list[tuple[int, int, int]],
    index: dict[str, int],
    labels: list[str],
    zero: int,
    n: int,
    stats: SolveStats,
) -> dict[str, dict[str, Any]]:
    """每条不同熄灯口令一次原向源点最长路推算，服务其下全部开工检查。"""
    groups: dict[str, list[Any]] = {}
    for scene in sheet.scene_changes:
        groups.setdefault(scene.lights_out, []).append(scene)

    derivations: dict[str, dict[str, Any]] = {}
    for out_code, group in groups.items():
        out_i = index[out_code]
        stats.shared_lights_out_runs += 1
        dist, _cycle = longest_path_solve(n, base_edges, source=out_i)
        if dist is None:
            derivations[out_code] = {"ok": False, "witness": None, "flags": {}}
            continue
        witness = assignment_from_source_dist(dist, zero, labels)
        if witness is None or validate_assignment(witness, sheet) is not None:
            derivations[out_code] = {"ok": False, "witness": None, "flags": {}}
            continue
        flags: dict[str, bool] = {}
        for scene in group:
            start_dist = dist[index[scene.start]]
            # 追加边 start -> out 权 1 与最长闭合路构成正环 ⇔ d[start] >= 0；
            # 整数权下分支可行 ⇔ d[start] <= -1。
            flags[scene.code] = start_dist is not None and int(start_dist) <= -1
        derivations[out_code] = {
            "ok": True,
            "witness": witness,
            "flags": flags,
            "source": f"shared_lights_out:{out_code}",
        }
    return derivations


def _shared_on_derivations(
    sheet: "NormalizedSheet",
    base_edges: list[tuple[int, int, int]],
    index: dict[str, int],
    labels: list[str],
    zero: int,
    n: int,
    stats: SolveStats,
) -> dict[str, dict[str, Any]]:
    """每条不同亮灯口令一次反向图源点最长路推算，服务其下全部收工检查。"""
    groups: dict[str, list[Any]] = {}
    for scene in sheet.scene_changes:
        groups.setdefault(scene.lights_on, []).append(scene)

    reversed_edges = [(v, u, w) for u, v, w in base_edges]
    derivations: dict[str, dict[str, Any]] = {}
    for on_code, group in groups.items():
        on_i = index[on_code]
        stats.shared_lights_on_runs += 1
        rev_dist, _cycle = longest_path_solve(n, reversed_edges, source=on_i)
        if rev_dist is None:
            derivations[on_code] = {"ok": False, "witness": None, "flags": {}}
            continue
        # 反向距离取负 + 锚点平移 => 原图基础约束的一组解。
        witness = assignment_from_source_dist(rev_dist, zero, labels, negate=True)
        if witness is None or validate_assignment(witness, sheet) is not None:
            derivations[on_code] = {"ok": False, "witness": None, "flags": {}}
            continue
        flags: dict[str, bool] = {}
        for scene in group:
            finish_dist = rev_dist[index[scene.finish]]
            # r[finish] = 原图 finish -> on 的最长路权；分支 B 可行 ⇔ r[finish] <= -1。
            flags[scene.code] = finish_dist is not None and int(finish_dist) <= -1
        derivations[on_code] = {
            "ok": True,
            "witness": witness,
            "flags": flags,
            "source": f"shared_lights_on:{on_code}",
        }
    return derivations


def analyze(sheet: "NormalizedSheet") -> Analysis:
    """对一份口令表做完整核查：基础可行性 + 共用灯令推算 + 每个换景露景判定。"""
    base_edges, index, labels, zero = build_graph(sheet)
    n = len(labels)
    stats = SolveStats(
        scene_count=len(sheet.scene_changes),
        branch_checks=2 * len(sheet.scene_changes),
        distinct_lights_out=len({s.lights_out for s in sheet.scene_changes}),
        distinct_lights_on=len({s.lights_on for s in sheet.scene_changes}),
    )

    stats.base_runs += 1
    dist, cycle = longest_path_solve(n, base_edges)
    if dist is None:
        return Analysis(
            solvable=False,
            conflict=_conflict_to_dict(cycle, labels) if cycle else None,
            stats=stats,
        )

    schedule = normalize_assignment(dist, zero, labels)  # type: ignore[arg-type]
    problem = validate_assignment(schedule, sheet)
    if problem is not None:
        raise RuntimeError(f"求解器返回的基础排法未通过复核：{problem}")

    # 额外求一组“所有换景都满足暗场包含”的排法（仅供修订参考）。
    # 暗场包含：t[start] >= t[lights_out]  => 边 lights_out -> start 权 0；
    #           t[finish] <= t[lights_on]   => 边 finish -> lights_on 权 0。
    dark_edges: list[tuple[int, int, int]] = list(base_edges)
    for scene in sheet.scene_changes:
        dark_edges.append((index[scene.lights_out], index[scene.start], 0))
        dark_edges.append((index[scene.finish], index[scene.lights_on], 0))
    stats.dark_reference_runs += 1
    dark_dist, _dark_cycle = longest_path_solve(n, dark_edges)
    dark_schedule = (
        normalize_assignment(dark_dist, zero, labels)  # type: ignore[arg-type]
        if dark_dist is not None
        else None
    )
    if dark_schedule is not None:
        if validate_assignment(dark_schedule, sheet) is not None:
            dark_schedule = None
        else:
            for scene in sheet.scene_changes:
                if not (
                    dark_schedule[scene.start] >= dark_schedule[scene.lights_out]
                    and dark_schedule[scene.finish] <= dark_schedule[scene.lights_on]
                ):
                    dark_schedule = None
                    break

    # 共用灯令推算：同一条熄灯口令下的所有开工检查共用一次原向整表时差推算；
    # 同一条亮灯口令下的所有收工检查共用一次反向整表时差推算。
    out_derivations = _shared_out_derivations(
        sheet, base_edges, index, labels, zero, n, stats
    )
    on_derivations = _shared_on_derivations(
        sheet, base_edges, index, labels, zero, n, stats
    )

    scene_reports: list[SceneReport] = []
    for scene in sheet.scene_changes:
        start_i = index[scene.start]
        finish_i = index[scene.finish]
        off_i = index[scene.lights_out]
        on_i = index[scene.lights_on]

        # ---- 分支 A：开工严格早于熄灯 ----
        out_deriv = out_derivations[scene.lights_out]
        witness_a: dict[str, int] | None = None
        witness_a_source: str | None = None
        branch_a = False
        if out_deriv["ok"]:
            branch_a = bool(out_deriv["flags"].get(scene.code))
            shared_witness = out_deriv["witness"]
            if branch_a and shared_witness[scene.start] < shared_witness[scene.lights_out]:
                witness_a = shared_witness
                witness_a_source = out_deriv["source"]
            elif branch_a:
                # 结论可行但共用见证未对该景显式露景（理论上不会发生）：回退单解。
                stats.fallback_runs += 1
                witness_a, _ = _solve_with_extra(
                    base_edges, n, labels, zero, [(start_i, off_i, 1)], sheet
                )
                if witness_a is not None:
                    witness_a_source = "per_scene_fallback:start_before_off"
                    branch_a = True
                else:
                    branch_a = False
        else:
            stats.fallback_runs += 1
            witness_a, _ = _solve_with_extra(
                base_edges, n, labels, zero, [(start_i, off_i, 1)], sheet
            )
            branch_a = witness_a is not None
            if branch_a:
                witness_a_source = "per_scene_fallback:start_before_off"

        # ---- 分支 B：收工严格晚于亮灯 ----
        on_deriv = on_derivations[scene.lights_on]
        witness_b: dict[str, int] | None = None
        witness_b_source: str | None = None
        branch_b = False
        if on_deriv["ok"]:
            branch_b = bool(on_deriv["flags"].get(scene.code))
            shared_witness_b = on_deriv["witness"]
            if branch_b and shared_witness_b[scene.finish] > shared_witness_b[scene.lights_on]:
                witness_b = shared_witness_b
                witness_b_source = on_deriv["source"]
            elif branch_b:
                stats.fallback_runs += 1
                witness_b, _ = _solve_with_extra(
                    base_edges, n, labels, zero, [(on_i, finish_i, 1)], sheet
                )
                if witness_b is not None:
                    witness_b_source = "per_scene_fallback:finish_after_on"
                    branch_b = True
                else:
                    branch_b = False
        else:
            stats.fallback_runs += 1
            witness_b, _ = _solve_with_extra(
                base_edges, n, labels, zero, [(on_i, finish_i, 1)], sheet
            )
            branch_b = witness_b is not None
            if branch_b:
                witness_b_source = "per_scene_fallback:finish_after_on"

        exposed = branch_a or branch_b

        # 两种露景都可能时，沿用开工过早（分支 A）的反例。
        if branch_a and witness_a is not None:
            violation = VIOLATION_START_BEFORE_OFF
            witness = witness_a
            witness_source = witness_a_source
        elif branch_b and witness_b is not None:
            violation = VIOLATION_FINISH_AFTER_ON
            witness = witness_b
            witness_source = witness_b_source
        else:
            violation = None
            witness = None
            witness_source = None

        scene_reports.append(
            SceneReport(
                code=scene.code,
                name=scene.name,
                start=scene.start,
                finish=scene.finish,
                lights_out=scene.lights_out,
                lights_on=scene.lights_on,
                exposed=exposed,
                violation=violation,
                violation_desc=VIOLATION_DESC.get(violation) if violation else None,
                branch_start_before_off=branch_a,
                branch_finish_after_on=branch_b,
                witness=witness,
                witness_source=witness_source,
            )
        )

    return Analysis(
        solvable=True,
        schedule=schedule,
        dark_schedule=dark_schedule,
        scenes=scene_reports,
        stats=stats,
    )
