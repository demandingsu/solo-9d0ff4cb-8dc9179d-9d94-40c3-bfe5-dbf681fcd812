# 木偶戏换景暗场核查接口（FastAPI + SQLite + Docker Compose）

舞监发口令单前，用本服务核查：**是否存在一份合法排法会让某次换景露在灯下**；
口令表按编号存入 SQLite，支持修订退回、旧单停发与「当前编号全排法暗场才放行领单」。

本次交付在原接口格式不变的前提下做了两项提速/收口：

1. **共用灯令推算**：多次换景共用同一条熄灯/亮灯口令时，同灯令下的开工/收工检查
   各只做**一次整表时差推算**（间接约束照算），逐景结论与露景见证都从共用推算中取出；
   两分支都可能时沿用开工过早反例。实测 5 景共用一对灯令时 Bellman-Ford 次数 **12 → 4**。
2. **报告按编号存用**：提交修订只做**一次完整核查**并把报告快照存入该版 `check_json`；
   查表与领单按编号复用这份报告，旧库缺报告时按编号补算并回存。换版后凭旧号领单一律 410。

- 交互文档：启动后打开 <http://localhost:8000/docs>（Swagger UI，已内置示例，可直接 Try it out）
- 只读文档：<http://localhost:8000/redoc>
- 首页导航与 curl 演示：<http://localhost:8000/>

---

## 1. 业务规则与判定口径

所有时刻都是**整数秒**（相对演出时间轴）。

1. 每条口令 `cue` 填写允许的最早/最晚整数秒：`earliest <= t_cue <= latest`。
2. 可指定两条口令的先后与最小间隔：`t[after] - t[before] >= min_interval`
   （`min_interval=0` 允许同秒；要求严格先后可填 `>=1` 或 `"strict": true`）。
3. 每次换景指定四条口令：开工 `start`、收工 `finish`、熄灯 `lights_out`、亮灯 `lights_on`：
   - 开工严格早于收工：`t[start] < t[finish]`（整数秒 ⇔ 差值 ≥ 1）；
   - 熄灯严格早于亮灯：`t[lights_out] < t[lights_on]`（差值 ≥ 1）。
4. 暗场包含边界（题目明确允许同秒对齐）：
   - 同秒熄灯可开工：安全条件 `t[start] >= t[lights_out]`；
   - 同秒收工可亮灯：安全条件 `t[finish] <= t[lights_on]`。
5. **露景存在性**：在全部合法约束下，只要以下任一违规分支仍有解，就存在会露景的合法排法：
   - 开工过早：`t[start] < t[lights_out]` ⇔ 加约束 `t[lights_out] - t[start] >= 1`
     （图上追加边 `start -> lights_out` 权 `1`，记为分支 A）；
   - 收工过晚：`t[finish] > t[lights_on]` ⇔ 加约束 `t[finish] - t[lights_on] >= 1`
     （图上追加边 `lights_on -> finish` 权 `1`，记为分支 B）。
   核查响应指出是**哪次换景**、违规类型，并给出该份排法中**每一条口令**的整数秒时刻
   （`exposures[].witness_schedule`）与见证来源（`witness_source`）。
   **同一换景两分支都可行时，沿用开工过早（分支 A）的反例。**
6. **领单闸门**：凭当前编号领单时，对每次换景的两个违规分支都必须**不可行**
   （即所有合法排法都让换景留在暗场），否则返回 `409 scene_exposed` 与露景报告，不改变领单状态。
7. **修订策略**：
   - 修订先做一次完整核查；**无解（约束矛盾）的修订直接 `409` 退回、不写库**，
     当前口令表与领单状态原样沿用；
   - 可行修订落库为新的自增**编号**并成为唯一当前编号，旧编号立即 `is_current=0`；
   - 此后凭旧编号领单返回 `410 old_sheet_stopped`（旧单停发）；旧编号仍可只读查询；
   - 领单成功后该编号 `claim_state=claimed`（记录领单人、时间）；重复领取幂等；
     所有领单/拒领尝试写入 `claim_log` 审计表。
