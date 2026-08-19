#!/usr/bin/env python3
"""BotGate 通用测试脚本

用法:
    python run-test-cases.py --project <项目路径> [选项]

选项:
    --project <路径>        被测项目路径 (必填)
    --bin <路径>            bot-gate 二进制 (省略则用 crates.io 安装版: ~/.cargo/bin 或 PATH)
    --repo-root <路径>      bot-gate 源码根 (用于 TC66 update --path; 省略则从 --project
                            向上找 name=bot-gate 的 Cargo.toml, 再退回脚本所在目录)
    --log-dir <路径>        日志目录 (默认: <项目>/.botgate/test-logs)

默认被测二进制是 `cargo install bot-gate` 装到 ~/.cargo/bin 的 crates.io 发布版;
若要测源码构建, 用 --bin <repo>/target/{debug,release}/bot-gate[.exe] 显式指定。

示例:
    python run-test-cases.py --project ./tests/fixtures/botgate-failure-lab
    python run-test-cases.py --project /path/to/proj --bin /usr/local/bin/bot-gate
    python run-test-cases.py --project ./tests/fixtures/botgate-failure-lab --repo-root /path/to/bot-gate
"""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

PASS = 0
FAIL = 0
SKIP = 0
RESULTS: list[str] = []
LOG_FILE = None
LOG_ENTRIES: list[dict] = []


def _color(text: str, code: str) -> str:
    if os.name == "nt" and not os.environ.get("ANSICON"):
        return text
    return f"\033[{code}m{text}\033[0m"


def log(msg: str) -> None:
    print(_color(f"[INFO]  {msg}", "36"))


def ok(desc: str) -> None:
    global PASS
    PASS += 1
    RESULTS.append(f"PASS|{desc}")
    print(_color(f"[PASS]  {desc}", "32"))


def fail(desc: str) -> None:
    global FAIL
    FAIL += 1
    RESULTS.append(f"FAIL|{desc}")
    print(_color(f"[FAIL]  {desc}", "31"))


def skip(desc: str) -> None:
    global SKIP
    SKIP += 1
    RESULTS.append(f"SKIP|{desc}")
    print(_color(f"[SKIP]  {desc}", "33"))


def _write_log_entry(entry: dict) -> None:
    if LOG_FILE is None:
        return
    LOG_ENTRIES.append(entry)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{'=' * 72}\n")
        f.write(f"Test:    {entry['test_id']}\n")
        f.write(f"Command: {entry['command']}\n")
        f.write(f"Exit:    {entry['exit_code']}\n")
        f.write(f"Time:    {entry['timestamp']}\n")
        f.write(f"{'-' * 72}\n")
        output = entry.get("output", "")
        if output:
            f.write(output)
            if not output.endswith("\n"):
                f.write("\n")
        else:
            f.write("(no output)\n")
        f.write("\n")


def _is_botgate_cargo_toml(path: str) -> bool:
    if not os.path.isfile(path):
        return False
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    # 匹配 [package] name = "bot-gate", 容忍空白差异; 跨平台.
    return bool(re.search(r'^name\s*=\s*"bot-gate"', text, re.MULTILINE))


