# DPTB Pilot Full：安装与使用

推荐使用一键安装向导。已有 Python 环境时，只需提供环境目录，向导就会进入检查并引导完成配置。无需手写 JSON 或插件来源文件。

## 一键安装（推荐）

准备好完整的 `dptb-pilot` 仓库、Python 3.11+ 环境和可用的 Codex。然后：

1. 双击插件目录里的 [setup.bat](setup.bat)，即仓库中的 `full_codex_plugin\dptb-pilot-full\setup.bat`。
2. 在 `Workspace directory` 输入框中确认工作区。默认已填入启动脚本时的当前目录，可用方向键、Home/End、退格直接修改，或用 Ctrl+A 清空后粘贴新路径。回车后显示完整路径，再回车确认；输入 `n` 返回修改。新目录会在保存配置时自动创建。
3. 在 `Python environment` 提示后粘贴已有环境目录，按回车。支持 Conda、venv 环境目录，也支持完整的 `python.exe` 路径；不需要提前激活环境。如果显示的默认环境正确，直接回车。
4. 根据检查结果完成提示。依赖齐全时直接继续；缺少依赖时输入 `y` 同意补装。知识库未就绪时可选择从 ModelScope 下载模型并初始化；仅使用本地计算时，Bohrium 配置直接回车跳过。
5. 根据最后的结果处理未完成项，然后在 Codex 中打开显示的工作区，新建对话开始使用。

可以输入的 Python 路径示例：

```text
C:\Users\your-name\miniconda3\envs\dptb
C:\work\dptb-pilot\.venv
C:\work\dptb-pilot\.venv\Scripts\python.exe
```

向导自动完成环境检查、保存 Python 和仓库路径、生成工作区配置、注册本地插件来源，并安装及检查 Codex 插件。默认工作区是启动脚本时的当前目录（双击时通常是脚本所在文件夹），以确认界面为准；已有远程 profile 和其他设置会保留。它复用所选 Python，不创建新环境；缺少科学软件时会提示相应工具不可用。

默认使用 Windows 自带 PowerShell 启动，不需要另外安装 PowerShell 7，也不需要管理员权限。**后文手动传递 JSON 的命令建议使用 PowerShell 7.3+。**

### 已知环境目录，直接进入检查

在仓库根目录打开终端执行：

```powershell
# 使用这个环境进入正常安装向导，省去输入环境路径。
.\full_codex_plugin\dptb-pilot-full\setup.bat -PythonPath "C:\path\to\existing-env"

# 只检查环境、工具和知识库：不补装依赖、不保存配置、不安装插件。
.\full_codex_plugin\dptb-pilot-full\setup.bat -PythonPath "C:\path\to\existing-env" -CheckOnly -NonInteractive
```

如需将计算文件放在另一个工作区：

```powershell
.\full_codex_plugin\dptb-pilot-full\setup.bat -PythonPath "C:\path\to\existing-env" -Workspace "D:\research\my-project"
```

`-Workspace` 会作为输入框的预填值，仍可修改确认；增加 `-NonInteractive` 时直接使用指定路径，未指定则采用当前目录。仅检查模式不创建工作区目录。

### 模型和资料下载源

embedding 模型默认从 **ModelScope（魔搭）** 下载固定版本的 `AI-ModelScope/all-MiniLM-L6-v2`，保存到所选工作区的 `.dptb-pilot/models/all-MiniLM-L6-v2/`。下载校验文件大小和 SHA-256，成功文件可复用，失败文件不会作为完整模型使用。索引构建与检索只从该本地目录加载，**不会回退到 Hugging Face 官方源**。

DeePTB 源码资料默认来自项目 GitHub 仓库，与模型下载分开；已有资料会复用。如果需要使用自己的可用 Git 镜像，可在启动时指定 HTTPS 仓库地址：

```powershell
.\full_codex_plugin\dptb-pilot-full\setup.bat -KnowledgeRepoUrl "https://your-mirror.example/DeePTB.git"
```

