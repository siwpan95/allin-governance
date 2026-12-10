import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check_tnt_redlines.py"


def run(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECKER), str(path)],
                          capture_output=True, text=True)


def test_clean_source_passes(tmp_path):
    good = tmp_path / "good.py"
    source = ("class Presence:\n"
              "    def __copy__(self):\n"
              "        raise RuntimeError('affine')\n"
              "    def __deepcopy__(self, memo):\n"
              "        raise RuntimeError('affine')\n"
              "def consume(x: 'Presence'):\n"
              "    return x\n")
    good.write_text(source, encoding="utf-8")
    result = run(good)
    assert result.returncode == 0, result.stdout


def test_amplify_and_promotion_are_loud(tmp_path):
    bad = tmp_path / "bad.py"
    source = ("class Presence:\n"
              "    def __copy__(self):\n"
              "        return self\n"
              "def promote(p: 'Proof') -> 'Presence':\n"
              "    return Presence()\n"
              "def use(c):\n"
              "    return c.amplify()\n")
    bad.write_text(source, encoding="utf-8")
    result = run(bad)
    assert result.returncode == 1
    assert "TNT001" in result.stdout
    assert "TNT002" in result.stdout
    assert "TNT003" in result.stdout


def test_parse_error_is_exit_two(tmp_path):
    broken = tmp_path / "broken.py"
    broken.write_text("def broken(:\n", encoding="utf-8")
    result = run(broken)
    assert result.returncode == 2
    assert "CHECK_ERROR" in result.stderr
