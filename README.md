# 18781 · Alderwick Hold Desk — B5 缺陷修复（FastAPI + React · 专家 · $110）v1

**订单：** 18781（客户代发 B5 缺陷修复·FastAPI + React·专家·平台托管 $110，#09768）
**交付：** v1.0，2026-12-28 · 完整可评测题包（任务书 + 初始 workspace + 参考解/补丁 + 独立 verifier + 真实实测 + 证据 + 授权）

原创虚构的 **Alderwick Tool Library — Hold Desk**：社区工具图书馆的「预约—审批—发放—归还」
工作台。**FastAPI 0.115 + SQLite + React 18（esbuild 本地包，无 CDN）**，真实角色/权限、
乐观版本、幂等键、状态机、库存保留/在借/维修计数、并发的应用层与 SQL 约束。初始草稿能跑通
旧 happy path（legacy smoke 4/4 绿），但在分页/筛选/sort、成员可见性、创建校验、幂等、角色/
归属、版本、状态迁移、库存容量、损坏归还、并发与前端竞态/乐观回滚/缓存刷新/重试 key 等
边角全部有真实缺陷。解题者要在既有工程上修复，保留旧功能。

## 包里有什么

| 路径 | 内容 |
|---|---|
| `TASK.md` | **给解题者的完整英文任务书**：产品、公开 wire 契约、前端行为、验收、禁止事项 |
| `PROBLEM.md` | 中文题面总览：场景、初始缺陷表、契约摘要、实测、反绕说明 |
| `initial/workspace/` | 初始工程：FastAPI+SQLite 后端、React `web/src`、已构建 `web/dist`、4 条 legacy smoke |
| `solution/workspace/` + `solution/reference.patch` | 参考解（source diff 只动 4 个源文件；已含重建 `web/dist`） |
| `variants/alternative/workspace/` | **不同正确实现**：RLock 串行写 + Python 侧筛选排序分页、序号守卫前端、`getRandomValues` key、成功后重取 → 40/40 PASS |
| `variants/{backend-only,frontend-only,idempotency-blind,capacity-blind}/workspace/` | 4 个真实负例（各注入一类缺失）→ 全部 FAIL |
| `verifier/run_verifier.py` | 单一入口：34 条 HTTP 验收 + 6 条真实 Chromium UI，产出 JSON/log，可选 `--legacy` |
| `verifier/tests/test_api.py` 等 | 34 条独立 pytest/httpx 测试（A4 B7 C4 D7 E12），每条全新 uvicorn + SQLite |
| `verifier/ui/run_ui.mjs` | playwright-core 真实 Chromium（151 headless）6 条检查，headless 1480×1080 |
| `reports/*.report.json` + `reports/logs/*.log` | 7 个候选的真实机器报告与原始日志；`reports/SUMMARY.md` 总表 |
| `evidence/screenshots/reference/` | 9 张真实 Chromium PNG + `ui-evidence.json`（6/6 checks，0 pageErrors，0 consoleErrors） |
| `ENVIRONMENT.md` | 精确版本、安装/复现命令、**宿主 temp/ACL 怪癖与 workaround 披露** |
| `RIGHTS.md` / `THIRD_PARTY_NOTICES.md` | 原创来源、无第三方素材/真实数据、CC0-1.0 + MIT、依赖许可 |
| `CHANGES.md` / `HANDOFF.md` / `PLAYTEST_RUBRIC.md` | 变更与踩坑实录、交接速查、人工评分 Rubric |
| `SHA256SUMS.txt` | 包内文件的 SHA-256 清单 |

## 实测结果（2026-12-28，本机真实运行；详见 `reports/SUMMARY.md`）

| candidate | verdict | passed / evaluated | API | UI | legacy（可选） | 失败 ids |
|---|---|---:|---:|---:|---|---|
| `initial/workspace` | **FAIL** | 4 / 40 | 4 / 34 | 0 / 6 | 4 passed | **30 API + UI01–UI06** |
| `solution/workspace` | **PASS** | **40 / 40** | 34 / 34 | 6 / 6 | 4 passed | — |
| `variants/alternative/workspace` | **PASS** | **40 / 40** | 34 / 34 | 6 / 6 | 4 passed | — |
| `variants/backend-only/workspace` | **FAIL** | 35 / 40 | **34 / 34** | 1 / 6 | not run | UI02–UI06 |
| `variants/frontend-only/workspace` | **FAIL** | 7 / 40 | 4 / 34 | 3 / 6 | not run | 30 API + UI01 UI04 UI05 |
| `variants/idempotency-blind/workspace` | **FAIL** | 35 / 40 | 30 / 34 | 5 / 6 | not run | D03 D04 D06 E10 + UI05 |
| `variants/capacity-blind/workspace` | **FAIL** | 37 / 40 | 31 / 34 | 6 / 6 | not run | E06 E07 E12 |

参考解/alternative 都 40/40，initial 仅 4/40 但其自带 4 条 legacy smoke 绿；backend-only 证明
只修后端不行；idempotency-blind 只破幂等就掉 5 项；capacity-blind 只漏算 reserved 就掉 3 项。
（完整 failedIds、耗时、逐项错误见 report JSON 与 log。）

