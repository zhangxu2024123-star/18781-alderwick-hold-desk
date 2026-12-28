# 18781 · Alderwick Hold Desk — FastAPI + React 全栈缺陷修复（专家档）

> 订单 18781（客户代发 B5 缺陷修复·FastAPI + React·专家·平台托管 $110，#09768）。
> 完整英文题目与契约见 [`TASK.md`](TASK.md)；本文件是中文题面总览、初始缺陷、实测与反绕说明。
> 自动门与原始证据见 `reports/`、`verifier/REPORT.md`。

## 1. 场景（原创虚构）

**Alderwick Tool Library — Hold Desk** 是一个虚构社区工具图书馆的「预约—发放—归还」工作台。
馆员（staff）审批会员（member）的工具预约：`requested → approved → issued → returned`，
或在 `requested/approved` 时取消 `cancelled`。批准会预留副本（`copies_reserved`），发放把
预留转为在借（`copies_on_loan`），归还 `damaged` 会把副本转入维修（`copies_in_repair`）。
工具总副本 `copies_total` 固定，`copies_available = total − on_loan − in_repair − reserved`
必须恒非负。每个预约有 `version`；所有命令带 `expected_version` 做乐观并发。创建预约和
发放命令必须带 `Idempotency-Key`。会员只能看到/取消自己的预约；只有 staff 能审批、发放、
登记归还。

技术栈：**FastAPI 0.115 + SQLite（Python stdlib sqlite3）+ React 18（esbuild 打包，本地
`web/dist`，无 CDN）**。`backend/{db,domain,main}.py` 提供 8 个 `/api/*` 端点并托管
`web/dist`。数据库首次启动自动建表并种入 5 个用户、14 件工具（含 1 件 `retired`）和
10 条预约。种子计数与预约状态一致。所有名称/凭据/文案均为原创虚构；token 是明显的
`alder-demo-*` 占位符。

## 2. 初始草稿真实存在的缺陷（`initial/workspace`）

`tests/test_legacy_smoke.py` **4/4 通过**：单桌 happy path（登录/看目录/预约/审批/发放/
好件归还）仍能跑。这份草稿的问题都是真实代码里的错误，不是人为开关：

| 区域 | 初始缺陷（真实代码） | 后果 |
|---|---|---|
| 目录分页/筛选 | `total = len(当前页 rows)`；`available` 在切片后才 Python 过滤；无参数枚举校验；`sort/order` 直接 f-string 拼进 SQL；`search` 直接 `LIKE '%..%'` | 总数/页数错、筛选后条数错、非法 sort 抛 500、SQL 注入面、`%`/`_` 变通配符、首尾空格不 trim |
| 预约列表 | 任何人（含 member）不带 `member_id` 时看到全馆预约；带别人的 `member_id` 也能看；忽略 `sort/order`；未校验 state/sort/order | 权限越界读取、排序筛选契约失效 |
| 创建预约 | 完全忽略 `Idempotency-Key`（表存在但不用）；不查「同会员同工具最多一条活动预约」；不查 retired、不查 `quantity ≤ copies_total`；member 可替别人建；staff 不选 member 时把 hold 建在 staff 名下；note 不限长；schema 无唯一索引 | 重复预约/重复入账风险、越权、无效预约、写入脏数据 |
| 审批/发放/归还/取消 | 不做角色校验；忽略 `expected_version`；不校验当前状态；不递增 `version`；审批可用量计算**漏掉 reserved**；归还忽略 `damaged`；取消总是扣 reserved（含 requested） | 会员能审批；旧版本静默覆盖；重复发放/取消/归还；坏件不进维修；计数器变负触发 CHECK 500；并发可超卖 |
| 并发/事务 | 每个命令「先 SELECT 再 UPDATE」自动提交，无 `BEGIN IMMEDIATE`，无条件更新守卫；无唯一索引 | 最后一个副本被两个审批同时承诺；同键并发创建两条；同 hold 并发发放两次；失败返回 500 而非 409 |
| 错误契约 | 只包装了 `ApiError`；未注册 `RequestValidationError` 处理（FastAPI 默认 `{"detail":[...]}`）；未处理未知路由/未捕获异常 | 422/404 形状与统一 `{"error":{code,message,fields?}}` 不符 |
| 前端请求竞态 | 搜索每次按键直接 fetch，无 abort、无序号守卫、无 debounce；旧响应后到覆盖新查询 | 打字「la」再打「w」：最终错误显示 `la` 的两个结果（Lawn aerator + Laser distance meter） |
| 前端乐观更新 | 冲突时保留乐观行、不回滚、不重取；没有 `conflict-banner` | 另一桌已取消的预约在自己的屏幕仍显示 approved |
| 前端缓存刷新 | 创建成功后不刷新 holds；动作成功后不更新工具可用数 | 新预约不出现；取消已批准预约后目录可用数不变 |
| 前端幂等重试 | 每次点击都用新随机 key；网络丢失后没有稳定重试 UI | 服务端已提交、响应丢失后重试产生重复/409；无法安全恢复 |

