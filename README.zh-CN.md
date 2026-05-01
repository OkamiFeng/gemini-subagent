# Gemini Subagent Skill

一个 Codex skill，用于在用户明确要求时，让 Codex 把边界清晰的子任务委托给 Gemini CLI，然后由 Codex 审查、整合和验证 Gemini 的输出。

这个 skill 是显式触发的：只有当用户明确要求使用 Gemini CLI、Gemini 或 `$gemini-subagent` 作为 subagent/helper 时才应启用。

## 环境要求

- 支持本地 skill 的 Codex。
- 已安装 Gemini CLI，并且 `gemini` 在 `PATH` 中可用。
- Gemini CLI 已登录，并且可以访问网络。
- Python 3。

## 安装

macOS/Linux：

```bash
git clone https://github.com/OkamiFeng/gemini-subagent.git ~/.codex/skills/gemini-subagent
```

Windows PowerShell：

```powershell
git clone https://github.com/OkamiFeng/gemini-subagent.git "$env:USERPROFILE\.codex\skills\gemini-subagent"
```

安装后重启 Codex，让 Codex 重新发现 skill。

## 使用方式

明确要求 Codex 使用该 skill，例如：

```text
Use $gemini-subagent to ask Gemini CLI to inspect the failing test logs and suggest likely causes.
```

该 skill 会引导 Codex：

- 从本地 Gemini CLI model registry 中选择合适模型。
- 分别检查 pro、flash、lite 三档模型的认证和 quota 状态。
- 为 Gemini 准备边界清晰的 prompt 文件。
- 通过仓库内置 wrapper 运行 Gemini CLI。
- 在整合前审查 Gemini 的输出，由 Codex 负责最终验证和回复。

## 脚本

- `scripts/select_gemini_model.py`：读取本地 Gemini CLI 模型定义，并为指定档位选择最强可见模型。
- `scripts/check_gemini_preflight.py`：检查 Gemini CLI 可用性、认证状态和 quota 元数据。
- `scripts/check_gemini_quota_matrix.py`：分别检查 pro、flash、lite 三档 quota bucket。
- `scripts/run_gemini_subagent.py`：选择模型、执行预检、运行 Gemini，并保存输出。

macOS/Linux 示例：

```bash
python3 scripts/run_gemini_subagent.py \
  --prompt-file /path/to/prompt.md \
  --cwd /path/to/workspace \
  --model-preference pro \
  --output-file /path/to/gemini-output.md
```

Windows PowerShell 示例：

```powershell
py -3 .\scripts\run_gemini_subagent.py `
  --prompt-file C:\path\to\prompt.md `
  --cwd C:\path\to\workspace `
  --model-preference pro `
  --output-file C:\path\to\gemini-output.md
```

## 平台说明

在 macOS/Linux 上，预检脚本会使用 PTY 捕获 Gemini CLI 的交互式启动信息；如果 Gemini CLI 输出 quota footer，脚本会解析其中的 quota 信息。

在 Windows 上，由于没有 POSIX PTY API，预检脚本会使用非交互式 subprocess fallback。此时可以通过一次成功的 Gemini CLI 调用推断认证可用，但如果 Gemini CLI 在非交互模式下不输出 quota 元数据，对应 quota 会显示为 `unknown`。

## 安全模型

Gemini 的输出应被视为未验证的 assistant 工作。Codex 仍然负责任务拆分、文件所有权控制、结果审查、验证和最终回复。

## License

MIT
