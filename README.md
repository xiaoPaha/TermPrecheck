# TermPrecheck / TPC / 终端预检

一个本地 Windows 桌面程序，用来静态预检 AI Agent 配置。它读取 Claude Code、MCP 和 dotenv 配置，并告诉人：

- 这条配置在做什么；
- 最坏会发生什么；
- 应该怎么改。

界面是原生 Tkinter，不依赖浏览器、Node、CDN 或在线服务。打包产物是单个 `TermPrecheck.exe`。

## 直接运行

双击 `dist/TermPrecheck.exe`，或：

```powershell
.\dist\TermPrecheck.exe .\examples\risky-agent
```

exe 是单文件程序。首次启动会解包到系统临时目录，因此系统临时目录必须可写；这是单文件打包的常见限制。

从源码运行需要 Python 3.11+（Windows 官方 Python 通常已包含 Tkinter）：

```powershell
python run.py gui
python run.py gui .\examples\risky-agent
```

## 界面功能

- **发现**：按严重度查看配置安全发现，包含 `severity`、`location`、`what_it_does`、`consequence`、`recommendation`。
- **命令报告**：展示本次扫描在配置里识别到的**全部命令**，以及每个命令的静态分级：
  - **预放行**：只命中内置只读白名单（如 `pwd`、`ls`、`git status`、版本查询）或个人知识库中明确列出的 `safe_commands`；
  - **已学习放行**：你之前在本项目复核并记住的精确命令；
  - **待确认**：未知命令、含 shell 组合或明显修改动作的命令；
  - **已标记**：命中危险规则，如远程下载后执行。
  
  “命令报告”只展示从配置中观察到的命令，**TPC 没有执行它们**。命令文本会对已知格式的凭据做脱敏，且不改变既有 finding 或退出码。

- **知识库**：显示本次读取的项目级/个人级知识文件、笔记和自定义资料。项目知识库内容标记为未验证资料。
- **扫描问题**：任何读取/解析不完整的原因都在这里，并让扫描返回退出码 2。

## 自动操作学习

在**命令报告**中选择一条“待确认”的命令，点击“记住选中的安全命令”即可。程序会：

1. 将该精确命令的指纹和简短说明保存到本机状态文件（打包版为 `<exe目录>\.termprecheck\learning.json`；源码运行使用 `%LOCALAPPDATA%\TermPrecheck\learning.json`）；
2. 立即重新扫描，把该命令标为“已学习放行”；
3. 以后对本项目的扫描、窗口内后台检测、静默检测和 Windows 计划任务都自动读取并应用这条学习记录；
4. 允许在命令报告中撤销单条学习，或清除本项目全部学习记录。

安全约束：

- 学习记录**不保存原始命令文本**，只保存命令指纹和短标签。
- 只有你显式点击“记住选中的安全命令”的命令才会被学习；程序不会因为命令重复出现就自动放行未知命令。
- **危险规则始终优先**：命中远程下载/解码执行等规则的命令不能被学习覆盖。
- 只有 `REVIEW` 状态的命令可以学习；已经预放行或已标记的命令不需要/不允许学习。
- 学习记录只影响 TPC 的分级展示，不是 Windows 或 Agent 的真实执行审批。

## 后台静默检测

### 窗口内静默检测

勾选控制条中的“窗口内静默检测”，窗口会最小化并按所选间隔静默周期扫描；不弹窗、不抢焦点。程序关闭时它停止。最近结果写到：

- 打包版：`<exe目录>\.termprecheck\last-background-report.json`
- 源码运行：`%LOCALAPPDATA%\TermPrecheck\last-background-report.json`

### 持久计划任务

点击控制条上的“计划任务…”，可以把同一份无窗口静默检测注册为 **Windows 任务计划程序** 任务：

- 注册后关闭 TermPrecheck、重新打开电脑仍会按间隔执行；
- 以当前 Windows 用户交互登录身份运行，**仅在该用户已登录时执行**；
- 不显示窗口，不执行配置中的命令，只写检测报告；
- 可在同一对话框查询或移除任务；
- 任务名按项目路径生成，避免不同项目互相覆盖。

单文件 exe 在计划任务中可能继承一个不可写的临时目录，导致 PyInstaller 解包失败。为避免“看似注册、实际没有报告”，TPC 会在本机状态目录生成一个固定内容的隐藏 `.vbs` 启动器：它只设置可写的临时目录并启动 `TermPrecheck.exe`，不执行被扫描配置中的任何命令。任务计划程序调用这个启动器；项目路径中的空格在启动器内部安全引用。该启动器依赖 Windows Script Host；如果组策略禁用了 `wscript.exe`，计划任务不会运行。

计划任务使用打包后的 `TermPrecheck.exe`；从源码运行界面时注册按钮会禁用。注册任务是对 Windows 的显式系统修改，界面会要求确认。

### 无窗口一次性检测

适合 Task Scheduler、脚本或其它调度器：

```powershell
.\dist\TermPrecheck.exe --silent --path C:\path\to\project
.\dist\TermPrecheck.exe --silent --path C:\path\to\project --user
.\dist\TermPrecheck.exe --silent --path C:\path\to\project --output D:\reports\tpc.json
```

