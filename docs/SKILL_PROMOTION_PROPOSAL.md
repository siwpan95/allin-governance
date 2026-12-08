<!-- doc-role: conclusion -->
# WorkBuddy 技能上提提案：从 allin 技能库到公共核

> **时点** 2026-12-08 ｜ **状态** 提案（P0 与 P1 已收口） ｜ **适用面** `allin` 单消费者体系
> **边界依据** `docs/规范/SPEC-206-公共核边界.md`（消费仓，边界四问 + 上提四步）
> **调研来源** `G:/repos/allin/.workbuddy/skills` 全量技能索引 + 治理仓现有门禁注册表

## 审计范围

本次只判「**技能里已成文、可机器执行的判据**」是否应从消费上提到公共核：
消费仓技能库 61 个已登记技能中挑出 9 个治理相关技能，加上 17 个未登记的本机技能，逐个读 `SKILL.md` 与随附脚本。
判定顺序严格按 `SPEC-206 §2`：复用面 ≥3 处、只读、随安全补丁/上游规范变化、单人可维护；任一问落在右列即留消费仓。
本提案**不处理**机器事实、实例台账、时点记录、运行产物；这些按 `SPEC-206 §4` 归位。

## 问题清单

### 严重

- **结论型文档无机械判据**：审计报告/走查清单里的 `file:line` 锚点失效、章节缺失、严重度乱序、数量口径自相矛盾，在 21 道门禁全绿时仍可发生。证据与修正口径已成型于 `allin/.workbuddy/skills/allin-audit-doc-check`，治理仓只有 `g15` 文档结构契约与 `g19` 路径断言，没有「结论是否站得住」这一层。
- **CA 捆绑包判据过时且会误报**：`allin/.workbuddy/skills/venv-security-audit` 的 G3 精确匹配是对的方向，但治理仓 `venv check` 只判解释器、home、pip 与 import 冒烟，完全没有证书链/uv 面；按公告，受影响面包含 pip 的 vendored certifi，OS 层不受信并不能消除风险（依据：GHSA-6q48-6c7w-9gw2、rules_python GHSA-f8vq-jw3w-q789）。

### 高

- **包名相似性检查缺位**：治理仓 `publish check` 只核版本源与产物状态。PyPI 的「too similar」是独立于 PEP 503 归一化的反仿冒检查，TestPyPI 是独立索引、干跑发现不了（依据：Warehouse `ultranormalize_name` 迁移脚本 `d18d443f89f0` 与 `ProjectService.check_project_name`）。
- **发版安装自检未证明装到 site-packages**：`publish verify` 已在独立 venv 各装 wheel/sdist，但未打印 `__file__`；在仓根运行可命中本地源码树形成假绿。

### 中

- **提交前密钥检查没有单一入口**：`g03` 与 `secrets-scan` 已覆盖内容与文件名两面，但「两条提交前命令」只在 `git-ship` 技能里，治理仓没有可直接调用的打包形态。
- **依赖树新鲜度未覆盖**：`deps` 只做三方对账；锁文件 importers 漂移、产物 mtime 早于源码这类「`--check` 全绿但启动失败」的形态没有判据。

### 低

- **429 纪律散在技能备忘里**：新建项目配额与流量限流是两套计数器，密集重试会打满 attempt 配额；治理仓 `PUBLISHING.md` 尚未写明判读口径（依据：Warehouse PR #20163，2026-06 起项目创建在 429 上返回 `RateLimit` / `RateLimit-Policy` 头）。

## 来源

1. 消费仓 `allin/.workbuddy/skills/INDEX.md` 与 26 个候选技能的 `SKILL.md`、随附脚本（本机快照，2026-12-08）。
2. `SPEC-206-公共核边界.md` §2–§5：边界四问、七类该进内容、五类不进内容、上提四步。
3. `GHSA-6q48-6c7w-9gw2`：certifi `>=2019.03.09,<2026.10.19` 含 `emSign ECC Root CA - G3`；2026.10.18 移除全部 emSign 根，2026.10.19 只恢复未受影响根。修复线 `>=2026.10.19`。
4. `GHSA-f8vq-jw3w-q789`：pip `>=26.2.2`、uv `>=0.13.4` 移除受影响根；uv `0.13.5` 进一步拒绝含泄露中间密钥的链。OS 层 distrust 不足。
5. PEP 503「Normalized Names」：常规归一化 = 小写 + 连续 `-_.` 折叠为 `-`；这是索引查找口径，**不是** PyPI 名称相似性口径。
6. Warehouse `d18d443f89f0_ultranormalize_name_function.py`：先去 `.`、`_`、`-`，再 `l/L/i/I→1`，再 `o/O→0`，最后小写；`ProjectService.check_project_name` 在限流检查之后调用，命中抛 `ProjectNameUnavailableSimilarError`（HTTP 400）。
7. Warehouse PR #20163（2026-06-15）：项目创建限流按 user/IP 与 attempt 双维度，429 上带 `RateLimit` / `RateLimit-Policy` 响应头。
8. 治理仓 `_gatesuite/RULES.md`、`registry.json`、`docs/INDEX.md`：门禁扩展点与文档契约。

