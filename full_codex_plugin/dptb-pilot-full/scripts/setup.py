"""Interactive setup using the user's existing Python; no server or model agent."""
from __future__ import annotations

import argparse
import getpass
import importlib.metadata as metadata
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

MARKETPLACE = "dptb-pilot-full-local"
PLUGIN_NAME = "dptb-pilot-full"


def ask(message: str, default: bool = False, *, interactive: bool = True) -> bool:
    if not interactive:
        return False
    suffix = "[Y/n]" if default else "[y/N]"
    value = input(f"{message} {suffix} ").strip().lower()
    return value in {"y", "yes", "是", "好"} if value else default


def read_object(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"文件必须包含 JSON 对象：{path}")
    return value


def initialize(repo: Path, workspace: Path) -> dict[str, str]:
    plugin = repo / "full_codex_plugin" / PLUGIN_NAME
    for path in (repo, plugin):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    os.environ.update({
        "DPTB_PILOT_REPO_ROOT": str(repo),
        "DPTB_PILOT_WORKSPACE": str(workspace),
        "DPTB_PILOT_CONFIG": str(workspace / ".dptb-pilot" / "config.local.json"),
        "DPTB_PILOT_PYTHON": sys.executable,
        "DPTB_PILOT_LOCAL_MODE": "1",
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
    })
    os.environ["PYTHONPATH"] = os.pathsep.join([str(plugin), str(repo), os.environ.get("PYTHONPATH", "")])
    return os.environ.copy()


def dependency_report(repo: Path) -> dict[str, Any]:
    requirements = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    try:
        from packaging.requirements import Requirement
    except ImportError:
        try:
            from pip._vendor.packaging.requirements import Requirement
        except ImportError:
            Requirement = None
    missing, installed = [], []
    for raw in requirements:
        requirement = Requirement(raw) if Requirement else None
        if requirement and requirement.marker and not requirement.marker.evaluate():
            continue
        name = requirement.name if requirement else re.split(r"[<>=!~\[]", raw, 1)[0].strip()
        try:
            version = metadata.version(name)
            if requirement and version not in requirement.specifier:
                missing.append({"requirement": raw, "installed": version, "reason": "version"})
            else:
                installed.append({"name": name, "version": version})
        except metadata.PackageNotFoundError:
            missing.append({"requirement": raw, "reason": "missing"})
    return {"installed": installed, "missing": missing, "version_constraints_checked": Requirement is not None}


def install_dependencies(repo: Path) -> None:
    # Explicit opt-in only. Reuse this interpreter; never create or replace an environment.
    print("正在向所选环境安装仓库依赖，可能下载较大的包……", flush=True)
    result = subprocess.run([sys.executable, "-m", "pip", "install", "-e", str(repo)], cwd=repo)
    if result.returncode:
        raise RuntimeError("依赖安装未完成；请检查上面的 pip 输出，修复后重跑向导。")


def json_result(stdout: str) -> dict[str, Any]:
    # Some imported packages write banners before the CLI's JSON envelope.
    decoder = json.JSONDecoder()
    for match in re.finditer(r"(?m)^\s*\{", stdout):
        try:
            value, _ = decoder.raw_decode(stdout[match.start():].lstrip())
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and ("ok" in value or "installed" in value or "marketplaces" in value):
            return value
    raise RuntimeError("命令未返回可识别的 JSON。请在终端重试检查命令。")


def cli(repo: Path, env: dict[str, str], *args: str, timeout: int = 180) -> dict[str, Any]:
    result = subprocess.run([sys.executable, "-m", "runtime.cli", *args], cwd=repo,
                            env=env, text=True, encoding="utf-8", errors="replace",
                            capture_output=True, timeout=timeout)
    if result.returncode and not result.stdout.strip():
        code = result.returncode & 0xFFFFFFFF
        raise RuntimeError(f"CLI 进程异常退出：{result.returncode} (0x{code:08X}); {result.stderr[-1500:]}")
    payload = json_result(result.stdout)
    if result.returncode or not payload.get("ok"):
        raise RuntimeError(str(payload.get("error") or "CLI 检查失败"))
    return payload


def check_tools(repo: Path, env: dict[str, str]) -> dict[str, Any]:
    print("检查工具能否导入（首次加载可能需要一些时间）……", flush=True)
    try:
        data = cli(repo, env, "tool", "list")["data"]
        unavailable = [{"name": item["name"], "error": item.get("availability_error")} for item in data if not item.get("available")]
        return {"available": len(data) - len(unavailable), "total": len(data), "unavailable": unavailable}
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        return {"available": 0, "error": str(exc)}


