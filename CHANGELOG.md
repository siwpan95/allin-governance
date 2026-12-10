# 变更记录

## 2.6.0 — 2026-12-08

### 技能判据上提：g21–g23 + 技术债查重 + P0 工具链

- **g21-doc-audit**：结论型文档 E1–E7（证据锚点、必备章节、严重度排序、无源结论、数量口径、疑点混入），只判 `doc-role: conclusion` 文档。
- **g22-review-evidence**：评审意见必须带 `置信度 n/10` 与 `file:line`/可验证事实；未验证区只允许 1–3 分，不判严重程度。
- **g23-skill-routing**：技能触发词 5–12、`auto_load` 豁免、INDEX 唯一来源、禁止清单副本；本机专属技能按 `local-only` 豁免。
- 三个新门禁接入 `govlib` 双向棘轮：`count:<n>` 额度、纯增长拒绝、过期账单、CI 下人手开关 exit 2。
- **repocheck 规则 54**：`--techdebt` 追加连续 5 行块 md5 查重，info 级、默认关闭；相邻滑动窗口折叠。
- **P0 工具链**：`secrets-scan --profile pre-commit`、`venv check --security`（G3/certifi/pip/uv 三面）、`publish check-name` 与 `__file__` 安装位置断言、`deps freshness` 四节体检、`PUBLISHING.md` 429 判读纪律。
- 212 tests passed。

## 2.5.36 — 2026-12-07

### venv shared：跨仓共享环境计划（公共核）

- `allin-governance venv shared --root <repos> --env <venv> [--only a,b]`
  扫一层源码仓，读取 `requires-python` / 依赖数，输出 eligible / blocked 与安装清单；
- 安装命令钉目标环境解释器，不在公共核里执行；由 allin `tools shared-env apply` 刷新；
- 新增 `plan_shared` 单测：仓发现、requirements 回退、安装清单。

## 2.5.35 — 2026-12-05

### baseline 随判定根走：台账不再进包（P4 / SPEC-206 §4）

- 14 个门禁（g01/g03/g04/g05/g06/g07/g08/g09/g11/g12/g13/g16/g17/g18/g20）缺省
  baseline 统一接入 `govlib.baseline_path(root, GATE, args.baseline)`（g19 自
  2026-11-25 的同款口径，g15 局部函数同步改造）：显式 `--baseline` > 仓内既有 >
  仓内默认落点 `tools/gate/governance/baseline/`。
- 包内 5 份实例台账（g01/g03/g07/g08/g09）迁回 allin 仓；包内 `baseline/` 只留
  出厂模板；孤儿文件 `hardcoded_gate_baseline.csv` 随迁存档（包内零代码引用）。
- 实测：g03 判 allin blocking 0（22 条存量接受正确接管）；判 governance 自身
  blocking 13 与改动前逐字一致（git stash 对照，夹具自引用悖论属存量显形）。
- 160 tests passed。

## 2.5.34 — 2026-12-02

### machine-trailer 例外

- EX-008 覆盖 `1041b579`：SIWPAN 补 DESKTOP-8RSV60V 2026-12 未归属节，
  属远端合并后的跨机补丁；数字由 machine_ledger 现场重算并 pin 到 `550e8b9`。
- 例外只覆盖这一笔已推送提交，后续仍要求 `Machine:` trailer。

## 2.5.33 — 2026-12-02

### Gitee 发版链路：显式身份与响亮失败

- `gitee` 子命令缺令牌时不再静默 exit 1：`SystemExit("...")` 的字符串原因统一打印到 stderr。
- `derive_identity` 自检新增「无 origin + 显式 --owner/--name」正例；没有 origin 且未显式给身份时仍 exit 2，并打印两种修法。
- `PUBLISHING.md` 写明 Release / attach_files API 路径与 owner/repo 必填性；没有 origin 时必须显式身份。
- 165 tests passed；`gitee selfcheck` 15/15。

## 2.5.32 — 2026-12-02

### preset 关闭可见与治理模板

- g14 新增 `disabled-opaque`：preset 中 `disabled: true` 必须在同一行带
  `# off_reason: <理由>`；六处禁用插件已补理由。
- 新增 `docs/SECURITY_REMEDIATION_TEMPLATE.md`（Fixed / Still open 双栏）
  与 `docs/CONFIG_EVOLUTION.md`（只增字段 + 标志门控 + 关闭要可见），README 收录入口。

## 2.5.31 — 2026-12-02

### repocheck 规则 5 内容级许可证判据

- 根目录有 LICENSE 不再等于 Pass：全文扫描 SPDX 标识（含 Python `#` 前缀），
  无 SPDX 时回退到许可证正文识别；空集/占位文本判红。
- copyleft 标记只记录为事实，不自动判红；与项目声明的交叉一致性仍由规则 10 裁决。
- 移植 XJ380 `check_ext4_sources.py` 的内容级扫描形态，但不采用其闭集哈希钉死：
  规则 5 覆盖自家高频源码，vendored/imported 目录才适合哈希钉死。

## 2.5.30 — 2026-12-02

### machine-trailer 历史例外 + 独立 pytest 工作流

- 例外台账新增 `EX-007`：覆盖 2026-12-01 历史提交 `a75d9cdc` 缺 `Machine:` trailer；
  该提交已推送并被后续 BOM/tag 锚定，不改写历史，只按 ADR §D2.4 的例外通道记账。
- 新增 `.github/workflows/tests.yml`：在 Windows runner 上以 Python 3.11 / 3.13
  跑 `pytest -q`，补上 `release.yml` 只验发布物、不跑源码回归的缺口。
- 工作流使用 `permissions: contents: read`、完整 SHA 固定的 action 与 20 分钟超时。

## 2.5.29 — 2026-12-01

### Trusted Publishing 端到端验证版

无功能变更。PyPI 侧 trusted publisher（Owner=siwpan95 / Repository=allin-governance /
Workflow=publish.yml / Environment=pypi）注册完成后，以新版本 tag 触发 publish.yml，
验证 OIDC 零令牌上传与 PEP 740 attestation 链路端到端可用——此前 2.5.28 及以前
均为本地令牌上传，Actions 发布从未实跑。

## 2.5.28 — 2026-12-01

### 判据的「位置、副作用、能力」三样都从猜测改成声明

这一版没有新功能，全在修**同一种病**：判据依赖的东西「靠约定猜」，一搬家就静默退化——
而 skip 不算 pass，报表上却看不出它为什么不判。

**位置（载体声明）**。`g14` 用 `root.parent/"agent"` 猜 preset 位置，大脑迁移后猜不中，
该判据从此全 skip。改为读 `allin:tools/gate/carriers.yml`（`id/owner/path/scope/role`）：
不猜、不静默（找不到时报**声明的位置**）、同 id 两条显式拒。`scope: publish|repo` 显式声明
路径相对谁——不「两个都试」，两处都在时会静默选错。

**副作用（effect 标签）**。新增 `_gatesuite/effects.py`：AST 扫每条判据的 `net` / `write`，
并把「自检/临时目录里的写」单列为 `write_in_selfcheck`——否则「判据有没有改工作树」永远答不了。
实测 20 条判据读路径只读 19 条，9 条写盘全在自检里。配套 `check_gate_effects.py`：
**C5 扫描 ⊆ 声明**（漏登记即红）、**C6 net 判据不得进 pre-commit**（该层必须离线）。
两个坑写成了测试：按模块根名判 `urllib` 会误伤凭据门禁（`urllib.parse` 是纯字符串解析）；
按方法名认 `replace` 会 16/20 误报（`str.replace` 是纯函数）。

**能力（scan 声明）**。`registry.json` 每条判据显式声明 `scan: true/false`（13/7），
口径沿用本文件自己的 `scope_comment`——**缺省 = 未声明 = 不可判定**。
配套 `check_gate_contract.py`（C7 漏声明 / C8 声明↔源码，后者用 AST 判模块级 `def scan(`，
因为套件里有类的同名方法）。