## 3. 参考解（`solution/workspace`）

参考解只改 4 个源文件（`backend/db.py`、`backend/domain.py`、`backend/main.py`、
`web/src/App.jsx`）外加重建的 `web/dist/*`。主要做法：

- `db.py`：加 `uq_holds_one_active(member_id, tool_id) WHERE state IN ('requested','approved','issued')`
  部分唯一索引（和库存 CHECK 一起做最后防线）。
- `domain.py`：整数/枚举/长度校验；SQL 中 `ESCAPE '\'` 转义 LIKE 通配符；`available` 与
  计数在同一 WHERE 中先过滤再 `COUNT`/分页；`ORDER BY <白名单表达式> <方向>, id ASC`；
  成员可见性强制 `member_id = 当前用户`；创建/发放的幂等记录（scope = 端点，含 hold id）
  与规范化请求指纹、成功才落库、重放原状态和 `Idempotent-Replayed` 头；所有命令
  `BEGIN IMMEDIATE` 事务 + 版本/状态/权限/容量检查 + 条件 UPDATE 守卫 + 计数器原子更新；
  `version += 1`；`damaged → in_repair`；429/404 等错误统一 envelope。
- `main.py`：`RequestValidationError` → 422 envelope（字段 loc 扁平化）；`StarletteHTTPException`
  → 404/405 envelope；兜底 `Exception` → 安全 500 `INTERNAL_ERROR`；API 响应 `no-store`。
- `web/src/App.jsx`：搜索 180ms debounce + `AbortController` + 请求序号守卫；动作乐观更新
  后以服务端 `hold+tool` 落盘；`409 VERSION_CONFLICT` 回滚并重取两栏、显示冲突横幅；
  创建成功刷新 holds；创建/重试保存同一 intent key + payload，字段编辑视为新意图；
  网络错误显示可重试按钮；发放使用 key；所有旧 data-testid 保留。

## 4. 对外契约（摘要）

完整版见 `TASK.md`。