8. **共用灯令推算口径（本次新增）**：
   - 对每个**不同的熄灯口令** `O`，在基础整图上从 `O` 做一次源点最长路 Bellman-Ford，
     得到 `d[v] =` 基础图中 `O → v` 的最大路径权；组内每个换景的分支 A 可行性为
     `d[start] <= -1`（追加边 `start→O,1` 与最长闭合路构成正环的整数判据）。
     该次距离向量锚点归零后本身就是一份满足**本版全表约束**、并让组内所有 A 可行换景
     确实 `start < O` 的整数秒排法，各景见证直接复用它（`witness_source="shared_lights_out:<O>"`）。
   - 对每个**不同的亮灯口令** `N`，在**反向基础图**上从 `N` 做一次源点最长路，
     得 `r[finish] =` 原图 `finish → N` 的最大路径权；分支 B 可行性为 `r[finish] <= -1`；
     反向距离取负并平移即得共用 B 见证（`witness_source="shared_lights_on:<N>"`）。
   - 时间窗锚点边、成对间隔边、换景次序边全部在同一张图里松弛，**间接约束照算**
     （例如 `LO→Z→F1→S2` 这类跨窗口/跨约束的传播会决定分支结论，随机差分已逐例比对）。
   - 报告 `solver_stats` 给出实际 BF 次数、分组数与「旧法逐景重解」的等价次数对照；
     共用推算万一未通过独立复核会自动回退旧的单景追加边重解并计入 `defensive_per_scene_fallback`
     （实测全部场景回退数为 0）。
9. **报告快照复用口径（本次新增）**：
   - `POST /api/revisions` 对入参表只调用一次 `analyze`，报告随修订写入 `revision.check_json`；
     提交响应、`GET /api/revisions[/{n}]`、`/api/verify/current`、`POST /api/claim`
     都按编号读取这份报告判定，**不再重新求解**（响应新增 `report_source`：`stored` / `backfilled`）。
   - 旧库行 `check_json` 为空时，按该编号 `payload_json` 补算一次、回存 `check_json`，
     之后继续走存报告路径。

## 2. 求解算法

全部约束都是差分约束 `t[v] >= t[u] + w`，建成带权有向图（边 `u -> v` 权 `w`）：

- 时间窗借锚点节点 `Z`（0 秒基准）：`Z -> i` 权 `earliest`、`i -> Z` 权 `-latest`；
- 间隔/次序约束按上式加边；场景两条严格次序加权 `1` 的边。

用**最长路 Bellman-Ford**（默认所有节点距离初值 0，等价虚拟源连权 0 边；
`source=` 模式仅源点为 0、其余不可达哨兵）：

- 第 `n` 轮仍可松弛 ⇒ 存在**正环** ⇒ 无合法排法，并回溯给出矛盾环；
- 收敛后距离即一组整数解，整体减去锚点距离令 `t_Z=0`，再用独立复核函数逐条校验窗口/约束/次序。

一次完整核查（`app/solver.py::analyze`）的 BF 调用结构为：

| 求解 | 次数 | 作用 |
|---|---:|---|
| 基础整图 BF | 1 | 基础可行性、正环冲突、基础参考排法 `schedule` |
| 暗场包含图 BF | 1 | 全暗参考排法 `dark_schedule`（修订参考） |
| 熄灯共用推算 | `distinct(lights_out)` | 每条共用熄灯口令一次原向源点推算，服务其下全部开工检查与 A 见证 |
| 亮灯共用推算 | `distinct(lights_on)` | 每条共用亮灯口令一次反向源点推算，服务其下全部收工检查与 B 见证 |
| 防御性单景回退 | 仅异常时 | 旧口径追加边整图重解，计数可见 |

即 BF 总次数与**换景数解耦**、只与不同灯令数相关：`bf_runs_total = 2 + D_out + D_on (+fallback)`；
旧实现为 `2 + 2×场景数`。无换景/无灯令引用时分组数为 0，结论与旧版完全一致。

露景判定不再为每个换景各跑两次整图 BF；逐景 A/B 布尔结论由共用推算的最长路值查表得到，
见证排法是共用推算距离向量的锚点归一化结果（并经 `validate_assignment` 全表复核 + 显式露景断言）。

## 3. 目录结构