**顺带修的真 bug**：`g14` 的自检被 `from ..carriers import` 打断（门禁都被 `python gates/x.py`
以脚本模式跑，没有包上下文，相对导入必炸）→ 改回 sys.path + 平铺导入；
`g16` 早前被改成「载体缺失即 skip」，迁移后**再也不判**、两个 `*-missing` 夹具永远抓不到
→ 三分取代二分（有文件→用它 / 仓在载体不在→判红 / 仓也不在→skip）；
`g16` 的注册表定位改为「被判仓优先 + 套件兜底」（被判仓优先是为了让自检夹具仍能注入缺陷）。
结果：`g00` 元判据 `blocking 2 → 0`；`g16` 从全 skip 变为 `scanned 3 / blocking 0 / skipped 0`。

**ML**：权重位置与重训指纹各收口一处（`resolve_ml_dir()` 单点解析；`_ml/stamps.py`
用 pathspec 限定的 last-commit 当指纹，不再拿整仓 HEAD——删个空文件也会被判「需重训」）；
`ml check --json` 出规范值，发布预检改吃 JSON 而不是 parse 散文。

**测试**：`_repocheck` 的两条既有红转绿（真因是 pytest 的 rootpath 把上一级插到
`sys.path[0]`，`import cli` 抓到包内同名模块）——147 → **158 passed**。

## 2.5.24 — 2026-11-29

### R11 兄弟仓登记可见 + R12 remediation 去内部化

**R11：并排布局的相邻仓被静默跳过。**
`projects check` 只看 `repos/` 等候选根，而「repo-a / repo-b 并排」是最常见的多仓形态，
单仓模式对它一言不发。现在发现相邻的 `.git` 仓并提示「相邻仓未登记：../x（登记：
projects.py add ../x）」，登记后归零。

两道闸防止帮倒忙（都是实测踩到）：父目录条目 > 64（发布区/临时目录/Temp）
或发现的仓 > 8 → 完全静默。实测在 Temp 下曾扫出 **32508 个「相邻仓」**，
逐条报一次 check 就是 3 万条红——沉默比轰炸更诚实。

**R12：g05 的 boundary 命中写「C 层运行产物被索引」，新人读不懂。**
改为「运行产物被当作源码提交了（platform/data/）：它删掉后系统会自动重建」，
并给**下一步命令**：`git rm --cached "<path>"` + 加进 `.gitignore`。
g03 模块说明里的 `~/.dsvault` 补一句「目录名随部署而定，门禁只保证明文不在工作区」。
内部术语仍留在**维护者视角的注释与常量**里（`MACHINE_SKIP_DIRS` 要用真实目录名），
但**使用者可见的 remediation 文案**已全部可读、可执行。

137 测试通过（+2）；另 2 条 `test_scanner` 失败是既有基线（裸 `import cli` 依赖从 `src/` 运行）。

## 2.5.23 — 2026-11-29

### `--reset-exemptions`：重置豁免表必须是显式动作

2.5.22 让 `--force` 不再覆盖 `credential-exemptions.tsv`，但没说「想重来怎么办」。
删文件也能达到目的，可那是个**隐式**动作：没有任何输出告诉使用者「这一下把账清了」。

新增 `--reset-exemptions`（唯一的例外开关）：

```text
$ allin-governance init . --force --reset-exemptions
  · 已重置凭据豁免表（--reset-exemptions）：tools/gate/governance/credential-exemptions.tsv
    换回空模板，旧条目不再生效
```

135 测试通过（+1）。

## 2.5.22 — 2026-11-29

### R21 升级不再丢豁免账；R22 升级前能看清差异

两条都是「外来源码长期维护」才会暴露的缺口（上一轮实战场记下的）。

**R21：`init --force` 把 `credential-exemptions.tsv` 换回空模板。**
那是使用者逐条查过上游、写了理由与到期日的账；一次「升级套装」就没了，再跑门禁又红回来。
它位置在套装目录里，但内容是**仓的政策**，不是套装快照 —— 改成 `force=False`：
首次生成、之后不覆盖，与 `baseline/*.txt`、`annotation-allowlist.txt` 同等待遇。

**R22：`--dry-run` 只给文件名，升级前看不到内容。**
升级骨架是常态动作，签名前看不到 diff 等于盲签。新增 `--diff`：

```text
$ allin-governance init . --force --dry-run --diff
  新建 0；保留 48；覆盖 1
    覆盖  src/allin_governance/_gatesuite/gates/g00_meta.py  (+0/-2)
  差异（--diff）：
    · src/allin_governance/_gatesuite/gates/g00_meta.py
      --- a/src/allin_governance/_gatesuite/gates/g00_meta.py
      +++ b/src/allin_governance/_gatesuite/gates/g00_meta.py
      @@ -802,4 +802,2 @@
      -
      -# local edit, will be overwritten by upgrade
```

覆盖项的 `(+n/-m)` 摘要来自同一份 diff，不是另算一遍 —— 两处各算一次，迟早对不上。
非文本文件退化为 `errors="replace"` 的行级 diff（本套件只发文本，够用）。

新增 3 条测试；其中「豁免表存活」带对照组（同一次 `--force` 里套装本体**确实**被覆盖），
否则这条测试会因为「什么都没做」而通过。

134 测试通过（+3；另 2 条 `test_scanner` 失败是既有基线：裸 `import cli` 依赖从 `src/` 运行）。

## 2.5.21 — 2026-11-29

### g03 三条降噪 + 凭据路径豁免（三个 Gitee 公开仓实战场逼出来的）

拿 Flask / requests / aliyun-oss-python-sdk 三个外部仓跑 `init --brownfield` + 门禁，
两个仓被判红，命中分三类：**机器卫生**、**测试/文档样例的误报**、**上游真的提交了测试私钥**。
下面按类收口。

- **机器本地明文只告警**：第三面判的是「这台机器上有没有裸露的密钥」，不是「这个仓守不守纪律」。
  实测把仓放在临时目录里，首跑吃到 **213 条**与仓无关的命中（`%TEMP%` 下的工具语料）。
  现在只出 `warn`，退出码不受影响；整机卫生用 `allin-governance secrets-scan <目录>` 显式跑。
- **裸 hex 只在「裸」或「凭据语境」时阻断**：`'etag': "e1ca…693f"`（requests 文档）、
  `PartInfo(2, 'AF94…063B')`（aliyun 分片 ETag）都被判成密钥。40/64 位早已按上下文判，
  30–39 位（含 Gitee PAT 的 32 位）现在对齐：整行只剩这个 hex，或行内有 token/password/密钥
  才阻断；键值对/函数调用里的 hex 降为 `warn`（`hex-secret-no-context`）。
- **URL userinfo 认字典词与占位符**：`user:pass%20pass@complex.url.com`、
  `{ENCODED_USER}:{ENCODED_PASSWORD}@...` 是 requests 的 URL 解析测试样例，不是凭据。
- **新增凭据路径豁免表** `tools/gate/governance/credential-exemptions.tsv`
  （`path<TAB>reason<TAB>expires`）：上游的测试自签证书/示例私钥不必逐行改动上游代码，
  一条 glob 收敛。缺列、日期写错、已过期一律判红——空豁免等于沉默豁免。
  BOM 也被容忍（记事本编辑后首行不会变成「坏数据」）。
- **自检设施新增告警通道断言**（`expect="warned"`）：2.5.19 加 `warn` 通道时自检没跟上，
  所有「只告警」的判据在自检里都等于「没抓到」。warn 与 finding 分列，不互相污染。