请将示例替换为可访问的 DeePTB 镜像地址。向导会保存选择到 `rag.knowledge_repo_url`。模型源可在配置的 `rag.model_endpoint` 中改成兼容 ModelScope 文件 API 的 HTTPS 镜像；失败时会报告错误，不自动切换至官方源。离线使用可将完整模型放到 `rag.embedding_model_path` 指定的目录后重跑检查。

正常安装模式的检查报告保存在该工作区的 `.dptb-pilot/setup-report.json`；仅检查模式在终端显示结果。看到“安装和基础检查完成”后即可开始；如果看到“尚需处理”，按报告处理依赖、知识库或插件安装问题，再运行向导。工具可用数量只表示导入检查结果，实际计算还需相应模型、输入文件和可执行程序。

缺少 Codex CLI 时，可先完成环境检查，安装支持 `codex plugin` 的 CLI 后重跑向导。若 CLI 已安装但未自动找到，可追加 `-CodexPath "C:\path\to\codex.exe"`。

向导已包含日常所需的默认配置；完成后可跳过文末的手动安装章节。

## 安装后开始使用

向导完成后，在 Codex 中打开向导显示的工作区并新建对话。日常使用以对话为主。你提供目标、输入文件和执行位置，由 Codex 查询工具、准备参数和生成计划。

### 先发送一条安装检查消息

使用向导完成配置后，可以直接发送：

> 请使用 DPTB Pilot Full 检查当前环境和知识库，再帮我制定计算方案。

若需要排查问题，也可以复制下面的话到 Codex，明确指定自己的仓库脚本路径：

> 请使用 DPTB Pilot Full，工作区是当前项目。所有插件命令使用仓库中的 C:\work\dptb-pilot\full_codex_plugin\dptb-pilot-full\scripts\dptb.ps1。先检查 Python 配置、可用工具和知识库，并检索“DeePTB 能带计算需要哪些输入”。告诉我还有哪些依赖或文件缺失。

预期看到：当前工作区和 Python 路径、可用工具检查结果，以及带来源的知识库片段。若有缺项，先按提示补齐。

### 再提出你的计算需求

将实际输入文件放进工作区，例如 `inputs/structure.vasp`。如果任务还需要模型、赝势或训练数据，也一并提供路径。然后发送：

> 使用 DPTB Pilot Full 在本地处理 inputs/structure.vasp。我希望完成 DeePTB 能带计算。先检索知识库，检查现有模型和环境是否足够，列出需要我提供的文件与参数，再给出计算方案供我确认。

Codex 应先给出步骤、输入、参数和风险。确认后可以回复：

> 同意这个方案和列出的参数，请执行。完成后列出结果文件，并提供可点击的本地路径。

需要调整时直接说明，例如：

> 暂不执行。先改成只检查结构和模型兼容性，把耗时计算留到下一步。

你无需手写 workflow JSON 或记住工具名。计算结果应来自实际工具执行；缺少模型或软件时，先补齐条件，再运行任务。

## 需要终端命令时

双击向导和日常对话不需要设置下面的变量。只有使用本页后续手动命令时，才在 PowerShell 中先执行：

```powershell
$Repo = "C:\work\dptb-pilot"  # 改成自己的仓库目录
$PluginRoot = Join-Path $Repo "full_codex_plugin\dptb-pilot-full"
$Workspace = $Repo  # 如果向导指定了其他工作区，改成那个目录
Set-Location $Workspace
$env:DPTB_PILOT_WORKSPACE = $Workspace
```

## 远程计算（可选）

安装向导最后可以直接配置 Bohrium；已配置的用户可以跳过本节命令，直接用对话提交任务。需要手动配置时，先准备自己的 Bohrium 账号、项目 ID、可用计算镜像和机型。镜像中应安装此次任务需要的科学软件。以下配置只需在使用远程计算时完成。

在你自己的交互式 PowerShell 终端执行，替换示例值：

