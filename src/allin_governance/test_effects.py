"""副作用扫描器（effects.py）的判据测试。

钉四个点，每个都对应一次实测踩坑：

1. **`urllib.parse` 不算联网**——按模块根名 `urllib` 判会把凭据门禁 g03 误标成联网。
2. **`str.replace` 不算写盘**——按方法名认 `replace` 曾让 16/20 条判据误报。
3. **自检/临时目录里的写盘单独计**——否则「判据有没有改工作树」永远答不了。
4. **读不懂就说读不懂**（`parse: false`），不把「没扫到」当「没有」。
"""

from __future__ import annotations

from ._gatesuite.effects import scan_source


def test_urllib_request_is_net_but_urllib_parse_is_not():
    assert scan_source("import urllib.request\n")["net"] is True
    assert scan_source("from urllib.parse import quote\n")["net"] is False


def test_str_replace_is_not_a_write():
    """实测：按方法名认 `replace` 会 16/20 误报——字符串替换是纯函数。"""
    src = "def f(s):\n    return s.replace('a', 'b')\n"
    assert scan_source(src)["write"] is False


def test_write_text_outside_selfcheck_is_a_tree_write():
    src = "def emit(p):\n    p.write_text('x')\n"
    result = scan_source(src)
    assert result["write"] is True
    assert result["write_in_selfcheck"] is False


def test_write_inside_selfcheck_is_sandbox_only():
    src = "def selfcheck():\n    p.write_text('x')\n"
    result = scan_source(src)
    assert result["write"] is False
    assert result["write_in_selfcheck"] is True


def test_write_inside_tempdir_function_is_sandbox_only():
    """函数自己建过临时目录 → 它写的是沙箱，不是工作树（g15 的 alias_capable 就是这种）。"""
    src = (
        "import tempfile, os\n"
        "def probe():\n"
        "    d = tempfile.mkdtemp()\n"
        "    os.makedirs(os.path.join(d, 'x'))\n"
    )
    result = scan_source(src)
    assert result["write"] is False
    assert result["write_in_selfcheck"] is True


def test_unparsable_source_reports_parse_false():
    result = scan_source("def broken(:\n")
    assert result["parse"] is False
    assert result["net"] is False and result["write"] is False