实测结果：Flask **14/14**（零豁免）；aliyun **14/14**（`tests/**` `examples/**` `unittests/**` 三条）；
requests **14/14**（`tests/certs/**` 一条）。改动前分别是 13/14、13/14、13/14。

131 测试 + 20 道门禁自检全绿（g03 自检 19 抓 / 11 静）。

## 2.5.20 — 2026-11-29

### `projects add` 支持兄弟目录（写新人指南时实测撞到的第一个崩溃）

按读者视角实测：`projects add ../another-repo`——也就是「把隔壁那个仓也纳进来」，**整条命令 traceback**：

```text
ValueError: 'C:\...\use-demo-2' is not in the subpath of 'C:\...\use-demo'
```

根因：`add()` 用 `target.resolve().relative_to(root.resolve())` 求相对路径，成员在工作区根之外时抛 `ValueError`，且没有捕获。而并排布局恰恰是最常见的形态。

- 改用 `os.path.relpath`：越界就如实写成 `../x`；
- `check()` 本来就用 `root / rel` 拼路径，带 `..` 照常解析，无需改；
- 新增 4 条测试（兄弟目录登记 / check 干净 / 未登记必报 / 幂等）。

顺带把「没有 workspace.json 时只报缺清单」这条口径写进测试注释：那是「还没接入」，与「有清单但漏登记」是两种状态，不该混判。

131 测试通过（+4；另 2 条既有失败与本改动无关——`test_scanner` 用裸 `import cli`，依赖从 `src/` 目录运行，属于测试布局旧账）。

## 2.5.19 — 2026-11-29

### g03 补 base64 面：能看见，但不拦（与 govrule `g03b` 对等）

`govrule probe` 把 g03b 标成「govrule 独有」——那就是**参照实现缺了一条判据**，
不是「口径不同」。能力补上，严重度按上游的 `severity warn` 对齐。

- `Report` 新增 `warn()` 通道（`warnings` 与 `findings` 分列，退出码不变）；
  汇总行在**有**告警时才多打 `; warned N`，既有输出逐字不变；
- g03 第四面：按行取 base64 片段（≥20 字符）→ 解码 → 只认提供商前缀
  （`ghp_ / github_pat_ / glpat- / AKIA / sk-`，与 g03b 的 where 子句逐字同集）；
  **不对解码结果做通用熵判定**：解码会把随机噪声的熵抬起来，那一层没有选择性；
- 与上游一致保持 **warn / 非阻断**：升 blocking 只由真实命中触发；
- 空语料保护：补充面遇到「索引为空」的夹具回 0，不让主判据的「拒判空语料」被它带崩。

实测：allin 313 文件，blocking 0 / warned 0；夹具（base64 包 `ghp_…`）warn 1、
exit 0；base64 包普通文本 0 告警。g03 自检 16/10 不变；129 测试通过（新增 2 条）。

## 2.5.18 — 2026-11-29

### g03 加 `--no-machine-plaintext`：让凭据门禁可被差分测试

govrule 新增 `probe`（差分探针）：把同一份夹具喂给 Python 门禁当第二实现，比红绿。
g03 此前除了 `--root` 还会扫「机器本地明文源」——`machine_scan_roots()` 把夹具的
**父目录**（`%TEMP%`）当工作区浅扫，结果扫到别人的仓库、报出 213 条与夹具无关的命中。

- 新增 `--no-machine-plaintext`：只判 `--root`，跳过父目录/家目录那两处机器源；
- **不放宽 tracked 面**：`git ls-files` 与 `.git/config` 照判；
- 默认行为不变（CI 仍扫机器源）；仅供夹具/差分测试显式使用。

实测：govrule `probe` 17 例可比全部一致（g03 11 例 / g01 / g05 / g19.command-targets）。

## 2.5.17 — 2026-11-29

### `ledger draft --with-days`：逐日明细的机读出口

月账落账要有「按日追加」的能力，而 `--json` 之前刻意剔掉 `days`（人读时太长）。
agent 的 `ledger tick` 需要逐日小节，只能解析渲染后的 Markdown —— 那是展示层，不该当接口。

- 新增 `--with-days`：JSON 带 `days[]`（日期/小节/证据文件/提交/标记），默认行为不变；
- 用途：`agent ledger tick` 按日生成条目并追加进本机月账（幂等、只增不改）；
- 不加开关时输出与 2.5.16 逐字节一致，既有调用方无感。

## 2.5.16 — 2026-11-29

### 工作区成员登记：让并排的仓被看见（R11）

`init` 能管一个仓，但工作区里并排放着多个仓时，**没有任何地方声明「谁归它管」**——
门禁扫不到它们，等于没管。

- 新增 `workspace.json`（`{"schema":"governance-workspace/v1","projects":[...]}`）：
  与 pnpm `pnpm-workspace.yaml`、Cargo `[workspace] members`、Nx `workspace.json` 同法，
  一份清单 + 成员路径；用 JSON 是为了零第三方解析依赖；
- 新增 `projects.py`（随骨架分发，stdlib-only）：`add` / `list` / `check`；
- `check` 把「目录里有仓但没登记」判成**错误**而不是提示——未声明的成员不会被任何判据看见，
  静默跳过比如实报错更危险；
- `npm run check` 现在是 `check:governance && check:projects`。

实测（清洁室工作区）：未登记时 exit 1 并逐条列出 `repos/pygeo2`、`repos/pygeo-tutorial`；
登记后 `projects: clean（2 个成员）`，`npm run check` 全绿。空仓 init 走「单仓模式」提示。

### remediation 说人话（R12）
g03 / g05 的提示里去掉了 `~/.dsvault`、`facts/machine/<id>`、`boundary`、`B/B'` 这类内部术语，
改成「删掉旧值 / `git rm --cached` / 移到专门的 facts 目录」这种可直接执行的说法。

### 又一次「门禁判自己」
`_HEX_RUN` 的字符类里含 `<F_DRIVE>/`，被 g01 当成盘符；带进目标仓后立刻红。已加行内标记。
同类问题这是第二次——**门禁源码本身也在被扫范围内**。

## 2.5.15 — 2026-11-29

### `init --brownfield`：接入已有仓时冻结存量（R10）

`init` 此前只适用于空仓：把陌生仓接进来，第一天就 4/14 道红、17 条阻断，
其中 16 条是对方仓的存量。一次性要求全绿，只会训练人「忽略红」。

- 新增 `--brownfield`：生成骨架后，把每道门禁**当前命中**写进 `baseline/<gate>.txt`；
- **凭据门禁例外**：密钥只有「轮换 / 移除」，没有「记进基线」这种处置，故不冻结；
- 与 golangci-lint `--new-from-rev`、rubocop_todo 同法：老债冻结、新债阻断。

实测（Gitee 第三方仓 `ni1o1/pygeo-tutorial`，MIT）：接入后 14/14 clean；
新增一处盘符 → g01 立刻 blocking 1。两个方向都验过。

### 门禁拷进目标仓后会判自己
g03 的注释里写着完整的 32 位 hex 示例，`init` 把门禁拷进目标仓后，g03 扫到自己的注释
就判红（`src/allin_governance/_gatesuite/gates/g03_credentials.py:83`）。注释已截断为
`1801377264ed4b38…`，并注明「整串写进注释会判它自己」。

## 2.5.14 — 2026-11-29

### 规则 23 认「同文件重复的裸 hex」为标识符

第三方仓接入实测（`ni1o1/pygeo-tutorial`，Gitee MIT）：`广东疫情地图.html` 的 echarts
容器 id `1801377264ed…（已截断，原文为 32 位容器 id）` 出现 10 次，被 hex-secret 整片判红。

- 同一文件内同一 30+ hex 出现 ≥3 次 ⇒ 标识符（凭据只出现一次，重复引用是 DOM id / 变量名）；
- 唯一出现仍按原判据（熵 + 长度带 + 凭据语境）判定；
- 实测：该仓 blocking 10 → 0；g03 自检 16/10/0 不变。