```powershell
$Profile = @{
    type = "bohrium"
    username = "your-email@example.com"
    project_id = "123"
    image_name = "YOUR_BOHRIUM_IMAGE"
    scass_type = "YOUR_SCASS_TYPE"
    platform = "ali"
    python_path = "python3"
    resources = @{ group_size = 1 }
} | ConvertTo-Json -Depth 5 -Compress

& "$PluginRoot\scripts\dptb.ps1" config profile upsert bohrium-main --input-json $Profile
& "$PluginRoot\scripts\dptb.ps1" config profile select bohrium-main
& "$PluginRoot\scripts\dptb.ps1" config show
```

`python_path` 在这里指**远程镜像里的解释器**，不要填本机的 Windows 路径。`scass_type` 和 `platform` 应与自己的资源选择一致，示例不是资源推荐。

如果尚未保存密码，命令会提示输入 Bohrium 密码，输入不会回显，并通过 `keyring` 保存到系统凭据库。不要把密码放进聊天、配置 JSON 或命令参数。若不能保存，先在所选 Python 环境中检查 `keyring` 及系统凭据服务。

**完成标志：** `config show` 显示 `active_profile` 为 `bohrium-main`。这只验证配置已保存；账号权限、镜像和机型仍需通过实际提交验证。

然后回到 Codex：

> 使用 DPTB Pilot Full 的 bohrium-main 配置，在 Bohrium 上运行这次任务。请先检查输入、镜像要求和计算参数，并展示提交方案，等我确认后再提交。

对多个独立任务，可以说：

> 这几组输入彼此独立。请制定最多同时执行 4 个任务的 Bohrium 方案，确认后并行提交，保留每个任务的 ID，完成后回收结果并列出文件。

### 自动等待和完成后继续

默认启用自动续接。你可以直接说：

> 使用 DPTB Pilot Full 按已批准的方案并行计算、回收结果并完成分析。等待由后台 runner 处理，不要反复询问进度；直到得到目标结果再给最终总结。

Codex 会记录本次目标，将远程任务关联到当前会话，并交给 runner。**远程等待期间不调用模型，不因状态轮询消耗模型 token**；本机 Python 按配置查询 Bohrium/Slurm。已批准且参数明确的后续工作流节点也由 runner 推进。一批任务结束、结果回收后，才恢复原 Codex 会话做结果分析；如有新的已授权远程步骤，再次进入后台等待。失败或提交状态不确定时先分析/对账，不自动重复提交付费计算。

这里的“持续运行”指目标持续推进。Codex 界面可能显示当前回合已结束或暂时空闲；插件不能强制桌面保持同一个回合无限运行。该交接不代表科学目标完成，完成事件会在同一会话启动后续回合。最终分析、必要决策和结果汇报仍会使用 token；仅等待和状态检查不调用模型。

首次在新会话使用时，插件会执行一次 `continuation doctor` 检查连接。优先复用 Codex 本地 daemon；若当前 Windows 桌面包没有可用 daemon，默认使用 Codex 自带运行时的 **stdio** 连接恢复同一会话。你无需安装 MCP 或 DPTB 后端，也无需设置监听端口。原生 stdio 续接写入同一会话历史，桌面实时显示取决于 Codex 版本；必要时重新打开该会话查看新增回合。

更新插件后请打开新会话，使新版 skill 和 Stop hook 生效。Stop hook 只记录交接状态，不阻止回合结束、不注入反复推理请求。用户主动插话时，后台会推迟自动续接，避免同时启动两个回合。

仅在诊断或手动操作时使用：

```powershell
& "$PluginRoot\scripts\dptb.ps1" continuation doctor
& "$PluginRoot\scripts\dptb.ps1" continuation status
```

