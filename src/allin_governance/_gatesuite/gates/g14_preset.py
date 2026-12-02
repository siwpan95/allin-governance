"""Gate g14 -- the governance preset stays mountable and stays honest.

The preset is the only artifact in this repository that a user *installs*, so its
structure is a contract:

* the governance block is present, ordered, and free of machine paths -- a drive
  letter inside it would follow every installation;
* the preset declares its own id (`allin`), so the factory `cordis`/`standard`
  presets remain available and a failed mount degrades instead of breaking a
  session;
* the plugin-name sequence equals the shipped preset's sequence, which turns
  "upstream reshaped the capability set" into a red gate instead of a surprise;
* every gate id the persona names exists in the registry, so the text cannot
  advertise a check that is not shipped;
* the in-repository files the persona tells the agent to read exist.

Exit codes follow the governance vocabulary: 0 clean, 1 blocking finding,
2 usage error, 3 environment error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runtime"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # _gatesuite：carriers 在这一层

import carriers  # noqa: E402  (path is fixed up immediately above)
import govlib  # noqa: E402  (path is fixed up immediately above)
from govlib import EXIT_BLOCKING, EXIT_OK, Report  # noqa: E402

GATE = "g14-preset"
TITLE = "governance: the preset stays mountable and honest"

# In allin the active governance preset is the cordis declarative carrier at
# preset/allin/allin.patch.yml (not a root-level governance/preset/ copy), and the
# preset that ships next to the gates is the one capability drift is judged against.
PRESET = "preset/allin/allin.patch.yml"
SHIPPED = "tools/gate/governance/preset/allin.patch.yml"

BEGIN = "<!-- GOVERNANCE:BEGIN -->"
END = "<!-- GOVERNANCE:END -->"
DRIVE_PATH = re.compile(r"[A-Za-z]:[\\/]")
PLUGIN_NAME = re.compile(r"^\s+name: '([^']+)'\s*$", re.MULTILINE)
GATE_ID = re.compile(r"`(g\d\d-[a-z-]+)`")
#: XJ380 的教训：关闭的功能必须让调用方察觉。preset 里任何 disabled: true
#: 都必须在同一行带 `# off_reason: ...`，否则能力被静默摘掉而没人知道。
DISABLED_LINE = re.compile(r"^\s*disabled:\s*(.+?)(?:\s+#\s*off_reason:\s*(\S.*))?$")
REQUIRED_REFERENCES = ("docs/INDEX.md", "docs/规范/SPEC-001-铁律.md", "docs/规范/SPEC-002-协作工作流程.md", "docs/事实源/机器分区索引.md")
REQUIRED_DECLARATIONS = ("- id: preset-allin", "name: '@deepseek-ai/dsh-agent-preset'", "id: allin", "order: 5")

#: Profile location probed for installed bundles: it lives outside the repository,
#: which is exactly why a repository move can break it without any in-repo gate noticing.
PROFILE_RELATIVE = ("profiles", "web")


def default_profile_dir() -> Path:
    """The active profile directory, derived from the environment, never hard-coded."""
    home = os.environ.get("DSH_HOME")
    base = Path(home) if home else Path(os.environ.get("USERPROFILE") or Path.home()) / ".dsh"
    return base.joinpath(*PROFILE_RELATIVE)


def profile_findings(profile: Path, report: Report) -> None:
    """Judge the profile's own bundle dependencies.

    A bundle installed with ``link:`` points at a directory elsewhere on disk; move
    or rename that directory and the link dangles, the plugin manager can no longer
    resolve the bundle, and a restarted DSH silently loses the preset. Nothing
    inside the repository can see that, so the probe reads the profile manifest.

    Only ``link:``/``file:`` dependencies are judged: the shipped ``@deepseek-ai/*``
    bundles resolve from the DSH installation rather than from the profile, and
    they are the installation's business, not a repository move's.
    """
    manifest = profile / "package.json"
    if not manifest.is_file():
        report.skip(f"profile manifest absent at {profile}", 1)
        return
    try:
        declaration = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        report.block("profile-manifest", str(manifest), 0, f"invalid JSON: {error}")
        return

    dependencies = declaration.get("dependencies", {}) or {}
    linked = {str(name): str(spec) for name, spec in dependencies.items()
              if isinstance(spec, str) and spec.startswith(("link:", "file:"))}
    bundles = declaration.get("dsh", {}).get("profile", {}).get("bundles", []) or []
    if not linked:
        report.skip("profile installs no local bundle; nothing a move could break", 1)
        return

    for name, spec in sorted(linked.items()):
        relative = spec.split(":", 1)[1]
        declared = Path(relative)
        target = declared if declared.is_absolute() else (profile / relative)
        if not target.exists():
            report.block("bundle-unresolved", spec, 0,
                         f"{name}: link target {target} does not exist "
                         "(the source directory was moved or renamed); re-run the plugin add")
            continue
        installed = profile / "node_modules" / name
        if not installed.exists():
            # Path.exists() follows symlinks, so a dangling link lands here too.
            report.block("bundle-unresolved", str(installed), 0,
                         f"{name}: not installed under the profile (dangling link or missing install)")
            continue
        package = installed / "package.json"
        if not package.is_file():
            report.block("bundle-unresolved", str(installed), 0, f"{name}: bundle has no package.json")
            continue
        try:
            meta = json.loads(package.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            report.block("profile-manifest", str(package), 0, f"invalid JSON: {error}")
            continue
        patch_relative = (meta.get("dsh", {}).get("bundle", {}) or {}).get("patch")
        if not patch_relative:
            report.exempt("bundle declares no patch")
            continue
        patch = installed / str(patch_relative)
        if not patch.is_file():
            report.block("bundle-patch-missing", str(patch), 0,
                         f"{name}: declares dsh.bundle.patch={patch_relative}, which does not exist")
            continue
        patch_text = govlib.read_text(patch) or ""
        if (BEGIN in patch_text) != (END in patch_text):
            report.block("bundle-markers", str(patch), 0, f"{name}: governance markers are unpaired in the patch")
            continue
        report.note(f"profile bundle {name} resolves to {installed} (patch {patch_relative})")

    for name in bundles:
        if str(name) not in linked:
            report.exempt("bundle resolved from the DSH installation, not the profile")


def plugin_names(text: str) -> list[str]:
    """The plugin-name sequence of a preset declaration, in order."""
    return PLUGIN_NAME.findall(text)


def scan(root: Path, registry_path: Path, profile: Path | None = None) -> Report:
    """Judge the preset against the shipped declaration, the registry, and the profile."""
    report = Report(title=TITLE)
    # 载体位置读声明（`tools/gate/carriers.yml`），不按约定猜 `../agent/...`。
    # 2026-12-01 之前是猜的：大脑迁移把 preset 搬去 agent 仓后，猜不中 → 这条判据
    # 从此全 skip（skip 不算 pass，但报表上看不出它在 skip）。改声明后，
    # 「找不到」的理由变成「声明的那个位置不存在」——才能区分「搬家」与「真没了」。
    #
    # 注意导入方式：本套件的门禁都被 g00 以 `python gates/x.py` 直接跑，
    # 没有包上下文。`from ..carriers import` 只在 `-m` 下成立，脚本模式会
    # ImportError —— 实测把 g14 的自检直接打断（g00 报「no SELFCHECK summary」）。
    # 所以沿用套件既有惯例：sys.path 注入 + 平铺导入。
    preset_path, why, entry = carriers.resolve(root, "preset-allin")
    label = (entry or {}).get("path") or PRESET
    if preset_path is None or not preset_path.is_file():
        detail = why or f"声明的载体不存在：{label}（owner={(entry or {}).get('owner', '?')}）"
        report.skip(f"preset-missing: {detail}")
        return report
    text = govlib.read_text(preset_path) or ""
    report.scanned += 1

    for declaration in REQUIRED_DECLARATIONS:
        if declaration not in text:
            report.block("declaration", label, 0, f"missing declaration: {declaration}")

    for number, line in enumerate(text.splitlines(), start=1):
        m = DISABLED_LINE.match(line)
        if not m or str(m.group(1) or "").strip().lower() not in ("true", "yes"):
            continue
        if not (m.group(2) or "").strip():
            report.block("disabled-opaque", label, number,
                         "disabled: true 必须在同一行带 # off_reason: <理由>，关闭要可见")

    if BEGIN not in text or END not in text:
        report.block("markers", label, 0, "the governance block markers are not both present")
        return report
    if text.index(BEGIN) > text.index(END):
        report.block("markers", label, 0, "the governance markers are out of order")
        return report
    block = text.split(BEGIN, 1)[1].split(END, 1)[0]

    for number, line in enumerate(block.splitlines(), start=1):
        if DRIVE_PATH.search(line):
            report.block("machine-path", label, number, line)

    for reference in REQUIRED_REFERENCES:
        # The allin preset names each reference inside the governance block as
        # `<仓根>/docs/...`, so match the bare path fragment (not a backtick-wrapped
        # token) and then confirm the file exists on disk.
        if reference not in block:
            report.block("reference-text", label, 0, f"the persona no longer names {reference}")
        elif not (root / reference).is_file():
            report.block("reference-missing", label, 0, f"{reference} is named but does not exist")

    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    registered = {str(entry.get("id")) for entry in registry.get("gates", []) if isinstance(entry, dict)}
    for identifier in sorted(set(GATE_ID.findall(block))):
        if identifier not in registered:
            report.block("unknown-gate", label, 0, f"the persona names {identifier}, which is not registered")

    # 参照份（shipped）同样走声明：它随能力层出厂，位置也搬过家。
    shipped_path, shipped_why, shipped_entry = carriers.resolve(root, "preset-allin-shipped")
    if shipped_path is None or not shipped_path.is_file():
        report.skip("shipped preset not present; capability drift unchecked"
                    + ("" if not shipped_why else f"（{shipped_why}）"), 1)
        if profile is not None:
            profile_findings(profile, report)
        return report
    shipped_label = (shipped_entry or {}).get("path") or SHIPPED
    shipped = plugin_names(govlib.read_text(shipped_path) or "")
    current = plugin_names(text)
    if not shipped or not current:
        report.skip("no plugin names extracted; drift unchecked", 1)
    elif shipped != current:
        report.block("capability-drift", label, 0,
                     f"plugin sequence differs from the shipped preset ({len(current)} vs {len(shipped)} entries); "
                     "replay the patch as documented in governance/preset/README.md")
    else:
        report.exempt("plugin sequence matches the shipped preset", 1)
    if profile is not None:
        profile_findings(profile, report)
    return report


def selfcheck() -> int:
    """Prove structural drift, missing markers, and machine paths are caught."""
    from selfcheck_fixtures import Case, run_cases, signals

    base = (
        "- insert:\n"
        "    - id: preset-allin\n"
        "      name: '@deepseek-ai/dsh-agent-preset'\n"
        "      config:\n"
        "        id: allin\n"
        "        order: 5\n"
        "        plugins:\n"
        "          - id: persona\n"
        "            name: '@deepseek-ai/dsh-persona'\n"
        "            config:\n"
        "              prefix: |-\n"
        "                base text\n"
        f"                {BEGIN}governance text naming `docs/INDEX.md`, `docs/规范/SPEC-001-铁律.md`, "
"`docs/规范/SPEC-002-协作工作流程.md`, `docs/事实源/机器分区索引.md` and `g00-meta`\n"
        f"                {END}\n"
        "          - id: agent-instructions\n"
        "            name: '@deepseek-ai/dsh-agent-instructions'\n"
    )
    registry = {"version": 1, "gates": [{"id": "g00-meta"}]}
    shipped = ("- insert:\n"
               "    - id: preset-cordis\n"
               "      name: '@deepseek-ai/dsh-agent-preset'\n"
               "      config:\n"
               "        id: cordis\n"
               "        order: 4\n"
               "        plugins:\n"
               "          - id: persona\n"
               "            name: '@deepseek-ai/dsh-persona'\n"
               "          - id: agent-instructions\n"
               "            name: '@deepseek-ai/dsh-agent-instructions'\n")

    def preset_files(preset_text: str) -> dict[str, str]:
        """A mountable in-repo preset, its referenced docs, the registry, and the shipped copy.

        2026-12-01：载体位置改读 `tools/gate/carriers.yml` 后，夹具必须一起给声明，
        否则判据在第一步就 skip —— 自检当时立刻抓到「注入的坏样本一条都没抓住」
        （caught 0）。夹具里的载体在本仓内，所以用 `scope: repo`。
        """
        carriers = (
            "version: 1\n"
            "carriers:\n"
            "  - id: preset-allin\n"
            "    owner: agent\n"
            "    scope: repo\n"
            "    path: preset/allin/allin.patch.yml\n"
            "    role: active\n"
            "  - id: preset-allin-shipped\n"
            "    owner: allin-governance\n"
            "    scope: repo\n"
            f"    path: {SHIPPED}\n"
            "    role: shipped\n"
        )
        return {
            "preset/allin/allin.patch.yml": preset_text,
            "docs/INDEX.md": "# index\n",
            "docs/规范/SPEC-001-铁律.md": "# spec\n",
            "docs/规范/SPEC-002-协作工作流程.md": "# spec\n",
            "docs/事实源/机器分区索引.md": "# facts\n",
            "tools/gate/governance/registry.json": json.dumps(registry),
            "tools/gate/carriers.yml": carriers,
            SHIPPED: shipped,
        }

    name = "mine-bundle"
    bundle_manifest = json.dumps({"name": name, "dsh": {"bundle": {"patch": "cordis.patch.yml"}}}) + "\n"
    ok_patch = f"{BEGIN}ok{END}\n"

    def profile_manifest(spec: str) -> str:
        """A profile package.json that links a local bundle."""
        return json.dumps({"name": "dsh-profile-web", "private": True,
                           "dependencies": {name: spec},
                           "dsh": {"profile": {"bundles": ["@deepseek-ai/dsh-base", name]}}}) + "\n"

    def profile_files(spec: str, patch: str | None) -> dict[str, str]:
        """A preset plus a profile whose ``spec`` link may or may not resolve."""
        files = preset_files(base)
        files["profile/package.json"] = profile_manifest(spec)
        files[f"profile/node_modules/{name}/package.json"] = bundle_manifest
        if patch is not None:
            files[f"profile/node_modules/{name}/cordis.patch.yml"] = patch
        # The link target lives outside the index, exactly as the old direct-write did.
        files[f"@elsewhere/{name}/package.json"] = bundle_manifest
        return files

    drifted = base.replace("          - id: agent-instructions\n"
                           "            name: '@deepseek-ai/dsh-agent-instructions'\n", "")
    silent_off = base.replace("          - id: agent-instructions\n"
                              "            name: '@deepseek-ai/dsh-agent-instructions'\n",
                              "          - id: agent-instructions\n"
                              "            name: '@deepseek-ai/dsh-agent-instructions'\n"
                              "            disabled: true\n")

    cases = [
        Case("a mountable preset that matches the shipped sequence", preset_files(base), expect="clean"),
        Case("a missing governance end marker", preset_files(base.replace(END, "")), by="markers"),
        Case("a machine path inside the governance block",
             preset_files(base.replace("governance text", "governance text in D:\\\\work")),  # gov-python: allow
             by="machine-path"),
        Case("a plugin sequence that no longer matches the shipped preset", preset_files(drifted),
             by="capability-drift"),
        Case("a plugin disabled without a visible reason", preset_files(silent_off),
             by="disabled-opaque"),
        Case("a persona naming an unregistered gate",
             preset_files(base.replace("`g00-meta`", "`g99-ghost`")), by="unknown-gate"),
        Case("a profile whose local bundle resolves",
             profile_files("link:../elsewhere", ok_patch), expect="clean"),
        Case("a link target that a move removed",
             profile_files("link:../removed-by-a-move", ok_patch), by="bundle-unresolved"),
        Case("a local bundle that is not installed under the profile",
             {**preset_files(base), "profile/package.json": json.dumps(
                 {"name": "dsh-profile-web", "dependencies": {name: "link:../elsewhere"},
                  "dsh": {"profile": {"bundles": [name]}}}) + "\n"},
             by="bundle-unresolved"),
        Case("a bundle whose declared patch is missing",
             profile_files("link:../elsewhere", None), by="bundle-patch-missing"),
        Case("a mounted patch with unpaired governance markers",
             profile_files("link:../elsewhere", f"{BEGIN}no end marker here\n"), by="bundle-markers"),
        Case("an absent profile is a counted skip, never a pass",
             {**preset_files(base), "@.probe-absent-profile": ""}, by="skip~profile manifest absent"),
    ]

    def check_fn(sandbox):
        root = sandbox.path
        registry_path = root / "tools/gate/governance/registry.json"
        # The absent-profile case marks itself so scan() probes a non-existent path;
        # a real profile dir is detected from its manifest.  Everything else scans
        # repository-only, exactly as the old per-case calls did.
        if (root / ".probe-absent-profile").exists():
            profile = root / "absent-profile"
        elif (root / "profile" / "package.json").is_file():
            profile = root / "profile"
        else:
            profile = None
        return signals(scan(root, registry_path, profile=profile))

    return run_cases(GATE, cases, check_fn)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--root", default=None, help="work tree to judge (default: discovered from this file)")
    parser.add_argument("--registry", default=None, help="registry file (default: governance/registry.json)")
    parser.add_argument("--profile", default=None,
                        help="DSH profile directory to probe for installed bundles "
                             "(default: $DSH_HOME/profiles/web, or the user profile's .dsh)")
    parser.add_argument("--no-profile", dest="profile_check", action="store_false",
                        help="skip the profile probe (repository-only judgment)")
    parser.add_argument("--quiet", action="store_true", help="print the summary line only")
    parser.add_argument("--selfcheck", action="store_true", help="inject fixtures and prove the gate works")
    govlib.add_baseline_argument(parser)
    args = parser.parse_args(argv)
    if args.selfcheck:
        return selfcheck()

    # The governance subtree lives at <root>/tools/gate/governance/, so the work
    # tree root is discovered by walking up to the git toplevel (layout-independent)
    # rather than assuming a fixed number of parent segments.
    root = Path(args.root).resolve() if args.root else govlib.repo_root()
    registry = Path(args.registry) if args.registry else govlib.GOVERNANCE_DIR / "registry.json"
    profile = None
    if args.profile_check:
        profile = Path(args.profile).resolve() if args.profile else default_profile_dir()
    report = scan(root, registry, profile=profile)
    print(report.render().splitlines()[0] if args.quiet else report.render())
    return report.exit_code()


if __name__ == "__main__":
    raise SystemExit(govlib.run_gate(main))