默认报告写入打包版相邻的 `.termprecheck` 目录（或源码运行时的 `%LOCALAPPDATA%\TermPrecheck`）。静默模式失败（目标不存在、参数错误、内部异常）也会写出带 `error` 和 `exit_code: 2` 的错误报告，避免无窗口程序“无声失败”。

## 本地知识库

TermPrecheck 不训练模型，也不自动写知识库。它在每次扫描时读取本地文件，把项目上下文和个人偏好带入命令分级与学习手册。

可选位置：

- 项目级：`.termprecheck/knowledge.json`
- 个人级：`~/.termprecheck/knowledge.json`（需要在界面勾选“包含用户级配置”，或 CLI 传 `--user`）

格式：

```json
{
  "version": 1,
  "safe_commands": ["npm run lint"],
  "notes": {
    "npm test": "先确认测试脚本，再执行。"
  },
  "lessons": [
    {
      "title": "本项目的验证顺序",
      "body": "先跑单元测试，再跑集成测试；不要跳过 git status。"
    }
  ]
}
```

安全规则：

- **项目知识库**可以提供 notes 和 lessons，但不能添加 `safe_commands`，仓库不能给自己的命令自我豁免。
- 项目知识库的 notes/lessons 会被标记为“未验证资料”，导出学习手册时会进行 HTML 转义，并明确警告不要执行其中的指令。
- 只有**个人知识库**的 `safe_commands` 会影响预分级，且必须精确匹配、无 shell 组合、不是明显修改命令。
- 任何知识库都不会压制 finding；危险命令检测优先级始终最高。
- 知识库只读，不执行，不联网。

## 终端学习手册

命令手册不再是默认标签页；通过菜单 **文件 → 导出终端学习手册…** 生成，或使用 CLI：

```powershell
termprecheck scan . --guide tpc-learning-guide.md
```

手册包含六组终端操作课程、练习建议、本次命令分级概览、个人知识库补充和项目资料警告。项目资料会以未验证内容和转义后的文本呈现。手册完全离线、确定性生成，不调用模型。

## 扫描范围与规则

按固定白名单发现，不做全盘或任意递归扫描：

- `.env`、`.env.local` 和常见 `.env.<environment>` 变体；
- `.claude/settings.json`、`.claude/settings.local.json`；
- `.mcp.json`、`.vscode/mcp.json`；
- 勾选用户级配置时，额外读取 Claude 用户级设置、`~/.claude.json` 和 Claude Desktop MCP 配置。

首批规则：

| 规则 | 检测内容 | 严重度 |
| --- | --- | --- |
| `TPC-PERM-001` | `bypassPermissions` 权限绕过 | critical |
| `TPC-PERM-002` | 宽泛 Bash / 全工具 allow | high |
| `TPC-MCP-001` | 自动信任所有项目 MCP server | high |
| `TPC-MCP-002` | 远程 MCP 使用明文 HTTP | high |
| `TPC-EXEC-001` | 下载/解码后直接执行 | high |
| `TPC-SECRET-001` | 已知格式的明文凭据 | high（JSON 配置）/ medium（dotenv） |
| `TPC-ENV-001` | 关闭 TLS 证书校验的环境变量 | high |

JSON/JSONC 配置出现重复对象键时会视为解析不完整并返回退出码 2，避免不同工具对“前值/后值”的解释歧义。

退出码：

| 退出码 | 含义 |
| --- | --- |
| `0` | 扫描完整，未发现 critical/high |
| `1` | 扫描完整，发现 critical/high |
| `2` | 扫描不完整（读取/解析失败、重复键、知识库损坏、超限、符号链接等） |

扫描不完整优先于 `1`。预放行和学习记录不改变退出码。

## 从源码构建 exe

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name TermPrecheck `
  --icon assets\termprecheck.ico `
  --paths src `
  --distpath dist `
  --workpath build\pyinstaller `
  app_entry.py
```

产物为 `dist/TermPrecheck.exe`。当前 exe 未做代码签名，Windows SmartScreen 可能对首次运行给出提示。

## 测试

```powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python -m unittest discover -s tests -v
```

测试覆盖规则正反例、命令分级、自动学习持久化与隔离、计划任务参数构建、静默错误报告、重复 JSON 键、知识库 HTML 转义、退出码、脱敏、无网络和无写入约束。

## 边界

- 不执行 hook、MCP、shell，不启动远程服务；命令报告展示的是配置中识别到的命令，不是系统实际执行历史。
- 不联网、不使用在线 API、不调用大模型。
- 不修改被扫描的配置；学习记录、后台报告、计划任务和导出文件都是显式/已选择功能。
- 计划任务不是 Windows 服务，只在当前用户登录时运行；它通过本机状态目录中的固定内容启动器调用 exe。
- 自动学习记住的是精确命令文本（指纹），不是项目文件内容；项目代码变更后仍应重新判断。
- 静态预检不是运行时沙箱；扫描干净或“已学习放行”都不等于 Agent 运行时安全。
- 当前尚未扩展 Cursor/Codex/Copilot 等其它 Agent 适配器，也未扩大命令规则覆盖。
