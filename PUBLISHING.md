# 发布流程（PUBLISHING）

> 建仓、推送、发版三件事的统一入口与本仓**自己的**发版纪律。
>
> **为什么有这份文件**：2026-11-25 之前，建仓推送与发版散在
> 「allin 的 `gitee_release.py` + 包内 `_github/` + 包仓 `release.sh`」三处，
> 而纪律只写在文档与 CI 里 —— 结果 2.1.0 发了**只有 wheel 没有 sdist** 的版本，
> `.github/workflows/release.yml` 里明明写着「构建 sdist + wheel」。
> **纪律没有统一入口，就必然被当作结果而不是依据。**
> 所以本文件配套的是 `allin-governance publish` 这个**可执行入口**，不是一段建议。

---

## 0. 三条链路一张图

```
                    ┌──────────────────────────────────────────┐
   建仓/推送         │  allin-governance gitee  <cmd>           │  ← 权威端
                    │  allin-governance github <cmd>           │  ← 镜像端
                    └──────────────────────────────────────────┘
   发版（PyPI）      │  allin-governance publish <check|build|  │
                    │                          verify|upload|release>
                    └──────────────────────────────────────────┘
```

| 链路 | 工具 | 权威性 |
| --- | --- | --- |
| **Gitee** | `allin-governance gitee`（`_gitee/release.py`） | **权威** —— 建仓、转公开、发发行版 |
| **GitHub** | `allin-governance github`（`_github/github_release.py`） | 镜像 —— 从本地推，不从 Gitee 拉 |
| **PyPI** | `allin-governance publish`（`_publish/pypi.py`） | 独立 —— 有自己的一套判据 |

> **推送方向是单向的**：Gitee（权威）→ 本地 → GitHub（镜像）。
> 不要反向拉，也不要在 GitHub 上直接改。

---

## 1. 建仓（新项目从 0 到双核）

```bash
# ① Gitee 建仓（默认私有，推送后再转公开）
allin-governance gitee --name <repo> --repo . --desc "<一句话>" create

# ② 加远端并推
git remote add origin https://gitee.com/siwpan/<repo>.git
git push -u origin master

# ③ 转公开
allin-governance gitee --name <repo> --repo . public

# ④ GitHub 建仓 + 推镜像
allin-governance github --token "$GITHUB_TOKEN" create --name <repo> --desc "<一句话>"
git remote add github git@github.com:siwpan95/<repo>.git
git push -u github master
allin-governance github --token "$GITHUB_TOKEN" public --name <repo>

# ⑤ 三方对账（必须相等）
git rev-parse HEAD
git ls-remote origin refs/heads/master
git ls-remote github refs/heads/master
```

**owner/name 与令牌纪律**（2026-12-02 补）：
- `create` 必须显式 `--owner`（组织时可换 owner）与 `--name`；仓库尚不存在，没有 remote 可推。
- `remote/public/release/attach/upload/status` 缺省从 `origin` 的
  `gitee.com/<owner>/<repo>.git` 推断；**没有 origin 或 origin 不是 Gitee** 时必须显式
  `--owner <owner> --name <repo>`，工具会 exit 2 并说明两种修法，绝不猜一个仓。
- 令牌取 `--token` / `GITEE_TOKEN` / `--token-file`；缺令牌现在会直接打印
  `[ERR] 没给令牌。用 --token / --token-file，或设环境变量 GITEE_TOKEN。`，不再静默 exit 1。
- Gitee API 的 Release 路径是 `POST /repos/{owner}/{repo}/releases`，附件是
  `POST /repos/{owner}/{repo}/releases/{id}/attach_files`；`owner/repo` 是路径的必需部分，
  所以「靠猜」从一开始就是错的。

**四条硬规矩**（都吃过大亏）：

1. **远端 URL 里不许嵌令牌**。`git remote add` 时用
   `https://gitee.com/<owner>/<repo>.git`，认证交给
   `credential.https://gitee.com.helper=store`。嵌了令牌的 URL 会明文躺在
   `.git/config` 里（2026-11-25 建 allin-governance 时踩过，已改回）。