## 疑点

- 已显式标注为疑点的条目不进「已确认问题清单」：`deps` 依赖树新鲜度只有 DSH 一个真实消费者，`SPEC-206` Q1 要求 ≥3 处复用；本次按「同类 pnpm workspace 通用判据」上提，若出现第二个消费者仍不需要，应按 §4 退回消费仓。
- 429 的具体配额数字（`4/86400s` 等）属于服务端配置，随版本变化；治理仓只写判读纪律，不把数字焊进判据。

## 处置建议

### P0（本批已落地）

1. `g21-doc-audit`：结论型文档 E1–E7 判据 + 退出码 0/1/2/3 + 复用 `govlib` v2 基线额度；只判带 `doc-role: conclusion` 标记的文档，避免读普通说明文档制造假阳性。
2. `secrets-scan --profile pre-commit`：把暂存文件的内容面与文件名面两条检查打包成单一入口，不自动改索引。
3. `venv check --security`：新增证书链三必查面（独立 certifi / pip vendored certifi / 全局 uv）、G3 精确字符串、版本修复线与 `uv_status` 唯一计数；`uv_status=ISSUE` 时返回 2。
4. `publish check-name`：离线给出 PEP 503 归一化与 Warehouse ultranormalize 两种形态，支持与既有项目名列表做碰撞预检；`publish verify` 增 `__file__` 位置断言。
5. `deps freshness`：pnpm workspace 四节体检（importers 漂移 / 包级链接 / 产物缺失 / mtime 新鲜度），只读、退出码 0/1。
6. `PUBLISHING.md` 补 429 判读纪律：区分流量限流与新建项目配额、不紧密重试、双端点复核。

### P1（2026-12-08 收口）

- **路由卫生已上提**：Q1 实测 `allin` / `agent` / `moba_battle_platform` 三个仓都在用 `.workbuddy/skills`，落为 `g23-skill-routing`（触发词 5–12、auto_load 豁免、INDEX 唯一来源、禁止清单副本）。
- **评审证据门已上提**：只上提 `file:line` + 置信度 1–10 + 未验证降级，落为 `g22-review-evidence`；严重程度仍用各自体系，不做四级/三级映射。
- **技能分发检查维持延期**：硬编码扫描、zip 非 ASCII 条目、端到端 6 项只有技能打包一个消费者，且 `_pack` 是 PyInstaller 批量打包、不是技能分发器；按 `SPEC-206 §4` 留消费仓。
- **统计纪律维持延期**：Bonferroni / 筛选-趋势-确认三档 / 两侧复核目前只有实验流水线一个消费者，按 Q1 不进公共核。
- **技术债查重已落地**：`repocheck --techdebt` 追加规则 54，按 `techdebt` 技能口径做 5 行块 md5 查重；默认关闭、info 级，避免低价值项成为日常体检的固定噪音。

### 明确不上提

机器事实/台账/记录/运行产物四类：`75 仓`、`124 venv`、`65.5 GB`、各机盘符与令牌路径、3.11 事故时点证据；以及 `lab-tournament-daily-automation` 的整本机运行事实。按 `SPEC-206 §4` 留消费仓。

### 落地纪律

新增规则先写 `_gatesuite/RULES.md`，再写脚本与 `registry.json` 条目（`gNN` 连续编号、八字段齐全、`--selfcheck` 必须 `N≥1 / M≥1 / K==0`）；新增文档必须进自动生成的 `docs/INDEX.md`；`VERSION` 是唯一版本源，`CHANGELOG.md` 允许落后但不回填。