```
/workspace
├── app/
│   ├── main.py          # FastAPI 路由：核查 / 修订 / 领单 / 查询 / 首页（报告按编号复用）
│   ├── schemas.py       # Pydantic 入站模型（兼容中英文字段别名）与规范化、结构校验
│   ├── solver.py        # 差分约束 BF/源点最长路、正环提取、共用灯令推算、露景分支分析、SolveStats
│   ├── db.py            # SQLite 连接、建表、DB_PATH
│   ├── repository.py    # 修订/口令/约束/换景/领单日志持久化、check_json 读写与补算回存
│   ├── seed.py          # 首次启动写入演示 1 号表
│   └── demo_data.py     # risk / safe / infeasible / shared_lights 四份内置载荷
├── examples/            # 可直接 curl 的 JSON（与内置演示数据一致）
│   ├── sheet_risks.json          # 1 号表：SC1 有合法露景排法，SC2 已锁暗场
│   ├── sheet_safe.json           # 2 号修订：收紧 SC1 窗口，全部排法暗场
│   ├── sheet_infeasible.json     # 无解修订（最早 100 > 最晚 10）
│   └── sheet_shared_lights.json  # 5 景共用 LO/ON：4 景露景、SC3 全暗、SC5 双分支取 A
├── tests/
│   ├── test_solver.py        # 求解器/判定口径 36 项断言（无第三方依赖）
│   ├── test_shared_cues.py   # 共用推算计数/见证/优先级 + 300 随机混合表 + 200 可行表差分（2443 项）
│   └── test_report_flow.py   # TestClient 全流程：一次核查、存报告复用、缺报告补算、换版领单（63 项）
├── scripts/
│   ├── smoke_flow.py         # 面向运行中服务的 51 项端到端冒烟（httpx，原流程回归）
│   ├── smoke_shared_flow.py  # 共用灯令 + 报告复用/补算/换版领单 53 项 HTTP 冒烟
│   ├── measure_shared_solves.py # 实测 BF 次数与耗时对照（计数包装器 + 规模扩展）
│   └── curl_demo.sh          # README 第 7 节 curl 演示的可执行复刻
├── test-results/        # 本次实测日志（见第 9 节）
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

## 4. 数据模型（SQLite）

- `revision`：编号 `number`(唯一自增)、标题、`is_current`（至多一个当前）、
  `claim_state`(`open/claimed`)、`claimant`、`claimed_at`、`created_at`、
  `payload_json`（规范化口令表完整快照，补算/核查以它为准）、
  `check_json`（**提交时那一次完整核查的报告快照，查表与领单按编号复用它**；
  新版报告含 `solver_stats`、每景 `witness_source`）。
- `cue`：修订下的口令 `code/name/earliest/latest/position`，`UNIQUE(revision_id, code)`。
- `cue_constraint`：`before_code/after_code/min_interval/position`。
- `scene_change`：`code/name/start_code/finish_code/lights_out_code/lights_on_code/position`。
- `claim_log`：每次领单尝试 `revision_number/claimant/result/detail_json/created_at`，
  `result ∈ issued / already_claimed / blocked_exposed / blocked_infeasible / stale_number / not_found`。

数据库路径由环境变量 `DB_PATH` 决定，默认 `./data/cue_sheets.db`；
Docker Compose 中为 `/data/cue_sheets.db` 并挂载命名卷 `cue-data`。
首次启动自动建表并写入演示 1 号表（已验证的风险场景，其存报告同样是新共用算法产物，
`bf_runs_total=6`：基础+暗场+LO1/LO2+ON1/ON2 各一次）。

## 5. API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/verify`（别名 `/verify`） | 核查任意口令表（不落库），返回可行性、每个换景的露景判定、共用统计与见证排法 |
| GET/POST | `/api/verify/current` | 核查 SQLite 中当前编号：**复用该版存报告** + `claim_gate` + `report_source` |
| POST | `/api/revisions` | 提交修订；**只核查一次**；无解 → 409 退回不写库；可行 → 201 生成新当前编号并附存报告 |
| GET | `/api/revisions` | 全部编号摘要（当前标记、领单状态、各类条数） |
| GET | `/api/revisions/current`（别名 `/api/current`、`/api/sheets/current`） | 当前编号完整表 + 存报告 + `claim_gate` |
| GET | `/api/revisions/{n}`（别名 `/api/sheets/{n}`） | 按编号查完整表与存报告；`check_json` 缺失时补算回存（`report_source=backfilled`） |
| POST | `/api/claim` | body `{"number": n, "claimant": "…"}` 凭编号领单；复用存报告闸门 |
| POST | `/api/revisions/{n}/claim`、`/api/sheets/{n}/claim` | 路径式领单（body 可只给 `claimant`） |
| GET | `/api/claim-log` | 领单/拒领审计 |
| GET | `/api/rules` | 判定语义、共用灯令推算与报告复用说明 |
| GET | `/api/examples/{risk\|safe\|infeasible\|shared}` | 内置示例载荷（`shared` = 共用灯令演示表） |
| GET | `/api/health` | 健康检查、DB 路径、当前编号与领单状态 |