**UI 真实证据**：9 张 1480×1080 PNG（登录、目录、搜索、创建后队列、取消后可用数、冲突回滚、
丢失响应、重试恢复、搜索最新胜出）。UI05 仅将 `route.fetch()` 成功后的**响应** abort，模拟
「服务器已提交但浏览器没收到」；UI06 仅用 route 把旧 `search=la` 响应延迟 1300ms。其余全是
真实 HTTP/真实浏览器；无 DOM 桩、无 mock API、无 jsdom。

## 快速复现（`18781/` 根下）

```powershell
# 首次（zip 不含 .venv / node_modules）
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --index-url https://mirrors.aliyun.com/pypi/simple/ -r verifier\requirements.txt
.venv\Scripts\python.exe -m pip install --index-url https://mirrors.aliyun.com/pypi/simple/ -r solution\workspace\requirements.txt
pushd verifier; npm ci --no-audit --no-fund; popd

# 自动门（参考解与初始）
.venv\Scripts\python.exe verifier\run_verifier.py --workspace solution\workspace --label reference `
    --json reports\reference.report.json --log reports\logs\reference.log --legacy
.venv\Scripts\python.exe verifier\run_verifier.py --workspace initial\workspace --label initial `
    --json reports\initial.report.json --log reports\logs\initial.log --legacy
# 期望：reference PASS 40/40；initial FAIL 4/40（legacy 4 passed）
```

一套完整 runner 约 70–105 s；Chromium 路径自动找 `%LOCALAPPDATA%\ms-playwright\chromium-*`，
找不到就 `$env:ALDER_CHROMIUM = 'C:\...\chrome.exe'`。UI 只用本地包，无外网。
应用手动启动：`cd solution\workspace; ..\..\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000`，
打开 `http://127.0.0.1:8000/`，点 demo 身份登录。

## 验证是怎么做的（摘要）

- **API 34 条**（`verifier/tests/test_api.py`）：每组测试用 `CANDIDATE_WORKSPACE` 启全新候选
  uvicorn + 全新种子 SQLite，只走 httpx 真实 loopback HTTP；verifier 不 import 候选代码、
  不读候选 tests 判分。覆盖目录分页元数据/先筛后页/`sort=available` 并列 id/搜索 trim 与
  `% _ \` 字面量/越界页，holds 成员边界/sort/page，创建校验与 retired、note、活动预约唯一、
  幂等重放/异 payload mismatch/失败不消费 key、并发同 key/异 key，角色/归属、版本冲突、
  非法迁移、容量（含 reserved）、完整生命周期版本与计数、damaged→in_repair、issue 幂等、
  并发 issue、并发审批最后一份不超卖。
- **UI 6 条**（`verifier/ui/run_ui.mjs`）：真实候选后端 + 真实候选 React `web/dist` + 真实
  Chromium；每条检查新起候选进程+新 DB；覆盖登录/目录分页/搜索/队列、创建后队列即时出现、
  取消后目录可用数即时更新、双 staff 上下文陈旧乐观审批回滚+冲突横幅、丢失响应重试同 key、
  旧搜索响应不覆盖最新查询。
- **PASS 条件**：API 34/34 且 exit 0、UI 6/6 `allOk`，无 skip/error；`--legacy` 另跑候选
  自带 4 条 smoke（不计入门）。参考解与独立 alternative 均 PASS。
- 反绕见 `PROBLEM.md §6` 与 `PLAYTEST_RUBRIC.md`；测试含多处精确序列/细节/状态集合断言，
  并非只查状态码。

## 如实披露的局限（必读）

- 仅在本机 **Windows 10 19045 + Python 3.12.5 + Node 22.22.1 + Chromium 151.0.7922.34** 实跑；
  未做 Docker/Linux 复跑、未做外部模型试做、未提交平台。
- **四负例与变体的报告未带 `--legacy`**（`legacy: null`，不是 gate；initial/reference/alternative
  已带且 4 passed）。
- 没有真实第三方 API：被修复对象就是本地 FastAPI 应用；测试中唯一网络干预是 UI05 的
  提交后丢响应（已用 API 断言提交前后各 1 条 hold）、UI06 的旧搜索延迟（已说明）。
- API 34 条每条重启服务器（约 52s），UI 约 15–19s；这是为隔离性的取舍，不是性能基准。
- 本机 **Python `tempfile.gettempdir()` 回落到 cwd、Node→Chromium `%TEMP%` EPERM、Python→Node
  临时目录 ACL** 等宿主怪癖已定位，最终 runner 用 `verifier/runtime-<label>-*` +
  `ALDER_RUNTIME_TMP` 处理并清理；详见 `ENVIRONMENT.md` 与 `CHANGES.md`。历史探针目录已清空。

## 来源 / 授权

领域、名称、种子数据、全部前后端代码、测试、截图与文档均为订单 18781 原创；无真实客户
数据、无个人隐私、无真实生产凭据（token 均为 `alder-demo-*` 虚构占位）。以 **CC0-1.0**
（代码亦可选 **MIT**）授权评测、改写、再分发与 AI 训练/评估；React 运行时保留其 MIT
许可，详见 `RIGHTS.md` / `THIRD_PARTY_NOTICES.md`。
