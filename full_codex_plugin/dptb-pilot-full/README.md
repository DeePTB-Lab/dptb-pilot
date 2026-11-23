# DPTB Pilot Full

[中文使用说明](README_zh.md)

This is the serverless Codex edition of DPTB Pilot. It runs the calculation tools directly from the local Codex workspace and does not require a deployed MCP server, FastAPI backend, or independent LLM agent.

## Quick install (recommended)

On Windows, double-click [setup.bat](setup.bat) in this plugin directory. The workspace field is prefilled with the current working directory: edit it or press Enter, then confirm the displayed path. Next, paste an existing Python 3.11+ environment directory (Conda or venv) or the full path to `python.exe`. No environment activation or new environment is required.

The wizard checks dependencies, tools, and the local knowledge base; saves workspace configuration; and registers and installs the Codex plugin. Missing dependencies and knowledge-base downloads require an explicit choice. Bohrium configuration is optional. Existing profiles and settings are retained. The default workspace is the directory from which setup was launched; confirm it in the wizard. A new directory is created when configuration is saved, not during check-only mode.

From the repository root, you can also supply the environment directly:

```powershell
.\full_codex_plugin\dptb-pilot-full\setup.bat -PythonPath "C:\path\to\existing-env"
```

To check the environment without installing dependencies, saving configuration, or installing the plugin:

```powershell
.\full_codex_plugin\dptb-pilot-full\setup.bat -PythonPath "C:\path\to\existing-env" -CheckOnly -NonInteractive
```

Add `-Workspace "D:\research\my-project"` to choose another workspace. The normal setup report is written to `.dptb-pilot/setup-report.json`; check-only mode prints it in the terminal. Resolve any remaining issues reported by the wizard, then open the workspace in Codex and start a new chat:

> Use DPTB Pilot Full to check my environment and knowledge base, then help me plan my calculation.

The embedding model is downloaded from **ModelScope**, pinned to a fixed revision and verified by size and SHA-256. It is stored in the selected workspace under `.dptb-pilot/models/all-MiniLM-L6-v2/` and loaded locally for indexing and search. There is no fallback to the official Hugging Face download endpoints. DeePTB source material uses the project's GitHub repository by default; pass `-KnowledgeRepoUrl "https://your-mirror.example/DeePTB.git"` to use your own HTTPS Git mirror. The chosen URL is saved in `rag.knowledge_repo_url`. A compatible ModelScope API mirror can be set with `rag.model_endpoint`.

Keep the full repository in place. The wizard uses built-in Windows PowerShell; you do not need PowerShell 7 for this entry point. If the Codex CLI cannot be found, install a CLI that supports `codex plugin` and rerun, or supply `-CodexPath "C:\path\to\codex.exe"`.

For the full walkthrough, see the [Chinese guide](README_zh.md). Optional manual commands follow; set the script path to the retained repository and keep your terminal in the configured workspace.

## Remote profiles

Create a profile without storing a password in JSON:

```powershell
$PluginRoot = "C:\work\dptb-pilot\full_codex_plugin\dptb-pilot-full"
& "$PluginRoot\scripts\dptb.ps1" config profile upsert bohrium-main --input-json '{"type":"bohrium","username":"user@example.com","project_id":"123"}'
& "$PluginRoot\scripts\dptb.ps1" config profile select bohrium-main
```

The profile setup prompts for the password without echoing it and stores it in the operating-system credential store. Environment variables can be used as temporary overrides.

The profile uses the local DPDispatcher/Bohrium SDK directly. `runner start` launches a local, non-listening polling process for submitted jobs.

Remote submissions run in isolated child processes so independent jobs can be submitted concurrently without sharing a process working directory. Submission state contains a deterministic idempotency key and remains `submission_unknown` after an interrupted submit; the runtime never silently resubmits an uncertain job.

## Automatic continuation