响应在原格式上**只增不改**：详情/领单响应新增 `report_source`；
`report` 内新增 `solver_stats`；每个 `report.scenes[]`/`exposures[]` 新增 `witness_source`。
请求体字段同时接受 `earliest/最早`、`before/先口令` 等别名，详见 /docs schema。

## 6. 启动方式

### 6.1 Docker Compose（交付指定方式）

```bash
docker compose up --build
# 打开 http://localhost:8000/docs
```

- 镜像基于 `python:3.12-slim`，启动命令即容器内 `uvicorn app.main:app --host 0.0.0.0 --port 8000`；
- 内置 `HEALTHCHECK` 打 `/api/health`；SQLite 存于命名卷 `cue-data:/data`（`DB_PATH=/data/cue_sheets.db`）；
- 首次启动自动建表、写入 1 号演示表。停止：`docker compose down`（加 `-v` 会删数据卷）。

### 6.2 本地虚拟环境（本仓库实测方式）

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
# 打开 http://localhost:8000/docs
```

> 本构建沙箱是 Debian 12、非 root、**没有 docker/podman 等容器运行时**
> （无 docker CLI、无 `/var/run/docker.sock`、无 sudo），因此无法在此实际执行
> `docker compose up --build`。已用与 Dockerfile `CMD` **完全相同**的 uvicorn 命令
> （Python 3.12.16，依赖版本与 `requirements.txt` 钉版一致）在 8000/8012/8013 端口
> 完成全部 HTTP 实测，并用自定义 `DB_PATH` 验证了环境变量契约；
> `docker-compose.yml` 已通过 YAML 解析（服务 `cue-dark-check`、端口 `8000:8000`、
> `DB_PATH=/data/cue_sheets.db`、卷 `cue-data:/data`），`Dockerfile` 指令齐备、
> 全部 Python 文件 `compileall` 通过。在有 Docker 的机器上按 6.1 即可复现。

## 7. /docs 演示脚本（与 `examples/` 对应）

```bash
B=http://localhost:8000
# 1) 核查 1 号风险表：SC1 露景 + 一份 11 条口令时刻的见证排法
curl -s -X POST $B/api/verify -H 'Content-Type: application/json' \
  --data-binary @examples/sheet_risks.json | python3 -m json.tool

# 2) 凭当前编号 1 领单 -> 409 scene_exposed（不改变 open 状态）
curl -s -X POST $B/api/claim -H 'Content-Type: application/json' -d '{"number":1}'

# 3) 提交无解修订 -> 409 revision_infeasible，不产生新编号
curl -s -X POST $B/api/revisions -H 'Content-Type: application/json' \
  --data-binary @examples/sheet_infeasible.json

# 4) 提交安全修订 -> 201，生效为当前编号 2，all_dark=true（全程只核查一次）
curl -s -X POST $B/api/revisions -H 'Content-Type: application/json' \
  --data-binary @examples/sheet_safe.json

# 5) 领 2 号单 -> 200 成功（复用 2 号存报告，附参考排法与回执）
curl -s -X POST $B/api/claim -H 'Content-Type: application/json' -d '{"number":2,"claimant":"舞监"}'

# 6) 再领旧编号 1 -> 410 old_sheet_stopped
curl -s -X POST $B/api/claim -H 'Content-Type: application/json' -d '{"number":1}'

# 7) 共用灯令表：5 景共用 LO/ON；solver_stats.bf_runs_total=4（旧法 12）
curl -s -X POST $B/api/verify -H 'Content-Type: application/json' \
  --data-binary @examples/sheet_shared_lights.json | python3 -m json.tool

# 8) 内置共用灯令示例
curl -s $B/api/examples/shared | python3 -m json.tool
```

一键复刻（带摘要与 HTTP 状态码，面向全新库）：`bash scripts/curl_demo.sh http://localhost:8000`。
求解次数/耗时实测：`.venv/bin/python scripts/measure_shared_solves.py`。

在 /docs 中可直接对 `POST /api/verify`、`POST /api/revisions`、`POST /api/claim`、
`GET /api/examples/shared` 点 Try it out；Swagger 已列出全部路径与别名 schema。