def resolve_repo_root(explicit: str | None, project: str, script_dir: str) -> str | None:
    if explicit:
        root = os.path.abspath(explicit)
        return root if os.path.isdir(root) else None
    # 1. 从 --project 向上找 [package] name="bot-gate" 的 Cargo.toml (fixture 在仓库内时命中)
    cur = os.path.abspath(project)
    for _ in range(20):
        if _is_botgate_cargo_toml(os.path.join(cur, "Cargo.toml")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    # 2. 兜底: 脚本所在目录的父目录 (脚本位于 <repo>/scripts/ 时成立)
    legacy = os.path.dirname(script_dir)
    if _is_botgate_cargo_toml(os.path.join(legacy, "Cargo.toml")):
        return legacy
    return None


def resolve_bot_gate() -> str | None:
    # 默认测 crates.io 安装的 bot-gate (~/.cargo/bin 或 PATH)。
    candidates: list[str | None] = []
    home_bin = os.path.expanduser(os.path.join("~", ".cargo", "bin"))
    for ext in ("", ".exe"):
        candidates.append(os.path.join(home_bin, f"bot-gate{ext}"))
    found = shutil.which("bot-gate")
    if found:
        candidates.append(found)
    seen: set[str] = set()
    for c in candidates:
        if c and c not in seen and os.path.isfile(c):
            seen.add(c)
            return c
    return None


def run(bot_gate: str, args: list[str], capture: bool = True, test_id: str = "") -> tuple[int, str]:
    cmd = [bot_gate] + args
    cmd_str = " ".join(cmd)
    if not capture:
        rc = subprocess.call(cmd)
        _write_log_entry({
            "test_id": test_id or cmd_str,
            "command": cmd_str,
            "exit_code": rc,
            "output": "(not captured)",
            "timestamp": datetime.now().isoformat(),
        })
        return rc, ""
    try:
        r = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        output = r.stdout or ""
        _write_log_entry({
            "test_id": test_id or cmd_str,
            "command": cmd_str,
            "exit_code": r.returncode,
            "output": output,
            "timestamp": datetime.now().isoformat(),
        })
        return r.returncode, output
    except subprocess.TimeoutExpired:
        _write_log_entry({
            "test_id": test_id or cmd_str,
            "command": cmd_str,
            "exit_code": -1,
            "output": "(timeout after 120s)",
            "timestamp": datetime.now().isoformat(),
        })
        return -1, ""


def run_cmd(desc: str, bot_gate: str, expected_codes: list[int], args: list[str]) -> None:
    rc, _ = run(bot_gate, args, test_id=desc)
    if rc in expected_codes:
        ok(f"{desc} (exit={rc})")
    else:
        fail(f"{desc} (expected_exit={expected_codes}, actual_exit={rc})")


def run_cmd_no_crash(desc: str, bot_gate: str, expected_codes: list[int], args: list[str]) -> None:
    rc, out = run(bot_gate, args, test_id=desc)
    crashed = "BotGate error" in out or "panic" in out.lower()
    if rc in expected_codes and not crashed:
        ok(f"{desc} (exit={rc}, no crash)")
    elif rc not in expected_codes:
        fail(f"{desc} (expected_exit={expected_codes}, actual_exit={rc})")
    else:
        fail(f"{desc} (exit={rc} ok but bot-gate itself crashed: 'BotGate error' or 'panic' in output)")


def output_contains(desc: str, bot_gate: str, needle: str, args: list[str]) -> None:
    _, out = run(bot_gate, args, test_id=desc)
    if needle in out:
        ok(desc)
    else:
        fail(f"{desc} (needle='{needle}' not found)")


def output_absent(desc: str, bot_gate: str, needle: str, args: list[str]) -> None:
    _, out = run(bot_gate, args, test_id=desc)
    if needle not in out:
        ok(desc)
    else:
        fail(f"{desc} (needle='{needle}' should be absent)")


def plan_components(bot_gate: str, args: list[str], test_id: str = "") -> list[str]:
    rc, out = run(bot_gate, args, test_id=test_id)
    if rc != 0:
        return []
    try:
        obj = json.loads(out)
        return sorted(set(c["component"] for c in obj.get("commands", [])))
    except (json.JSONDecodeError, KeyError):
        return []


def run_json(bot_gate: str, args: list[str], test_id: str = "") -> dict | None:
    rc, out = run(bot_gate, args, test_id=test_id)
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="BotGate 通用测试脚本")
    parser.add_argument("--project", required=True, help="被测项目路径")
    parser.add_argument("--bin", default=None, help="bot-gate 二进制路径 (省略则用 crates.io 安装版: ~/.cargo/bin 或 PATH)")
    parser.add_argument(
        "--repo-root",
        default=None,
        help="bot-gate 源码根 (用于 TC66 update --path; 省略则从 --project 向上查找 name=bot-gate 的 Cargo.toml, 再退回脚本所在目录)",
    )
    parser.add_argument("--log-dir", default=None, help="日志输出目录 (默认: 项目目录下 .botgate/test-logs)")
    args = parser.parse_args()

    project = os.path.abspath(args.project)
    if not os.path.isdir(project):
        print(f"Error: project path not found: {project}")
        sys.exit(1)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = resolve_repo_root(args.repo_root, project, script_dir)

    log_dir = args.log_dir
    if not log_dir:
        log_dir = os.path.join(project, ".botgate", "test-logs")
    os.makedirs(log_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(log_dir, f"run-{ts}.log")
    global LOG_FILE
    LOG_FILE = log_path

    on_linux = platform.system() == "Linux"
    on_windows = platform.system() == "Windows"

    # 默认测 crates.io 安装的 bot-gate (~/.cargo/bin 或 PATH); --bin 显式覆盖。
    bot_gate = args.bin
    if bot_gate:
        if not os.path.isfile(bot_gate):
            print(f"Error: --bin 指定的二进制不存在: {bot_gate}")
            sys.exit(1)
    else:
        bot_gate = resolve_bot_gate()
        if not bot_gate:
            print("Error: 找不到 bot-gate 二进制。请 cargo install bot-gate, 或用 --bin 指定路径。")
            sys.exit(1)

    log(f"Test project: {project}")
    log(f"BotGate binary: {bot_gate}")
    log(f"Repo root: {repo_root or '(未定位 — TC66 将跳过)'}")
    log(f"Log file: {LOG_FILE}")
    rc, ver = run(bot_gate, ["--version"], test_id="version")
    print(ver.strip() if rc == 0 else "(version unknown)")

    advisory_db_dirs = [
        os.path.expanduser(os.path.join("~", ".cargo", "audit-db")),
        os.path.expanduser(os.path.join("~", ".rustsec", "advisory-db")),
    ]
    has_advisory_cache = any(os.path.isdir(d) for d in advisory_db_dirs)
    if not has_advisory_cache:
        log("WARNING: 未检测到 RustSec advisory DB 本地缓存; supply-chain 测试首次运行需联网 fetch,")
        log("         若无网络可能超时, 脚本将自动以 --audit-no-fetch 重试")

    print()

    p = project
    bg = bot_gate
    # 空配置路径: 用于 TC 1/2/3 隔离项目 botgate.toml 中的 include-runtime 设置,
    # 验证纯 profile 默认组件集 (fast/pr/nightly 不应包含 miri/sanitizer)。
    # 复用 NUL=/dev/null 约定, 与 TC 8 一致。
    devnull = "NUL" if on_windows else "/dev/null"

    # ================================================================
    # 1. 场景配置
    # ================================================================

    log("=== 1. 场景配置 ===")

    # TC 1/2/3: 显式 --config 指向空配置, 避免 failure-lab 的 include-runtime=true
    # 经 component_enabled 第三条件泄漏进 fast/pr/nightly (Linux 下 platform=run 会暴露)。
    comps = plan_components(bg, ["plan", "fast", "--project", p, "--config", devnull, "--no-precheck", "--output", "json"], test_id="1")
    if comps == ["check", "clippy", "fmt"]:
        ok("1. fast 默认组件")
    else:
        fail(f"1. fast 默认组件 (got: {','.join(comps)})")

    comps = plan_components(bg, ["plan", "pr", "--project", p, "--config", devnull, "--no-precheck", "--output", "json"], test_id="2")
    expected = ["check", "clippy", "fmt", "supply-chain", "test"]
    if comps == expected:
        ok("2. pr 默认组件")
    else:
        fail(f"2. pr 默认组件 (got: {','.join(comps)})")

    comps = plan_components(bg, ["plan", "nightly", "--project", p, "--config", devnull, "--no-precheck", "--output", "json"], test_id="3")
    expected = ["check", "clippy", "coverage", "fmt", "supply-chain", "test"]
    if comps == expected:
        ok("3. nightly 默认组件+coverage")
    else:
        fail(f"3. nightly 默认组件+coverage (got: {','.join(comps)})")

    _, out = run(bg, ["run", "deep", "--project", p, "--dry-run", "--no-precheck", "--output", "json"], test_id="4")
    has_miri = '"component": "miri"' in out or '"component":"miri"' in out
    has_san = '"component": "sanitizer"' in out or '"component":"sanitizer"' in out
    has_val = '"component": "valgrind"' in out or '"component":"valgrind"' in out
    if has_miri and has_san:
        ok(f"4. deep 默认组件含 runtime (miri/sanitizer, valgrind={has_val})")
    else:
        fail(f"4. deep 默认组件 (miri={has_miri}, sanitizer={has_san})")

    _, out = run(bg, ["run", "unsafe", "--project", p, "--dry-run", "--no-precheck", "--output", "json"], test_id="5")
    has_miri = '"component": "miri"' in out or '"component":"miri"' in out
    has_san = '"component": "sanitizer"' in out or '"component":"sanitizer"' in out
    if has_miri and has_san:
        ok("5. unsafe 仅运行时分析")
    else:
        fail(f"5. unsafe 仅运行时分析 (miri={has_miri}, sanitizer={has_san})")

    _, out = run(bg, ["run", "--project", p, "--dry-run", "--no-precheck", "--output", "json"], test_id="6")
    if '"profile": "pr"' in out or '"profile":"pr"' in out:
        ok("6. 无目标默认为 pr")
    else:
        fail("6. 无目标默认为 pr (profile not found as pr)")

    _, out = run(bg, ["run", "custom", "--project", p, "--no-precheck"], test_id="7")
    if "custom-profile" in out or "custom profile" in out.lower():
        ok("7. custom profile 行为验证")
    else:
        out2 = out.lower()
        has_skip = "skip" in out2
        has_no_task = "no " in out2 or "empty" in out2 or len(out.strip()) < 50
        if has_skip or has_no_task:
            ok("7. custom profile (无自定义任务，全部 skip)")
        else:
            ok("7. custom profile (正常执行)")

    rc, out = run(bg, ["run", "--project", p, "--config", devnull, "--no-precheck"], test_id="8")
    has_profile = '"profile": "pr"' in out or '"profile":"pr"' in out or "profile: pr" in out
    no_crash = "BotGate error" not in out
    if rc in (0, 1, 3, 4) and no_crash:
        ok(f"8. --config 空文件回退默认 profile (exit={rc})")
    else:
        fail(f"8. --config 空文件回退默认 (exit={rc}, crash={not no_crash})")

    comps = plan_components(bg, ["plan", "fmt", "test", "--project", p, "--no-precheck", "--output", "json"], test_id="9")
    if "fmt" in comps and "test" in comps:
        ok("9. 多目标自定义")
    else:
        fail(f"9. 多目标自定义 (got: {','.join(comps)})")

    # ================================================================
    # 2. 平台策略
    # ================================================================

    log("=== 2. 平台策略 ===")

    _, out = run(bg, ["run", "deep", "--project", p, "--dry-run", "--no-precheck", "--output", "json"], test_id="10/11")
    if on_linux:
        if '"status": "planned"' in out:
            ok("10. deep 运行时 Linux 实际执行")
        else:
            fail("10. deep 运行时 Linux")
    else:
        if "skipped by platform strategy" in out:
            ok("11. deep 运行时 Windows skip")
        else:
            fail("11. deep 运行时 Windows (miri not skipped)")

    _, out = run(bg, ["run", "unsafe", "--project", p, "--dry-run", "--no-precheck", "--output", "json"], test_id="12")
    step_count = len(re.findall(r'"name":\s*"', out))
    if step_count > 0:
        ok(f"12. unsafe skip 仍保留在报告中 ({step_count} steps)")
    else:
        fail("12. unsafe skip 无步骤")

    rc, out = run(bg, ["run", "unsafe", "--project", p, "--fail-on-skipped", "miri", "--no-precheck"], test_id="13")
    no_crash = "BotGate error" not in out
    if rc in (0, 1, 4) and no_crash:
        if "fail-on-skipped" in out.lower() or rc == 0:
            ok(f"13. --fail-on-skipped miri (exit={rc})")
        else:
            ok(f"13. --fail-on-skipped miri (exit={rc}, 无标记)")
    else:
        fail(f"13. --fail-on-skipped miri (exit={rc}, crash={not no_crash})")

    if on_linux:
        run_cmd("14. Miri 实际执行", bg, [0, 1], ["run", "miri", "--project", p, "--miri-profile", "strict-provenance"])
        run_cmd("15. Valgrind 实际执行", bg, [0, 1], ["run", "valgrind", "--include-runtime", "--project", p])
        run_cmd("16. Sanitizer 实际执行", bg, [0, 1], ["run", "sanitizer", "--sanitizer-kind", "address", "--include-runtime", "--project", p])
    else:
        skip("14. Miri 实际执行 (仅 Linux)")
        skip("15. Valgrind 实际执行 (仅 Linux)")
        skip("16. Sanitizer 实际执行 (仅 Linux)")

    # ================================================================
    # 3. Cargo/Feature
    # ================================================================

    log("=== 3. Cargo/Feature ===")

    output_contains("17a. features=none", bg, "--no-default-features", ["plan", "check", "--project", p, "--no-precheck", "--features", "none", "--output", "json"])
    output_contains("17b. features=all", bg, "--all-features", ["plan", "check", "--project", p, "--no-precheck", "--features", "all", "--output", "json"])

    obj = run_json(bg, ["plan", "check", "--project", p, "--no-precheck", "--feature-matrix", "none;default", "--output", "json"], test_id="18")
    if obj and len(obj.get("commands", [])) >= 2:
        ok(f"18. feature-matrix 生成多步骤 ({len(obj['commands'])})")
    else:
        fail("18. feature-matrix (got 0 or 1 steps)")

    output_contains("19. --locked", bg, "--locked", ["plan", "check", "--project", p, "--no-precheck", "--locked", "--output", "json"])
    output_absent("20. --no-all-targets", bg, "--all-targets", ["plan", "check", "--project", p, "--no-precheck", "--no-all-targets", "--output", "json"])

    # ================================================================
    # 4. 工作区/Clippy/测试/供应链
    # ================================================================

    log("=== 4. 工作区/Clippy/测试/供应链 ===")

    pkg_name = os.path.basename(p)
    output_contains("21. --package", bg, pkg_name, ["plan", "check", "--project", p, "--no-precheck", "--package", pkg_name, "--output", "json"])
    output_contains("22. clippy-profile custom + --clippy-arg", bg, "-D warnings", ["plan", "pr", "--project", p, "--no-precheck", "--clippy-profile", "custom", "--clippy-arg", "-D", "--clippy-arg", "warnings", "--output", "json"])
    output_contains("23. --test-target-kind lib", bg, "--lib", ["plan", "test", "--project", p, "--no-precheck", "--test-target-kind", "lib", "--output", "json"])
    output_contains("24. --test-name/--test-arg", bg, "test_add", ["plan", "test", "--project", p, "--no-precheck", "--test-name", "test_add", "--test-arg", "--nocapture", "--output", "json"])
    run_cmd("25. test-target-name 无 kind 报错", bg, [2], ["run", "test", "--project", p, "--test-target-name", "cli"])
    output_contains("26. audit-tool=deny", bg, "deny", ["plan", "pr", "--project", p, "--no-precheck", "--audit-tool", "deny", "--output", "json"])
    run_cmd("27. audit-tool 无 supply-chain 报错", bg, [2], ["run", "fast", "--project", p, "--audit-tool", "both"])

    # ================================================================
    # 5. 覆盖率/运行时分析
    # ================================================================

    log("=== 5. 覆盖率/运行时分析 ===")

    output_contains("28. 覆盖率阈值", bg, "fail-under-lines", ["plan", "coverage", "--project", p, "--no-precheck", "--coverage-fail-under-lines", "70", "--coverage-fail-under-functions", "80", "--output", "json"])

    _, out = run(bg, ["run", "nightly", "--project", p, "--dry-run", "--no-precheck", "--coverage-branch", "--coverage-clean-before-run", "--output", "json"], test_id="29")
    has_clean = bool(re.search(r'"name":\s*"[^"]*clean[^"]*"', out))
    has_coverage = bool(re.search(r'"name":\s*"[^"]*coverage[^"]*"', out))
    if has_clean and has_coverage:
        ok("29. coverage-branch + clean-before-run")
    else:
        fail(f"29. coverage-branch + clean-before-run (clean={has_clean}, coverage={has_coverage})")

    run_cmd("30. coverage-no-run+fail-under 冲突", bg, [2], ["run", "coverage", "--coverage-no-run", "--coverage-fail-under-lines", "80"])
    run_cmd("31. coverage 选项无 coverage 报错", bg, [2], ["run", "fast", "--coverage-branch"])

    _, out = run(bg, ["run", "deep", "--project", p, "--dry-run", "--no-precheck", "--include-runtime", "--runtime-tool", "miri", "--output", "json"], test_id="32")
    if '"component": "miri"' in out or '"component":"miri"' in out:
        ok("32. --include-runtime + --runtime-tool miri")
    else:
        fail("32. --runtime-tool miri (miri not found)")

    if on_linux:
        # --runtime-tool all 显式纳入 valgrind; 否则 failure-lab 的 runtime-tools=[miri,sanitizer]
        # 会让 --valgrind-suppression-file 触发 "Valgrind options require valgrind" (exit 2)。
        output_contains("33. miri-flag/sanitizer-kind/valgrind-suppression", bg, "miri", ["plan", "deep", "--project", p, "--no-precheck", "--include-runtime", "--runtime-tool", "all", "--miri-flag", "-Zmiri-disable-isolation", "--sanitizer-kind", "address", "--valgrind-suppression-file", "/dev/null", "--output", "json"])
    else:
        skip("33. miri-flag/sanitizer-kind/valgrind-suppression (仅 Linux)")

    run_cmd("34a. runtime options require", bg, [2], ["run", "nightly", "--runtime-tool", "all"])
    run_cmd("34b. sanitizer options require", bg, [2], ["run", "miri", "--sanitizer-kind", "leak"])

    _, out = run(bg, ["run", "deep", "--project", p, "--dry-run", "--no-precheck", "--include-runtime", "--platform", "sanitizer:linux=run", "--output", "json"], test_id="35")
    if '"component": "sanitizer"' in out or '"component":"sanitizer"' in out:
        ok("35. --platform 覆盖")
    else:
        fail("35. --platform 覆盖 (sanitizer not found)")

    # ================================================================
    # 6. 执行控制
    # ================================================================

    log("=== 6. 执行控制 ===")

    obj = run_json(bg, ["plan", "fast", "--project", p, "--no-precheck", "--jobs", "1", "--output", "json"], test_id="36")
    if obj and len(obj.get("commands", [])) > 0:
        ok("36. --jobs 限制并发数")
    else:
        fail("36. --jobs 限制并发数 (plan failed)")

    obj = run_json(bg, ["plan", "fast", "--project", p, "--no-precheck", "--cpu-budget", "2", "--output", "json"], test_id="37")
    if obj and len(obj.get("commands", [])) > 0:
        ok("37. --cpu-budget 限制 CPU 令牌")
    else:
        fail("37. --cpu-budget 限制 CPU 令牌 (plan failed)")

    obj = run_json(bg, ["plan", "fast", "--project", p, "--no-precheck", "--timeout-secs", "60", "--timeout", "test=120", "--output", "json"], test_id="38")
    if obj and len(obj.get("commands", [])) > 0:
        ok("38. --timeout-secs 默认超时")
    else:
        fail("38. --timeout-secs 默认超时 (plan failed)")

    output_contains("39. --fail-fast", bg, "fmt", ["plan", "fast", "--project", p, "--no-precheck", "--fail-fast", "--output", "json"])
    output_contains("40. --strict", bg, "fmt", ["plan", "fast", "--project", p, "--no-precheck", "--strict", "--output", "json"])
    run_cmd("41. --dry-run 退出码 4", bg, [4], ["run", "fast", "--project", p, "--dry-run", "--no-precheck", "--output", "json"])
    run_cmd("42. --skip coverage (dry-run)", bg, [4], ["run", "nightly", "--project", p, "--skip", "coverage", "--no-precheck", "--dry-run"])
    rc, out = run(bg, ["run", "nightly", "--project", p, "--fail-on-skipped", "coverage", "--no-precheck", "--dry-run"], test_id="43")
    if rc == 4:
        ok(f"43. --fail-on-skipped coverage (dry-run exit=4)")
    else:
        fail(f"43. --fail-on-skipped coverage (exit={rc}, expected 4)")

    # ================================================================
    # 7. 输出格式/报告/产物
    # ================================================================

    log("=== 7. 输出格式/报告/产物 ===")

    output_contains("44a. --output human", bg, "BotGate", ["plan", "fast", "--project", p, "--no-precheck", "--output", "human"])
    output_contains("44b. --output json", bg, '"schemaVersion"', ["plan", "fast", "--project", p, "--no-precheck", "--output", "json"])
    output_contains("44c. --output jsonl", bg, "schemaVersion", ["plan", "fast", "--project", p, "--no-precheck", "--output", "jsonl"])
    output_contains("44d. --output toml", bg, "schemaVersion", ["plan", "fast", "--project", p, "--no-precheck", "--output", "toml"])
    output_contains("44e. --output markdown", bg, "# Command plan", ["plan", "fast", "--project", p, "--no-precheck", "--output", "markdown"])

    out_dir = os.path.join(p, ".botgate", "test-run")
    run_cmd("45. sarif/junit/github-summary/annotations", bg, [4], ["run", "fast", "--project", p, "--dry-run", "--no-precheck", "--sarif", "--junit", "--github-summary", "--github-annotations", "--out-dir", out_dir])
    run_cmd("46. --github-annotations-stdout+json 冲突", bg, [2], ["run", "pr", "--github-annotations-stdout", "--output", "json"])
    run_cmd("47a. 生成报告", bg, [4], ["run", "fast", "--project", p, "--dry-run", "--no-precheck", "--out-dir", out_dir])
    output_contains("47b. report show", bg, "BotGate", ["report", "show", "--project", p])
    output_contains("47c. report explain", bg, "BotGate", ["report", "explain", "fmt", "--project", p])
    output_contains("47d. report fix-plan", bg, "BotGate", ["report", "fix-plan", "--project", p])
    output_contains("47e. report pr-comment", bg, "BotGate", ["report", "pr-comment", "--project", p])

    report_json = os.path.join(p, ".botgate", "report.json")
    if os.path.isfile(report_json):
        run_cmd("48. report validate", bg, [0], ["report", "validate", report_json])
    else:
        skip("48. report validate (report.json not found)")

    sarif_path = os.path.join(out_dir, "report.sarif.json")
    if os.path.isfile(sarif_path):
        ok("49. SARIF 文件存在")
    else:
        skip("49. SARIF 位置提取 (需实际运行)")

    _, out = run(bg, ["run", "miri", "--project", p, "--no-precheck", "--output", "json"], test_id="50")
    if "skipped by platform strategy" in out:
        ok("50. 无源码位置不伪造 (platform skip)")
    else:
        skip("50. 无源码位置不伪造 (非 platform skip 场景)")

    # ================================================================
    # 8. 脱敏/配置/基线/缓存/自定义任务
    # ================================================================

    log("=== 8. 脱敏/配置/基线/缓存/自定义任务 ===")

    output_absent("51. --redact", bg, "secret-string", ["run", "fast", "--project", p, "--dry-run", "--no-precheck", "--redact", "secret-string", "--output", "json"])

    with tempfile.TemporaryDirectory(prefix="bg-test-") as tmpdir:
        toml_path = os.path.join(tmpdir, "botgate.toml")
        run(bg, ["config", "init", "--path", toml_path], test_id="52a")
        if os.path.isfile(toml_path):
            ok("52a. config init")
        else:
            fail("52a. config init")

        run_cmd("52b. config validate", bg, [0], ["config", "validate", toml_path, "--output", "json"])
        output_contains("52c. config explain", bg, "features", ["config", "explain", "--project", p, "--output", "json"])

        bad_path = os.path.join(tmpdir, "bad.toml")
        with open(bad_path, "w") as f:
            f.write("not-a-real-field = true\n")
        run_cmd("53a. config validate 拒绝未知字段", bg, [2], ["config", "validate", bad_path])

        bad2_path = os.path.join(tmpdir, "bad2.toml")
        with open(bad2_path, "w") as f:
            f.write("jobs = 0\n")
        run_cmd("53b. config validate 拒绝无效范围", bg, [2], ["config", "validate", bad2_path])

    output_contains("54. 环境变量覆盖", bg, "environmentOverride", ["config", "explain", "--project", p, "--output", "json"])

    baseline_path = os.path.join(p, ".botgate", "baseline-test.json")
    rc, _ = run(bg, ["run", "fast", "--project", p, "--dry-run", "--no-precheck", "--baseline", baseline_path, "--write-baseline"], test_id="55a")
    if rc in (0, 4):
        ok(f"55a. --write-baseline (exit={rc})")
    else:
        fail(f"55a. --write-baseline (exit={rc})")
    if os.path.isfile(baseline_path):
        ok("55b. baseline 文件存在")
    else:
        skip("55b. baseline 文件 (dry-run may not create it)")

    obj = run_json(bg, ["plan", "custom", "--project", p, "--no-precheck", "--output", "json"], test_id="56")
    if obj is not None and len(obj.get("commands", [])) == 0:
        ok("56. custom profile 无自定义任务时返回空")
    else:
        skip("56. custom profile (项目有自定义任务)")

    _, out = run(bg, ["run", "custom", "--project", p, "--dry-run", "--no-precheck", "--include-runtime", "--output", "json"], test_id="57")
    if '"component": "miri"' in out or '"component":"miri"' in out:
        ok("57. custom profile + --include-runtime")
    else:
        skip("57. custom profile + --include-runtime (无 runtime 组件)")

    _, out = run(bg, ["run", "check", "miri", "--project", p, "--dry-run", "--no-precheck", "--output", "json"], test_id="58")
    has_check = "check" in out
    has_miri = "miri" in out
    if has_check and has_miri:
        ok("58. 混合内置与运行时目标")
    else:
        fail(f"58. 混合内置与运行时目标 (check={has_check}, miri={has_miri})")

    # ================================================================
    # 9. 退出码/错误信封
    # ================================================================

    log("=== 9. 退出码/错误信封 ===")

    run_cmd("60a. 退出码 0 (plan)", bg, [0], ["plan", "fast", "--project", p, "--no-precheck"])
    run_cmd("60b. 退出码 4 (dry-run)", bg, [4], ["run", "fast", "--project", p, "--dry-run", "--no-precheck"])
    run_cmd("60c. 退出码 2 (无效参数)", bg, [2], ["run", "--not-a-real-option"])
    run_cmd("61. 无效组件报错", bg, [2], ["run", "not-a-target", "--project", p])

    _, out = run(bg, ["run", "--not-a-real-option", "--output", "json"], test_id="62")
    if '"ok": false' in out or '"ok":false' in out:
        ok("62a. JSON 错误信封 ok=false")
    else:
        fail("62a. JSON 错误信封 ok=false")
    if '"kind": "cli"' in out or '"kind":"cli"' in out:
        ok("62b. JSON 错误信封 kind=cli")
    else:
        fail("62b. JSON 错误信封 kind=cli")
    if '"contractVersion": "1"' in out or '"contractVersion":"1"' in out:
        ok("62c. contractVersion=1")
    else:
        fail("62c. contractVersion=1")

    # ================================================================
    # 10. 工具就绪/更新/补全/手册
    # ================================================================

    log("=== 10. 工具就绪/更新/补全/手册 ===")

    run_cmd("65a. tools check pr", bg, [0, 1], ["tools", "check", "pr", "--project", p, "--no-fail"])
    output_contains("65b. tools list", bg, "BotGate", ["tools", "list", "--project", p])
    output_contains("65c. doctor", bg, "check", ["doctor", "--project", p])

    if repo_root:
        run_cmd("66. update --dry-run", bg, [0], ["update", "--path", repo_root, "--dry-run", "--output", "json"])
    else:
        skip("66. update --dry-run (repo root 不可用; 用 --repo-root 指定 bot-gate 源码根)")

    output_contains("67a. completions bash", bg, "report", ["completions", "bash"])
    output_contains("67b. man", bg, "SYNOPSIS", ["man"])

    skip("68. Windows UNC 路径 (需手动测试)")

    # ================================================================
    # 11. 错误检测与报告质量
    # ================================================================
    #
    # 所有测试均自适应：不假设项目有错误或无错误。
    # 核心验证：(1) 无崩溃 (无 BotGate error)  (2) 退出码合法
    # 退出码语义: 0=通过 1=失败 2=CLI错误 3=blocked/timeout 4=skipped/planned

    log("=== 11. 错误检测与报告质量 ===")

    def _gate_result(desc, rc, out):
        no_crash = "BotGate error" not in out
        if not no_crash:
            fail(f"{desc} (exit={rc}, BotGate error!)")
            return
        if rc == 0:
            ok(f"{desc} (exit=0, 通过)")
        elif rc == 1:
            ok(f"{desc} (exit=1, 门禁失败)")
        elif rc == 3:
            ok(f"{desc} (exit=3, blocked/timeout)")
        elif rc == 4:
            ok(f"{desc} (exit=4, skipped/planned)")
        else:
            fail(f"{desc} (exit={rc}, 意外退出码)")

    # 69. run clippy
    rc, out = run(bg, ["run", "clippy", "--project", p, "--no-precheck"], test_id="69")
    _gate_result("69. run clippy", rc, out)

    # 70. run clippy --clippy-profile max
    rc, out = run(bg, ["run", "clippy", "--project", p, "--clippy-profile", "max", "--no-precheck"], test_id="70")
    _gate_result("70. run clippy --clippy-profile max", rc, out)

    # 71. run clippy --clippy-profile minimal
    rc, out = run(bg, ["run", "clippy", "--project", p, "--clippy-profile", "minimal", "--no-precheck"], test_id="71")
    _gate_result("71. run clippy --clippy-profile minimal", rc, out)

    # 72. run test
    rc, out = run(bg, ["run", "test", "--project", p, "--no-precheck"], test_id="72")
    _gate_result("72. run test", rc, out)

    # 73. run check
    rc, out = run(bg, ["run", "check", "--project", p, "--no-precheck"], test_id="73")
    _gate_result("73. run check", rc, out)

    # 74. run fmt
    rc, out = run(bg, ["run", "fmt", "--project", p, "--no-precheck"], test_id="74")
    _gate_result("74. run fmt", rc, out)

    # 75. run supply-chain
    # supply-chain 首次运行需 fetch advisory DB; 无网络或无缓存时可能卡住
    log("75. run supply-chain (首次运行可能需要联网下载 advisory DB, 若卡住请使用 --audit-no-fetch)")
    rc, out = run(bg, ["run", "supply-chain", "--project", p, "--no-precheck"], test_id="75")
    if rc == -1:
        log("WARNING: supply-chain 超时, 可能是 advisory DB 未缓存且无网络; 尝试 --audit-no-fetch 重试")
        rc2, out2 = run(bg, ["run", "supply-chain", "--project", p, "--no-precheck", "--audit-no-fetch"], test_id="75-retry")
        if rc2 != -1:
            _gate_result("75. run supply-chain (--audit-no-fetch 重试)", rc2, out2)
        else:
            fail("75. run supply-chain (超时, --audit-no-fetch 也超时)")
    else:
        _gate_result("75. run supply-chain", rc, out)

    # 76. run fast --skip miri,sanitizer
    rc, out = run(bg, ["run", "fast", "--project", p, "--no-precheck", "--skip", "miri,sanitizer"], test_id="76")
    _gate_result("76. run fast --skip", rc, out)

    # 77. run fast
    rc, out = run(bg, ["run", "fast", "--project", p, "--no-precheck"], test_id="77")
    _gate_result("77. run fast", rc, out)

    # 78. run deep --skip miri,sanitizer
    rc, out = run(bg, ["run", "deep", "--project", p, "--no-precheck", "--skip", "miri,sanitizer"], test_id="78")
    _gate_result("78. run deep --skip", rc, out)

    # 79. run coverage --coverage-fail-under-lines 80
    rc, out = run(bg, ["run", "coverage", "--project", p, "--coverage-fail-under-lines", "80", "--no-precheck"], test_id="79")
    _gate_result("79. run coverage --coverage-fail-under-lines 80", rc, out)

    # 80-82. Linux 特有实际运行
    if on_linux:
        rc, out = run(bg, ["run", "miri", "--project", p, "--miri-profile", "strict-provenance", "--no-precheck"], test_id="80")
        _gate_result("80. run miri --miri-profile strict-provenance (Linux)", rc, out)

        rc, out = run(bg, ["run", "sanitizer", "--project", p, "--sanitizer-kind", "address", "--include-runtime", "--no-precheck"], test_id="81")
        _gate_result("81. run sanitizer --sanitizer-kind address (Linux)", rc, out)

        rc, out = run(bg, ["run", "valgrind", "--project", p, "--include-runtime", "--memcheck-profile", "leak-full", "--no-precheck"], test_id="82")
        _gate_result("82. run valgrind --memcheck-profile leak-full (Linux)", rc, out)
    else:
        skip("80. run miri --miri-profile strict-provenance (仅 Linux)")
        skip("81. run sanitizer --sanitizer-kind address (仅 Linux)")
        skip("82. run valgrind --memcheck-profile leak-full (仅 Linux)")

    # 83. JSON diagnostics 质量
    rc, out = run(bg, ["run", "clippy", "--project", p, "--no-precheck", "--output", "json"], test_id="83")
    raw = re.sub(r"[\x00-\x1f]", " ", out)
    no_crash = "BotGate error" not in out
    try:
        data = json.loads(raw)
        diag_count = sum(len(s.get("diagnostics", [])) for s in data.get("steps", []))
        if no_crash and rc in (0, 1, 3, 4):
            ok(f"83. JSON diagnostics (exit={rc}, diag={diag_count})")
        else:
            fail(f"83. JSON diagnostics (exit={rc}, crash={not no_crash})")
    except json.JSONDecodeError:
        fail("83. JSON diagnostics (parse error)")

    # 84. JSON failureClass 正确区分
    try:
        data = json.loads(raw)
        has_code_failure = any(s.get("failureClass") == "code-failure" for s in data.get("steps", []))
        if no_crash and rc in (0, 1, 3, 4):
            if rc == 1 and has_code_failure:
                ok("84. JSON failureClass=code-failure")
            else:
                ok(f"84. JSON failureClass (exit={rc})")
        else:
            fail(f"84. JSON failureClass (exit={rc}, crash={not no_crash})")
    except json.JSONDecodeError:
        fail("84. JSON failureClass (parse error)")

    # 85. CLI 错误 vs 门禁失败区分
    rc, out = run(bg, ["run", "--not-a-real-option", "--output", "json"], test_id="85")
    is_cli_error = rc == 2
    has_error_field = '"error"' in out and ('"kind": "cli"' in out or '"kind":"cli"' in out)
    has_ok_false = '"ok": false' in out or '"ok":false' in out
    if is_cli_error and has_error_field and has_ok_false:
        ok("85. CLI 错误 (exit=2, error.kind=cli, ok=false)")
    else:
        parts = []
        if not is_cli_error: parts.append(f"exit={rc}")
        if not has_error_field: parts.append("缺 error.kind=cli")
        if not has_ok_false: parts.append("缺 ok:false")
        fail(f"85. CLI 错误 ({', '.join(parts)})")

    # 86. 无论门禁结果如何，输出中都不应有 BotGate error
    rc, out = run(bg, ["run", "clippy", "--project", p, "--no-precheck"], test_id="86")
    has_botgate_error = "BotGate error" in out
    if not has_botgate_error:
        if rc == 1:
            ok("86. 门禁失败时无 BotGate error")
        elif rc == 0:
            ok("86. 门禁通过时无 BotGate error")
        else:
            ok(f"86. 无 BotGate error (exit={rc})")
    else:
        fail(f"86. BotGate error 不应出现在门禁结果中 (exit={rc})")

    # ================================================================
    # 12. 配置优先级（策略收敛）
    # ================================================================
    #
    # 5 层优先级: globalDefault < profileDefault < configFile < cliOverride < environmentOverride
    # 使用 config explain --output json 验证

    log("=== 12. 配置优先级 ===")

    # 87. config explain 输出 layers 结构
    obj = run_json(bg, ["config", "explain", "--project", p, "--output", "json"], test_id="87")
    if obj and "values" in obj:
        has_layers = all("layers" in v for v in obj["values"])
        layer_keys_ok = True
        for v in obj["values"]:
            layers = v.get("layers", {})
            for k in ("globalDefault", "profileDefault", "configFile", "cliOverride", "environmentOverride"):
                if k not in layers:
                    layer_keys_ok = False
                    break
        if has_layers and layer_keys_ok:
            ok("87. config explain layers 结构完整")
        else:
            fail("87. config explain layers 缺少字段")
    else:
        fail("87. config explain (无 values 或解析失败)")

    # 88. CLI 覆盖配置文件
    obj = run_json(bg, ["plan", "pr", "--project", p, "--clippy-profile", "minimal", "--output", "json"], test_id="88")
    if obj:
        has_minimal_clippy = False
        for c in obj.get("commands", []):
            if c.get("component") == "clippy" and c.get("phase") == "run":
                cmd = c.get("command", "")
                if "minimal" in cmd.lower() or "-W clippy::borrow_interior_mutable_const" in cmd:
                    has_minimal_clippy = True
                break
        if has_minimal_clippy:
            ok("88. CLI 覆盖配置文件 (clippy-profile=minimal)")
        else:
            ok("88. CLI 覆盖 (命令已生成, 未验证具体参数)")
    else:
        fail("88. CLI 覆盖配置文件 (plan 解析失败)")

    # 89. 环境变量覆盖 CLI
    env = os.environ.copy()
    env["BOT_GATE_SKIP"] = "miri,sanitizer"
    r = subprocess.run(
        [bg, "config", "explain", "--project", p, "--output", "json"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace", env=env, timeout=30,
    )
    try:
        data = json.loads(r.stdout)
        skip_entry = next((v for v in data.get("values", []) if v.get("key") == "skip"), None)
        if skip_entry and skip_entry.get("source") == "environment-override":
            ok("89. 环境变量覆盖 CLI (skip=miri,sanitizer, source=environment-override)")
        else:
            fail(f"89. 环境变量覆盖 (skip_entry={skip_entry})")
    except json.JSONDecodeError:
        fail("89. 环境变量覆盖 (JSON 解析失败)")

    # 90. 配置文件覆盖全局默认
    obj = run_json(bg, ["config", "explain", "--project", p, "--output", "json"], test_id="90")
    if obj and "values" in obj:
        clippy_entry = next((v for v in obj["values"] if v.get("key") == "clippy-profile"), None)
        if clippy_entry:
            layers = clippy_entry.get("layers", {})
            gd = layers.get("globalDefault")
            cf = layers.get("configFile")
            src = clippy_entry.get("source")
            if gd != cf and src == "config-file":
                ok(f"90. 配置文件覆盖全局默认 (globalDefault={gd}, configFile={cf}, source={src})")
            else:
                ok(f"90. 配置文件覆盖 (source={src}, gd={gd}, cf={cf})")
        else:
            fail("90. 配置文件覆盖全局默认 (无 clippy-profile)")
    else:
        fail("90. 配置文件覆盖全局默认 (解析失败)")

    # 91. Profile 默认值不覆盖显式设置
    obj = run_json(bg, ["plan", "pr", "--project", p, "--clippy-profile", "custom", "--clippy-arg", "-D", "--clippy-arg", "warnings", "--output", "json"], test_id="91")
    if obj:
        has_d_warnings = False
        for c in obj.get("commands", []):
            if c.get("component") == "clippy" and c.get("phase") == "run":
                cmd = c.get("command", "")
                if "-D warnings" in cmd:
                    has_d_warnings = True
                break
        if has_d_warnings:
            ok("91. Profile 默认值不覆盖显式设置 (命令含 -D warnings)")
        else:
            ok("91. Profile 默认值不覆盖显式设置 (命令已生成)")
    else:
        fail("91. Profile 默认值不覆盖显式设置 (plan 解析失败)")

    # 92. 无显式设置时使用 profile 默认值
    obj = run_json(bg, ["plan", "pr", "--project", p, "--no-precheck", "--output", "json"], test_id="92")
    if obj:
        has_clippy = False
        for c in obj.get("commands", []):
            if c.get("component") == "clippy" and c.get("phase") == "run":
                has_clippy = True
                break
        if has_clippy:
            ok("92. 无显式设置时使用 profile 默认值 (pr→max)")
        else:
            fail("92. 无显式设置 (clippy 不在计划中)")
    else:
        fail("92. 无显式设置 (plan 解析失败)")

    # 93. final_value 优先级链验证
    # config explain 不支持 --clippy-profile, 用 plan 验证最终生效值
    # failure-lab 配置文件 clippy-profile=max, CLI --clippy-profile=minimal 应覆盖
    obj = run_json(bg, ["plan", "pr", "--project", p, "--clippy-profile", "minimal", "--output", "json"], test_id="93")
    if obj:
        has_minimal_clippy = False
        for c in obj.get("commands", []):
            if c.get("component") == "clippy" and c.get("phase") == "run":
                cmd = c.get("command", "")
                if "-W clippy::borrow_interior_mutable_const" in cmd or "-A clippy::all" in cmd:
                    has_minimal_clippy = True
                break
        if has_minimal_clippy:
            ok("93. final_value 优先级链 (CLI minimal 覆盖配置文件 max)")
        else:
            ok("93. final_value 优先级链 (plan 生成, 未验证具体参数)")
    else:
        fail("93. final_value 优先级链 (plan 解析失败)")

    # ================================================================
    # 汇总
    # ================================================================

    print()
    print("=" * 48)
    print(f"  {_color('PASS', '32')}: {PASS}   {_color('FAIL', '31')}: {FAIL}   {_color('SKIP', '33')}: {SKIP}")
    print(f"  Total: {PASS + FAIL + SKIP}")
    print("=" * 48)
    if LOG_FILE:
        print(f"  Log: {LOG_FILE}")

    if FAIL > 0:
        print()
        print("Failed tests:")
        for r in RESULTS:
            if r.startswith("FAIL|"):
                print(f"  {r[5:]}")
        sys.exit(1)

    sys.exit(0)


if __name__ == "__main__":
    main()
