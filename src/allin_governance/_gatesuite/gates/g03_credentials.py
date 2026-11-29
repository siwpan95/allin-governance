"""Gate g03 -- credentials must never reach the repository or sit on disk in cleartext.

Three faces are judged, because all three have already leaked in practice:

* **tracked content** -- provider tokens, private keys, ``Authorization`` headers,
  URL userinfo, and secret-looking assignments. Candidate lines come from
  ``git grep --cached``, so the gate judges the **index**, not a possibly
  partially-staged working tree, and only candidate files are re-read.
* **``.git/config`` in full** -- a one-off token URL records the token in
  ``branch.<name>.remote``, which ``git remote -v`` never shows.
* **machine-local plaintext files** (2026-11-01) -- a PAT lying in a ``.txt`` on the
  desktop or in the workspace root never reaches the repository, yet it is exactly
  as exposed. The gate does not move credentials for anyone; it makes the red line
  mechanical: report it, and YOU move the credential into a managed secret store
  (on the author's machine this happens to be ``~/.dsvault``) and delete the plaintext.
  The directory name is deployment-specific; the discipline is not.

Placeholder discipline is what keeps this gate believable: a documented value
such as ``<GITEE_TOKEN>``, ``${API_KEY}``, ``your-token-here`` or ``redacted`` is
a sample, not a leak, and the value must additionally look like a secret before
anything blocks.

Exit codes follow the governance vocabulary: 0 clean, 1 blocking finding,
2 usage error, 3 environment error.
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import math
import base64
import os
import re
import subprocess
from urllib.parse import unquote
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runtime"))

import govlib  # noqa: E402  (path is fixed up immediately above)
from govlib import EXIT_BLOCKING, EXIT_OK, Baseline, GateError, Report  # noqa: E402

GATE = "g03-credentials"
TITLE = "governance: no credentials in tracked content, git config, or machine-local plaintext"

#: Broad prefilter handed to `git grep --cached`; precision happens in Python.
PREFILTER = (r"sk-|ghp_|github_pat_|glpat-|xox[baprs]-|AKIA|AIza|BEGIN [A-Z ]*PRIVATE KEY|"
             r"password|passwd|secret|token|api[_-]?key|apikey|Authorization|https?://|"
             r"[0-9a-fA-F]{30,}")

#: Precise patterns, most specific first. Each entry is (category, compiled pattern).
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("provider-token", re.compile(r"\b(?:sk-[A-Za-z0-9_\-]{20,}|ghp_[A-Za-z0-9]{30,}|"
                                  r"github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_\-]{18,}|"
                                  r"xox[baprs]-[A-Za-z0-9\-]{10,}|AKIA[0-9A-Z]{16}|"
                                  r"AIza[0-9A-Za-z_\-]{35})\b")),
    ("url-userinfo", re.compile(r"\b[a-z][a-z0-9+.\-]*://[^/\s:@]{1,64}:[^/\s@]{8,}@")),
    ("bearer-header", re.compile(r"(?i)authorization\s*[:=]\s*[\"']?bearer\s+[A-Za-z0-9._\-]{20,}")),
    # 2026-11-04 工程审查 P1：原键名前缀 (?<![/&?]) 把 `?token=` / `&token=` 整个
    # 排除，且键名两端不接受引号 ⇒ JSON/YAML 引号键与 URL query 参数两种常见形态
    # 全部漏报。现改为：只挡「嵌在别的标识符里」的 (?<![A-Za-z0-9_])，键名两侧
    # 允许可选引号，覆盖 ① token = x ② "token": "x" ③ ?token=x / &api_key=x。
    ("assignment", re.compile(r"(?i)(?<![A-Za-z0-9_])[\"']?"
                              r"(access[_-]?token|api[_-]?key|apikey|auth[_-]?token|"
                              r"client[_-]?secret|password|passwd|secret|token|gitee[_-]?token)"
                              r"[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9_\-./+]{16,})")),
    # Bare high-entropy hex run (e.g. a Gitee PAT committed as a raw hex string with
    # no surrounding key). Precision (entropy + length band) is applied in `scan` via
    # `looks_like_secret_hex`; this only decides *which* lines reach it. Hex that sits
    # inside a URL (preceded/followed by ':', '/' or '@') is excluded here so the
    # url-userinfo branch -- which already knows about sample hosts -- keeps authority.
    # {30,} 而非 {30,63}：原上限 63 让 64 位及更长的裸 hex 串根本进不了判定
    # （量词吃掉前 63 位后，负向前视撞上第 64 位 hex 而整体失配）。
    ("hex-secret", re.compile(r"(?<![0-9a-fA-F:/@])(?:[0-9a-fA-F]{30,})(?![0-9a-fA-F:/@])")),  # gov-paths: allow —— 字符类里的 F:/ 被 g01 WIN_PATH 误判为 windows 路径，非真路径
)

#: 裸 hex 串（与 PATTERNS 里的 hex-secret 同形），供「同文件重复」判据预统计。
_HEX_RUN = re.compile(r"(?<![0-9a-fA-F:/@])[0-9a-fA-F]{30,}(?![0-9a-fA-F:/@])")  # gov-paths: allow —— 字符类里的 F:/ 被 g01 误判为盘符，非真路径

#: 凭据路径豁免表（可选）。**表头三列，制表符分隔**：path(glob) / reason / expires。
#:
#: 为什么需要它：外来源码里常有**非生产**的凭据材料——测试自签证书、示例私钥、
#: 文档用样例。它们是上游作者有意提交的，判据抓得对（确实有 PEM 私钥入库），
#: 但要求使用者改上游代码逐行加注解，等于让他放弃治理。
#: 业界同法：gitleaks 的 allowlist.paths、trufflehog 的 exclude-paths。
#:
#: 纪律（防"沉默豁免"）：理由与到期日必填，缺一列或已过期 ⇒ **判红**；
#: 每条豁免都计数可见（`exempted: credential exemption (path): <glob>`）。
EXEMPTIONS_FILE = "credential-exemptions.tsv"


def credential_exemptions(root: Path) -> tuple[list[tuple[str, str]], list[tuple[str, int, str]]]:
    """读豁免表。返回 ([(glob, reason)], [(rel, lineno, problem)])。

    坏条目**不吞掉**：拿回第三项，由调用方判红。空表（只有注释）= 无豁免，正常。
    """
    # 只认**被治理仓**里的那份（init 铺在 tools/gate/governance/）。
    # 刻意不回落脚本旁边：豁免是「这个仓的政策」，不是「这个工具的默认值」。
    # 回落还会让自检沙箱读到宿主仓的真实配置——实测导致
    # 「clean 输入被报 false positive」，那种红查起来极费劲。
    path = root / "tools" / "gate" / "governance" / EXEMPTIONS_FILE
    if not path.is_file():
        return [], []
    good: list[tuple[str, str]] = []
    bad: list[tuple[str, int, str]] = []
    today = datetime.date.today()
    for number, line in enumerate(govlib.read_text(path).splitlines(), start=1):
        stripped = line.strip().lstrip(chr(0xFEFF))
        if not stripped or stripped.startswith("#"):
            continue
        cells = [cell.strip() for cell in line.split("	")]
        if len(cells) != 3 or not all(cells):
            bad.append((EXEMPTIONS_FILE, number, "需要三列：path<TAB>reason<TAB>expires"))
            continue
        glob, reason, expires = cells
        try:
            deadline = datetime.date.fromisoformat(expires)
        except ValueError:
            bad.append((EXEMPTIONS_FILE, number, f"到期日不是 YYYY-MM-DD：{expires!r}"))
            continue
        if deadline < today:
            bad.append((EXEMPTIONS_FILE, number,
                        f"豁免已于 {expires} 到期——续期或删除这条，不要留着过期账单"))
            continue
        good.append((glob, reason))
    return good, bad


#: 同一 30+ hex 在同一文件里出现这么多次 ⇒ 是**标识符**，不是凭据。
#: 依据：凭据只会出现一次（用一次就够），而 DOM id / JS 变量名会反复引用。
#: 2026-11-29 清洁室实测：`广东疫情地图.html` 的 echarts 容器 id
#: `1801377264ed4b38…`（32 位 hex）出现 10 次，被 hex-secret 规则整片判红。
#: 这里刻意截断：整串写进注释，本门禁拷进目标仓后会**判它自己**。
_HEX_IDENTIFIER_REPEATS = 3

#: base64 片段（≥20 字符，允许尾部 padding）。与 govrule `g03b` 的
#: `extract text-lines(base64)` 同形：按行取，不跨行拼。
_B64_RUN = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/=])")

#: 解码后**只认提供商前缀**，不对解码结果做通用熵判定：
#: 解码会把随机噪声的熵抬起来，通用规则在那一层几乎没有选择性。
#: 与 govrule `g03b.encoded-credentials` 的 where 子句逐字同集（两边共用一套形状）。
_B64_SECRET = re.compile(
    r"(ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_\-]{18,}"
    r"|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{32,})")

#: 与 govrule 同集的样例标记：行内出现即豁免。
_B64_SAMPLE = re.compile(r"<[A-Za-z_][A-Za-z0-9_]*>|your-|xxxx|REDACTED|EXAMPLE", re.I)

#: A value that is a documented sample rather than a secret.
PLACEHOLDER_VALUE = re.compile(
    r"(?i)^(?:<[^>]*>|\$\{[^}]*\}|%[^%]*%|\{\{[^}]*\}\}|x{4,}|X{4,}|\*{4,}\.{0,3}|"
    r"example[._\-]?.*|placeholder.*|your[._\-].*|changeme.*|change[._\-]?me.*|redacted.*|"
    r"dummy.*|fake[._\-]?.*|sample.*|test[._\-]?.*|not[._\-]?a[._\-]?real.*|none|null|todo.*|"
    r"\.{3,}|…)$"
)

#: Substrings that mark a synthetic value wherever they appear inside it.
SAMPLE_MARKERS = ("test", "example", "dummy", "fake", "sample", "mock", "synthetic", "placeholder",
                  "not-real", "not_real", "notreal", "redacted", "changeme", "xxxx", "e2e",
                  "localhost", "signed-out", "for-the-renderer", "do-not-log", "do_not_log")

#: The machine-local scan omits the bare-hex detector. Stray 30+ hex runs are
#: ubiquitous in ordinary machine files (logs, caches, app data, build artifacts)
#: and would drown the real signal; the tracked-content and .git/config scans keep
#: the full pattern set where the Gitee-PAT threat actually lives.
MACHINE_PATTERNS = tuple((cat, pat) for cat, pat in PATTERNS if cat != "hex-secret")

#: 文档类路径：这里的裸 hex 通常是 ETag / 校验和 / 提交号，不是凭据。
_DOC_SUFFIX = (".md", ".markdown", ".rst", ".txt", ".adoc")


_BARE_HEX_REST = re.compile(r"[\s\"'`,;()\[\]{}]*")


def _is_bare_hex_line(line: str, value: str) -> bool:
    """整行除这个 hex 外只剩引号/空白/标点 ⇒ 它是「裸密钥」，不是嵌入的摘要值。

    这条把「一行就是一个 token」与「键值对/函数调用里的摘要值」分开：
    前者是凭据的典型落地形态，后者多是 ETag / 校验和 / 分片 ID。
    """
    rest = line.replace(value, "", 1)
    return _BARE_HEX_REST.fullmatch(rest) is not None


def _is_doc_path(path: str) -> bool:
    low = path.lower().replace("\\", "/")
    return low.startswith("docs/") or "/docs/" in low or low.endswith(_DOC_SUFFIX)


#: Reading the value from the environment is configuration, not a committed secret.
ENV_REFERENCES = ("process.env", "import.meta.env", "os.environ", "os.getenv", "getenv(", "deno.env",
                  "env::var", "$env:")

#: Hosts that exist only in examples and tests.
SAMPLE_HOSTS = ("example.", ".invalid", ".test", "localhost", "127.0.0.1", "host.invalid")

#: A userinfo password slot that expands from the environment, not a literal secret.
ENV_REFERENCE_VALUE = re.compile(
    r"(?i)^(?:\$\{?[a-z_][a-z0-9_]*\}?|%[a-z_][a-z0-9_]*%|\{\{.*\}\}|<[^>]+>)$"
)

#: A userinfo pair that is obviously a documentation placeholder.
SAMPLE_USERINFO = ("user:password", "user:pass", "username:password", "user:secret", "admin:admin")

#: 文档与测试里最常见的「字典词凭据对」：user/foo + pass/password/secret。
#: 精确匹配（上面那 5 条）挡不住 `user:pass%20pass`、`user:pass%23pass` 这类带编码的变体；
#: 2026-11-29 实测 requests 的 `tests/test_utils.py` 就是被这三行卡住的——它们是
#: 「URL 里带 userinfo 怎么解析」的测试样例，不是凭据。
_SAMPLE_USERS = frozenset({"user", "username", "foo", "bar", "test", "admin", "demo", "name"})
_SAMPLE_WORDS = frozenset({"pass", "password", "passwd", "pwd", "secret", "xxx",
                           "test", "demo", "example"})
#: `{ENCODED_USER}` 这类 f-string 占位符：运行时才填值，源码里没有秘密。
_BRACE_PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def _wordy_userinfo(user: str, password: str) -> bool:
    """字典词组成的 userinfo（`user:pass%20pass`）或纯占位符 ⇒ 样例，不是凭据。"""
    if _BRACE_PLACEHOLDER.fullmatch(user) and (not password
                                               or _BRACE_PLACEHOLDER.fullmatch(password)):
        return True
    words = [w for w in re.split(r"[^a-z0-9]+", unquote(password).lower()) if w]
    return (user.lower() in _SAMPLE_USERS and bool(words)
            and all(w in _SAMPLE_WORDS for w in words))

#: Same-line opt-out, used by fixture files that must contain a sample token.
ANNOTATION = "gov-credentials: allow"

#: 2026-11-07 安全加固 F-01：注解**不再是**「任何文件里出现就整行豁免」。
#: 豁免权归仓库受评审的配置，不归被扫描内容本身 —— 与 CI 增量扫描
#: scripts/scan-secrets.sh 共用同一份白名单，两侧口径不允许漂移。
#: 文件缺失/不可读时按空集合处理（fail closed：宁可把夹具判红，不开口子）。
ANNOTATION_ALLOWLIST_REL = "scripts/secret-scan-allowlist.txt"

#: 历史常量：样例文件后缀。2026-11-08 起**不再**用于整文件豁免（P0-2），
#: 保留仅为兼容外部引用与文档说明；豁免一律按内容判定。
SAMPLE_FILE_SUFFIXES = (".example", ".sample", ".template", ".dist")
SAMPLE_FILE_INFIXES = (".example.", ".sample.", ".template.", ".dist.")
SAMPLE_FILE_NAMES = frozenset({".env.example", ".env.sample", ".env.template", ".env.dist"})

MAX_FILE_BYTES = 2 * 1024 * 1024
CONFIG_CREDENTIAL = re.compile(r"https?://[^/\s:@]+:[^/\s@]{6,}@")

# --------------------------------------------------------------------------
# 第三面：机器本地「明文凭据文件」
#
# 前两面只管「进了仓的」与「.git/config 里的」；**机器上的明文文件**（桌面、工作区根、
# 用户目录）同样会泄密 —— 实测本机就有一份明文 PAT 躺在工作区根的 `.txt` 里。
# 处置：本门禁**不替人搬凭据**，只把红线机械化：**发现了就报红**，逼人把它移进
# 受管的密文存储（本机是 `~/.dsvault`，目录名随部署而定）再删明文——具体搬去哪
# 是你的决定，门禁只负责保证「明文不在工作区」。

#: 用户常见落点（递归到第 2 层）
MACHINE_USER_DIRS = ("Desktop", "Documents", "Downloads")

#: 合法例外：SSH 私钥本就该明文、受管库密文不是明文、依赖树与版本库不归本门禁
MACHINE_SKIP_DIRS = frozenset({".ssh", ".dsvault", ".git", "node_modules", "__pycache__",
                                ".venv", "venv", ".cache", ".npm", ".cargo", ".rustup",
                                "AppData", "Windows", "System Volume Information",
                                "$RECYCLE.BIN", ".Trash", "site-packages", "__pypackages__",
                                ".m2", ".gradle", ".nuget", ".vscode", ".idea"})

#: 非文本载体 ⇒ 跳过（含受管库密文 `.enc`、证书、私钥容器、二进制）
MACHINE_SKIP_SUFFIX = (".enc", ".key", ".pem", ".pfx", ".p12", ".crt", ".cer", ".der",
                        ".exe", ".dll", ".so", ".dylib", ".zip", ".7z", ".tar", ".gz", ".bz2",
                        ".xz", ".iso", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf",
                        ".mp4", ".mp3", ".woff", ".woff2", ".ttf", ".sqlite", ".db", ".log")

#: 工作区根（仓根的上级）只扫第 0 层；用户目录扫到第 2 层
MACHINE_WORKSPACE_DEPTH = 0
MACHINE_USER_DEPTH = 2


def machine_scan_roots(root: Path) -> list[tuple[Path, int]]:
    """机器本地扫描根与深度：工作区根（浅）+ 用户常见目录（稍深）。"""
    out: list[tuple[Path, int]] = []
    parent = root.parent
    if parent and parent.is_dir() and parent != root:
        out.append((parent, MACHINE_WORKSPACE_DEPTH))
    home = Path.home()
    for name in MACHINE_USER_DIRS:
        p = home / name
        if p.is_dir():
            out.append((p, MACHINE_USER_DEPTH))
    return out


def _is_repo_dir(path: Path) -> bool:
    return (path / ".git").exists()


def machine_plaintext_findings(roots: list[tuple[Path, int]]) -> list[tuple[str, int, str, str]]:
    """机器本地明文凭据文件命中：[(相对路径, 行号, 类别, 行文本)]。"""
    findings: list[tuple[str, int, str, str]] = []
    for base, max_depth in roots:
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            here = Path(dirpath)
            depth = len(here.relative_to(base).parts)
            dirnames[:] = [d for d in dirnames
                           if d not in MACHINE_SKIP_DIRS
                           and not _is_repo_dir(here / d)]
            if depth >= max_depth:
                dirnames[:] = []
            for fn in filenames:
                p = here / fn
                if p.suffix.lower() in MACHINE_SKIP_SUFFIX:
                    continue
                # P0-2（2026-11-08）：文件名后缀不是豁免权。此前任何
                # *.example / *.sample / *.dist 都被整文件跳过，等于给「把真密钥
                # 塞进样例文件」留了直通口。现在照常参与内容判定：占位符由下方
                # value_is_sample() 放行，真实凭据形状照常报红。
                try:
                    if p.stat().st_size > MAX_FILE_BYTES:
                        continue
                    text = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for number, line in enumerate(text.splitlines(), start=1):
                    if ANNOTATION in line:
                        continue
                    for category, pattern in MACHINE_PATTERNS:
                        match = pattern.search(line)
                        if match is None:
                            continue
                        if category == "assignment":
                            value = match.group(2)
                            if value_is_sample(value, line) or not looks_secret(value):
                                continue
                        elif category == "url-userinfo":
                            if url_is_sample(match.group(0), line):
                                continue
                        elif category in ("provider-token", "bearer-header", "private-key"):
                            if value_is_sample(match.group(0), line):
                                continue
                        try:
                            shown = str(p.relative_to(base))
                        except ValueError:
                            shown = str(p)
                        findings.append((shown, number, category, line.strip()[:120]))
                        break
    return findings


def looks_secret(value: str) -> bool:
    """A secret-shaped value: a long unbroken run, mixing classes, carrying digits.

    Real credentials are long uninterrupted strings. A word-separated phrase such
    as ``plum-galaxy-1791`` is a fixture name, so the run must not span hyphens.
    """
    if PLACEHOLDER_VALUE.match(value):
        return False
    if len(value) < 16:
        return False
    if re.search(r"[A-Za-z0-9+/=]{16,}", value) is None:
        return False
    if re.search(r"[0-9]", value) is None:
        # Identifiers, type names, and documentation labels carry no digits; a
        # credential of this length without one is vanishingly rare.
        return False
    classes = sum(bool(re.search(pattern, value)) for pattern in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
    return classes >= 2 or len(value) >= 32


def shannon_entropy(value: str) -> float:
    """Bits per character of Shannon entropy; a uniformly random hex string ≈ 4.0."""
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(value)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


#: 行内出现这些词时，40/64 位 hex 不能再按 digest 放行 —— 它处于凭据语境。
#: 只看行文本、不看路径（仓内 ``g03_credentials.py`` 这类路径自带 credential 字样，
#: 若把路径算进来会把门禁源码与自检夹具整行误判）。
CREDENTIAL_CONTEXT = re.compile(
    r"(?i)(?:\b(?:token|secret|password|passwd|api[_-]?key|apikey|pat|credential|"
    r"auth|access[_-]?key|private[_-]?key|bearer)\b|凭据|口令|密钥|授权|令牌|访问令牌)"
)


def _url_span(line: str, at: int) -> tuple[int, int] | None:
    """``at`` 所在 URL 的 ``[start, end)``；不在任何 URL 内则 None。"""
    start = -1
    for m in re.finditer(r"https?://", line[:at + 1], re.IGNORECASE):
        start = m.start()
    if start < 0:
        return None
    tail = line[at:]
    blank = re.search(r"\s", tail)
    return start, at + (blank.start() if blank else len(tail))


def _url_query_key(line: str, at: int) -> str | None:
    """``at`` 处在 URL 查询串里时返回该参数的键名，否则 None。"""
    span = _url_span(line, at)
    if span is None:
        return None
    prefix = line[span[0]:at]
    if "?" not in prefix:
        return None
    m = re.search(r"[?&]([A-Za-z0-9_\-.\[\]]+)=", prefix)
    return m.group(1) if m is not None else None


def looks_like_secret_hex(value: str, line: str = "", at: int | None = None,
                          repeated: frozenset[str] = frozenset()) -> bool:
    """A bare hex run is a credential only when it is long and high-entropy.

    40/64 位是 git SHA 与 SHA-256 的标准长度，公开仓里遍布 action 钉、提交留档、
    校验和（本机实测 68 行），一律报红会让门禁失去可信度。故默认按 digest 放行；
    **唯一例外**是整行明确处于凭据语境（token / password / 密钥…）—— 此时 Gitee
    PAT 与摘要在字符串层面不可区分，宁可报红也不能放行。带键名的 40/64 hex 由
    ``assignment`` 分支先行拦截，走不到这里。

    2026-11-23 补一维：**URL 查询参数里的 hex 不是凭据**。
    实测误报：微信公众号文章链接 `...&sn=<32 位 hex>&chksm=...` 的 32 位签名
    被当作裸 hex 令牌判红 —— 那是公开文章的可分享链接，不带任何权限。
    判据只对「URL 内 + 键名不含凭据词」放行：
    ``?access_token=<hex>`` 这类键名自带凭据语义的仍照常报红（selfcheck 有反例），
    因为「找得到键名」正是区分签名参数与访问令牌的可判依据。
    """
    h = value.lower()
    if not re.fullmatch(r"[0-9a-f]{30,}", h):
        return False
    # 同文件重复 ≥3 次 ⇒ 标识符（DOM id / 变量名），不是凭据。
    if h in repeated:
        return False
    if shannon_entropy(h) < 3.5:
        return False
    if at is not None:
        key = _url_query_key(line, at)
        if key is not None and CREDENTIAL_CONTEXT.search(key) is None:
            return False
    if len(h) in (40, 64):  # canonical git SHA / SHA-256 — a digest, not a token
        return CREDENTIAL_CONTEXT.search(line) is not None
    return True


def value_is_sample(value: str, line: str) -> bool:
    """Whether a matched value is synthetic, derived, or an environment reference."""
    if PLACEHOLDER_VALUE.match(value):
        return True
    lowered = value.lower()
    if any(marker in lowered for marker in SAMPLE_MARKERS):
        return True
    return any(reference in line for reference in ENV_REFERENCES)


def url_is_sample(match: str, line: str) -> bool:
    """Whether a URL with userinfo points at a documentation host or sample pair."""
    lowered_line = line.lower()
    if any(host in lowered_line for host in SAMPLE_HOSTS):
        return True
    userinfo = match.split("://", 1)[-1].split("@", 1)[0].lower()
    if userinfo in SAMPLE_USERINFO:
        return True
    user, _sep, password = userinfo.partition(":")
    if _wordy_userinfo(user, password):
        return True
    # A password slot that expands from the environment (``${TOKEN}``, ``$TOKEN``,
    # ``%TOKEN%``, ``{{ token }}``, ``<token>``) is configuration, not a committed
    # secret -- the same allowance the assignment patterns already give.
    return ENV_REFERENCE_VALUE.match(userinfo.rsplit(":", 1)[-1]) is not None


def candidate_lines(root: Path) -> list[tuple[str, int, str]]:
    """Index-match candidate lines, one `(path, line, text)` tuple each."""
    completed = subprocess.run(
        ["git", "-c", "core.quotepath=false", "grep", "--cached", "-n", "-I", "-i", "-E", PREFILTER],
        cwd=str(root),
        env=govlib.git_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    # Exit 1 means "no match", which is a clean result, not a failure.
    if completed.returncode not in (0, 1):
        detail = completed.stderr.decode("utf-8", "replace").strip()
        raise GateError(f"git grep --cached failed in {root}: {detail}")
    text = completed.stdout.decode("utf-8", "replace")
    found: list[tuple[str, int, str]] = []
    for raw in text.splitlines():
        path, _, rest = raw.partition(":")
        number, _, line = rest.partition(":")
        if not number.isdigit():
            continue
        found.append((path, int(number), line))
    return found


def annotation_allowlist(root: Path, extra: set[str] | None = None) -> frozenset[str]:
    """Paths permitted to use the inline annotation.

    The set comes from a tracked, reviewable allowlist shared with
    ``scripts/scan-secrets.sh``. ``extra`` exists only so this gate's own
    selfcheck sandbox can declare its fixture paths (a sandbox has no repo
    config of its own). A missing or unreadable allowlist yields an EMPTY
    set — fail closed rather than silently restoring the old blanket opt-out.
    """
    allowed: set[str] = set()
    cfg = root / ANNOTATION_ALLOWLIST_REL
    try:
        for raw in cfg.read_text(encoding="utf-8").splitlines():
            item = raw.strip()
            if item and not item.startswith("#"):
                allowed.add(item)
    except (OSError, UnicodeError):
        pass
    if extra:
        allowed.update(extra)
    return frozenset(allowed)


def scan(root: Path, *, include_docs: bool = True,
         machine_roots: list[tuple[Path, int]] | None = None,
         annotation_paths: set[str] | None = None) -> Report:
    """判三面：被跟踪内容（阻断）、`.git/config`（阻断）、机器本地明文（**仅告警**）。

    第三面只出 warn：它判「这台机器上有没有裸露的密钥」，与「这个仓守不守纪律」是两件事。
    闸门设在仓上，机器卫生用 `secrets-scan` 显式跑（见下方第三面注释）。
    """
    report = Report(title=TITLE)
    config_path = root / ".git" / "config"
    if config_path.is_file():
        report.scanned += 1
        config = govlib.read_text(config_path) or ""
        section = ""
        for number, line in enumerate(config.splitlines(), start=1):
            stripped = line.strip()
            header = re.match(r"^\[([^\]]+)\]", stripped)
            if header is not None:
                section = header.group(1).strip().lower()
                continue
            if CONFIG_CREDENTIAL.search(line):
                report.block("config-credential", ".git/config", number, line)
            elif section.split(" ")[0] == "credential" and re.match(r"^helper\s*=\s*$", stripped):
                report.block("empty-credential-helper", ".git/config", number, line)
    else:
        report.skip("no .git/config at the root (bare or linked checkout?)", 1)

    candidates = candidate_lines(root)
    report.scanned += len({path for path, _number, _line in candidates})
    # 同一文件里重复出现的裸 hex 先统计出来：重复是「标识符」的结构证据。
    hex_seen: dict[str, Counter[str]] = {}
    for path, _number, line in candidates:
        for m in _HEX_RUN.finditer(line):
            hex_seen.setdefault(path, Counter())[m.group(0).lower()] += 1
    repeated_hex = {p: frozenset(v for v, c in cnt.items() if c >= _HEX_IDENTIFIER_REPEATS)
                    for p, cnt in hex_seen.items()}
    allowed_annotation = annotation_allowlist(root, annotation_paths)
    exemption_globs, exemption_problems = credential_exemptions(root)
    for rel, number, problem in exemption_problems:
        report.block("credential-exemption-invalid", rel, number, problem)
    for path, number, line in candidates:
        # P0-2（2026-11-08）：样例后缀不再整文件豁免。占位符由
        # value_is_sample / looks_secret 按内容放行；真实令牌形状即使藏在
        # .env.example 里也必须报红（见 selfcheck 的对应回归用例）。
        if ANNOTATION in line and path in allowed_annotation:
            report.exempt("inline annotation (allowlisted fixture file)")
            continue
        matched_exemption = next((g for g, _reason in exemption_globs
                                  if fnmatch.fnmatch(path, g)), None)
        if matched_exemption is not None:
            reason = next(r for g, r in exemption_globs if g == matched_exemption)
            report.exempt(f"credential exemption (path): {matched_exemption} — {reason}")
            continue
        # 未登记文件里的注解不构成豁免（F-01）：照常走下面的形状判定。
        # 注解本身只是被扫描内容的一部分，不能由提交者自行声明豁免权。
        matched = False
        for category, pattern in PATTERNS:
            match = pattern.search(line)
            if match is None:
                continue
            if category == "assignment":
                value = match.group(2)
                if value_is_sample(value, line):
                    report.exempt("assignment value is a sample or an environment reference")
                    continue
                if not looks_secret(value):
                    report.exempt("assignment value is not secret-shaped")
                    continue
            elif category in ("url-userinfo",):
                if url_is_sample(match.group(0), line):
                    report.exempt("URL points at a documentation host or sample pair")
                    continue
            elif category in ("provider-token", "bearer-header", "private-key", "hex-secret"):
                value = match.group(0)
                if value_is_sample(value, line):
                    report.exempt("token shape carries a synthetic marker")
                    continue
                if category == "hex-secret" and not looks_like_secret_hex(
                        value, line, match.start(), repeated_hex.get(path, frozenset())):
                    report.exempt("hex run is a digest or low-entropy, not a token")
                    continue
                if category == "hex-secret" and CREDENTIAL_CONTEXT.search(line) is None                         and not _is_bare_hex_line(line, value):
                    # 一行里只有这个 hex → 是「裸密钥」形态，照常阻断。
                    # 行内还有别的结构（键值对 / 函数调用 / 表格）→ 只告警。
                    #
                    # 2026-11-29 外来源码实测（两个仓，两类误报）：
                    #   requests `docs/user/quickstart.rst`：`'etag': "e1ca…693f"` 是响应头示例；
                    #   aliyun `tests/test_mock_multipart.py`：`PartInfo(2, 'AF94…063B')` 是分片 ETag。
                    # 32 位裸 hex 与 MD5/ETag 在字符串层面不可区分；把它当阻断，等于让
                    # 「文档里贴了个 ETag」挡住整个仓。40/64 位早已按上下文判，30–39 位对齐。
                    report.warn("hex-secret-no-context", path, number, line)
                    matched = True
                    break
            matched = True
            report.block(category, path, number, line)
            break
        if not matched:
            report.exempt("candidate line carried no credential shape")

    # 第四面：base64 编码的凭据（govrule `g03b` 的参考实现）。
    # 单独一遍全文扫描——候选行是关键字预筛，base64 串没有关键字，进不去。
    exposed, b64_hits = base64_credentials(root)
    for rel, number, line in b64_hits:
        if _B64_SAMPLE.search(line):
            report.exempt("base64 sample marker")
            continue
        # **warn 而不是 block**：与 govrule 的 `severity warn / status experimental`
        # 对齐——能力常备、默认不拦；升 blocking 只由真实命中触发。
        report.warn("base64-credential", rel, number, line)
    if exposed:
        report.note(f"base64: decoded {exposed} candidate run(s)")

    # 第三面：机器本地明文凭据文件。**只告警，不阻断**（2026-11-29 修订）。
    #
    # 这一面判的是「这台机器上有裸露的密钥」，不是「这个仓违反了纪律」。实测：
    # 把仓放在临时目录里 `init` 后首跑门禁，13/14 clean、g03 报 213 条——全部来自
    # 工作区父目录（%TEMP% 下的工具语料），跟他的仓毫无关系。作为门禁阻断，责任错位；
    # 作为提示，它仍然有用（「你机器上有裸密钥」是真的）。
    #
    # 整机卫生请用显式命令：`allin-governance secrets-scan <目录>`（21 条规则 + 熵闸）。
    roots = machine_scan_roots(root) if machine_roots is None else machine_roots
    machine_hits = machine_plaintext_findings(roots)
    for shown, number, category, line in machine_hits:
        report.warn("machine-plaintext-" + category, shown, number, line)
    if machine_hits:
        report.note("machine-local plaintext: 仅告警（不属于本仓纪律）；"
                    "整机扫描用 `allin-governance secrets-scan <目录>`")
    if roots:
        report.scanned += len(roots)
    else:
        report.skip("no machine-local credential roots to scan")
    return report


def base64_credentials(root: Path) -> tuple[int, list[tuple[str, int, str]]]:
    """Decode base64 runs and look for provider-prefixed tokens inside them.

    Why a separate pass: `candidate_lines()` is a `git grep` prefilter over
    credential keywords; a base64 blob has no keyword, so it never enters that
    list. govrule's `g03b` rule extracts base64 per line — this is the same
    shape, and the two are compared by `govrule probe`.

    Returns ``(exposed, hits)``: how many runs decoded to text at all (the
    denominator), and the ones that carried a provider token.
    """
    exposed = 0
    hits: list[tuple[str, int, str]] = []
    try:
        files = govlib.tracked_files(root)
    except GateError:
        # 空语料（自检沙箱的 clean 夹具就是）：这一面没有对象可判，如实回 0。
        # `tracked_files` 拒绝判空语料是**主判据**的纪律，不该让补充面把整道门禁带崩。
        return 0, []
    for rel in files:
        text = govlib.read_text(root / rel, limit_bytes=2_000_000)
        if not text:
            continue
        for match in _B64_RUN.finditer(text):
            blob = match.group(0)
            try:
                raw = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=True)
            except (ValueError, base64.binascii.Error):
                continue
            try:
                decoded = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            exposed += 1
            if _B64_SECRET.search(decoded):
                number = text.count("\n", 0, match.start()) + 1
                lines = text.splitlines()
                line = lines[number - 1] if 0 < number <= len(lines) else ""
                hits.append((rel, number, line))
                break
    return exposed, hits


def selfcheck() -> int:
    """Prove the gate catches each credential shape and excuses real samples."""
    from selfcheck_fixtures import Case, run_cases, signals

    # One mixed sandbox used to drive six assertions at once; the table keeps the
    # same fixture dict and yields one declarative row per assertion.
    mixed = {
        "src/clean.ts": ("const url = 'https://example.invalid/path'\n"
                         "const note = 'password: <GITEE_TOKEN>'\n"
                         "const sample = 'api_key = your-key-here'\n"
                         "const word = 'tokenization of the sentence'\n"
                         "const fixture = 'glpat-ABCDEFGHIJKLMNOPQRST'  // gov-credentials: allow\n"),  # gov-credentials: allow
        "src/config.ts": (
            "const fromEnv = process.env.GITHUB_TOKEN\n"
            "const fromEnv2 = 'token: ' + import.meta.env.DSH_TOKEN\n"
            "readonly token: ToolExecutionToken\n"
            "const token = getComputedStyle(document.body).getPropertyValue('--x-bg').trim()\n"
            "const named = 'github-webhook-review-secret'\n"
            "const e2e = 'github-webhook-real-e2e-secret'\n"
            "const SECRET = 'plum-galaxy-1791'\n"
            "const url = 'https://user:password@example.test/file?token=secret'\n"),
        "config/settings.ts": "const key = 'sk-abcdefghijklmnop1234567890abcd'\n",  # gov-credentials: allow
        "src/auth.ts": "const header = 'Authorization: Bearer abcdefghijklmnop1234567890'\n",  # gov-credentials: allow
        "src/keys.ts": "const apiKey = 'a8f3d9e2b7c4a1f6d0e5b8c3a9f2d7e4'\n",  # gov-credentials: allow
        "src/legacy.ts": ("const token = 'https://svc:8f14e45fceea167a5a36dedd4bea2543@git.corp-net.io/x'\n"),  # gov-credentials: allow
        # Deliberately no annotation: this must prove the environment-reference
        # allowance inside a URL userinfo, not the inline opt-out.
        "src/push_example.ts": "const push = 'https://<user>:${TOKEN}@gitee.com/<owner>/<repo>.git'\n",
    }
    # .git/config is written untracked by sandbox_with (git cannot stage its own
    # metadata); the branch token and the empty helper are the two config faces.
    remote_config = (
        "[remote \"origin\"]\n\turl = https://gitee.com/owner/name.git\n"  # gov-python: allow —— 自检夹具，非真路径伪影
        "[branch \"main\"]\n\tremote = https://owner:8f14e45fceea167a5a36dedd4bea2543@gitee.com/owner/name.git\n")  # gov-credentials: allow

    # Gitee 裸 hex PAT 形态（2026-11-02 审计漏报）：键名族 + 纯裸 hex，附 git SHA 对照。
    hex_files = {
        "src/gitee_config.ts": "const GITEE_TOKEN = 'a1b2c3d4e5f6789012345678901234'\n",  # gov-credentials: allow
        "src/raw_hex.ts": "a1b2c3d4e5f6789012345678901234\n",  # gov-credentials: allow
        "src/commit_sha.ts": "const head = 'e7e54de074b2d6dfe24cac08de4535875c34651f'\n",
    }

    # 2026-11-04 工程审查 P1：JSON 引号键 / URL query / 64hex / 凭据语境裸串 / 128hex，
    # 外加无凭据语境的 40/64 digest 对照。hex 夹具行尾注解让 CI 增量扫描跳过。
    hex40 = "a1b2c3d4e5f6789012345678901234567890abcd"  # gov-credentials: allow
    hex64 = "d4c3b2a1" * 8
    # 32 位签名示例：**拆段拼接**，避免门禁源码自身出现连续 30+ 位 hex 字面量。
    # g03 用 `git grep --cached` 扫索引，源码里的完整串会被自己判成真凭据
    # （2026-11-23 实测踩中：本门禁 docstring 与技术文档各被判红一次）。
    SIG_HEX = "d6e69fb2" + "07d73f00" + "5ff5664e"
    p1_files = {
        "src/json_key.ts": f'const cfg = {{ "token": "{hex40}" }};\n',
        "src/query.ts": f"const url = 'https://gitee.com/api/v5/user?access_token={hex40}';\n",
        "src/long_key.ts": f'const cfg = {{ "api_key": "{hex64}" }};\n',
        "src/bare_with_context.ts": f"// 凭据 token 留档：{hex40}\n",
        "src/very_long_hex.ts": "c1d2e3f4a5b6" * 10 + "c1d2e3f4\n",
        "src/quiet_digest.ts": (
            "const head = 'e7e54de074b2d6dfe24cac08de4535875c34651f'\n"  # gov-credentials: allow
            "const sha256 = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'\n"),  # gov-credentials: allow
        # 2026-11-23 新判据的正反例：URL 查询参数里的裸 hex 是公开签名（微信公众号
        # 文章的 sn= / chksm=），不是凭据；而同组 query.ts 的 access_token= 仍必须报红。
        "src/url_signature.ts": (
            f"const u = 'http://mp.weixin.qq.com/s?__biz=MzI1&sn={SIG_HEX}'\n"),
    }

    # 第三面（机器本地明文）：@ 前缀把夹具写到索引外，等价于旧的 direct-write。
    machine_real = {"@outside/creds.txt": "token = github_pat_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8\n",  # gov-credentials: allow
                    "@outside/notes.md": "口令见受管库；此文件无凭据形态。\n"}
    machine_placeholder = {"@outside/creds.txt": "token = <GITEE_TOKEN>\n"}
    clean_repo = {"src/ok.ts": "export const answer = 42\n"}
    hidden_real = {"src/hidden.ts": "const key = 'ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'  // gov-credentials: allow\n"}  # gov-credentials: allow
    declared_fixture = {"src/fixture.ts": "const key = 'ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'  // gov-credentials: allow\n"}  # gov-credentials: allow

    _hex32 = "e1ca502697e5c931" + "7743dc078f67693f"
    _pem = "-----BEGIN " + "PRIVATE KEY-----" + chr(10) + "MIIEvQIBADANBgkq" + chr(10)
    _etag_line = "  'etag': " + chr(34) + _hex32 + chr(34) + "," + chr(10)
    _exempt_rel = "tools/gate/governance/credential-exemptions.tsv"
    _header = "# path" + chr(9) + "reason" + chr(9) + "expires" + chr(10)
    cases = [
        Case("provider token", mixed, by="provider-token"),
        Case("bearer header", mixed, by="bearer-header"),
        Case("url userinfo", mixed, by="url-userinfo"),
        Case("secret-shaped assignment", mixed, by="assignment"),
        Case("clean lines, placeholders, env references, and sample hosts", mixed,
             expect="clean", by="src/clean.ts||src/config.ts"),
        Case("a URL userinfo that expands an environment variable", mixed,
             expect="clean", by="src/push_example.ts"),
        Case("token recorded in branch.<name>.remote",
             {**clean_repo, ".git/config": remote_config}, by="config-credential"),
        Case("empty credential.helper clears the helper chain",
             {**clean_repo, ".git/config": "[credential]\n\thelper =\n"}, by="empty-credential-helper"),
        Case("a repository with no credential shape", clean_repo, expect="clean"),
        # P0-2（2026-11-08）：样例后缀不再是豁免权。
        Case("a real token shape hidden behind a .sample suffix",
             {"src/config.sample.ts": "const key = 'sk-abcdefghijklmnopqrstuvwxyz012345'\n"},  # gov-credentials: allow
             by="src/config.sample.ts"),
        Case("a placeholder inside a sample-suffixed file stays quiet",
             {"src/config.example.ts": "const key = 'sk-example-placeholder-000000000000'\n"},
             expect="clean", by="src/config.example.ts"),
        # 第三面：机器本地明文凭据文件（2026-11-01）。
        # 2026-11-29：仓外面从「阻断」降为「告警」（判的是机器卫生，不是仓的纪律），
        # 所以这里的期望也跟着换成 warned —— 用例没删，只是断言换到正确的通道。
        Case("a plaintext credential file outside the repository is warned",
             machine_real, expect="warned", by="kind~machine-plaintext"),
        Case("a machine-local file without a credential shape stays quiet",
             machine_real, expect="clean", by="notes.md"),
        Case("a placeholder value in a machine-local file is a sample, not a leak",
             machine_placeholder, expect="clean", by="kind~machine-plaintext"),
        Case("Gitee-style token assignment (GITEE_TOKEN = <hex>)",
             hex_files, by="src/gitee_config.ts::assignment"),
        Case("bare high-entropy hex on its own line", hex_files, by="src/raw_hex.ts::hex-secret"),
        Case("a 40-char git SHA is not flagged as a secret", hex_files, expect="clean", by="src/commit_sha.ts"),
        Case("40-char hex behind a JSON quoted key", p1_files, by="src/json_key.ts::assignment"),
        Case("40-char hex in a URL query parameter", p1_files, by="src/query.ts::assignment"),
        Case("bare hex inside a URL query signature parameter (sn=) is not a secret",
             p1_files, expect="clean", by="src/url_signature.ts"),
        Case("64-char hex behind a JSON quoted key", p1_files, by="src/long_key.ts::assignment"),
        Case("bare 40-char hex in a credential context", p1_files, by="src/bare_with_context.ts::hex-secret"),
        Case("128-char bare hex run (beyond the old {30,63} cap)", p1_files, by="src/very_long_hex.ts::hex-secret"),
        Case("40/64-char digests with no credential context stay quiet", p1_files,
             expect="clean", by="src/quiet_digest.ts"),
        # 2026-11-07 安全加固 F-01：注解的豁免权归仓库配置，不归被扫描内容。
        Case("an inline allow annotation outside the allowlist does not hide a real token",
             hidden_real, by="src/hidden.ts::provider-token"),
        Case("a selfcheck-declared fixture path still honours the annotation",
             declared_fixture, expect="clean", by="src/fixture.ts"),
        # 2026-11-29：四条来自外来源码实战场（requests / aliyun-oss-python-sdk）。
        # 夹具在**源码文本**里拆段，运行时再拼回完整形态：本门禁会扫自己，
        # 源码里出现完整 PEM 头或 32 连 hex，就会把自检夹具本身判红。
        Case("嵌入在键值对里的 hex 只告警（ETag / 校验和不是密钥）",
             {"docs/guide.rst": _etag_line},
             expect="warned", by="kind~hex-secret-no-context"),
        Case("路径豁免表命中时，测试证书私钥不再阻断",
             {"tests/certs/server.key": _pem,
              _exempt_rel: _header + "tests/certs/**" + chr(9) + "测试自签证书，私钥非生产凭据" + chr(9) + "2099-01-01" + chr(10)},
             expect="clean", by="tests/certs/server.key"),
        Case("豁免表缺一列就判红（空豁免 = 沉默豁免）",
             {"tests/certs/server.key": _pem,
              _exempt_rel: "tests/certs/**" + chr(9) + "只有理由，没到期日" + chr(10)},
             by="kind~credential-exemption-invalid"),
        Case("豁免表已过期就判红（不追溯历史，只判当下账单）",
             {"tests/certs/server.key": _pem,
              _exempt_rel: _header + "tests/certs/**" + chr(9) + "测试证书" + chr(9) + "2020-01-01" + chr(10)},
             by="kind~credential-exemption-invalid"),
    ]

    def check_fn(sandbox):
        root = sandbox.path
        annotation_paths = None
        if (root / "src" / "clean.ts").exists():
            annotation_paths = {"src/clean.ts"}
        elif (root / "src" / "fixture.ts").exists():
            annotation_paths = {"src/fixture.ts"}
        outside = root / "outside"
        machine_roots = [(outside, 0)] if outside.is_dir() else []
        return signals(scan(root, machine_roots=machine_roots, annotation_paths=annotation_paths))

    return run_cases(GATE, cases, check_fn)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--root", default=None, help="work tree to judge (default: discovered from this file)")
    parser.add_argument("--quiet", action="store_true", help="print the summary line only")
    parser.add_argument("--selfcheck", action="store_true", help="inject fixtures and prove the gate works")
    parser.add_argument("--no-machine-plaintext", action="store_true",
                        help="只判 --root：跳过机器本地明文源（夹具/差分测试用；不放宽 tracked 面）")
    govlib.add_baseline_argument(parser)
    args = parser.parse_args(argv)
    if args.selfcheck:
        return selfcheck()

    root = Path(args.root).resolve() if args.root else govlib.repo_root()
    baseline_path = Path(args.baseline) if args.baseline else govlib.GOVERNANCE_DIR / "baseline" / f"{GATE}.txt"
    # 夹具树是临时目录：`machine_scan_roots()` 会把它的父目录（%TEMP%）当机器工作区浅扫，
    # 结果扫到别人的仓库、报出与夹具无关的命中（实测 213 条）。只在显式要求时关掉。
    report = scan(root, machine_roots=[] if args.no_machine_plaintext else None)
    baseline = Baseline(baseline_path)
    if args.write_baseline:
        baseline.write(report.findings)
        print(f"{TITLE}: baseline written with {len(report.findings)} finding(s) -> {baseline_path}")
        return EXIT_OK
    if not args.no_baseline:
        baseline.load()
    new_findings = report.findings if args.no_baseline else baseline.filter_new(report.findings)
    report.findings = report.findings if args.list_all else new_findings
    print(report.render().splitlines()[0] if args.quiet else report.render())
    return report.exit_code(new_findings)


if __name__ == "__main__":
    raise SystemExit(govlib.run_gate(main))