### 自身两处写死盘符（被 govrule 的 g01 照出来的自伤）
`g09` 自检夹具与 `_publish/pypi.py` 的历史发布机候选，均按该文件既有做法加行内标记；
docstring 里的路径改写。复判 blocking 0。

## 2.5.13 — 2026-11-29

### 规则 23 认行内豁免标记，并去掉两类结构性误报（R9）

`publish_area_gate` 曾出现「一次红、五次绿」的不可复现阻断：同一行在
`allin/scripts/scan-secrets.sh`（认 `gov-credentials: allow`）与 repocheck
（不认）里结论相反。判据不认标记，等于把「证据齐全的豁免」当成「没写过的豁免」。

- **行内标记**：同行出现 `gov-credentials: allow` / `repo-hygiene: allow` /
  `gitleaks:allow` / `pragma: allowlist secret` 即放行，跨行不算——
  与 gitleaks、detect-secrets 同法（业界只有行内豁免，没有块级豁免）；
- **报告仍留痕**：detail 写「N 行按行内标记放行」。静默豁免与静默漏报在日志上无法区分；
- **两类结构性误报**（2026-11-29 实测于 allin）：
  1. 含中日韩文字的值 ⇒ 人读文案，不是凭据
     （`KEY_UNAVAILABLE: '密钥不可用（未配置或已被轮换移除）'`）；
  2. 小写单词 + 分隔符的可读 slug ⇒ 标识符
     （`pageKey: 'governance-dashboard'`、`assetKey: 'orphan-probe.txt'`）。
     **键名含 pass/pwd/secret 时不适用** ——「word-word-word」也可能是一句口令。
- 占位词表补 `FIXTURE`（与 gitleaks stopwords 同法）。

实测：allin 由 3 处命中降为 **0**；停放区 73 仓全扫 **4 处 / 2 仓**
（压缩 JS 与遗留脚本），说明移回批次不会引发连锁红。

测试 122 通过（新增 3 条标记锁测）。

## 2.5.12 — 2026-11-29

### `repocheck`：单仓形态优先 + `.pem` 按内容判私钥

三条「已有能力不够用」的实测缺口（登记在 `agent/REQUIREMENTS.md` 的 R1/R2/R4）：

1. **单仓形态**（R2）：旧实现见子目录就发现「项目」，`repocheck agent --self` 把
   `agent/agent`、`agent/tests` 当独立项目，报「无 .git / 无 README」——健康分 7.2。
   现在：根有 `.git` 且**未声明 workspace** ⇒ 根就是一个项目，子目录不再当项目。
   声明判定按主流口径（`pnpm-workspace.yaml` / `lerna.json` / `nx.json` / `rush.json` /
   `go.work` / `package.json#workspaces` / `Cargo.toml [workspace]`），
   `--profile monorepo` 仍走发现。实测 agent：项目数 3 → **1**，健康分 7.2 → **9.6**；
   allin（monorepo profile）仍 3 个、发布区仍 78 个，均未回归。
2. **`.pem` 内容门**（R1）：`.pem` 既装私钥也装公开证书。旧实现按后缀一刀切，
   把 `digicert-root-g4.pem`（公共 CA 根证书）判 error。现按内容头判
   `BEGIN … PRIVATE KEY`（RSA/EC/ENCRYPTED/OPENSSH 全覆盖），与主流密钥扫描器同口径；
   `.key/.p12/.pfx/.jks/.keystore` 仍按后缀。
3. **`materials build --check`**（R4）：重算一遍与盘上产物比内容（剔除 `generated_at`），
   过期即 exit 1 并指名差异（`变更 1：docs/INDEX`）。判据是「重新生成 + diff」：
   陈旧的生成物比没有生成物更危险，因为它看起来是最新的。

测试：119 通过（新增 6 条锁测），2 条既有 `_repocheck/test_scanner.py` 失败与本轮无关。

## 2.5.11 — 2026-11-29

### `materials` 不再把符号链接别名算成第二份文档（728 → 367）

`allin` 用 `docs/facts -> docs/事实源` 这类符号链接做 ASCII 入口。`docs.rglob("*.md")`
会跟着链接进去，同一篇文档被记两行：**728 行里 365 行是别名副本**，且别名行的
`effective_from` 全空（git 不跟踪链接路径）——`728 篇 / 已登记 134` 这个被写进
两份 CHANGELOG 与「三仓对齐」的数字因此翻倍失真。

- 判据：`p.resolve() != p` ⇒ 该行走过符号链接，跳过；
- 实测 allin：**367 条（已登记 135），空 `effective_from` 0 行**（此前 362/728）；
- 连带修正：`govrule g01.dead-root` 对同一篇文档只报 1 条（此前 2 条，路径 `docs/md/`
  与 `docs/历史/` 各一次）。

### 订正 2.5.7 的实测数字
2.5.7 写的「728 篇文档、已登记 134」应读作 **367 / 135**；偏差全部来自上述别名重复。
保留原文不改（记录只增不改），在此订正。

## 2.5.10 — 2026-11-29（**未发布**）

### 单消费者边界：装错地方从「静默判错树」变为 exit 2

`allin-governance` 只服务 `allin` 一个仓（2026-11-29 用户定调）。此前包被装到别处时，
`repo_root()` 从包位置向上找 `.git`，会命中隔壁仓并**正常地给出错误结论**——门禁不报错，
只是判错了树。

- 新增 `allin_governance/consumer.py`：`resolve_root()` 顺序为
  `--root` → `ALLIN_ROOT` → cwd 上溯 → 所在 venv 上溯；一个都没有就抛 `ConsumerRootError`，
  消息里写明「本包只服务 allin」与三种合法用法；
- `_facts/cli.py` 的 `_repo_root()` 改用 `resolve_root()`，不再回落 `parents[2]`；
- `govlib.repo_root()` 缺省起点从 `GOVERNANCE_DIR` 改为 `Path.cwd()`，找不到 `.git` 时
  以 **exit 2**（用法错）而非 exit 3（环境坏）退出，消息点明单消费者边界；
- 8 条锁测（`_toolkit/test_consumer.py`）：显式/环境变量/cwd/venv 四种解析、非仓根拒绝、
  找不到不许猜、门禁缺省走 cwd。

> 为什么不做「可移植」适配：单消费者的正确姿态是**拒绝错误环境**，不是让判据在任何环境都
> 看起来能跑。可移植等于把错误用法合法化。

### 修 `_facts` 打包缺件：`build_licenses` 在消费仓直接崩
`_facts` 是 allin `tools/facts` 的快照，但打包后丢了同目录的 `sha256util`，
且 `_repo_root()` 在包内形态下推不出消费仓 `tools/`，`runtime_defaults` 也导入失败：

- `_facts/sha256util.py` 随包分发，`cli.py` 优先相对导入；
- `_facts/cli.py` 的 `sys.path` 注入补上 `cwd/tools`（消费仓形态）；
- 实测：`python -m allin_governance._facts.build_licenses --check` 从
  `ModuleNotFoundError` 变为 `licenses-sync: clean`。

另：这篇修的是**包形态**才暴露的问题；仓内直跑一直正常，所以此前没被发现。

## 2.5.9 —— 2026-11-28

### 修订 = 生效区间（Effectivity），不是批次
用户更正：`revision` 是**版本生效区间**的标识，不是一个「批次」对象；
仓储的 lot 概念不适用于知识库——文档被引用不会减损，复制不消耗。

物料记录新增：`revision`（= 内容摘要，标识一次生效区间）、`effective_from`（git 最后提交日）、
`effective_to`（未撤回为 null）。`digest` 保留为兼容字段。

同时明确：**仓储隐喻只在「工作流/状态机/检验门」这一段成立**，
库存/BOM/成本没有对应物（它们的前提是「东西会被用掉」）。这一点写进了记录，不再重犯。