2. **建仓先私有，推送后再转公开**。半成品公开出去再收回是二次事故。
3. **转公开后做匿名复核**：`gitee ... status` / `github ... verify`，
   要看到 `private=False` 且匿名可读。
4. **起新仓第一步就把四件事做齐**：`git init` + README + LICENSE + registry 登记。
   发布区门禁 `publish_area_gate` 会拦「裸目录」——只建了目录没初始化的，
   任何机器跑巡检都会看到它。

---

## 2. PyPI 发版

### 2.1 四道判据（对应四个子命令）

| 子命令 | 判什么 | 不过会怎样 |
| --- | --- | --- |
| `publish check-name` | PEP 503 / Warehouse 两种归一化；对已知项目名查「too similar」 | 生产上传被 400 拒名（TestPyPI 干跑发现不了） |
| `publish check` | 版本**三处一致**：`pyproject.toml` / `__init__.py` / `VERSION` | 发出错版本号（用户装到旧内容） |
| `publish build` | 产出 **wheel + sdist 双产物** | **2.1.0 的坑**：只有 wheel 也照样能上传成功 |
| `publish verify` | dist 里**每个产物各装一次**，版本必须对 | sdist 缺文件时，只有走 sdist 的客户端才炸 |
| `publish upload` | `twine check` + 上传双产物 | 元数据错、README 渲染坏 |

### 2.2 标准发版（一条命令）

```bash
# 在包仓根
allin-governance publish release            # check → build → verify（不上传）
allin-governance publish release --upload   # 上面三步 + 真的上传
```

**这就是唯一入口。** 不要手打 `python -m build --wheel` —— 那正是 2.1.0 漏 sdist 的原因。

> ⚠️ `--repo` 指向别的仓时必须放在子命令**前**：
> `allin-governance publish --repo E:\projects\repos\agent release`。
> （argparse 顶层参数，2026-12-01 实测纠正——本文档旧示例写反了顺序。）

### 2.2.1 模板化：复用到其他仓（2026-12-01）

`publish` 链路已泛化，agent / govrule 实测通过。版本源判据从「三处一致」泛化为
「**在场版本源 ≥2 处且全部一致**」：

| 仓 | 版本源 | 形态 |
| --- | --- | --- |
| allin-governance | pyproject + `__init__` + VERSION | 三源（原判据，行为不变） |
| agent | pyproject + `agent/__init__.py` | 双源字面量 |
| govrule | pyproject（dynamic attr）+ `govrule/_version.py`（经 `__init__` 再导出跟随） | 双源同文件回声 |

- **单源仓不放行**：发错版本无兜底（2.1.0 教训的推广）。
- dynamic 版本（`version = {attr = "pkg._version.__version__"}`）自动跟随到声明文件。
- govrule 的 init 源是「同文件回声」，一致性判据对它弱化，由 dynamic 单源事实补偿——
  这是刻意接受的，不为凑源数去改仓代码。
- `verify` 的装包导入名按顶层包自动发现（不再写死 allin_governance）。

### 2.3 发版后

```bash
# 索引可能要等一会儿（实测 20~60 秒）
curl -s https://pypi.org/pypi/allin-governance/json | python -c "
import json,sys; d=json.load(sys.stdin)
print(sorted(d['releases'])[-1], [f['filename'] for f in d['releases'][sorted(d['releases'])[-1]]])"

# 双产物都要在，不是只有一个
```

> **同版本不可覆盖**。发错了只能升版本号再发，或者 `twine delete`（有窗口期）。
> 所以 `check` 放在第一步。

### 2.4 429 与名称冲突判读（2026-12 补）

**名称：两种归一化不是一个口径，别用一个替代另一个。**

| 口径 | 算法 | 用途 |
| --- | --- | --- |
| PEP 503 常规归一化 | 小写 + 连续 `-_.` 折叠成单个 `-` | **索引查找**：`foo.bar` 与 `foo-bar` 是同一个项目 |
| Warehouse `ultranormalize_name` | 先删 `.` `_` `-`，再 `l/L/i/I→1`，再 `o/O→0`，最后小写 | **PyPI「too similar」**：`foo-bar` 与 `f00_bar` 同名级别 |