## 8. 本次改动清单（相对初始基线）

**求解内核 `app/solver.py`（重写露景分析路径，对外函数/报告字段保持兼容）**

- `longest_path_solve` 增加可选 `source` 参数：支持单源最长路（不可达哨兵），
  默认全 0 初始化行为与正环提取不变；
- 新增 `SolveStats` 与报告字段 `solver_stats`：真实 BF 次数分项、不同灯令分组数、
  分支检查数、旧法等价次数与节省次数；
- 新增 `_shared_out_derivations` / `_shared_on_derivations`：按熄灯/亮灯口令分组，
  每组一次整表源点（或反向源点）推算，逐景给出 A/B 可行性并直接产出共用见证；
- `analyze` 不再为每景追加违规边重解；保留基础解、暗场参考解、独立复核与
  「A 优先」选例口径；异常自动回退旧单景求解并计数；
- `SceneReport` 新增 `witness_source`，`to_report()` 新增 `solver_stats`（纯增字段）。

**报告复用与补算 `app/main.py` / `app/repository.py`**

- 新增 `repository.store_check_report()`；
- 新增 `_report_for_row(row)`：命中 `check_json` 返回 `stored`，缺失则按编号
  `payload_json` 补算一次并回存、返回 `backfilled`；
- `_detail_from_row`（所有 GET 编号/当前/核查当前）与 `_claim` 改为只消费存报告
  构造闸门与响应，**删除请求路径上的第二次 `analyze`**（原提交响应会在路由核查后
  经 `_detail_from_row` 再核查一遍；领单/查询每次都实时重算）；
- `POST /api/revisions` 保持单次 `analyze`，落库报告即响应报告；
- `/api/rules` 与 OpenAPI 描述、首页导航页补充共用推算/报告复用语义与第 7–9 步演示。

**演示载荷与测试/脚本**

- 新增 `examples/sheet_shared_lights.json` 与 `app/demo_data.py::SHARED_LIGHT_PAYLOAD`，
  注册 `GET /api/examples/shared`（别名 `shared_lights/shared-light`）；
- 新增 `tests/test_shared_cues.py`（计数对账、规模解耦、固定场景、300 随机混合表 +
  200 可行表与旧口径逐景 oracle 差分）、`tests/test_report_flow.py`
  （TestClient + 计数包装 + 直接改 SQLite 模拟旧库缺报告）；
- 新增 `scripts/smoke_shared_flow.py`（53 项 HTTP 冒烟，含本机 DB 缺报告补算演练）、
  `scripts/measure_shared_solves.py`（次数/耗时实测）、`scripts/curl_demo.sh`；
- 重新生成 `test-results/` 下全部日志。

**未改动**：接口路径与请求/响应主体格式、SQLite schema 与关系表、Dockerfile/compose、
既有 `tests/test_solver.py`（36 项原样通过）与 `scripts/smoke_flow.py`（51 项原样通过）。

## 9. 实测结果（2026-12-08，本环境真实执行）

环境：Debian 12 / Python 3.12.16（uv 管理的独立 venv）、依赖按
`requirements.txt`/`requirements-dev.txt` 钉版安装（fastapi 0.115.6、
uvicorn 0.34.0、pydantic 2.10.4、httpx 0.28.1）；无容器运行时。
日志均在 `test-results/`。

### 9.1 断言与差分测试

| 命令 | 结果 | 日志 |
|---|---|---|
| `.venv/bin/python tests/test_solver.py` | 退出 0，**36/36 断言通过**（旧口径回归） | `solver-tests.log` |
| `.venv/bin/python tests/test_shared_cues.py` | 退出 0，**2443/2443 项通过** | `shared-cues-tests.log` |
| `.venv/bin/python tests/test_report_flow.py` | 退出 0，**63/63 项通过** | `report-flow-tests.log` |
| `python -m compileall app tests scripts` | 通过，无语法错误 | — |

`test_shared_cues.py` 的差分覆盖（新共用算法 vs 旧「每景追加边整图 BF」oracle）：

- 交付共用表：真实 `longest_path_solve` 包装计数 = `solver_stats.bf_runs_total = 4`；
  旧法等价 12；SC1/SC2/SC5 的见证是**同一份** `shared_lights_out:LO` 排法
  （`LO=100, S1=55, S2=88, S5=40`，同时露出三景），SC4 见证来自 `shared_lights_on:ON`
  （`ON=190, F4=230`）；SC5 双分支可行而 `violation=start_before_lights_out`；