Remote work now attaches to a persistent goal in the originating Codex thread. The skill uses `continuation begin --goal ...` and `continuation wait`; a non-blocking Stop hook hands off the turn. The local runner polls, retrieves artifacts and advances the approved DAG without model calls. Once the batch settles it resumes Codex once to analyze results and continue the authorized goal. Independent jobs in the same goal share one completion notification. The goal is only complete after Codex verifies results and calls `continuation complete`.

`continuation doctor` checks the native connection without model inference. The bridge prefers the existing daemon and falls back to Codex's bundled stdio runtime when the desktop package has no usable daemon. This does not deploy a DPTB backend, use a separate LLM provider, or open a listening port. The same persisted thread is resumed; desktop live refresh depends on the Codex version. A handoff may look like an ended turn in the UI. The plugin cannot keep one desktop turn open indefinitely; pure remote waiting is token-free, while subsequent analysis uses model tokens.

Open a new chat after updating the plugin so the skill and Stop hook are loaded. Use `continuation status` for recovery, `continuation pause --id ... --reason ...` to pause automatic continuation, and `continuation resume --id ...` from the originating chat to resume. Remote jobs are not cancelled by pausing the goal. A pending permission request stops headless continuation rather than bypassing approvals.

Goals, event delivery state and acknowledgements are stored in each session's `continuations/` and `wakeups/` directories. Summaries live in `files/continuations/`. A returned turn ID confirms a start; a CLI exit code alone does not. Ambiguous consumption is marked `delivery_unknown` and requires inspecting/acknowledging the original event instead of blindly resending. Runner restart does not repeat a completed notification or submit uncertain jobs again. After reboot, restart the runner in the original workspace. Set `continuation.enabled` to false to disable the feature, or `continuation.native_fallback` to false to require the daemon transport.

## State

Use `rag doctor` to test a separate 150-record, 384-dimensional Chroma database and query it again in another process. Windows defaults to Chroma's Python backend with exact search in its persisted-log buffer to avoid native HNSW access violations. This keeps embedding retrieval but costs more startup time and memory for large corpora. RAG operations run in subprocesses; native failures return a structured error with a diagnostic log path.

`rag rebuild` builds a new immutable generation under `.dptb-pilot/knowledge/`, verifies its chunk count and a fresh-process query, then publishes `rag.index_path`. Failed or interrupted builds never replace the active index, and the legacy repository index is retained.

Task state, workflow state, event logs, and artifacts are stored below `.dptb-pilot/sessions/<session_id>/` in the active workspace. Existing `codex_plugin/dptb-pilot` remains available as the MCP-backed edition.

Workflow commits start in `pending_approval`. Codex presents the plan and RAG review context, then calls `workflow approve --id ...` or `workflow reject --id ...` before execution. Plans with incomplete remote submission state require explicit reconciliation.


## Manual installation (alternative)

Use these steps only if you are not using the wizard. Run from the repository root and replace the example paths:

1. Install the repository dependencies into your existing Python environment:

   ```powershell
   & "C:\path\to\python.exe" -m pip install -e .
   ```

2. Create `.dptb-pilot/config.local.json` in the workspace. Set `python_path` to the interpreter and `repository_root` to the retained repository:

   ```json
   {
     "version": 1,
     "python_path": "C:/path/to/python.exe",
     "repository_root": "C:/work/dptb-pilot",
     "active_profile": "local",
     "profiles": {"local": {"type": "local"}},
     "workflow_mode": "auto"
   }
   ```

3. Register the bundled marketplace and install the plugin:

   ```powershell
   codex plugin marketplace add .\full_codex_plugin
   codex plugin add dptb-pilot-full@dptb-pilot-full-local
   codex plugin list --marketplace dptb-pilot-full-local
   ```

4. From your configured workspace, run the repository's `scripts/dptb.ps1` with `status`, `tool list`, and `rag search --query "DeePTB band structure inputs"`. Check individual tool availability and RAG errors, then open a new Codex chat.

The legacy `scripts/install.ps1 -Copy` option only copies plugin files. It does not configure Python, prepare the knowledge base, or register the plugin. Running `scripts/install.ps1` without `-Copy` now opens the setup wizard.