## 2.5.7 —— 2026-11-28

### 知识库物料主数据：文档即物料（用户纠正）
上一轮把「物料」理解成源码与依赖，得出「BOM/库存没有对应物」的结论。用户纠正：
**知识库对应的就是工单/生产订单/物料**。这个纠正成立——文档有 id、有修订、有负责人、
有状态，正是 material master 回答的四问。

新增 `materials build|list`：

```
allin-governance materials build --root <allin>   # → facts/materials.json
```

每条：`id`（去 .md 的稳定物料号）、`path`、`title`（首个一级标题，没有就空着不猜）、
`digest`（内容 sha256 前 12 位——**修订判据，不是时间戳**）、`lines`、
`updated_at`（git 最后提交日）、`status`（在 docs/INDEX.md 里即 registered）、`links_out`。

**不建数量/批次/库位**：文档没有这些语义，造了就是空对象（测试里有一条守着）。

实测 allin：728 篇文档、已登记 134——**这个比例本身就是「知识库有多少没进索引」的答案**。

3 条测试。

## 2.5.6 —— 2026-11-28

### `upgrade-in-place` + `--base`：把「修」和「重建」之间的那条路补上
调研指出 `repair` 的合法领地只有 pip 层，碰解释器基准只有两条路：
`python -m venv --upgrade`（基准被**就地升级**）或 rebuild（基准搬家/没了）。
上一版只有 repair/rebuild，中间那段只能靠手敲。新增：

```
allin-governance venv upgrade-in-place --root <仓根> [--base <解释器>]
```

`rebuild` 同时新增 `--base`：跨仓重建时**必须显式给基准**，否则会把 A 仓的解释器
装进 B 仓（调研点名的错误用法）。

### 实测：三仓的 venv 历史
- `allin`：已有 .venv（3.13.14，home 指 3.13.12 → drift-name-only，不阻断）；
- `govrule`：**没有 .venv** → 用 rebuild 建出（3.13.14，home=vendor/python，0 问题），
  250 测试在 venv 里通过；
- `allin-governance`: 同样建出 .venv 并 `pip install -e ".[full]"`。

### 一个如实记录的既有缺陷
`_repocheck/test_scanner.py` 两个用例在**任何解释器**上都失败
（`attempted relative import with no known parent package`），与本次改动无关；
不修、不掩盖，留给该模块的负责人。

## 2.5.5 —— 2026-11-28

### 判据分级：drift-name-only 不该阻断
2.5.4 把 home 漂移一律记 issue，导致「3.13.12 指向 vs 3.13.14 解释器」这类**同名小版本差**
被判红。调研口径：路径存在 ≠ 健康，但一致性要分两档——跨 minor 是 ABI 风险（阻断），
同名小版本差只是命名漂移（提示）。

`check()` 现在返回 `issues`（阻断）+ `notes`（提示）；`venv check` 退出码只看 issues。
实测 allin：exit 0，NOTE drift-name-only。6 测试不变。

## 2.5.4 —— 2026-11-28

### 调研指出的三处缺陷，修在 venv 能力里
1. **rebuild 安装失败仍报成功**（最严重）：`pip install` 失败只 break，旧环境已被改名、
   目标是半成品，却返回 `rebuilt: True`。现在失败即删新环境、把旧环境改名还原，返回
   `rebuilt: False, rolled_back: True`；
2. **home 判据只看 `Path.exists()`**：路径存在不等于健康。新增四元组：路径存在、
   major.minor 与解释器一致（`drift-abi` / `drift-name-only`）、`home == base_prefix`、
   `import ssl, sqlite3, ctypes` 冒烟；
3. **基准解释器跨 minor 默认重建**：会换 ABI。现在拒绝并提示显式指定基准。

配套：allin 的深度巡检 `repair_home()` 对跨 minor **拒绝改写 pyvenv.cfg**
（把 ABI 问题伪装成修好比不修更危险），并在注释里指向 `venv rebuild` 的正解。

6 条测试（新增 ABI 漂移分类、cross-minor 拒绝重建）。

### PKM 与 TextCNN（调研结论，未动工）
- 文档体系暂不拆仓：现有门禁（索引双射/链接/机器事实）绑在仓内路径上，拆出去等于
  让判据跨仓失效；建议先在 `docs/pkm/` 做索引分段与派生视图（调研 §5）；
- TextCNN（Kim 2014）已在 `_ml/` 作为骨架，接 PKM 之前先攒标注集；
  接法应是「软判断只用于排序，硬结论仍由判据给」，与现有 router 的分工一致。

## 2.5.3 —— 2026-11-28

### venv check / repair / rebuild：虚拟环境的体检与自愈
每个仓都有 `.venv`，每个仓都会坏。修法不依赖业务语义——典型该下沉的能力。

```
allin-governance venv check   --root <仓根> [--json]
allin-governance venv repair  --root <仓根>     # 只修 pip（ensurepip），不猜解释器
allin-governance venv rebuild --root <仓根> [--dry-run]   # 旧环境改名保留，再重建
```

判据（check）：解释器可执行 / `pyvenv.cfg` 的 home 指向仍存在 / pip 可用。
- `home-missing`（换机/卸载 Python 的典型症状）**原地修不了**，repair 明确拒绝并建议 rebuild；
- rebuild 先把旧 venv 改名为 `.bak-<时间戳>`，失败则回滚，不静默删除；
- 有 `requirements-dev.txt` / `requirements.txt` 时按序安装。

消费仓里那套 964 行深度巡检（7 项）保持原样，作为超集委派源；本命令是不依赖消费仓的最小闭环。

4 条测试（临时目录，假 venv：无环境 / 坏 home / dry-run 不改动）。

## 2.5.2 —— 2026-11-28

### 从「只报告」到「解决需求」：`scan --catalog`
三仓分工定案：allin 是消费方（需求：发布区有哪些仓、怎么启动、远端是谁），
本仓解决需求，govrule 负责审批与交付。

`scan` 此前只报项目数与重复检出，消费方无法据此登记。新增：

```
allin-governance scan --catalog --root <REPOS_ROOT> [--out catalog.json]
```

产出 `allin-governance/discovery-catalog/v1`：每仓的 id/path/checkout/launch（探针）
/publish.repo+branch，以及 schema/generated_at/hostname/discovered/probe_unavailable。
**只含机器可判字段**，人工语义（name/category/note/verify…）绝不出现——
那是消费仓 `registry/projects/` 的职责。

实测：78 仓，探针可用 26、不可用 52（不伪造，交人工）。

契约测试 `test_catalog_contract` 守两条：机器字段齐全、人属字段零混入。
消费方（allin）侧另做 schema/discovered 一致性校验，provider 升级不能静默降级。

## 2.5.1 —— 2026-11-28

### `facts verify` 崩了：`current_machine` 搬家后调用点没跟上
`current_machine()` 已提到 `_gatesuite/runtime/govlib.py`（g19 也要用，一份实现一处维护），
但 `_facts/verify_facts.py` 三处仍调用 `gate.current_machine()` ——
`g20_facts` 模块里已经没有这个名字，于是 `AttributeError` 直接崩。

实测：`allin-governance facts verify --root .` → `AttributeError: module ... has no attribute 'current_machine'`
修复：三处改 `gate.govlib.current_machine()`；修后 `scanned 1 file(s); findings 0`。

### 为什么现在才发现
这条命令不在 20 道门禁里，也不在 pre-commit 里——**只有完整跑一遍全流程才会碰到**。
同类的还有：`scan`、`verify`、`pack`。判据覆盖不到的地方，只能靠「按新人的路线走一遍」。

## 2.5.0 —— 2026-11-26