`continuation status` 的 `goals` 保存目标，`events` 保存每次完成通知、队列 ID、实际启动的 turn ID 和确认状态。`ready: true` 说明连接与读取能力通过检查，不等同于科学任务成功。消息只有得到实际 turn ID 才记录为已启动；Codex 读取结果后还需确认该事件。断线或进程中断导致消息是否已执行无法确定时，标记 `delivery_unknown`，不会盲目重发。此时在原会话让 Codex 读取记录并确认对应事件后继续。

这些记录存储在 `.dptb-pilot/sessions/<session_id>/continuations/` 和 `wakeups/`；摘要位于 `files/continuations/`，原 artifact 清单仍然保留。并行任务按目标合并通知，已经消费的事件不会因 runner 重启再次触发模型。

手动暂停或继续目标（不会取消远程计算）：

```powershell
& "$PluginRoot\scripts\dptb.ps1" continuation pause --id GOAL_ID --reason "用户暂停"
& "$PluginRoot\scripts\dptb.ps1" continuation resume --id GOAL_ID
```

需要新授权、输入缺失或权限请求时，自动续接会暂停并保留状态；它不绕过 Codex 的权限控制。配置中可用 `"continuation": {"enabled": false}` 关闭自动续接，或设置 `native_fallback: false` 仅允许 daemon 方式。

想主动查看进度时说：

> 检查刚才提交的任务状态，列出已完成、运行中和失败的任务，回收已完成的结果。

远程任务提交后由本机 runner 跟踪。电脑休眠、关机或断网时，本机暂时不能查询和回收；恢复后，在原工作区运行：

```powershell
& "$PluginRoot\scripts\dptb.ps1" runner start
& "$PluginRoot\scripts\dptb.ps1" runner poll
```

切回本地默认配置：

```powershell
& "$PluginRoot\scripts\dptb.ps1" config profile select local
```

调用时仍应告诉 Codex“本地”或“Bohrium”；手动执行的 `tool call` 始终走本地，远程提交要使用 `task submit --profile bohrium-main` 或远程工作流。

### 使用 Slurm 的用户

向集群管理员确认主机名、用户名、SSH 私钥路径、远程工作目录、Python 路径及队列资源后，按以下格式创建配置：

```powershell
$SlurmProfile = @{
    type = "slurm"
    hostname = "cluster.example.org"
    username = "your-user"
    remote_root = "/scratch/your-user/dptb"
    key_filename = "C:/Users/your-user/.ssh/id_ed25519"
    python_path = "/path/on/cluster/bin/python"
    resources = @{ number_node = 1; cpu_per_node = 4 }
} | ConvertTo-Json -Depth 5 -Compress

& "$PluginRoot\scripts\dptb.ps1" config profile upsert slurm-main --input-json $SlurmProfile
& "$PluginRoot\scripts\dptb.ps1" config profile select slurm-main
```

随后在对话里明确要求使用 `slurm-main`。私钥文件保留在本机，不要把内容写进 JSON 或聊天；集群资源参数以管理员给出的配置为准。

## 查看结果、继续任务

计算完成后可以直接问 Codex：

> 列出本次任务的 artifact，按文件名、用途、是否已在本地整理，并给我可点击的文件路径。把远程文件先暂存到本地。

结果通过对话中的列表和文件链接查看；目前没有额外的专属 artifact 侧栏。当前会话的记录默认保存在工作区 `.dptb-pilot/sessions/default/`。输入和结果应与这份记录一起保留，便于之后继续使用。

只在需要手动检查时使用以下命令（先按“需要终端命令时”一节设置变量）：

| 要做的事 | 命令（接在 `& "$PluginRoot\scripts\dptb.ps1"` 后） |
| --- | --- |
| 列出工作流 | `workflow list` |
| 查询任务 | `task status TASK_STATE_ID` |
| 等待任务，最多等待 1 小时 | `task wait TASK_STATE_ID --timeout 3600` |
| 取消任务 | `task cancel TASK_STATE_ID` |
| 查看后台跟踪进程 | `runner status` |
| 停止本机跟踪进程 | `runner stop` |
| 列出产物 | `artifact list` |
| 查看预览信息 | `artifact preview ARTIFACT_ID` |
| 将远程产物暂存到本地 | `artifact stage ARTIFACT_ID` |
| 另存一份产物 | `artifact download ARTIFACT_ID --output-name band.png` |

