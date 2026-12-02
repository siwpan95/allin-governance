#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gitee_release.py — Gitee 建仓 / 转公开 / 发布发行版（分步、可重入、零三方依赖）
==============================================================================

**迁入包内**（2026-11-25，2.2.0）：原址 `allin/tools/gitee_release.py`。
建仓推送与发版散在「allin 的 gitee 工具 + 包内 github + 包仓 release.sh」三处，
纪律没有统一入口就必然形同虚设 —— 本模块与 `_github/`、`_publish/` 共同构成发布链路，
流程与判据见包根 `PUBLISHING.md`。

把"发一个版本"从手工点网页变成可复现的命令。每个子命令都能单独跑，
重复跑是幂等的（已存在就跳过，不重复创建），所以中断了可以直接重跑。

    python tools/gitee_release.py whoami
    python tools/gitee_release.py --name pluginplayer create
    python tools/gitee_release.py --name pluginplayer remote
    python tools/gitee_release.py --name pluginplayer public
    python tools/gitee_release.py --name pluginplayer release --tag v1.0.0 \
                                           --title "PluginPlayer v1.0.0" --notes-file notes.md
    python tools/gitee_release.py --name pluginplayer attach --tag v1.0.0 --file dist.zip
    python tools/gitee_release.py --name pluginplayer status

令牌来源（**绝不要写进仓库**）：
    1. --token HEX
    2. 环境变量 GITEE_TOKEN
    3. --token-file 指定的文件（从中提取第一段 32/64 位 hex）

【发布流程见 DEPLOY.md「发布流程（Gitee）」；下面是踩过的平台坑，别再踩一遍】
  · Gitee 单附件上限 **100MB**（社区版），仓库总附件 ≤ 1GB。
    发布载荷解压后 127MB，但压成 zip 只有 47.9MB（2.65x）—— 所以发**一个 zip**，
    而不是 17 个散文件（散文件还会丢目录结构：附件名不允许带路径分隔符）。
  · `PATCH /repos/{owner}/{repo}` **必须带 `name` 字段**，
    否则 400 `{"messages": ["name is missing"]}`（转公开时会撞上）。
  · `GET /releases/tags/{tag}` 在 tag 不存在时返回 **200 + null**，不是 404 ——
    只判状态码会走进"已存在"分支然后对 None 取属性。
  · 建仓用 `auto_init: false`：否则会多一个无关的首次提交，且默认分支不再是你要推的那个。
  · **`--repo` 的默认值是 cwd，不是本工具所在仓根**（2026-10-06 改）：此前默认取
    工具自身仓根，导致「未带 `--repo` 跑 `remote`」会把 /allin 的 origin 改写掉。
    现在有本地副作用的子命令（remote/release/attach/upload）**必须**能解析出 git 工作树，
    否则退出码 2；`selfcheck` 子命令断言这套解析的取值与两个方向。
  · **`--repo` 的默认值是 cwd，不是本工具所在仓根**（2026-10-06 改）：此前默认取
    工具自身仓根，导致「未带 `--repo` 跑 `remote`」会把 /allin 的 origin 改写掉。
    现在有本地副作用的子命令（remote/release/attach/upload）**必须**能解析出 git 工作树，
    否则退出码 2；`selfcheck` 子命令断言这套解析的取值与两个方向。
  · 响应的 `html_url` 可能为 null；发行版网页地址按
    `https://gitee.com/{owner}/{repo}/releases/{tag}` 构造。
  · 发布页上 Gitee 自动附的源码包链接（`/archive/refs/tags/*.zip`）**不是直链**：
    匿名 HTTP 客户端拿到的是 HTML 页面。GPL 义务要求的源码指向应当写 `git clone` 地址。