- 合成 k=1/2/4/8 全共用一对灯令：新法 BF 恒为 4，旧法 `2+2k`；
- 300 份随机表（含 277 份矛盾表）逐景比对 A/B 布尔结论一致；
- 200 份拒绝采样可行表共 625 个换景分支：A 可行 315、B 可行 326、双分支 111，
  530 份露景见证全部通过全表独立复核且确实露景，结论/优先口径与 oracle 完全一致。

`test_report_flow.py`（临时 SQLite + TestClient + `app.main.analyze` 计数）关键实测：

- 提交共用修订与安全修订期间 `analyze` 调用数均**恰为 1**；
- 报告已存时连续 GET 编号/当前/别名与 `POST /api/claim`（含 409 拒领、200 领单）
  的 `analyze` 调用数为 **0**；
- 直接 `UPDATE revision SET check_json=NULL` 模拟旧库：GET 返回
  `report_source=backfilled`、触发恰好 1 次补算、`check_json` 被回存；再查为 `stored` 且 0 求解；
  对缺报告的当前号领单同样补算后按报告闸门裁决；
- 无解修订 409 且编号列表不增长；安全修订生效为 3 号后，旧号 1/2 领单均 410；
  3 号全暗领单 200、重复领幂等；已领后再提交无解修订，当前编号/`claimed`/领单人沿用。

### 9.2 共用灯令求解次数与耗时（`scripts/measure_shared_solves.py`）

日志：`test-results/shared-solve-measure.log`（计数为确定性结果；耗时为同机单次对照，
随机器波动，数量级差异稳定）。

| 场景 | 新法 BF 调用 | 旧法 BF 调用 | 次数降幅 | 新法耗时 | 旧法耗时 | 加速 |
|---|---:|---:|---:|---:|---:|---:|
| 交付示例 5 景共用 LO/ON | **4** | 12 | 8（67%） | 0.57 ms | 1.69 ms | 3.0× |
| 合成 k=5 | 4 | 12 | 8 | 0.41 ms | 1.13 ms | 2.8× |
| 合成 k=20 | **4** | 42 | 38 | 2.51 ms | 35.17 ms | 14.0× |
| 合成 k=50 | **4** | 102 | 98 | 12.96 ms | 297.38 ms | 22.9× |

交付示例逐景判定（与 HTTP 响应一致）：

```
SC1: A=1 B=0 => start_before_lights_out  见证来源=shared_lights_out:LO
SC2: A=1 B=0 => start_before_lights_out  见证来源=shared_lights_out:LO
SC3: A=0 B=0 => 全暗
SC4: A=0 B=1 => finish_after_lights_on    见证来源=shared_lights_on:ON
SC5: A=1 B=1 => start_before_lights_out   见证来源=shared_lights_out:LO（两分支都可能，取开工反例）
```

### 9.3 真实 uvicorn HTTP 冒烟（Dockerfile CMD 同款命令）

- 8000 端口、`DB_PATH=/tmp/cue-delivery/main.db`（全新库，首启种子 1 号）：
  `python scripts/smoke_flow.py http://127.0.0.1:8000` → 退出 0，
  **51/51 通过、0 失败**（日志 `test-results/smoke-flow.log`）。原流程在新算法+存报告
  路径下全部保持：1 号 SC1 露景见证 11 条全覆盖且合法、领 1 号 409、无解修订 409 不增号、
  安全修订 201 成 2 号全暗、领 2 号 200、旧 1 号 410、路径幂等、状态沿用、审计五类齐全、
  `/docs` 200 且含 Swagger。
- 8012 端口、`DB_PATH=/tmp/cue-shared/cue.db`（全新库）：
  `python scripts/smoke_shared_flow.py http://127.0.0.1:8012` → 退出 0，
  **53/53 通过、0 失败**（日志 `test-results/smoke-shared-flow.log`）。其中脚本经
  `/api/health` 拿到本机 DB 路径后直接用 sqlite3 清空 `check_json`，实测了
  GET 补算（`backfilled`→回存→`stored`）与缺报告当前号领单补算后 409；
  并完整走了 shared 修订（2 号 409 拦截）→ 无解退回 → safe 修订（3 号 200 领单）
  → 旧号 1/2 均 410 → 幂等 → 状态沿用。