`TASK_STATE_ID` 用返回记录的 `state_id`。单独提交时通常与 `task_id` 相同；工作流中的节点通常是 `WORKFLOW_ID-T1`，不能只写 `T1`。

`task wait --timeout` 只限制等待时间，不取消远程任务。`runner stop` 也不取消远程任务。`artifact download` 默认另存到工作区的 `.dptb-pilot/` 下，以返回的 `path` 为准；已有同名文件时默认拒绝覆盖。

## 常见问题

| 遇到的问题 | 处理方法 |
| --- | --- |
| Codex 找不到插件 | 检查 `codex plugin list --marketplace dptb-pilot-full-local`；确认已安装并开启新对话。只复制目录不等于已安装。 |
| 插件找不到 Python | 重跑向导并输入环境目录；也可检查工作区配置中的绝对 `python_path`，确认它与环境变量指向同一个环境。 |
| 终端可用，Codex 中不可用 | 确认 Codex 打开的工作区与配置文件所在目录一致，并使用仓库内的脚本路径；不要只依赖另一个终端设置的环境变量。 |
| 工具显示不可用 | 阅读 `tool list` 中该工具的 `availability_error`，在同一个 Python 环境补齐依赖。 |
| JSON 参数解析失败 | 使用 PowerShell 7.3+；工具参数较长时让 Codex 写入 UTF-8 JSON 文件，再用 `--input-file` 传入。 |
| 知识库无法初始化 | 重跑安装向导并选择初始化知识库；也可按文末“检查工具和知识库”操作。 |
| 检索出现 `0xC0000005` / `access violation` | 先运行 `rag doctor` 检查独立测试库。更新插件并补齐 `chroma-hnswlib` 后运行 `rag rebuild`，新索引验证成功后才切换；错误详情见 `.dptb-pilot/logs/rag-*.log`。 |
| 工具报告 TensorBoard / Protobuf 不匹配 | 向导会检查 TensorBoard 版本约束；补装仓库依赖后重试工具检查，不要仅因为 `status` 成功就认定所有工具可用。 |
| Bohrium 密码无法保存 | 在交互式终端配置，确认该 Python 中安装了 `keyring` 且操作系统凭据库可用。 |
| 远程任务状态不更新 | 在原工作区检查 `runner status`，恢复网络后运行 `runner start` 和 `runner poll`。 |
| 列表中找不到之前的任务 | 检查工作区是否改变；如果使用过 `--session-id`，查询时必须使用相同值。 |
| 状态是 `submission_unknown` | 先查远程调度器是否已接收任务，不要直接重提。让 Codex 协助对账，使用 DPDispatcher 的 submission hash；不要把 Bohrium 的展示 job ID 当作该 hash。 |

需要手动对账时，二选一执行：

```powershell
# 已确认存在远程任务，并取得正确的 DPDispatcher submission hash。
& "$PluginRoot\scripts\dptb.ps1" task reconcile TASK_STATE_ID --submission-hash DISPATCHER_SUBMISSION_HASH

# 仅在确认远程没有接收任务时执行；之后如需重试，再创建新任务。
& "$PluginRoot\scripts\dptb.ps1" task reconcile TASK_STATE_ID --mark-not-submitted
```

已有远程任务对账成功后继续跟踪原任务，不要重新提交。若使用工作流，可让 Codex 在对账后恢复工作流。

## 手动安装与配置（备用）

仅在不使用向导或需要逐步排查时阅读。以下命令按顺序在同一个 PowerShell 窗口执行，示例路径均需替换；手动传递 JSON 建议使用 PowerShell 7.3+。

### 1. 准备代码和 Python 环境

需要准备：