退出码: 0 成功；1 失败
"""

import argparse
import glob
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

# 网络超时来自**单一事实源**（2026-11-11 起收敛，原 `tools/runtime_defaults.py`）。
# 2.2.0 迁入包后该模块不在包里，改为「包内优先 → 仓内回退 → 内置默认值」三段：
# 迁包不能因为一个可选依赖就把整个发布工具打死。
try:  # ① 包内若将来收编 runtime_defaults，走这条
    from allin_governance import runtime_defaults as _rd  # type: ignore[attr-defined]
except ImportError:
    try:  # ② 旧仓内布局（tools/ 与本文件同目录）
        _TOOLS_DIR = str(Path(__file__).resolve().parent)
        if _TOOLS_DIR not in sys.path:
            sys.path.insert(0, _TOOLS_DIR)
        import runtime_defaults as _rd  # noqa: E402
    except ImportError:  # ③ 兜底：内置默认值（与 runtime_defaults 的出厂值一致）
        class _Fallback:  # noqa: D401
            """最小替代：只提供 timeout(key)。"""

            _DEFAULTS = {"url_open": 30, "http_upload": 120}

            def timeout(self, key: str) -> int:
                return self._DEFAULTS.get(key, 30)

        _rd = _Fallback()  # type: ignore[assignment]

API = "https://gitee.com/api/v5"
MAX_ATTACH_MB = 100.0        # Gitee 社区版单附件上限（见文件头）

# P5：令牌只经 Authorization 头传递；重定向仅允许回 gitee.com 同主机，跨主机
# 重定向直接拒绝，避免令牌随 3xx 被带去第三方（B310 虽判非 SSRF，但凭据外带面仍在，须收敛）。
ALLOWED_REDIRECT_HOSTS = frozenset({"gitee.com"})


class _SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_host = urllib.parse.urlparse(newurl).netloc.split(":")[0].lower()
        if new_host not in ALLOWED_REDIRECT_HOSTS:
            return None  # 跨主机重定向：不跟随，令牌不外带
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            # 同源重定向也剥离并重建 Authorization（纵深防御）。
            new.remove_header("Authorization")
            new.add_header("Authorization", req.get_header("Authorization") or "")
        return new


_GITEE_OPENER = urllib.request.build_opener(_SameHostRedirectHandler())


GITEE_REMOTE = re.compile(r"gitee\.com[:/](?P<owner>[\w.-]+)/(?P<repo>[\w.-]+?)(?:\.git)?/?$")


def load_token(arg=None, token_file=None):
    if arg and arg.strip():
        return arg.strip()
    env = os.environ.get("GITEE_TOKEN", "").strip()
    if env:
        return env
    if token_file:
        try:
            with open(token_file, encoding="utf-8", errors="replace") as fh:  # P3 L-1
                txt = fh.read()
        except OSError as e:
            raise SystemExit("[ERR] 读不到令牌文件 %s (%s)" % (token_file, e))
        for tok in re.findall(r"[0-9a-f]{32,64}", txt):
            return tok
        raise SystemExit("[ERR] %s 里没有 32/64 位 hex 令牌" % token_file)
    raise SystemExit("[ERR] 没给令牌。用 --token / --token-file，或设环境变量 GITEE_TOKEN。")


def api(method, path, token, data=None, timeout=None, retries=2):
    """JSON 请求。返回 (status, parsed_or_text)。网络抖动重试两次。

    P5：令牌经 Authorization 头传递（不再拼进 URL query），重定向仅限同主机，
    避免令牌出现在 URL（日志/代理/referer）或被 3xx 带去第三方。

    第二阶段：默认超时取单一事实源 url_open=60（值不变）；延迟到调用时读取，
    显式传值者优先（见 cmd_release 里创建 release 的 POST=120 显式豁免）。
    """
    if timeout is None:
        timeout = _rd.timeout("url_open")
    url = API + path
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=body, method=method)
        if body is not None:
            req.add_header("Content-Type", "application/json;charset=UTF-8")
        # P5：令牌仅在头内，绝不进 URL。
        req.add_header("Authorization", "token " + token)
        try:
            with _GITEE_OPENER.open(req, timeout=timeout) as r:  # gov-python: allow — urllib opener 不收 encoding（返回字节流），下方已显式 decode("utf-8")
                raw = r.read().decode("utf-8", "replace")
                try:
                    return r.status, json.loads(raw)
                except ValueError:
                    return r.status, raw
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw
        except urllib.error.URLError as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
        except Exception as e:                        # noqa: BLE001
            last = e
            time.sleep(1.5 * (attempt + 1))
    return -1, str(last)


def upload_file(path, token, filepath, timeout=None):
    """流式 multipart 上传（不把上百 MB 的附件读进内存）。

    第二阶段：默认超时取单一事实源 http_upload=1800（值不变）；大附件上传需长窗口。
    """
    if timeout is None:
        timeout = _rd.timeout("http_upload")
    name = os.path.basename(filepath)
    size = os.path.getsize(filepath)
    boundary = "----pp" + uuid.uuid4().hex
    pre = ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
           "Content-Type: application/octet-stream\r\n\r\n" % (boundary, name)).encode("utf-8")
    post = ("\r\n--%s--\r\n" % boundary).encode("utf-8")
    conn = http.client.HTTPSConnection("gitee.com", timeout=timeout)
    conn.putrequest("POST", path)
    conn.putheader("Content-Type", "multipart/form-data; boundary=%s" % boundary)
    conn.putheader("Content-Length", str(len(pre) + size + len(post)))
    conn.putheader("Authorization", "token " + token)
    conn.endheaders()
    conn.send(pre)
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            conn.send(chunk)
    conn.send(post)
    resp = conn.getresponse()
    return resp.status, resp.read().decode("utf-8", "replace")


# 本工具自身所在的仓根。**曾经**它是 `--repo` 的默认值 —— 2026-10-06 的事故根因：
# 未带 `--repo` 执行 `remote` 时，它把 /allin 的 origin 改写成了目标仓。
TOOL_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 会在目标仓里跑 git 命令的子命令（有本地副作用）：必须能解析出一个**真工作树**
GIT_SIDE_EFFECT_CMDS = ("remote", "release", "attach", "upload")


def resolve_repo(args):
    """把 `--repo` 解析成实际目标仓；有副作用的子命令**必须在 git 工作树里**。

    - 不给 `--repo` -> 取 **cwd**（不再取工具自身仓根，见文件头事故记）；
    - 给了 `--repo` -> 用它，并归一化到工作树根（`git rev-parse --show-toplevel`）；
    - 有副作用的子命令解析不到工作树 -> **退出码 2 + 说明**，绝不静默猜一个目录。

    调试铁律 41：拿到坏输入必须响亮失败，不许"打印提示就返回 0"。
    """
    raw = (args.repo or "").strip()
    explicit = bool(raw)
    repo = os.path.abspath(raw) if explicit else os.getcwd()
    if args.cmd in GIT_SIDE_EFFECT_CMDS:
        if not os.path.isdir(repo):
            print("[FAIL] --repo 不是目录: %s" % repo)
            sys.exit(2)
        probe = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=repo,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if probe.returncode != 0:
            print("[FAIL] 目标不是 git 工作树: %s" % repo)
            print("       `%s` 会在目标仓里执行 git 操作，拒绝在非仓目录上猜。" % args.cmd)
            print("       用法：cd <目标仓> 后执行，或显式 --repo <目标仓路径>")
            sys.exit(2)
        top = probe.stdout.decode("utf-8", "replace").strip()
        if not explicit:
            print("[INFO] 未给 --repo，按 cwd 解析目标仓: %s" % top)
        args.repo = top or repo
    else:
        args.repo = repo
    return args.repo


def derive_identity(args):
    """owner/name 缺省时**从 git remote 推断**——绝不硬编码某个仓。

    2026-12-01 事故（本节写的就是它的现场）：`--name` 默认值曾是 `pluginplayer`。
    于是在 allin-governance 目录里跑 `gitee release --tag v2.5.28`，它实际去
    **pluginplayer** 仓建发行版 → Gitee 回 `400 创建标签失败：v2.5.28`
    （那个仓里当然没有这个 tag），而人看到的只是「发行版没建成」，
    完全看不出「操作打到了别的仓」。

    与 2026-11 的 `--desc` 硬编码同型（错贴 PluginPlayer 描述那回）：
    **默认值把操作带到别的仓**，比报错更危险——因为 `status`/`attach` 这类只读或半只读
    子命令会在错仓上「成功」，报表显示一切正常。

    口径：缺省不猜；推不出来就 exit 2 并给两条修法。
    """
    if args.owner and args.name:
        return
    repo = (getattr(args, "repo", "") or os.getcwd())
    probe = subprocess.run(["git", "-C", repo, "remote", "get-url", "origin"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    url = probe.stdout.decode("utf-8", "replace").strip() if probe.returncode == 0 else ""
    m = GITEE_REMOTE.search(url)
    if not m:
        print("[FAIL] 无法推断 Gitee owner/name：%s 的 origin 不是 gitee 地址（%s）"
              % (repo, url or "<空>"))
        print("       两条修法：① 显式 --owner <owner> --name <repo>；"
              "② 先 `git remote add origin https://gitee.com/<owner>/<repo>.git`")
        sys.exit(2)
    args.owner = args.owner or m.group("owner")
    args.name = args.name or m.group("repo")
    print("[INFO] 目标仓由 origin 推断: %s/%s" % (args.owner, args.name))


#: 需要「已在 Gitee 存在的仓」的子命令——这些必须在跑之前把 owner/name 定下来。
#: `create` 不在此列：建仓时仓还不存在，没有 remote 可推，必须由人显式给名字。
IDENTITY_REQUIRED = ("remote", "public", "release", "attach", "upload", "status")


def cmd_selfcheck(args, token):
    """自检：断言"目标仓解析"的**具体取值**与**两个方向**（离线、不需要令牌）。

    调试铁律 61：自检必须断言分类/字段值，且每个方向各一条用例；只断言"有输出"抓不出判反。
    """
    import contextlib
    import io
    import shutil
    import tempfile

    class _A:
        def __init__(self, cmd, repo):
            self.cmd, self.repo = cmd, repo

    fails = []

    def check(name, cond, detail=""):
        print("  %s %s%s" % ("ok  " if cond else "FAIL", name,
                             "" if cond else "  <- " + detail))
        if not cond:
            fails.append(name)

    root = tempfile.mkdtemp(prefix="gitee_rel_selfcheck_")
    plain = os.path.join(root, "not_a_repo")
    repo_a, repo_b = os.path.join(root, "repo_a"), os.path.join(root, "repo_b")
    saved = os.getcwd()
    try:
        for d in (plain, repo_a, repo_b):
            os.makedirs(d)
        for d in (repo_a, repo_b):
            subprocess.run(["git", "init", "-q", d], check=True)

        # ① 不给 --repo -> 取 cwd（**尤其是不能取工具自身仓根** = 事故回归用例）
        os.chdir(repo_a)
        with contextlib.redirect_stdout(io.StringIO()):
            got = resolve_repo(_A("remote", ""))
        check("默认取 cwd", os.path.realpath(got) == os.path.realpath(repo_a), got)
        check("默认不再是工具自身仓根（事故回归）",
              os.path.realpath(got) != os.path.realpath(TOOL_REPO_ROOT), got)

        # ② 显式 --repo 胜出（反方向）
        with contextlib.redirect_stdout(io.StringIO()):
            got = resolve_repo(_A("remote", repo_b))
        check("显式 --repo 胜出", os.path.realpath(got) == os.path.realpath(repo_b), got)

        # ③ 有副作用的子命令在非仓目录 -> 退出码 2（响亮失败）
        os.chdir(plain)
        code = None
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                resolve_repo(_A("remote", ""))
        except SystemExit as e:
            code = e.code
        check("非仓目录 + 有副作用 -> exit 2", code == 2, repr(code))

        # ④ 无副作用的子命令在非仓目录 -> 正常工作（另一方向，别把门关死）
        with contextlib.redirect_stdout(io.StringIO()):
            got = resolve_repo(_A("create", ""))
        check("纯 API 子命令不要求工作树",
              os.path.realpath(got) == os.path.realpath(plain), got)

        # ⑤ argparse 这一层：默认值必须是哨兵，**不能**是工具自身仓根
        #    （上面用的是伪 args，测不到 argparse；这一条才真正覆盖事故回归）
        parser = build_parser()
        parsed = parser.parse_args(["remote"])
        check("argparse 默认值是哨兵（不是工具自身仓根）",
              parsed.repo == "" and os.path.abspath(parsed.repo or os.getcwd())
              != os.path.realpath(TOOL_REPO_ROOT), repr(parsed.repo))

        # ⑤b owner/name 也必须缺省为空 —— 2026-12-01 事故回归：
        #    `--name` 曾硬编码 `pluginplayer`，于是 release 打到了别的仓。
        parsed = parser.parse_args(["release", "--tag", "v0", "--title", "t"])
        check("owner/name 缺省为空（不指向任何具体仓）",
              parsed.owner == "" and parsed.name == "", "%r/%r" % (parsed.owner, parsed.name))
        parsed = parser.parse_args(["create", "--name", "x"])
        check("显式 --name 生效", parsed.name == "x", parsed.name)

        # ⑤c 从 origin 推断；推不出来必须 exit 2（不许猜一个仓）
        subprocess.run(["git", "-C", repo_a, "remote", "add", "origin",
                        "https://gitee.com/acme/widget.git"], check=True)
        fake = _A("release", repo_a)
        fake.owner = fake.name = ""
        with contextlib.redirect_stdout(io.StringIO()):
            derive_identity(fake)
        check("origin 推断 owner/name", (fake.owner, fake.name) == ("acme", "widget"),
              "%r/%r" % (fake.owner, fake.name))

        # ⑤d 没有 origin 时，显式 --owner/--name 必须直接通过（不能再去摸 remote）
        explicit = _A("release", repo_b)
        explicit.owner, explicit.name = "acme", "gadget"
        with contextlib.redirect_stdout(io.StringIO()):
            derive_identity(explicit)
        check("无 origin 时显式 owner/name 生效",
              (explicit.owner, explicit.name) == ("acme", "gadget"),
              "%r/%r" % (explicit.owner, explicit.name))

        subprocess.run(["git", "-C", repo_b, "remote", "add", "origin",
                        "git@github.com:someone/other.git"], check=True)
        fake_b = _A("release", repo_b)
        fake_b.owner = fake_b.name = ""
        code = None
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                derive_identity(fake_b)
        except SystemExit as e:
            code = e.code
        check("origin 非 gitee -> exit 2（不猜仓）", code == 2, repr(code))

        os.chdir(repo_a)
        with contextlib.redirect_stdout(io.StringIO()):
            got = resolve_repo(parser.parse_args(["remote"]))
        check("真 parser + 无 --repo -> cwd",
              os.path.realpath(got) == os.path.realpath(repo_a), got)

        # ⑥ 子目录也要归一化到工作树根（否则 git -C 子目录会另建 tag/远端）
        sub = os.path.join(repo_a, "sub", "deep")
        os.makedirs(sub)
        os.chdir(sub)
        with contextlib.redirect_stdout(io.StringIO()):
            got = resolve_repo(_A("release", ""))
        check("子目录归一化到工作树根",
              os.path.realpath(got) == os.path.realpath(repo_a), got)

        # ⑦ P5 回归（深度审计 #14）：附件上传 URL 不得含任何令牌，且请求仍带
        #    Authorization 头。全程离线：静态断言 URL + 假 HTTPSConnection 记录头部。
        url = attach_files_url("/api/v5", "/repos/siwpan/pluginplayer", "12345")
        check("附件上传 URL 无令牌字样且保留 /api/v5 与 release id",
              "token" not in url.lower()
              and url.startswith("/api/v5/repos/")
              and url.endswith("/releases/12345/attach_files"), url)

        class _FakeResp:
            status = 201
            def read(self):
                return b"{}"

        class _FakeConn:
            seen = None
            def __init__(self, *a, **k):
                _FakeConn.seen = self
                self.headers = []
                self.request_line = None
            def putrequest(self, method, path):
                self.request_line = (method, path)
            def putheader(self, k, v):
                self.headers.append((k, v))
            def endheaders(self, *a, **k):
                pass
            def send(self, *a, **k):
                pass
            def getresponse(self):
                return _FakeResp()

        tiny = os.path.join(root, "attach.bin")
        with open(tiny, "wb") as fh:  # gov-python: allow (binary fixture; encoding N/A)
            fh.write(b"x")
        real_conn = http.client.HTTPSConnection
        http.client.HTTPSConnection = _FakeConn
        try:
            st, _txt = upload_file(url, "FAKETOKEN0000", tiny)
        finally:
            http.client.HTTPSConnection = real_conn
        conn = _FakeConn.seen
        hdrs = conn.headers if conn else []
        req_path = conn.request_line[1] if conn and conn.request_line else ""
        check("上传请求仍带 Authorization 头且 path 无令牌（假连接，离线）",
              st == 201
              and ("Authorization", "token FAKETOKEN0000") in hdrs
              and "token" not in req_path.lower(),
              repr(hdrs) + " | " + repr(req_path))
    finally:
        os.chdir(saved)
        shutil.rmtree(root, ignore_errors=True)

    total = 15
    print("SELFCHECK_%s (%d/%d)" % ("PASSED" if not fails else "FAILED",
                                    total - len(fails), total))
    return 0 if not fails else 1


# 本工具自身所在的仓根。**曾经**它是 `--repo` 的默认值 —— 2026-10-06 的事故根因：
# 未带 `--repo` 执行 `remote` 时，它把 /allin 的 origin 改写成了目标仓。
def repo_path(args):
    return "/repos/%s/%s" % (args.owner, args.name)


def get_release(args, token, tag):
    st, d = api("GET", "%s/releases/tags/%s" % (repo_path(args), tag), token)
    if st == 200 and isinstance(d, dict) and d.get("id"):
        return d
    return None


# ============================================================================
# 子命令
# ============================================================================

def cmd_whoami(args, token):
    st, d = api("GET", "/user", token)
    if st != 200:
        print("[FAIL] 令牌不可用: %s %s" % (st, str(d)[:200]))
        return 1
    print("[OK] login=%s name=%s id=%s" % (d.get("login"), d.get("name"), d.get("id")))
    return 0


def derive_desc_from_readme(repo):
    """从本地 README.md 首行标题（# ...）取仓库描述；无标题则取首行非空文本；都没有返回 ''。

    用于建仓时自动按 README 填描述，避免错贴别的仓（如早先 --desc 硬编码成
    PluginPlayer 描述，导致 d20-table-link 等被错贴）的描述。
    """
    for base in (repo, os.getcwd()):
        p = os.path.join(base, "README.md")
        if not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    s = line.strip()
                    if not s:
                        continue
                    if s.startswith("# "):
                        return s[2:].strip()
                    return s
        except OSError:
            continue
    return ""


def cmd_create(args, token):
    st, d = api("GET", repo_path(args), token)
    if st == 200:
        print("[SKIP] 仓库已存在: %s (private=%s default_branch=%s)"
              % (d.get("full_name"), d.get("private"), d.get("default_branch")))
        return 0
    # 描述：显式 --desc 优先；否则从本地 README.md 首行标题自动取，避免错贴别的仓描述
    desc = (args.desc or "").strip()
    if not desc:
        desc = derive_desc_from_readme(args.repo)
        if desc:
            print("[INFO] 未传 --desc，从 %s/README.md 首行标题取描述: %s"
                  % (args.repo, desc))
    payload = {
        "name": args.name,
        "private": True,          # 先私有：推完再转公开，避免半成品被看到
        "auto_init": False,       # 不自动建 README（会多一个无关提交）
        "has_issues": True,
        "has_wiki": False,
        "can_comment": True,
    }
    if desc:
        payload["description"] = desc
    # 2026-11-24 反哺（anatomy3d P1）：空仓库（auto_init=False 且无 license_template）
    # 调 public 会被 Gitee 422 拒绝「空仓库不支持设置为公开仓库」。给出
    # --license-template 时同步开 auto_init 生成 Initial commit；此后首推需
    # merge --allow-unrelated-histories -X ours（SPEC-001 铁律 4 既有口径）。
    if getattr(args, "license_template", ""):
        payload["license_template"] = args.license_template.strip()
        payload["auto_init"] = True
        print("[INFO] 指定 license_template=%s，auto_init 随之开启（将生成 Initial commit）"
              % payload["license_template"])
    st, d = api("POST", "/user/repos", token, payload)
    if st in (200, 201):
        print("[OK] 已创建私有仓库: %s (id=%s)" % (d.get("full_name"), d.get("id")))
        return 0
    print("[FAIL] 建仓失败: %s %s" % (st, str(d)[:300]))
    return 1


def cmd_remote(args, token):
    url = "https://gitee.com/%s/%s.git" % (args.owner, args.name)
    names = subprocess.run(["git", "remote"], cwd=args.repo,
                           stdout=subprocess.PIPE).stdout.decode().split()
    if "origin" in names:
        subprocess.run(["git", "remote", "set-url", "origin", url], cwd=args.repo, check=True)
        print("[OK] origin 已更新: %s" % url)
    else:
        subprocess.run(["git", "remote", "add", "origin", url], cwd=args.repo, check=True)
        print("[OK] 已添加 origin: %s" % url)
    return 0


def cmd_public(args, token):
    st, d = api("GET", repo_path(args), token)
    if st != 200:
        print("[FAIL] 读仓库失败: %s %s" % (st, str(d)[:200]))
        return 1
    if not d.get("private"):
        print("[SKIP] 已经是公开仓库")
        return 0
    # 必须带 name —— 见文件头的平台坑说明
    st, d = api("PATCH", repo_path(args), token, {"name": args.name, "private": False})
    if st == 200:
        print("[OK] 已转为公开: https://gitee.com/%s/%s" % (args.owner, args.name))
        return 0
    print("[FAIL] 转公开失败: %s %s" % (st, str(d)[:300]))
    return 1


def cmd_release(args, token):
    tag = args.tag
    have = subprocess.run(["git", "tag", "-l", tag], cwd=args.repo,
                          stdout=subprocess.PIPE).stdout.decode().strip()
    if not have:
        subprocess.run(["git", "tag", "-a", tag, "-m", args.title], cwd=args.repo, check=True)
        print("[OK] 已创建标签 %s" % tag)
    else:
        print("[SKIP] 本地已有标签 %s" % tag)
    # -f：允许把 tag 前移到"全量回归通过的那个提交"
    rc = subprocess.run(["git", "push", "-f", "origin", tag], cwd=args.repo,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT).returncode
    if rc != 0:
        print("[FAIL] 推送标签失败（先 git remote 配好、并能免密推送）")
        return 1
    print("[OK] 标签已推送")

    if get_release(args, token, tag):
        print("[SKIP] 发行版已存在: %s" % release_url(args, tag))
        return 0
    if args.notes_file:
        with open(args.notes_file, encoding="utf-8") as fh:  # P3 L-1
            body = fh.read()
    else:
        body = ""
    data = {"tag_name": tag, "name": args.title, "body": body, "prerelease": args.pre}
    # ⚠⚠ Gitee 的 POST /releases **必须**带 `target_commitish`，否则直接
    #   400 {"messages": ["target_commitish is missing"]}（2026-09-22 实测撞到）。
    #   原实现只在显式传 --branch 时才带上它 -> **不传必失败**。
    #   改成：没传就自动探测仓库当前分支，保证默认路径也能成功。
    branch = args.branch
    if not branch:
        branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                                cwd=(getattr(args, "repo", None) or os.getcwd()),
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace").stdout.strip()
    data["target_commitish"] = branch or "master"
    st, d = api("POST", "%s/releases" % repo_path(args), token, data, timeout=120)
    if st in (200, 201):
        print("[OK] 发行版已创建: %s (id=%s)" % (release_url(args, tag), d.get("id")))
        return 0
    print("[FAIL] 建发行版失败: %s %s" % (st, str(d)[:300]))
    return 1


def release_url(args, tag):
    return "https://gitee.com/%s/%s/releases/%s" % (args.owner, args.name, tag)


def attach_files_url(api_path, repo, release_id):
    """附件上传 URL（P5：令牌绝不进 URL，只经 Authorization 头传递）。

    `upload_file` 是直连 HTTPSConnection("gitee.com") + 原样 path，必须自带
    `/api/v5` 前缀；令牌由 upload_file() 的 `Authorization: token ...` 头携带。
    早期实现把令牌作为 query 参数拼进 URL，会随日志/代理/referer 外泄，
    与文件头 P5 声明及 api() 的口径冲突，已收敛为纯路径。
    """
    return "%s%s/releases/%s/attach_files" % (api_path, repo, release_id)


def upload_attachments(args, token, files):
    rel = get_release(args, token, args.tag)
    if not rel:
        print("[FAIL] 找不到发行版 %s（先跑 release 子命令）" % args.tag)
        return 1
    existing = {a.get("name") for a in (rel.get("assets") or [])}
    fail = []
    for i, path in enumerate(files, 1):
        if not os.path.isfile(path):
            print("[%d/%d] [FAIL] 文件不存在: %s" % (i, len(files), path))
            fail.append((os.path.basename(path), "文件不存在"))
            continue
        name = os.path.basename(path)
        mb = os.path.getsize(path) / 1048576.0
        if name in existing:
            print("[%d/%d] [SKIP] %-36s 已存在" % (i, len(files), name))
            continue
        if mb > MAX_ATTACH_MB:
            print("[%d/%d] [SKIP] %-36s %.1f MB 超过 %.0fMB 上限"
                  % (i, len(files), name, mb, MAX_ATTACH_MB))
            fail.append((name, "超过 %.0fMB" % MAX_ATTACH_MB))
            continue
        # ⚠⚠ 路径必须带 `/api/v5` 前缀：`api()` 内部会自动补，但 `upload_file` 是**直连**
        #    （HTTPSConnection("gitee.com") + 原样 path）—— 少了前缀就是 404。
        #    2026-09-22 实测踩到：4 个附件全部返回 `你所访问的页面不存在 (404)` 的 HTML 页，
        #    而同一路径手工带上 /api/v5 后立刻 201。这个坑不报错、只静默失败，非常阴。
        _api_path = API[len("https://gitee.com"):]          # "/api/v5"
        # P5：URL 不带任何 query（尤其不带令牌）；令牌只经 upload_file() 的 Authorization 头。
        url = attach_files_url(_api_path, repo_path(args), rel["id"])
        t0 = time.time()
        try:
            st, txt = upload_file(url, token, path)
        except Exception as e:                        # noqa: BLE001
            st, txt = -1, "%s: %s" % (type(e).__name__, e)
        ok = st in (200, 201)
        print("[%d/%d] [%s] %-36s %6.1f MB %6.1fs %s"
              % (i, len(files), "OK" if ok else "FAIL", name, mb, time.time() - t0,
                 "" if ok else str(txt)[:180]))
        if not ok:
            fail.append((name, str(txt)[:180]))
    if fail:
        print("\n[FAIL] %d 个附件失败: %s" % (len(fail), fail))
        return 1
    print("\n[PASS] 附件上传完成")
    return 0


def cmd_attach(args, token):
    return upload_attachments(args, token, args.file)


def cmd_upload(args, token):
    """按 build.py --release 的口径挑出发布载荷，逐个上传（小文件场景用）。

    大文件多的时候更推荐先压成一个 zip 再 attach —— 见文件头。
    载荷口径 2026-11-24 起**内联在本函数里**（原先复用 pluginplayer 的 gen_third_party_notices），
    否则"哪些文件算发布载荷"会有两个真相。
    """
    # 2026-11-24：原实现 `import gen_third_party_notices` 拿到 dist 载荷口径 ——
    # 但该模块**不在本仓**，它住在 pluginplayer 仓的 tools/ 下，是个跨仓隐式依赖。
    # 全哥指令「跨仓依赖改内联」，故把两段逻辑原样收进来。
    #
    # 来源：pluginplayer/tools/gen_third_party_notices.py
    #   - is_runtime_artifact()（第 218 行起）
    #   - dist_payload()（第 230 行起）
    #   - 常量 RUNTIME_ARTIFACT_DIRS / RUNTIME_ARTIFACT_PREFIXES
    # ⚠ 这些常量描述的是 **pluginplayer 的 dist/ 结构**（logs/、selftest_out*、test_assets*）。
    #   内联消除的是「import 不到」的硬失败，但没有消除语义耦合 ——
    #   若上传别的项目的 dist，需要按那个项目的结构改这里。
    RUNTIME_ARTIFACT_DIRS = ("logs",)
    RUNTIME_ARTIFACT_PREFIXES = ("selftest_out", "test_assets")

    def is_runtime_artifact(rel):
        top = rel.split("/")[0]
        if top in RUNTIME_ARTIFACT_DIRS or top.startswith(RUNTIME_ARTIFACT_PREFIXES):
            return True
        if rel.lower().endswith(".log"):
            return True
        if rel == "config/rpc-token.txt":
            return True
        return False

    def dist_payload(include_artifacts=False, dist=None):
        root = dist
        if not os.path.isdir(root):
            return None
        files = []
        for cur, _dirs, fs in os.walk(root):
            for f in fs:
                pp = os.path.join(cur, f)
                rel = os.path.relpath(pp, root).replace(os.sep, "/")
                if not include_artifacts and is_runtime_artifact(rel):
                    continue
                files.append((rel, os.path.getsize(pp)))
        files.sort()
        return files


    d = args.dir or os.path.join(args.repo, "dist")
    payload = dist_payload(dist=d)
    if payload is None:
        print("[FAIL] %s 不存在（先 build.py --release）" % d)
        return 1
    files = [os.path.join(d, r.replace("/", os.sep)) for r, _s in payload]
    print("[INFO] 待上传 %d 个文件（口径同 build.py --release）" % len(files))
    return upload_attachments(args, token, files)


def cmd_status(args, token):
    st, d = api("GET", repo_path(args), token)
    if st != 200:
        print("[FAIL] 读仓库失败: %s %s" % (st, str(d)[:200]))
        return 1
    print("仓库: %s  private=%s  default_branch=%s"
          % (d.get("full_name"), d.get("private"), d.get("default_branch")))
    print("      https://gitee.com/%s/%s" % (args.owner, args.name))
    st, rels = api("GET", "%s/releases" % repo_path(args), token)
    if st == 200 and isinstance(rels, list):
        print("发行版 %d 个:" % len(rels))
        for r in rels[:10]:
            assets = r.get("assets") or []
            print("   %-10s %-38s 附件 %d 个  %s"
                  % (r.get("tag_name"), (r.get("name") or "")[:38], len(assets),
                     release_url(args, r.get("tag_name"))))
    return 0



def _common_options(subparser):
    """把 `--owner/--name/--token/--token-file` 也挂到子命令上（**顺序无关**）。

    2026-12-01 实测：这些选项原先只挂在父级，写成 `create --name x` 或
    `release --token-file f` 都直接 `unrecognized arguments`。人很自然会写在子命令后面，
    报错却指着「参数不认识」而不是「位置不对」——这种摩擦会逼人改用错误写法。

    argparse 的坑：子解析器的 `default` 会**覆盖**父解析器已解析的值。所以这里的默认值
    必须是 `SUPPRESS`（不写属性），否则 `--token-file X release`（父级给的）会被子级空值冲掉。
    """
    for opt, helptext in (
        ("--owner", "同父级 --owner"),
        ("--name", "同父级 --name"),
        ("--token", "同父级 --token"),
        ("--token-file", "同父级 --token-file"),
    ):
        subparser.add_argument(opt, default=argparse.SUPPRESS, help=helptext)
    return subparser


def build_parser():
    """构造参数解析器（抽成函数：自检必须能拿到**真 parser**）。

    2026-10-06 自证教训：自检原先构造伪 args 直接调 `resolve_repo()`，**绕过了 argparse 默认值**，
    于是"把 `--repo` 默认值改回工具自身仓根"这个**正是事故本身的回归**竟然测不出来。
    调试铁律 61：自检要断言真实取值；61/65 合起来的结论是——**测不到默认值就等于没测**。
    """
    ap = argparse.ArgumentParser(description="Gitee 建仓 / 转公开 / 发布发行版")
    ap.add_argument("--owner", default="", help="Gitee 用户名；留空则从 origin 推断")
    ap.add_argument("--name", default="", help="仓名；留空则从 origin 推断（**不再有硬编码默认**，见 derive_identity）")
    # default 必须是空串哨兵：要能区分"没给"（-> cwd）与"显式给了"（-> 归一化并提示）
    ap.add_argument("--repo", default="",
                    help="目标仓路径；留空 = 当前工作目录（cwd）")
    ap.add_argument("--desc", default="",
                    help="仓库描述；留空则自动从 --repo（或 cwd）下 README.md 首行标题取")
    ap.add_argument("--license-template", default="",
                    help="建仓许可证模板（如 MIT）；给出时自动开启 auto_init，避免空仓不能转公开")
    ap.add_argument("--token", default="")
    ap.add_argument("--token-file", default="")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("whoami", "create", "remote", "public", "status", "selfcheck"):
        sub.add_parser(n)
    s = sub.add_parser("release")
    s.add_argument("--tag", required=True)
    s.add_argument("--title", required=True)
    s.add_argument("--notes-file", default="")
    s.add_argument("--branch", default="", help="留空则由 Gitee 从 tag 推断")
    s.add_argument("--pre", action="store_true", help="标为预览版")
    s = sub.add_parser("attach")
    s.add_argument("--tag", required=True)
    s.add_argument("--file", action="append", default=[])
    s = sub.add_parser("upload")
    s.add_argument("--tag", required=True)
    s.add_argument("--dir", default="")
    for subparser in sub.choices.values():       # 通用选项：写在子命令后面也要认
        _common_options(subparser)
    return ap


def main(argv: list[str] | None = None) -> int:
    """入口。`argv` 可传（包内 CLI 分发时用），不传则读 `sys.argv`（命令行直跑）。

    2.2.1 补：原签名是 `main()` 无参，被 `allin-governance gitee` 分发调用时
    传 argv 就 `TypeError` —— 迁包后必须真跑一遍才暴露。
    """
    ap = build_parser()
    args = ap.parse_args(argv)

    if args.cmd == "selfcheck":                  # 自检是离线的，先于取令牌
        return cmd_selfcheck(args, "")
    token = load_token(args.token, args.token_file)
    resolve_repo(args)                           # 解析并（有副作用时）校验目标仓
    if args.cmd in IDENTITY_REQUIRED:
        derive_identity(args)                    # owner/name 缺省 → 从 origin 推断，绝不硬编码
    fn = {"whoami": cmd_whoami, "create": cmd_create, "remote": cmd_remote,
          "public": cmd_public, "release": cmd_release, "attach": cmd_attach,
          "upload": cmd_upload, "status": cmd_status}[args.cmd]
    return fn(args, token)


if __name__ == "__main__":
    sys.exit(main())