Warehouse 迁移 `d18d443f89f0` 定义了 `ultranormalize_name`；
`ProjectService.check_project_name` 用它比对已有项目，命中抛 400
`ProjectNameUnavailableSimilarError`。**TestPyPI 是独立索引**，在 TestPyPI
干跑成功不代表生产可用；生产必须先查，本地可用
`allin-governance publish check-name <name> --existing <已有名...> --json`
做离线预检（`exit 1` = 相似名命中）。

**429：两套独立计数器，不要混为一谈。**

1. **分流量限流**：按请求/时间窗计数，通常是临时打满。
2. **新建项目配额**：按账号可新建项目数计数，发布流程之外的另一本账。

Warehouse PR #20163（2026-06）起，**项目创建**在 429 上会返回
`RateLimit` / `RateLimit-Policy` 响应头。判读纪律：
先读响应头判是哪类限流、何时可重试；**不要紧密重试**，间隔至少 30 分钟。
配额数字属于服务端配置，不要写死成代码里的判据。

复核必须**双端点一起看**：

```bash
curl -s https://pypi.org/pypi/<pkg>/<ver>/json   # 具体版本是否落地
curl -s https://pypi.org/pypi/<pkg>/json         # 项目本身是否在索引里
```

只看版本端点，会把「项目已存在但该版本未发」误判成失败；只看项目端点，
又看不到本次版本是否真的传上去。

> **来源边界**：以上依据 PEP 503、Warehouse migration `d18d443f89f0`、
> Warehouse PR #20163。GHSA 安全公告与本节判读无关，不要混进来当依据。

---

## 3. 消费方怎么升级（allin 仓一侧）

```bash
.venv/Scripts/python.exe -m pip install --force-reinstall --no-deps \
  /d/projects/repos/allin-governance/dist/allin_governance-<ver>-py3-none-any.whl
```

然后**同步版本自述**（`check_readme_refs` 会红，它是故意的）：

- `README.md` 的「当前版本 `<ver>`
- `architecture/system-architecture.svg` 的 `packages/allin-governance（PyPI，<ver>）`

---

## 4. 踩过的坑（都是真的，不是假设）

| 坑 | 现象 | 根因 |
| --- | --- | --- |
| **只发 wheel** | PyPI 上只有 `.whl` | 手打 `build --wheel`；CI 的「双产物」判据因为人没走 CI 而失效 |
| **令牌进 URL** | `.git/config` 里有明文 token | `git remote add` 时把凭据拼进了 URL |
| **`[\/]` 只匹配正斜杠** | Windows 路径下判据恒 false | JS 正则里 `[\/]` 等价 `[/]`，反斜杠要用 `[/\\]` 或干脆 `endsWith()` |
| **`run.ts` 用错解释器** | 装了新版却报旧路径 | 它自己找 `python3`（PATH 上另一份旧包）；要传 `DSH_GOVERNANCE_PYTHON` |
| **裸 curl 建 GitHub 仓失败** | HTTP 000 | 本机直连 `api.github.com` 不通，但 SSH 与包内 `_github` 的 API 路径都通 |
| **数据目录警告刷屏** | 每次构建 4 条 `Package would be ignored` | `baseline`/`preset`/`ledger` 没登记进 `packages` |

---

## 5. 这份文件怎么被 enforcing

光写不判就是纸。当前有三层：

| 层 | 手段 | 管什么 |
| --- | --- | --- |
| **命令层** | `publish release` 自带四道判据，任一步不过就停 | 走入口就不会漏 |
| **CI** | `.github/workflows/release.yml`：构建双产物 + 各装一次 | 走 CI 的路径 |
| **文档层** | 本文件 + README 指向它 | 让人知道入口在哪 |

> **注意第 1 层与第 2 层的关系**：CI 只保护「走 CI 的路径」。
> 人力发版绕过 CI 时，只有**命令层**能兜住 —— 这也是为什么把判据做进
> `publish` 子命令，而不是只写在 workflow 里。