**两件事：扫盘补「区语义 + 未纳入清单 + 口径指纹」；`pyinstaller-tool` 仓并入为 `pack` 子命令。**

### `scan`：三处不足按业界口径补齐

2026-11-26 整盘实战（`scan --root <G_DRIVE>/`）暴露的问题，逐条对照业界做法修：

| 不足 | 修法 | 依据 |
| --- | --- | --- |
| 默认单层报「47 项 / 含 git 0」，而整盘实有 87 个 git 仓 —— 读数缺分母语义 | 读数行显式声明 `扫描范围：仅一级目录，未递归 —— 递归请加 --deep`；JSON 加 `scope.depth/note` | ADR-0011「没有分母的 scanned 不算量过」；业界「Record exclusions and revision IDs when saving metrics」 |
| `archive/` 的有意归档备份被判「同远端仓多份检出」/「内容高度相似」，产生永久假告警 | 新增有序 `ZONE_RULES`（`release` / `archive` / `runtime` / `temp` / `system` / `other`，按路径组件、first-match-wins）；只有 `release`+`other` 参与重复判定 | kylin-x-kernel `code_stats.py` 的 ordered `path_rules`（规则对象参与回归测试） |
| `c` vs `tmp` 79%、`nodejs` vs `nodejs_v22_backup` 50% 等非项目目录入相似度 | 同上：runtime/temp/system 区不参与判定；归档区「只报不警」并单独提示计数 | scc `--no-gen` 跳过非源文件；cloc `--exclude-dir` |
| `found.000`~`found.014` 既不在项目数也不在任何一节，无法判断跳过还是漏掉 | 新增 `skipped` 清单**逐条带 reason**（`not-a-directory` / `hidden-directory` / `skip-dir` / `zone=...` / `shallow` / `no-project-signal`）；文本报告按 reason 汇总 | tokei / kylin `code_stats.py` 的 uncounted + reason 形态 |

实测效果（同机同时段）：整盘深扫的可疑重复 **13 组 → 5 组**，且余下 5 组均为真重复
（`dse-core` 同发布名、`art_video_gen` / `video-generator` / `an-engine` 内容相似、3 处 `MIGRATED.txt` 残留）。

另加 `rules_digest`（规则表前 12 位摘要）：规则一改指纹就变，两次读数是否同口径可机读判断。
回归用例 9 条见 `src/allin_governance/_toolkit/test_scan_repos.py`（含「归档区不报警」与「release 区真重复照报」双向断言）。

### 新增 `pack` 子命令（`pyinstaller-tool` 仓并入）

来源：`siwpan/pyinstaller`（PyPI `pyinstaller-tool` 1.0.0，MIT，2026-10-22）。用户定调
「并入 allin-governance，删除其远端和本地仓，仅保留 PyPI」⇒ 能力重构为 CLI，原仓下线。

- 子命令：`info`（环境探测）/ `build`（单脚本）/ `build-all`（批量）/ `selfcheck`（无依赖自检）。
- GUI 自动检测**只看 import 行**：原 `全能宝.bat` 用 `findstr` 全文匹配，注释里提到 `tkinter` 会误判成 GUI（打出来没控制台、报错看不见）。回归用例正反例各二。
- `pyinstaller` 是**可选依赖**（`pip install 'allin-governance[pack]'`）：不装也能 `info`/`selfcheck`，`build` 时返回退出码 3。
- 不搬 Tkinter GUI（公共核是零三方依赖 CLI）。

---
## 2.4.2 —— 2026-11-26

**把"扫描域"和"抑制额度"变成可判的字段，并修一条把自然写法判红的窗口口径。**

### 新增

- **`registry.json` 的 `scope` 字段**：每道门禁声明自己判哪些文件（glob 数组）。
  20 道里**确证 11 道**、其余 9 道留空 —— **缺省 = 未声明 ⇒ 不可判定**，不给 `**/*` 默认值
  （给了等于"什么都声明了"，字段立刻变噪声）。依据：ESLint flat config 的 `files`/`ignores` 形态。

### 变更：基线格式 v2（`count:<n>` 额度 + 头部元数据）

- 每行 `count:<n> <key>`：同一键最多抑制 n 条，**超量则整组全报**（ESLint bulk suppressions 口径）；
  裸键按 `count:1` 解释，旧基线不会失效。
- 头部落 `# written / # commit / # reason`；**旧基线缺头只 WARN，新写入缺头判红**。
- 14 份基线已迁移。

> **迁移踩到的坑（留档）**：首版把额度一律写成 `count:1`，而 g09 有 3 个键在真实仓里各出现 2/4/3 次
> ⇒ 额度不够 ⇒ **整组被放出来**，表现为"存量违规突然变新增"。修法不是调大全局额度，而是
> **按实际出现次数抬这 3 个键**（`1→2`、`1→4`、`1→3`），且**不吸收任何新键**。
> 教训：**"额度"和"条数"是两个量，迁移时按 1 一刀切，等于把"重复命中"判成了"超量违规"。**

### 修复：D14 的限定词窗口按**可见字符**计数

`交接卷 **2026-09** §五十九` 这种自然写法原被判"裸 §"：窗口量的是原始字符，`**` 与 `**`
把「交接卷」挤出了 12 字符外。改为**从 `§` 向前数 12 个可见字符（`*` `_` 反引号不计）**。
- 放宽的是**计量的方式**，不是判定：裸 `§五十九`（前后无限定词）仍判红；
- `g15 --selfcheck` 仍抓到 26 条注入缺陷（与改前同数），真实仓 `D14-qualified` 196 → 202。

### 说明

- 本次 `scope` 只声明**能确证**的 11 道；未确证的 9 道留空，是刻意的"不可判定"，不是遗漏。
- 基线里仍有 11 个键当前扫描已不再出现（历史冻结项）；棘轮按"只拦新增"处理，不会因此判红。


## 2.4.1 —— 2026-11-25

**自检不许再随环境变。** 修一个只在 CI 才红的缺陷。

### 缺陷

2.4.0 的棘轮自检里，有一条用例验的是「人类本地跑、`--pass-on-stale` 应被放行」，但它**继承了宿主环境变量 `CI`**。GitHub Actions 全局注入 `CI=true` ⇒ 该分支在 CI 里永远走"被拒" ⇒ 用例必红：

```
FAIL missed injected defect: ratchet/human-only-in-ci-rejected
SELFCHECK {"caught":11,"clean":4,"misreports":0}
```

本地永远绿（本地没有 `CI`），CI 100% 红（不是 flaky）。连带把 `check_blind_gates.py --two-halves` 判成 `selfcheck_exit=1`。

### 修法

- `govlib.controlled_env(**values)`：`None` 表示**该变量必须不存在**（走 `os.environ.pop`，不设空串 —— `""` 与"不存在"在 `in os.environ` 上语义不同）；`finally` 无条件还原。
- 那条用例拆成**三条各自钉死环境的断言**，无一处读宿主：`CI=None + --ci` ⇒ 拒；`CI=1 + 无 --ci` ⇒ 拒；`CI=None + 无 --ci` ⇒ 放行。
- 新增第 9 条 `ratchet/env-window-restored`：窗口跑完，`os.environ["CI"]` 必须与进场逐字相同 —— 泄漏的 `CI=1` 会让同进程后续所有用例换行为，比没有窗口更难查。
- 全局审计：只有 `g15`(`ALLIN_GATE_STRICT_SKIP`) 与 `g17`(`ALLIN_REPOS_ROOT`) 在自检里动环境，两处都是显式设值 + `finally` 还原，不继承。

### 实测

| 环境 | g19 自检 |
| --- | --- |
| 无 `CI` | `SELFCHECK {"caught":13,"clean":4,"misreports":0}` exit 0 |
| `CI=true` | 同上，exit 0 |
| `CI=0` | 同上，exit 0（"有人明确关掉"不应被读成 CI）|