def check_rag(repo: Path, env: dict[str, str]) -> dict[str, Any]:
    from runtime.rag_assets import model_complete, settings

    workspace = Path(env['DPTB_PILOT_WORKSPACE'])
    asset_config = settings(workspace, read_object(workspace / '.dptb-pilot' / 'config.local.json'))
    if not model_complete(Path(asset_config['embedding_model_path'])):
        return {"ready": False, "reason": "缺少本地 embedding 模型；可从 ModelScope 初始化", "model_path": asset_config['embedding_model_path']}
    try:
        cli(repo, env, 'rag', 'doctor', timeout=120)
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        return {"ready": False, "reason": f"Chroma 独立测试库检查失败：{exc}"}
    print("检查知识库离线检索和模型缓存……", flush=True)
    try:
        offline = {**env, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
        data = cli(repo, offline, "rag", "search", "--query", "DeePTB band structure inputs", "--n-results", "1")["data"]
        return {"ready": bool(data.get("results")) and not data.get("error"), "chunk_count": data.get('chunk_count'), "index_path": data.get('index_path'), "api_impl": data.get('api_impl'),
                "reason": data.get("error") or (None if data.get("results") else "知识库无检索结果")}
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        return {"ready": False, "reason": str(exc)}


def prepare_rag(repo: Path, env: dict[str, str]) -> None:
    from runtime.rag_assets import allowed_url, settings

    workspace = Path(env['DPTB_PILOT_WORKSPACE'])
    asset_config = settings(workspace, read_object(workspace / '.dptb-pilot' / 'config.local.json'))
    source = repo / "dptb_pilot" / "tools" / "data" / "deeptb_knowledge" / "repo" / "DeePTB"
    if not source.exists():
        git = shutil.which("git")
        if not git:
            raise RuntimeError("未找到 Git，无法获取默认知识库资料。安装 Git 后重跑向导。")
        source.parent.mkdir(parents=True, exist_ok=True)
        url = allowed_url(asset_config['knowledge_repo_url'])
        print(f"下载 DeePTB 资料：{url}", flush=True)
        subprocess.run([git, "clone", "--", url, str(source)], check=True, env=env)
    print(f"正在初始化知识库；模型源：{asset_config['model_endpoint']}（不回退到 Hugging Face 官方源）", flush=True)
    # Stream progress; do not keep a multi-hour indexing process behind a captured pipe.
    result = subprocess.run([sys.executable, "-m", "runtime.cli", "rag", "rebuild"], cwd=repo, env=env)
    if result.returncode:
        raise RuntimeError("知识库初始化失败；保留已有文件，可在修复网络或依赖后重跑。")


def save_workspace(repo: Path, workspace: Path) -> Path:
    from runtime.state import atomic_write_json, file_lock
    from runtime.rag_assets import settings

    config_path = workspace / ".dptb-pilot" / "config.local.json"
    with file_lock(config_path):
        value = read_object(config_path)  # Fail closed on damaged user configuration.
        value.setdefault("version", 1)
        value.setdefault("profiles", {"local": {"type": "local"}})
        if not isinstance(value["profiles"], dict):
            raise ValueError("已有配置的 profiles 必须是 JSON 对象。")
        value["profiles"].setdefault("local", {"type": "local"})
        value.setdefault("active_profile", "local")
        value.setdefault("workflow_mode", "auto")
        value.setdefault("strict_scientific_routing", True)
        value.setdefault("max_parallelism", 4)
        value.setdefault("poll_interval_seconds", 30)
        value.update({"python_path": sys.executable, "repository_root": str(repo)})
        if not isinstance(value.get('rag', {}), dict):
            raise ValueError('已有配置的 rag 必须是 JSON 对象。')
        rag = value.setdefault('rag', {})
        for key, default in settings(workspace, value).items():
            rag.setdefault(key, default)
        if os.getenv('DPTB_PILOT_KNOWLEDGE_REPO_URL'):
            from runtime.rag_assets import allowed_url
            rag['knowledge_repo_url'] = allowed_url(os.environ['DPTB_PILOT_KNOWLEDGE_REPO_URL'])
        # Preserve remote profiles and user settings; never copy passwords into a new config.
        secret_keys = {"password", "token", "access_key", "app_key", "secret", "api_key"}
        if any(secret_keys.intersection(profile) for profile in value["profiles"].values() if isinstance(profile, dict)):
            raise ValueError("已有配置含明文密钥，请先迁移到系统凭据库；向导未覆盖原配置。")
        if config_path.exists() and read_object(config_path) != value:
            shutil.copy2(config_path, config_path.with_name(f"config.local.json.bak-{time.time_ns()}"))
        atomic_write_json(config_path, value)
    return config_path


def find_codex(explicit: str | None = None) -> str | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"找不到 Codex CLI：{path}")
        return str(path.resolve())
    command = shutil.which("codex.exe") or shutil.which("codex")
    if command:
        return command
    app_root = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "OpenAI" / "Codex" / "bin"
    candidates = sorted(app_root.glob("*/codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
    return str(candidates[0]) if candidates else None


def codex_command(executable: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    command = [executable, *args]
    if os.name == "nt" and Path(executable).suffix.lower() in {".cmd", ".bat", ".ps1"}:
        # Do not concatenate workspace paths into cmd.exe code (spaces, &, %, Unicode).
        env["DPTB_SETUP_CODEX"] = executable
        env["DPTB_SETUP_ARGS"] = json.dumps(args)
        command = ["powershell.exe", "-NoProfile", "-Command",
                   "$cliArgs = @(ConvertFrom-Json $env:DPTB_SETUP_ARGS); & $env:DPTB_SETUP_CODEX @cliArgs; exit $LASTEXITCODE"]
    return subprocess.run(command, env=env, text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=120)


def install_codex(repo: Path, executable: str) -> dict[str, Any]:
    def run(args: list[str]) -> subprocess.CompletedProcess[str]:
        result = codex_command(executable, args)
        if result.returncode:
            raise RuntimeError(f"Codex 命令失败（退出码 {result.returncode}）：{result.stderr.strip()[-1200:]}")
        return result

    marketplace = repo / "full_codex_plugin"
    known = json_result(run(["plugin", "marketplace", "list", "--json"]).stdout).get("marketplaces", [])
    existing = next((item for item in known if item.get("name") == MARKETPLACE), None)
    if existing and Path(existing["root"]).resolve() != marketplace.resolve():
        raise RuntimeError("同名插件来源指向另一个仓库。请先在 Codex 中检查来源，向导未覆盖它。")
    if not existing:
        run(["plugin", "marketplace", "add", str(marketplace)])
    installed = json_result(run(["plugin", "list", "--marketplace", MARKETPLACE, "--json"]).stdout).get("installed", [])
    entry = next((item for item in installed if item.get("name") == PLUGIN_NAME), None)
    if not entry or not entry.get("installed") or not entry.get("enabled"):
        run(["plugin", "add", f"{PLUGIN_NAME}@{MARKETPLACE}"])
    verified = json_result(run(["plugin", "list", "--marketplace", MARKETPLACE, "--json"]).stdout).get("installed", [])
    entry = next((item for item in verified if item.get("name") == PLUGIN_NAME), None)
    if not entry or not entry.get("installed") or not entry.get("enabled"):
        raise RuntimeError("未确认插件已安装并启用，请在 Codex 插件列表中检查。")
    return {"installed": True, "enabled": True, "marketplace": MARKETPLACE}


def configure_bohrium() -> None:
    from runtime.config import get_secret, load_config, select_profile, upsert_profile

    current = load_config().get("profiles", {}).get("bohrium-main", {})
    profile = {**current, "type": "bohrium"}
    fields = [("username", "Bohrium 邮箱", ""), ("project_id", "项目 ID", ""),
              ("image_name", "计算镜像（需含所用科学软件）", ""), ("scass_type", "机型", ""),
              ("platform", "平台", "ali"), ("python_path", "远程 Python 命令", "python3")]
    for field, label, fallback in fields:
        default = str(current.get(field) or fallback)
        value = input(f"{label} [{default}]: ").strip() or default
        if not value:
            raise ValueError(f"{label} 不能为空，未保存此 profile。")
        profile[field] = value
    if not profile["project_id"].isdigit():
        raise ValueError("项目 ID 必须为数字。")
    secrets = {}
    if not get_secret("bohrium-main", "password") or ask("更新已保存的 Bohrium 密码？"):
        password = getpass.getpass("Bohrium 密码（不回显，仅保存到系统凭据库）: ")
        if not password:
            raise ValueError("密码未输入，未保存此 profile。")
        secrets["password"] = password
    profile.setdefault("resources", {"group_size": 1})
    upsert_profile("bohrium-main", profile, secrets)
    select_profile("bohrium-main")
    print("Bohrium 配置已保存。尚未提交任务或验证远程资源。")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="DPTB Pilot Full 本地安装向导")
    result.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[3])
    result.add_argument("--workspace", type=Path)
    result.add_argument("--check-only", action="store_true")
    result.add_argument("--non-interactive", action="store_true")
    result.add_argument("--install-dependencies", action="store_true")
    result.add_argument("--skip-codex", action="store_true")
    result.add_argument("--prepare-rag", action="store_true")
    result.add_argument("--codex-path")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    repo = args.repo_root.resolve()
    workspace = (args.workspace or Path.cwd()).resolve()
    if not (repo / "dptb_pilot" / "__init__.py").is_file():
        raise ValueError("请从完整仓库运行 setup.bat。")
    env = initialize(repo, workspace)
    interactive = not args.non_interactive and not args.check_only
    print(f"\n所选 Python：{sys.executable}\n工作区：{workspace}\n复用已有环境，不创建新环境。", flush=True)
    report: dict[str, Any] = {"version": 1, "python": sys.executable, "workspace": str(workspace), "check_only": args.check_only}
    deps = dependency_report(repo)
    if deps["missing"]:
        print("缺少或版本不匹配的依赖：")
        for item in deps["missing"]:
            print("  - " + item["requirement"] + (f"（当前 {item['installed']}）" if item.get("installed") else ""))
        if not args.check_only and (args.install_dependencies or ask("现在补装这些仓库依赖？可能下载较大的包。", interactive=interactive)):
            install_dependencies(repo)
            deps = dependency_report(repo)
    else:
        print("仓库依赖检查通过，无需重新安装。")
    report["dependencies"] = deps
    if not args.check_only:
        print(f"配置已保存：{save_workspace(repo, workspace)}")
    report["tools"] = check_tools(repo, env)
    print(f"可用工具：{report['tools'].get('available', 0)}/{report['tools'].get('total', '?')}")
    if report["tools"].get("unavailable"):
        print("部分工具需要额外的科学软件，详情将列入检查报告。")
    report["rag"] = check_rag(repo, env)
    if not report["rag"]["ready"] and not args.check_only:
        print("知识库尚未就绪：" + str(report["rag"].get("reason")))
        if args.prepare_rag or ask("现在准备资料/模型并构建新索引？验证成功后切换，旧索引保留。", interactive=interactive):
            try:
                prepare_rag(repo, env)
                report["rag"] = check_rag(repo, env)
            except Exception as exc:
                report["rag"] = {"ready": False, "reason": str(exc)}
    executable = find_codex(args.codex_path)
    report["codex"] = {"found": bool(executable), "installed": False, "skipped": args.skip_codex or args.check_only}
    if not args.check_only and not args.skip_codex:
        if executable:
            print("注册本地插件来源并检查 Codex 安装……", flush=True)
            try:
                report["codex"].update(install_codex(repo, executable))
            except Exception as exc:
                report["codex"]["error"] = str(exc)
        else:
            report["codex"]["error"] = "未找到支持插件的 Codex CLI。安装后重跑向导，或使用 -CodexPath 指定。"
    if interactive and ask("现在配置 Bohrium 远程计算？本地使用直接回车跳过。"):
        try:
            configure_bohrium()
        except Exception as exc:
            # Credentials are never included in the report or command arguments.
            print(f"Bohrium 配置未完成：{type(exc).__name__}。请检查输入和系统凭据库后重试。")
            report["bohrium"] = {"configured": False}
        else:
            report["bohrium"] = {"configured": True}
    issues = []
    if deps["missing"]:
        issues.append("仓库依赖仍有缺项或版本不匹配")
    if report["tools"].get("error") or not report["tools"].get("available") or report["tools"].get("unavailable"):
        issues.append("工具检查未通过")
    if not report["rag"]["ready"]:
        issues.append("知识库尚未就绪")
    if not args.check_only and not report["codex"].get("installed"):
        issues.append("Codex 插件安装尚未完成" + ("（本次跳过）" if args.skip_codex else ""))
    if report.get("bohrium", {}).get("configured") is False:
        issues.append("Bohrium 配置未完成")
    report["remaining"] = issues
    if not args.check_only:
        from runtime.state import atomic_write_json

        report_path = workspace / ".dptb-pilot" / "setup-report.json"
        atomic_write_json(report_path, report)
        print(f"检查报告：{report_path}")
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["codex"].get("error"):
        print(report["codex"]["error"])
    if issues:
        print("\n检查完成，尚需处理：" + "；".join(issues))
    else:
        print("\n检查通过。" if args.check_only else "\n安装和基础检查完成。")
    if not args.check_only:
        print(f"在 Codex 中打开 {workspace}，新建对话，然后发送：")
        print("请使用 DPTB Pilot Full 检查当前环境和知识库，再帮我制定计算方案。")
    return 2 if issues else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Exception, KeyboardInterrupt) as exc:
        print(f"\n安装未完成：{exc}", file=sys.stderr)
        raise SystemExit(1)