- 已能正常使用的 Codex，以及支持 `codex plugin` 子命令的 Codex CLI。
- 完整的 `dptb-pilot` 仓库，包括 `full_codex_plugin/dptb-pilot-full`。
- Python 3.11 或更高版本；新环境可从 Python 3.11 开始。
- 要使用的科学软件。例如运行 DeePTB 计算需要 DeePTB，运行 ABACUS 或 LAMMPS 需要对应程序。先检查安装和知识库时，不必先安装全部科学软件。

先进入**自己的仓库目录**。后续命令继续在同一个 PowerShell 窗口运行：

```powershell
# 将这一行改为你的实际仓库路径。
Set-Location "C:\work\dptb-pilot"
$Repo = (Get-Location).Path
$PluginRoot = Join-Path $Repo "full_codex_plugin\dptb-pilot-full"
$Workspace = $Repo
```

如果已有可用的科学计算环境，指定该环境的 Python：

```powershell
# 例如仓库已有 .venv 时使用此路径；也可以改为已有 Conda 环境的 python.exe。
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
& $Python --version
```

如果还没有环境，先安装 Python 3.11，然后执行以下命令创建环境，再继续下一步：

```powershell
py -3.11 -m venv .venv-full
$Python = Join-Path $Repo ".venv-full\Scripts\python.exe"
```

将仓库及其声明的依赖安装到所选环境中：

```powershell
& $Python -m pip install -e "$Repo"
```

安装过程可能下载较大的 Python 依赖；DeePTB 和外部计算程序仍需按所用工具另外准备。这里无需启动旧版 Web 服务，也无需配置独立模型 API。

**完成标志：** `& $Python --version` 显示正确的解释器版本，安装命令成功结束。请保留仓库目录：当前版本的工具与知识库仍会使用仓库中的文件。

### 2. 配置工作区和 Python 路径

首次使用建议直接以仓库根目录作为 Codex 工作区，即上面的 `$Workspace = $Repo`。输入结构、训练配置和结果文件都放在这个目录内。

创建配置目录并打开配置文件：

```powershell
New-Item -ItemType Directory -Force -Path "$Workspace\.dptb-pilot" | Out-Null
$ConfigPath = Join-Path $Workspace ".dptb-pilot\config.local.json"
Write-Output $Python
notepad $ConfigPath
```

把下面内容保存到文件中，将 `python_path` 改成上一步输出的 **Python 绝对路径**，并将 `repository_root` 改成实际仓库路径。如果文件已经存在，只修改需要的字段，保留已有远程配置：

```json
{
  "version": 1,
  "python_path": "C:/work/dptb-pilot/.venv/Scripts/python.exe",
  "repository_root": "C:/work/dptb-pilot",
  "active_profile": "local",
  "profiles": {
    "local": { "type": "local" }
  },
  "workflow_mode": "auto",
  "strict_scientific_routing": true,
  "max_parallelism": 4,
  "poll_interval_seconds": 30
}
```

如果刚创建的是 `.venv-full`，路径也要改为 `.venv-full/Scripts/python.exe`。文件保存为 UTF-8；路径使用正斜杠可以避免 JSON 的反斜杠转义问题。

让当前终端使用相同的工作区和解释器，然后检查：

```powershell
$env:DPTB_PILOT_WORKSPACE = $Workspace
$env:DPTB_PILOT_PYTHON = $Python
& "$PluginRoot\scripts\dptb.ps1" config show
& "$PluginRoot\scripts\dptb.ps1" status
```

检查返回值中的 `workspace_root`、`python_path` 和 `active_profile` 是否正确。环境变量仅对当前终端及其子进程生效；保存在文件中的 `python_path` 供之后的 Codex 会话使用。

日常保留 `workflow_mode: "auto"` 即可：Codex 会为复杂任务先给出方案。希望每次计算都先审阅方案，可改为 `"always"`。

