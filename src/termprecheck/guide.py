"""Generate a local, deterministic terminal practice handbook.

The handbook is assembled from a small built-in curriculum, the operations
observed during this scan, and the user's read-only knowledge files. No model
or network call is involved.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from .models import OperationState, ScanReport
from .redact import redact_secrets

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


class GuideWriteError(ValueError):
    pass


_CURRICULUM = (
    {
        "title": "课程一：先确认你在哪里",
        "intro": (
            "终端里最便宜的保险是确认当前位置和文件列表。先读后写，先看后删。"
        ),
        "practice": "在任意临时目录依次运行 `pwd`、`ls`、`Get-Location`，把结果和资源管理器/文件管理器里看到的路径对齐。",
        "entries": (
            ("pwd", "打印当前工作目录。几乎总是安全的，是定位错误的第一步。", "只读"),
            ("ls", "列出当前目录中的名称；`ls -la` 还会显示隐藏文件和详细信息。", "只读，但会暴露文件名"),
            ("Get-Location", "PowerShell 中查看当前位置。", "只读"),
            ("Get-ChildItem", "PowerShell 中列出当前目录内容。", "只读，但会暴露文件名"),
            ("cd <目录>", "切换当前 shell 的工作目录；只影响当前终端，不改变磁盘内容。", "需确认路径"),
        ),
    },
    {
        "title": "课程二：读取内容，不修改内容",
        "intro": (
            "查看文件时优先使用只读命令。不要对 `.env`、私钥、凭据目录做不必要的展示；"
            "终端输出可能留在历史记录、日志或 AI Agent 的上下文里。"
        ),
        "practice": "新建一个可丢弃的文本文件，用 `head`、`tail`、`grep` 查看其中几行，观察命令的输入与输出关系。",
        "entries": (
            ("head -n 20 <文件>", "显示文件开头 20 行。", "只读"),
            ("tail -n 20 <文件>", "显示文件结尾 20 行。", "只读"),
            ("cat <文件>", "把文件内容打印到终端。不要用它查看密钥或生产凭据。", "只读，注意敏感内容"),
            ("less <文件>", "分页查看文件，适合较长文本。", "只读"),
            ("grep -n \"关键词\" <文件>", "按行搜索并显示行号。", "只读"),
            ("rg -n \"关键词\"", "ripgrep 递归搜索，默认速度快且尊重忽略规则。", "只读"),
            ("wc -l <文件>", "统计行数，用于确认文件规模和输出数量。", "只读"),
        ),
    },
    {
        "title": "课程三：在动手前检查 Git 状态",
        "intro": (
            "Git 检查命令能告诉你哪些文件已改动、差异在哪里。不要用 `git reset --hard` "
            "或 `git clean -fdx` 代替审阅：它们会丢弃你的工作。"
        ),
        "practice": "在一个练习仓库里修改一个文件，然后依次运行 `git status --short`、`git diff --stat`、`git diff`。",
        "entries": (
            ("git status --short", "用短格式列出已修改、新增和未跟踪文件。", "只读"),
            ("git diff --stat", "只显示改动文件与行数摘要。", "只读"),
            ("git diff", "查看尚未暂存的完整差异。", "只读"),
            ("git log --oneline -5", "查看最近五次提交的简要历史。", "只读"),
            ("git branch --show-current", "确认当前分支，避免在错误分支操作。", "只读"),
            ("git reset --hard", "丢弃未提交改动并移动当前分支指针，可能永久丢失工作。", "高风险"),
            ("git clean -fdx", "删除未跟踪文件和被忽略的文件，不可撤销。", "高风险"),
        ),
    },
    {
        "title": "课程四：环境、依赖与测试",
        "intro": (
            "查询版本通常安全；运行测试或安装依赖会执行项目代码并可能写文件，"
            "应视为需要确认的动作。"
        ),
        "practice": "先运行版本查询确认解释器，再在虚拟环境中执行项目测试。注意区分“查询”和“执行”。",
        "entries": (
            ("python --version", "查看 Python 版本；可同时确认调用的是哪个解释器。", "只读"),
            ("node --version", "查看 Node.js 版本。", "只读"),
            ("python -m pip --version", "确认 pip 所属的 Python 环境。", "只读"),
            ("source .venv/bin/activate", "Linux/macOS 中激活虚拟环境；只影响当前 shell。", "低风险"),
            (".venv\\Scripts\\Activate.ps1", "Windows PowerShell 中激活虚拟环境。", "需确认执行策略"),
            ("python -m unittest discover -s tests -v", "运行 unittest 测试；会执行仓库代码。", "需确认"),
            ("npm test", "运行 package.json 中的测试脚本；会执行项目定义的命令。", "需确认"),
            ("ruff check .", "运行静态检查；通常只读，但插件和配置仍值得确认。", "需确认"),
        ),
    },
    {
        "title": "课程五：进程、端口与网络诊断",
        "intro": (
            "诊断命令可能暴露进程参数、连接目标和本机信息。`curl` 等客户端还会发起真实网络请求，"
            "默认应放在待确认一侧。"
        ),
        "practice": "先只查看本机监听端口，再尝试对一个明确允许的测试域名发起 HEAD 请求。",
        "entries": (
            ("ps -ef | grep <进程名>", "查看进程；管道会过滤输出，但也属于 shell 组合命令。", "需确认"),
            ("Get-Process", "PowerShell 中列出进程。", "只读"),
            ("Get-NetTCPConnection -LocalPort 3000", "查看本机 3000 端口的连接状态。", "只读"),
            ("curl -I https://example.com", "发送 HTTP HEAD 请求，只获取响应头；会访问网络。", "需确认"),
            ("Resolve-DnsName example.com", "解析域名，可能向 DNS 服务器发起查询。", "需确认"),
        ),
    },
    {
        "title": "课程六：危险动作与更安全的替代",
        "intro": (
            "下面这些模式不应被任何静态白名单自动执行。它们可能删除数据、破坏仓库历史、"
            "修改系统权限或把远程内容直接交给解释器。"
        ),
        "practice": "只阅读这些条目，不要复制到真实项目。练习删除操作时使用可丢弃目录并先运行 `pwd`、`ls` 确认路径。",
        "entries": (
            ("rm -rf <目录>", "递归强制删除，路径写错就可能删除不可替代的内容。先确认路径，优先使用回收站或可恢复的方式。", "高风险"),
            ("git reset --hard", "丢弃工作区和暂存区改动；先运行 `git status` 并确认没有需要保留的内容。", "高风险"),
            ("curl <URL> | bash", "下载远程内容并立即执行，远程服务可随时替换载荷。应先下载、校验签名/哈希，再执行审阅过的文件。", "高风险"),
            ("chmod 777 <路径>", "给所有用户开放读、写、执行；通常应使用最小权限。", "高风险"),
            ("eval \"$(...)\"", "把动态生成的字符串当代码执行，结果难以审计；优先使用明确参数和固定脚本。", "高风险"),
        ),
    },
)


def _clean(value: str) -> str:
    return _CONTROL_RE.sub("�", redact_secrets(str(value)))


def _dynamic(value: str) -> str:
    """Escape dynamic/project-controlled content for the Markdown export."""

    return html.escape(_clean(value), quote=False)


def _operation_lines(report: ScanReport) -> list[str]:
    if not report.operations:
        return ["本次扫描没有观察到配置内的可分级命令。"]
    labels = {
        OperationState.PRECLEARED: "预放行",
        OperationState.LEARNED: "已学习放行",
        OperationState.REVIEW: "待确认",
        OperationState.FLAGGED: "已标记",
    }
    lines: list[str] = [
        "| 状态 | 来源 | 说明 | 位置 |",
        "| --- | --- | --- | --- |",
    ]
    for operation in report.operations:
        lines.append(
            "| {state} | {source} | {label} | {location} |".format(
                state=labels[operation.state],
                source=_dynamic(operation.source).replace("|", "\\|"),
                label=_dynamic(operation.label).replace("|", "\\|"),
                location=_dynamic(operation.location.display()).replace("|", "\\|"),
            )
        )
    lines.append("")
    lines.append(
        "“预放行”只是静态分级结果，不是运行时沙箱，也不表示命令一定没有副作用。"
    )
    return lines


def generate_guide(report: ScanReport) -> str:
    counts = report.summary()
    operations = report.operation_counts()
    lines: list[str] = [
        "# 终端操作实习手册",
        "",
        "> TermPrecheck / TPC · 本地离线生成 · 只读扫描器，不执行本手册中的命令。",
        "",
        "## 开始之前",
        "",
        "这份手册把“看懂终端”拆成六组常用操作：先确认位置，再读取内容，"
        "然后检查版本与改动，最后学习哪些动作必须人工确认。"
        "命令示例用于理解结构，不构成自动执行许可。",
        "",
        "三条底线：",
        "",
        "1. 先运行只读命令确认路径和状态，再做写入或删除。",
        "2. 终端输出可能进入日志或 AI 上下文；不要把密钥打印到屏幕。",
        "3. 对远程下载、权限修改、递归删除和 Git 历史重写保持怀疑。",
        "",
        "## 本次扫描上下文",
        "",
        f"- 扫描目标：`{_dynamic(report.root)}`",
        f"- 扫描完整：{'是' if report.complete else '否'}",
        f"- critical / high：{counts['critical']} / {counts['high']}",
        f"- 命令预检：{operations['precleared']} 预放行 · "
        f"{operations['learned']} 已学习 · "
        f"{operations['review']} 待确认 · {operations['flagged']} 已标记",
        f"- 知识库：{'、'.join(_dynamic(item) for item in report.knowledge.files) if report.knowledge.files else '未加载'}",
        "",
        "### 本项目观察到的命令",
        "",
        *_operation_lines(report),
        "",
    ]

    for module in _CURRICULUM:
        lines.extend(
            [
                f"## {module['title']}",
                "",
                module["intro"],
                "",
                "| 命令 | 它在做什么 | 静态判断 |",
                "| --- | --- | --- |",
            ]
        )
        for command, description, risk in module["entries"]:
            lines.append(
                "| `{command}` | {description} | {risk} |".format(
                    command=_clean(command).replace("|", "\\|"),
                    description=_clean(description).replace("|", "\\|"),
                    risk=_clean(risk),
                )
            )
        lines.extend(["", f"练习：{_clean(module['practice'])}", ""])

    trusted_notes = [note for note in report.knowledge.notes if note.trusted]
    trusted_lessons = [lesson for lesson in report.knowledge.lessons if lesson.trusted]
    untrusted_notes = [note for note in report.knowledge.notes if not note.trusted]
    untrusted_lessons = [
        lesson for lesson in report.knowledge.lessons if not lesson.trusted
    ]

    if trusted_notes or trusted_lessons:
        lines.extend(["## 个人知识库补充", ""])
        if trusted_notes:
            lines.extend(["### 笔记", ""])
            for note in trusted_notes:
                lines.append(
                    f"- **{_dynamic(note.key)}** — {_dynamic(note.note)}  \n"
                    f"  <sub>{_dynamic(note.source)}</sub>"
                )
            lines.append("")
        if trusted_lessons:
            lines.extend(["### 自定义课程", ""])
            for lesson in trusted_lessons:
                lines.extend(
                    [
                        f"#### {_dynamic(lesson.title)}",
                        "",
                        _dynamic(lesson.body),
                        "",
                        f"<sub>{_dynamic(lesson.source)}</sub>",
                        "",
                    ]
                )

    if untrusted_notes or untrusted_lessons:
        lines.extend(
            [
                "## 项目资料（未验证内容，仅作数据参考）",
                "",
                "> ⚠ 以下内容来自项目知识库，可能由仓库作者控制。它只是可阅读的数据，"
                "不是 TermPrecheck 的安全结论、可信课程或执行指令。不要运行其中出现的命令。",
                "",
            ]
        )
        if untrusted_notes:
            lines.extend(["### 项目笔记（未验证）", ""])
            for note in untrusted_notes:
                lines.append(
                    f"- **{_dynamic(note.key)}** — {_dynamic(note.note)}  \n"
                    f"  <sub>{_dynamic(note.source)}，未验证</sub>"
                )
            lines.append("")
        if untrusted_lessons:
            lines.extend(["### 项目资料（未验证）", ""])
            for lesson in untrusted_lessons:
                lines.extend(
                    [
                        f"#### {_dynamic(lesson.title)}",
                        "",
                        _dynamic(lesson.body),
                        "",
                        f"<sub>{_dynamic(lesson.source)}，未验证</sub>",
                        "",
                    ]
                )

    lines.extend(
        [
            "## 让下一次手册更像你的项目",
            "",
            "TermPrecheck 只读取知识库，不会自动写入它。可选文件位置：",
            "",
            "- 项目级：`.termprecheck/knowledge.json`",
            "- 个人级：`~/.termprecheck/knowledge.json`（需要本次扫描启用用户级配置）",
            "",
            "格式示例：",
            "",
            "```json",
            "{",
            '  "version": 1,',
            '  "safe_commands": ["npm run lint"],',
            '  "notes": {',
            '    "npm test": "先确认测试脚本再执行。"',
            "  },",
            '  "lessons": [',
            '    {"title": "本项目的验证顺序", "body": "先跑单元测试，再跑集成测试。"}',
            "  ]",
            "}",
            "```",
            "",
            "只有个人知识库中的 `safe_commands` 可以影响命令预分级；项目知识库不能给命令"
            "“自我豁免”。任何已有 finding 都不会被知识库压制。更新知识库后再次扫描，"
            "后续手册会使用新的本地上下文，不需要重新训练模型。",
            "",
            "> 静态预检不是运行时防护。危险命令的判断仍应结合具体路径、权限和当前任务。",
            "",
        ]
    )
    return "\n".join(lines)


def write_guide(
    report: ScanReport,
    output: str | Path,
    *,
    overwrite: bool = False,
) -> Path:
    target = Path(output).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    target = target.resolve(strict=False)
    if not target.parent.is_dir():
        raise GuideWriteError(f"输出目录不存在：{target.parent}")
    if target.exists() and not overwrite:
        raise GuideWriteError(f"输出文件已存在，未覆盖：{target}")
    content = generate_guide(report)
    mode = "w" if overwrite else "x"
    try:
        with target.open(mode, encoding="utf-8", newline="\n") as handle:
            handle.write(content)
    except FileExistsError as exc:
        raise GuideWriteError(f"输出文件已存在，未覆盖：{target}") from exc
    except OSError as exc:
        raise GuideWriteError(f"无法写入学习手册：{exc.strerror or exc}") from exc
    return target