`--selfcheck-all` 在 `CI=true` 与无 `CI` 两种环境均 **20/20 clean**；下游 `check_blind_gates --two-halves` 回绿（`selfcheck_exit=0`）。

### 判据未放宽

`g19` 判 `allin`：`scanned 89 / blocking 0 / exempted 350`（89 而非 88，是 `architecture/adr/ADR-0011-…md` 新增后判定面 +1，非回归）。

### 教训

**自检用例必须显式设定它要测的环境变量，不能继承。** 继承的后果是「测了 runner」—— 本地绿、CI 红，且两边都自认有理。

## 2.4.0 —— 2026-11-25

**判据开始计量自己的工作量。** 三件事：基线从"只拦新增"升级为**双侧棘轮**；`g15` 补上 `scanned`；`g15` 自检的负对照从"能打印"变成"能判"。

### 新增

| 机制 | 语义 | 借鉴 |
| --- | --- | --- |
| 基线双侧棘轮（`g19` 试点） | **纯增长**（一条没修好、只是长胖）拒绝写入并退 1；**混账**（既修又新）允许写，但强制打印 `-fixed <n> +new <n>` 两列；基线里存在**当下已不命中**的键（stale）⇒ 退 1 并逐条指名，提示 prune | ESLint bulk suppressions（MIT）：抑制记数量、超量全报、残留逼 prune |
| CI 硬拦 | `CI=1` 或 `--ci` 下出现 `--pass-on-stale` / `--allow-baseline-growth` ⇒ **exit 2**（判在参数解析，不是文档约束） | 同上 |
| 机读计数行 | 每次查账打印 `counts: scanned=<n> baseline=<n> stale=<n> new=<n>` | 同上；"只有退出码的日志里，挂 12 条和一条都没有长得一样" |
| `g15-docs-contract` 补 `scanned` | 判定面 = `docs/` 去历史树与 ASCII 别名目录，实测 **141**；输出加 `scanned N file(s)`，保留旧 `blocking=… new=…` 形态（历史执行记录引用它） | ADR-0011 D3 |

### 修正

- **`g15` 自检的 `MISSED case not caught` 原来只 `print`**，不计载荷、不改退出码 —— 把判红整段删掉，自检**照样 exit 0**。现计入 selfcheck 并影响退出码（`caught 24 → 26`），两条新用例各自做过变异测试：删盲门判红 → `MISSED empty-hub` + exit 1；不再记 SKIP → `MISSED no-index` + exit 1。
- `g19` 自检 `4/3 → 12/4`（新增 8 条棘轮 detects + 1 条 quiet）。

### 判据未放宽（实测）

- `g19` 判 `allin`：`scanned 88 / blocking 0 / exempted 350 / exit 0`，hostname 豁免 3+3 不变。
- `g15` 判 `allin`：`exempted` 36 项与 2.3.1 **逐字相同**，`blocking=0` 一致；唯一差别是多出 `scanned 141`（与 `D1-registered=141` 自洽）。
- `--selfcheck-all`：**20/20 clean**。

### 已知（未落，勿当作已实现）

- 基线键的 `count:<n>` 格式与 `# written: <ISO> commit:<sha> reason:<原话>` 头部元数据**未落** —— 需 17 份基线同改，单点先落会把"试点"变成"试点即破格式"，留 2.4.x 批量。
- `g06-numbering` 在本仓与消费仓均为 **0 对象**（`git ls-files` 无 `*.zh.md` / `vN.*`）。它记的是 `skipped`（理由与判定同屏、可复核），不是 `blind`、也不是 `pass`。但"永远是 SKIP"应当是被 owner 登记过的决定，不是没人注意到的默认。
- 删掉基线文件再 `--write-baseline` 仍可绕过增长拦阻（ESLint 同一缺口）。缓解：首建账输出明写"提交前看 `git diff` 是否被整体重写"，把绕过变成 diff 可见 —— 不是机制，是可见性。

## 2.3.1 —— 2026-11-25

**判据的读取路径跟上提仓**：不再假设"套件在本仓"。

### 修复

| 判据 / 组件 | 病 | 修法 |
| --- | --- | --- |
| `g00-meta` | 43 条阻断 = 20 条 `registry: script not found` + 23 条 untracked-support。它按仓内布局认 `registry.parent.parent/script`，而编排层早已会剥 `governance/` 前缀 | 新增 `resolve_gate_script()`（仓内优先、包内兜底）；`untracked_support()` 剪枝 `.venv/.tox/.nox/venv/site-packages/dist-packages/node_modules/__pycache__` 及任一祖先含 `pyvenv.cfg` 的子树，**跳过数打进 note**（排除不许静默） |
| `g18-exceptions` | 例外台账随套件进包后 `不可读`；baseline / ledger / known-gaps 同理 | `locate()` 仓内优先、包内兜底；标签写包内相对名而非绝对路径（绝对路径换机即变假漂移） |
| `g19-docs-refs` | 它逼本机 agent 去改他机分区文件，唯一绿法是违反铁律 6 | 按 `SPEC-001:135`「门禁同源」：`docs/事实源/机器/<stem>/` 且 `stem != hostname` 时 path-ref 与 command-target 一律豁免并计入 `exempted`（不静默跳过）；baseline 改以仓根为基准 |
| `g15-docs-contract` | `--root` 默认值在 argparse 构造时就上溯，传了也照旧可能 exit 3 | 改惰性解析 |
| `run.ts` / `govlib` | 无 `--root` 透传，仓根与解释器靠 `.git` 上溯与 `cwd` 猜 | 新增 `resolve_root()`（显式 root 绝不被上溯覆盖）；`--root` 逐道下发、子进程 `cwd=root`、解释器优先 `<root>/.venv`；用法错 2 / 环境错 3 分离 |
| `_repocheck/rules_gate` | `has_gate_suite` 只认 `tools/gate/governance`，在内核仓跑 `--only-gates` 时 20 条门禁规则一条都不挂 —— 命令照常返回、健康分照给，**没验还报绿** | 补包内布局识别 |

### 自证

`--selfcheck-all` 20/20；`g00` 12/4 → 13/5、`g18` 4/1 → 7/2。新增成对用例：异机事实**必须放过**、本机漂移**必须判红**（只证前者等于只证豁免存在，没证它没越界）。

### 已知

README 的"当前版本"自 2.1.0 起未更新（写 `2.0.2`），本版一并订正。`release_preflight` 的五处一致性检查一直存在，但 2.1–2.3 三次发版没有跑到它 —— 判据存在不等于判据被执行。

## 2.3.0 —— 2026-11-25

**文本分类骨架：TextCNN 打底，规则降级**（全哥定的结构）。

### 交付

| 模块 | 职责 |
| --- | --- |
| `_ml/protocol.py` | 协议层：`Prediction(label, score, source)` / `TextClassifier` —— 只依赖标准库 |
| `_ml/fallback.py` | 降级：关键词规则（永远可用），**也是标签口径的唯一准绳** |
| `_ml/textcnn.py` | 底座：TextCNN（Kim 2014 三核并行，CPU 分钟级）；torch **延迟导入** |
| `_ml/router.py` | 路由：模型 ≥ 阈值走模型，否则降级；**不一致时两边都留档** |
| `_ml/dataset.py` | 语料：记忆月账 + 各机月账条目（标签来自 `[tag]`） |
| `_ml/train.py` | 训练与评估（每次打印基线，防"准确率幻觉"） |

CLI：`allin-governance ml train|eval|route|corpus`
依赖：`pip install 'allin-governance[ml]'` —— **torch 不进 `dependencies`**，
没装时骨架照常可用（`route`/`corpus` 走规则）。

### 实测结果（诚实的负结果）

语料：`docs/记录/记忆/` 339 条 → 归一化 5 类（governance 120/agent 90/tooling 56/其他 47/fact 24）
→ 去重后 train 266 / val 63。