- `bash scripts/curl_demo.sh http://127.0.0.1:8013` 的逐命令输出存于
  `test-results/curl-demo.log`（含各步 HTTP 状态码与摘要）。
- 两个服务运行日志无 traceback；`GET /` 首页含新增共用灯令演示段，`/docs` 与
  `/openapi.json` 正常。

### 9.4 容器契约核对

- `docker-compose.yml` 经 PyYAML 解析：服务 `cue-dark-check`、`build: .`、
  `image: puppet-cue-dark-check:1.0.0`、端口 `8000:8000`、
  `environment.DB_PATH=/data/cue_sheets.db`、挂载命名卷 `cue-data:/data`、
  `restart: unless-stopped`；
- `Dockerfile`：`python:3.12-slim`、钉版 requirements 先装、`COPY app ./app`、
  `HEALTHCHECK` 打 `/api/health`、`CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]`；
- 本地实测使用同版本 Python 3.12 与同一 CMD（仅 `DB_PATH` 指向 /tmp 验证环境契约），
  建表/种子/报告/领单全部正常。

## 10. 余项与已知限制

1. **未在本沙箱实跑 Docker**：环境无容器运行时/ socket / sudo，`docker compose up --build`
   仅完成 YAML/指令校验与等价 uvicorn + `DB_PATH` 实测；建议在 Docker 主机首次执行时确认
   镜像构建、命名卷与 healthcheck（预期与本地一致）。
2. **存报告是不可变版本快照（本次刻意的语义）**：查表/领单永远用提交时报告，保证
   「按编号使用该版存下的报告」与领单可追溯；因此若未来升级求解语义，**已存在且
   `check_json` 完整的旧编号不会自动重算**（仅缺报告的行才补算）。需要全局刷新时可加
   「报告版本号 + 迁移/重算接口」或清卷重种子；当前交付库（含 Compose 新命名卷）首启即
   生成新版报告。
3. **共用推算的最优性范围**：当前共享粒度是「同一灯令口令节点」。若未来出现
   同一灯令下还区分灯路/场次、或露景分支需要更细的分组，可在 `SolveStats` 与分组键上扩展；
   差分约束模型本身对数百条口令仍是毫秒级（k=50 全共用实测新法约 13 ms 含全部 4 次 BF）。
4. **无鉴权与角色权限**：接口开放，适合本地演示/内网核查；正式发单需加登录、
   舞监/修订人/审核人角色、操作鉴权与 HTTPS。
5. **修订流程是「提交即生效」**：无草稿、审批、回滚到指定旧版本接口；目前靠
   「无解退回 + 编号递增 + 旧单停发 + 报告快照」保证安全，后续可加草稿/审批与版本对比。
6. **求解器面向差分约束小图**：若出现非线性/资源冲突（同一灯控台、人力占用），
   需引入 ILP/CP-SAT 或增量求解；共用推算的最长路闭包思路可作为其快速预检层。
7. **时间轴为相对整数秒**：未映射真实时钟/跨日与排练节拍；对接演出时间表需加时间原点与日期字段。
8. **测试工程化**：目前是独立断言脚本 + HTTP 冒烟 + shell 演示（日志在 `test-results/`），
   函数式用例也可被 pytest 收集，但尚未接 pytest/CI、覆盖率与容器内冒烟；可补 GitHub Actions。
9. **可观测/运维**：未加结构化日志、指标与 SQLite 备份/migration（schema 由
   `CREATE TABLE IF NOT EXISTS` 初始化，`check_json` 新字段是 JSON 内部演进、无需改表）；
   后续字段演进需要 migration。
10. **演示前端**：`/` 为导航页，核心交互在 `/docs`；后续可做甘特图式排法可视化与
    露景高亮专用页面（报告已含全部时刻、见证来源与统计数据）。

复现全部测试与实测：

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python tests/test_solver.py
.venv/bin/python tests/test_shared_cues.py
.venv/bin/python tests/test_report_flow.py
.venv/bin/python scripts/measure_shared_solves.py
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 &
.venv/bin/python scripts/smoke_flow.py http://127.0.0.1:8000
bash scripts/curl_demo.sh http://127.0.0.1:8000
# 共用流程冒烟请另起一个全新 DB 的实例（如 8012 端口）后：
DB_PATH=/tmp/cue-shared/cue.db .venv/bin/uvicorn app.main:app --port 8012 &
.venv/bin/python scripts/smoke_shared_flow.py http://127.0.0.1:8012
```