- `GET /api/tools`：`search`（trim、大小写不敏感子串、`% _ \` 字面量）、`category` 六选一、
  `status active|retired`、`available true|false`（只看 `copies_available>0`，不隐含 active）、
  `sort name|category|available|total`、`order asc|desc`、`page ≥1`、`page_size 1..50`。
  先筛选计数后分页；`name/category` 大小写不敏感；并列永远 `id ASC`；`total_pages=ceil(total/page_size)`
  （0 条时为 0）；超出末页返回 200 空 items 与真实计数。
- `GET /api/holds`：`state/tool_id/member_id/sort created|updated|tool/order/page/page_size`；
  member 强制只看自己（带别人 `member_id` → 403）；staff 可筛选全部；`tool` 排序按小写工具名；
  并列 `id ASC`。
- 统一错误信封 `{"error":{"code","message","fields"?,"details"?}}`；422 `VALIDATION_ERROR`；
  未知路由 404 `NOT_FOUND`；安全 500。
- `POST /api/holds`（任意登录用户，201，必须 `Idempotency-Key`）：`quantity 1..3`；
  member 只能自己，staff 必须给真实 member；工具存在且 active；`quantity ≤ copies_total`；
  note trim 后 ≤140；同会员同工具最多一条活动预约（409 `ALREADY_ACTIVE` + `details.hold_id`）；
  幂等成功重放 201/原 body/`Idempotent-Replayed: true`，同 key 异 payload → 409
  `IDEMPOTENCY_MISMATCH`；仅成功消费 key（409 后同 key 可再试）。
- `POST /api/holds/{id}/approve`（staff，`expected_version`）：`requested→approved`，容量按
  **含 reserved** 的当前 `copies_available` 判断，不足 409 `INSUFFICIENT_COPIES`
  `details:{available,requested}`，并发/原子。
- `POST /api/holds/{id}/issue`（staff，`expected_version` + 必须 `Idempotency-Key`）：
  `approved→issued`，reserved→on_loan；幂等重放 200；同 key 异 body 409。
- `POST /api/holds/{id}/return`（staff，`expected_version` + `condition good|damaged`）：
  `issued→returned`；good 只减 on_loan；damaged 另加 in_repair。
- `POST /api/holds/{id}/cancel`（staff 或持有者，`expected_version`）：仅 requested/approved；
  approved 取消释放 reserved；issued 等不可取消（`INVALID_TRANSITION`）。
- 每个成功命令 `version += 1`；旧版本 409 `VERSION_CONFLICT`，`details.current_version` /
  `current_state`；正确版本但状态不对 409 `INVALID_TRANSITION`，`details.from/action`。
- 并发：同一 key 并发创建 → 仅一条、两个 201 同 body（一个带重放头）；不同 key 同会员同工具
  并发 → 一个 201 一个 409 `ALREADY_ACTIVE`；并发审批最后一个副本 → 一个 200 一个 409
  `INSUFFICIENT_COPIES`；并发发布同一 hold → 一个 200 一个 409 `VERSION_CONFLICT`。
- 前端：见 `TASK.md` 的 data-testid 清单和 6 项行为（创建后立即出现在队列、动作后目录计数
  更新、冲突回滚 + 横幅、丢失响应重试复用 key、搜索最新响应胜出、旧快乐路径可用）。

## 5. 验证（独立、真实运行）

`verifier/run_verifier.py` 不 import 候选代码：

- **34 条 HTTP 验收测试**（`verifier/tests/test_api.py`；A 4、B 7、C 4、D 7、E 12）。每条测试
  用 `CANDIDATE_WORKSPACE` 启一个全新的候选 `uvicorn` 进程和全新种子 SQLite 文件，只有 httpx
  真实 loopback HTTP；并发测试用 `threading.Barrier` + 多 httpx client 同时发请求。包含：
  分页/筛选/sort 稳定、LIKE 通配符转义、成员越权、幂等重放/不匹配/未消费、并发同键、
  并发不同键、版本冲突、非法状态迁移、角色/归属、容量、损坏归还、并发超卖、并发 issue。
- **6 条真实 Chromium UI 检查**（`verifier/ui/run_ui.mjs`，playwright-core 1.66.1，
  chromium-1234 151.0.7922.34，headless 1480×1080）：真实候选后端 + 真实候选 React
  `web/dist` + 真实浏览器点击/输入/断言；UI05 仅用 `route.fetch()` 后 abort 模拟**响应丢失**
  （服务器已提交），UI06 用 route 延迟制造旧搜索响应后到。
- 每条候选（reference/initial/alternative/负例）都有独立 report JSON + 原始 log。

### 自动门实测（2026-12-28，Windows，本机真实运行）

| 候选 | verdict | passed / evaluated | API | UI | 失败项 | 说明 |
|---|---|---:|---|---|---|---|
| `initial/workspace` | **FAIL** | 4 / 40 | 4/34 | 0/6 | A02 A03 B01–B07 C01 C03 D01–D07 E01–E12 + UI01–UI06 | 仅 health/auth/member-basic 等 4 条旧行为与 4 条自有 smoke 通过 |
| `solution/workspace` | **PASS** | **40 / 40** | 34/34 | 6/6 | — | 参考解；自有 smoke 4/4 |
| `variants/alternative` | **PASS** | **40 / 40** | 34/34 | 6/6 | — | 不同正确实现（见下） |
| `variants/backend-only` | **FAIL** | 见 SUMMARY | 34/34 | 1/6 | UI02–UI06 | 只修后端，前端竞态/缓存/冲突/重试原样 |
| `variants/frontend-only` | **FAIL** | 见 SUMMARY | 4/34 | 见 SUMMARY | 大量 API + 部分 UI | 只修前端，服务端缺陷原样 |
| `variants/idempotency-blind` | **FAIL** | 见 SUMMARY | 少 D03/D04/D06/E10 等 | UI05 失败 | 去掉幂等查/存 | 其它逻辑仍参考解 |
| `variants/capacity-blind` | **FAIL** | 见 SUMMARY | 少 E06/E07/E12 | UI 全过 | 审批容量漏算 reserved | 其它逻辑仍参考解 |

（精确数值、failedIds、耗时见 `reports/SUMMARY.md` 与各自 `*.report.json`。）

`alternative` 不是「换文件名的 reference」：后端把写事务改为进程级 `threading.RLock`
串行化 + 普通 `BEGIN`，把目录/预约的筛选、排序、分页整体改为 Python 侧实现（不用 SQL
LIKE/ORDER BY），幂等/版本/容量规则相同；前端去掉 `AbortController` 改用请求序号守卫，
key 生成改用 `getRandomValues`，成功后的目录/队列用重新拉取服务器状态而不是直接套用
响应；仍 40/40。

## 6. 反绕与负例

- 34 条 API 测试全部从 HTTP 黑盒断言：状态码、错误码、details、计数、排序 id 序列、header、
  并发结果集合；没有读候选字段/内部函数，也不读取候选自带 tests 作为判分。
- UI 检查全部真实浏览器；UI05 的 1 次响应丢失是唯一网络干预，且紧接调用前/后都用 API
  断言「服务器此刻只有 1 条 hold」，不在页面内塞数据。无 DOM 桩、无 mock API、无 jsdom。
- 负例：
  - `backend-only`：reference 后端 + initial 前端 → API 应全过而 UI 必须失败，证明「只修
    后端」不通过；
  - `frontend-only`：initial 后端 + reference 前端 → API 必须失败（证明前端改不了后端缺陷）；
  - `idempotency-blind`：只破坏幂等查/存 → 幂等/重试类必须失败；
  - `capacity-blind`：只把审批容量改为漏算 reserved → 容量/并发超卖必须失败。
- 参考解与 alternative 都 40/40，说明门不是只认某一种写法。初始 legacy 4/4 绿，说明题目
  不是让解题者重写一切，而是在既有可运行工程上做缺陷修复。

## 7. 已知边界

- 只在本机 Windows + Python 3.12 + Node 22 + playwright-core 1.66.1 + 已装 chromium-1234
  上实跑；没有 Docker/Linux 复跑。截图来自 headless Chromium 的参考解 UI；不是打包后的
  桌面应用（这本就是浏览器 Web 应用，无 Electron）。
- 初始/参考/变体自带 smoke 通过 `tests/` 跑；变体报告默认没加 `--legacy`（不是 gate）。
- 测试每个用例重启服务器（34 次），一套 API 约 50–60s，UI 约 16s；完整 runner 约 70–110s。
  这是为隔离和真实性的取舍，不是性能基准。
- 本包未做外部旗舰模型独立试做、未提交平台。其余见 `ENVIRONMENT.md` 与 `CHANGES.md`。