```
基线（多数类占比）= 0.317
epoch 1..8  val_acc = 0.317 / 0.317 / 0.302 / 0.333 / 0.317 / 0.302 / 0.365 / 0.302
最终 val_acc = 0.302  ← 低于基线
混淆：governance→agent 13 / 其他→agent 8 / agent→governance 5 / tooling→agent 5
```

**结论：pipeline 通了，模型无效。** 266 条 / 5 类训不出可用分类器（元宝那篇说"几千条"
是有道理的）。模型把 governance 大量判成 agent，说明它学到的是**类别大小**而非特征。

配套事实：模型与规则**分歧 73%（44/60）**——分岐本身是有价值的信号，
说明规则抓到的东西模型没抓到（反之亦然）。

### 骨架仍然成立的理由

1. **降级链路实测可用**：无 torch → 全程 fallback（分类正确）；有权重但置信度低 → 回落规则；
2. **底座随时可换**：`TextClassifier` 协议与实现无关，将来换 embedding/小模型不用改调用方；
3. **接口把「谁给的结论」变成一等公民**：`Prediction.source` 强制标 `textcnn`/`fallback`，
   治理系统的输出不许说不清来源。

### 硬边界（写进 `_ml/__init__.py`，防止骨架搭错层）

**硬判据不许概率化。** 路径存在性、序号连续、断链、版本集合相等是事实判定；
一旦变成"模型说 92% 概率通过"，治理就失去依据。本包只服务软判断。

## 2.2.2 —— 2026-11-25

**修 2.2.1 漏掉的第二处迁包缺陷：`gitee_release.main()` 签名不接受 argv。**

2.2.1 修了 `import runtime_defaults`，但 `main()` 仍是 `def main():`（无参、自己 parse
`sys.argv`）—— `allin-governance gitee <cmd>` 分发时传 argv 直接
`TypeError: main() takes 0 positional arguments but 1 was given`。

**两个缺陷都是「从 PyPI 装一次、真跑一遍」才暴露的**，仓内测试跑不出来（仓内 import 走的是
源码目录，不走包）。这条写进教训：**迁包后必须从安装态真跑每条子命令**。

## 2.2.1 —— 2026-11-25

**修 2.2.0 的致命缺陷：`gitee` 子命令在包内形态下直接 ImportError。**

2.2.0 把 `gitee_release.py` 迁进包时，它顶层的 `import runtime_defaults` 没跟着处理 ——
那个模块只在 allin 仓的 `tools/` 下存在。于是从 PyPI 装 2.2.0 后跑
`allin-governance gitee …` 会 `ModuleNotFoundError: No module named 'runtime_defaults'`。

**修法**：三段回退（包内 → 仓内旧布局 → 内置默认值），迁包不因一个可选依赖就把整个发布工具打死。

**这个缺陷是「发布链路收拢」自己抓出来的**：2.2.0 的第一次 `publish release` 跑完，
allin 侧一跑 `pytest tests/test_gitee_release_pure.py` 就炸了 —— 新入口第一时间暴露了迁包漏项。

## 2.2.0 —— 2026-11-25

**发布链路收拢：`gitee` / `github` / `publish` 三个子命令 + `PUBLISHING.md`。**

背景是全哥一句话：「gitee、github、pypi 这些建仓推送与发版的内容建议收拢到一起，
并补上对应 readme。不然你那句『下次发版请用 release.sh --upload』大概就是形同虚设 ——
**就好像纪律没有门禁支持，就会被当作结果而不是依据**。」

### 新增

- `gitee` 子命令：`_gitee/release.py`（从 allin 仓 `pluginplayer:tools/gitee_release.py` 迁入）。
  建仓/转公开/发发行版，与 `github` 配对成「Gitee 权威 → 本地 → GitHub 镜像」双核。
- `publish` 子命令：`_publish/pypi.py`，四道可独立执行的判据 ——
  `check`（版本三处一致）/ `build`（**双产物**）/ `verify`（**各装一次**）/ `upload`，
  外加 `release` 一条龙。
- `PUBLISHING.md`：三条链路的完整命令 + 判据表 + **6 条真踩过的坑**。

### 为什么这能防住 2.1.0 那种漏

2.1.0 漏 sdist 不是「不知道要 sdist」，而是**判据存在但被绕过**：
CI 里写着「构建 sdist + wheel」，人手打 `build --wheel` 上传。
现在 `publish build` / `publish upload` **在代码里硬要求双产物**，
且 CI 改走**同一条命令** —— 命令层与 CI 层不再存在「一条有判据、一条没有」。

## 2.1.0 —— 2026-11-25

**新增判据 D19：共有月账不按机归属。**

`记录/记忆/YYYY-MM.md` 是三台机**共有**的月账，只该记「跨机成立的结论」；
「这件事是哪台机做的」属于过程，该进各机的 `事实源/机器/<机>/月账/`。
早期用 `- **2026-11-01 23:50（@SIWPAN）**` 给条目标归属，这个格式已废弃。

### 判据

- 范围：`记录/记忆/YYYY-MM.md`（月卷）
- 只判**时间戳里**的 `（@机名）` —— 明确的条目归属；
  正文里的 `（@SIWPAN 实证）` 是**教训来源**，合法，不判；
- 与 D18 同精神：只判 `>= 2026-11-25` 的条目，存量历史不逼迫改写；
- 自检加了 `mem-owned-entry` 用例并断言「拦下它的必须是 D19 自己」
  （`caught 23 → 24`，`misreports=0`）。

### 为什么想到这个角度

起初想判「共有月账里有没有本机路径」，一测发现**72 处全是教训里的反面例证**
（"载荷写死 OS 会假绿"这类）—— 说明路径本身在教训里是必要的，那个角度站不住。
最后选的是**唯一能自动判且不误伤的窄信号**：条目时间戳里的归属标注。

## 2.0.2 —— 2026-11-25

**包内形态的门禁入口修好；消费仓的台账不再随公共核分发。**

- `_gatesuite/run.ts` 识别包内形态（目录名以 `_gatesuite` 结尾），定位 gate 脚本时剥掉
  registry 里的 `governance/` 前缀 —— 修掉「装包后跑门禁找不到脚本」；判定不依赖路径分隔符。
- `ledger/` 只保留 `*.example.csv`：豁免表与基线棘轮属于消费仓的 B 层实例数据，
  打进公共核等于「别人装包也带着 allin 的豁免表」，发布区扫描口径会互相污染。
  真实台账由消费仓经 `--exemptions` 传入，缺省从 cwd 向上找 `governance/ledger/` 或 `tools/gate/ledger/`。
- 发布序列从 `1.1.2` 直接到 `2.0.2`，**没有 2.0.1**（PyPI `releases` 实测无此键）。
  本版与 `VERSION` / `pyproject.toml` / `src/allin_governance/__init__.py` 三处同为 `2.0.2`。

升级：`pip install -U allin-governance==2.0.2`

## 2.0.0 —— 2026-11-25

**公共核提仓：从 `allin` 仓迁出，成为独立发行仓。**

破坏性变更（2.0.0）：

- 源码位置变了（`packages/allin-governance` + `tools/` 六目录 → 本仓 `src/allin_governance/`）；
- `pyproject.toml` 的跨目录 `package-dir` 映射**全部取消**——包内即真身，不存在第二份；
- 随之 `check_pkg_parity.py` 失去对账对象（已从消费仓移除）。

功能与 1.1.2 等价：8 个子命令、20 道门禁套件、`facts measure` 无仓模式均不变。

## 历史

2.0.0 之前的历史见消费仓 [`allin`](https://gitee.com/siwpan/allin) 的 `CHANGELOG.md` 与
`packages/allin-governance/`（P1 前仍然存在）。