如果以后换一个项目目录，在该目录重新放置 `.dptb-pilot/config.local.json`，并让 Codex 打开那个目录。工作区由 `DPTB_PILOT_WORKSPACE`、`CODEX_WORKSPACE_ROOT`、当前目录依次决定，**修改 JSON 中的 `workspace_root` 不能切换工作区**。

### 3. 把插件安装到 Codex

以下命令已按本机 Codex CLI `0.166.0-alpha.5.1` 的帮助核对。先确认你的版本支持对应命令：

```powershell
codex --version
codex plugin --help
```

仓库已自带本地插件来源文件 `full_codex_plugin/.agents/plugins/marketplace.json`，无需手写。注册并安装：

```powershell
codex plugin marketplace add "$Repo\full_codex_plugin"
codex plugin add dptb-pilot-full@dptb-pilot-full-local
codex plugin list --marketplace dptb-pilot-full-local
```

在 Codex 中打开 `$Workspace` 对应目录并新建对话，确认 `dptb-pilot-full` 已安装、已启用；必要时重启 Codex。

`scripts/install.ps1 -Copy` 仅复制文件。完整配置与安装应使用 `setup.bat`，或完成这里的手动步骤。请保留原仓库，工具和知识库仍需使用它。

### 4. 检查工具和知识库

先用独立测试库验证向量写入、查询和跨进程重新打开（不会打开原索引）：

```powershell
& "$PluginRoot\scripts\dptb.ps1" rag doctor
```

Windows 插件默认使用 Chroma 的 Python 后端和缓冲区精确向量检索，避免本机原生 HNSW 运算崩溃。它仍以 embedding 相似度检索；与 HNSW 相比，大知识库会有更高的启动时间和内存开销。索引按不可变批次构建，不直接向已发布集合追加数据。

先确认要用的工具可用：

```powershell
& "$PluginRoot\scripts\dptb.ps1" tool list
```

在结果中检查目标工具的 `available` 是否为 `true`。如果是 `false`，根据 `availability_error` 安装缺少的依赖。仅看到 `status` 返回工具数量，不代表每个工具都能成功导入。

再测试知识库：

```powershell
& "$PluginRoot\scripts\dptb.ps1" rag sources
& "$PluginRoot\scripts\dptb.ps1" rag search --query "DeePTB 能带计算需要哪些输入" --n-results 3
```

**完成标志：** 检索结果的 `data.results` 中出现文档片段和来源。即使外层 `ok` 为 `true`，也要检查 `data.error` 是否报错。

若出现 `Knowledge base is not initialized`，准备好知识库资料后再重建：

- DeePTB 源码和文档放在仓库的 `dptb_pilot/tools/data/deeptb_knowledge/repo/`。
- 补充论文和 notebook 分别放在同级的 `paper/`、`notebook/`。
- 若已有这套目录、Chroma 索引和模型缓存，优先沿用并直接测试检索。

首次缺少 DeePTB 资料时，可执行：

```powershell
$KnowledgeRepo = Join-Path $Repo "dptb_pilot\tools\data\deeptb_knowledge\repo\DeePTB"
if (-not (Test-Path $KnowledgeRepo)) {
    git clone https://github.com/deepmodeling/DeePTB.git "$KnowledgeRepo"
}
& "$PluginRoot\scripts\dptb.ps1" rag rebuild
& "$PluginRoot\scripts\dptb.ps1" rag search --query "DeePTB 能带计算需要哪些输入" --n-results 3
```

首次重建会按需从 ModelScope 下载 `all-MiniLM-L6-v2` embedding 模型，并在工作区 `.dptb-pilot/knowledge/index-…/` 中构建新索引。记录数完整且独立进程查询验证成功后，才更新配置中的 `rag.index_path`；失败时旧索引不变。原仓库中的索引和之前的工作区索引均保留，日志位于 `.dptb-pilot/logs/`。

重建完成后，检索使用本地索引与所选工作区的模型目录，不使用 Hugging Face 官方下载源。离线机器应提前准备这些文件；资料目录可读、模型存在或命令能启动，都不能替代实际检索验收。

