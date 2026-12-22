# 运行时验证记录（阶段 0 清单）

本文件记录 Claude Code 便携运行时相关的**已验证**与**尚未验证**事项。现场使用前请先完成「上线前检查」一节；如有参数调整，把结果写回本文件并同步修改 `launcher/Start-Repair.ps1`。

## 本机已验证

- 本机版本：Claude Code `2.1.335`，可执行文件约 422 MB（`%APPDATA%\npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe`）。
- `claude.exe --help` 中存在以下参数：`--bare`、`--restricted`、`--strict-mcp-config`、`--mcp-config`、`--settings`、`--tools`、`--no-session-persistence`、`--setting-sources`。
- `--append-system-prompt-file` 能被 CLI 解析（用 `--version` 验证；帮助文本以 `--append-system-prompt[-file]` 形式提及）。
- 本仓库的 MCP 服务已通过真实 stdio 客户端测试（工具列表、`list_fixes`、`propose_fix`、`get_fix_status`、`save_report`、非法参数拒绝）；PyInstaller 打包后的 `app/mcp/repair-mcp.exe` 也已用真实 stdio 客户端验证能列出 6 个工具、读取修复目录并真实执行一次 `overview` 采集。
- 修复执行器的确认/取消/前置失败/防重放流程已由 pytest 覆盖；`flush-dns` 在本机实际执行过一次，结果写入测试案例目录。
- 8 个采集 scope 均在本机非管理员权限下成功产出脱敏 JSON；`disk` 的 BitLocker 与 SMART 计数器、`security` 的部分字段可能需要提权，已通过 `elevation_hint` 提示。**UAC 提权采集路径尚未在真实桌面上完整点过。**
- **本机在线冒烟（2026-12-21）**：用打包后的 `claude.exe` 和启动器的完整参数组合 `--bare --restricted --strict-mcp-config --tools Skill --no-session-persistence`，通过本机环境里的 `ANTHROPIC_AUTH_TOKEN` 兼容网关发送一条 `-p` 提示，成功返回。模型列出的可用工具只有 `collect, read_evidence, list_fixes, propose_fix, get_fix_status, save_report, Skill`，可见技能为全部 8 个（triage、pc-slow、disk-health、network、crash-bsod、printer-devices、security-check、report）。说明在该版本与网关上参数组合、技能加载和密钥鉴权可用。
- **本机端到端演练（2026-12-21）**：同一隔离参数下用 `-p` 模拟“打印机打印不了”，Agent 自动调用 `overview`、`devices` 两个只读 scope，读取真实脱敏证据，给出结论（系统里只有虚拟打印机）并调用 `save_report`；`actions.log` 中只有 `collect` 和 `save_report`，没有修改类操作。测试结束后检查 `state/` 与 `reports/`，未发现环境中的 Token 明文；`state/claude-livetest/` 内是 Claude Code 自身的非机密设置（machineID/userID 等），不含密钥。
- **U 盘预置配置验证（2026-12-21）**：`config/provider.json` 指向兼容服务的 Anthropic 协议端点 `.../apps/anthropic`（Claude Code 需要的不是 OpenAI 兼容的 `/compatible-mode/v1`），模型 `deepseek-v4.1-flash-1214`；密钥预置在 `config/credentials.json`。清空宿主机的 `ANTHROPIC_*` / `CLAUDE_CODE_*` 环境变量后，先从 U 盘运行 `启动电脑维修专家.cmd -CheckOnly` 通过（893 项完整性校验 + 网络预检），再用隔离参数从 U 盘发起 `-p` 测试，返回“U盘预置配置成功”，退出码 0。stderr 有 `unrecognized_model` 提示（不影响调用）。该密钥文件在 U 盘上是可读的，任何拿到 U 盘的人都能使用，需加密保管并在丢失时轮换。
- **桌面会话窗口验证（2026-12-21）**：Claude Agent SDK 实测支持多轮会话、工具调用和 `interrupt()`；模拟点击流程（发送 → 处理中停止 → 同一会话继续提问）通过：停止收到 `error_during_execution` 后会话仍返回“停止后继续成功”。打包后的 `app/gui/repair-gui.exe` 能启动并显示“电脑维修专家”主窗口、关闭退出码 0；从 `启动电脑维修专家.cmd` 经过预检/告知后自动打开 GUI，关闭窗口后启动器退出码 0。测试产生的案例与状态目录已清理。
- **软件入口与无黑窗验证（2026-12-22）**：根目录 `电脑维修专家.exe`（onefile 窗口启动器）启动后只出现“电脑维修专家”主窗口，未出现 `ConsoleWindowClass` / `claude` 黑窗；关闭窗口后无残留 `repair-gui.exe` 或 U 盘运行时进程。源码级完整流程（窗口后台校验 2698 个文件 → 窗口内显示告知 → 点击同意 → 写入 `consent.json` → 会话返回“软件入口成功”）通过。旧的 `.cmd` 启动器带 `REPAIR_PREAUTHORIZED=1` 打开 GUI 的回退路径也通过。

## 尚未验证（必须在干净机器上确认）

以下项目无法只靠本机测试证明，**未验证前不要把 U 盘用于同事的正式电脑**：

1. 在**没有安装 Claude Code、没有 `~/.claude`** 的干净 Win10/Win11 上，仅靠 U 盘上的 `claude.exe` 能启动并完成鉴权；本机本身装有 Claude Code，所以“零安装、无宿主机残留”尚未被证明。
2. 在干净宿主机上不读取 `~/.claude` 用户配置、`.claude` 项目配置、插件和其它 MCP；不创建 `%USERPROFILE%\.claude`，不安装程序、计划任务或启动项。本机验证只覆盖了参数、可见工具与技能。
3. 自动更新确实停用（`DISABLE_AUTOUPDATER=1`），长时间运行不会替换或联网更新 `claude.exe`。
4. 在干净宿主机上 `--no-session-persistence` 确实不留下对话文件；使用直接输入的 API Key 时，`state/claude/` 内不出现明文密钥或登录凭据（目前只验证了继承环境变量 Token 的情况）。
5. UAC 提权只读采集与 `修复.cmd` 的提权修复在真实交互式桌面上都能正确弹窗、取消和返回结果；目前测试只覆盖了不需要管理员的 `flush-dns` 和临时标记脚本，且是在非交互输入下。
6. 真实交互式 TUI 下输入 `/exit`、技能自动调用（非 `-p` 模式）以及修复后回到同一会话查询状态的行为。

## 上线前检查（在干净虚拟机或备用机执行）

准备：一台未装过 Claude Code 的 Win10/Win11 虚拟机（建议先打快照），U 盘或等同的独立目录，`dist/RepairExpert/` 完整复制过去。

1. **记录基线**：已安装程序列表、启动项、`%USERPROFILE%\.claude` 是否存在、`%APPDATA%\Claude`、相关服务状态。
2. **设置测试密钥**：只在测试终端里设置环境变量（不要写进 `provider.json`）：
   - 官方：`ANTHROPIC_API_KEY`
   - 兼容网关：`ANTHROPIC_AUTH_TOKEN` + `ANTHROPIC_BASE_URL`（以及所需模型变量）
3. 在 U 盘目录运行 `启动电脑维修专家.cmd`。确认：完整性校验通过、网络预检通过、告知出现、输入 Y 后进入对话。
4. 在对话中输入：「先告诉我你有哪些工具，以及你能加载哪些技能；不要调用任何修改系统的工具。」
   - 期望：只有 `collect`、`read_evidence`、`list_fixes`、`propose_fix`、`get_fix_status`、`save_report` 和 `Skill`；没有 Bash/Read/Write/Edit/WebFetch。
   - 期望能列出 8 个技能（triage、pc-slow、disk-health、network、crash-bsod、printer-devices、security-check、report）。
   - 如果 `--tools Skill` 影响了技能加载或 MCP 调用，记录现象并按下节回退，不要用放开 Bash 的方式解决。
5. 做一次真实故障场景，例如在虚拟机里停止 Print Spooler，然后说「打印机打印不了」。期望：先加载 `triage` 和 `printer-devices`，调用 `collect("overview")` 与 `collect("devices")`，看到 `spooler_status=Stopped`，提出 `restart-spooler` 的待确认请求。
6. 另开窗口运行 `修复.cmd <请求号>`：先试一次输入 `no`（必须不执行），再试一次输入 `CONFIRM` 并接受 UAC（必须恢复服务并写入结果）。回到 Agent 用 `get_fix_status` 查看。
7. 让 Agent 生成报告。检查 `reports\<案例>\report.md` 与 `evidence\*.json`：不出现测试机用户名、主机名、序列号、公网 IP、密钥。
8. **宿主机残留检查**：对比第 1 步基线；确认没有新安装程序、启动项/计划任务/服务，`%USERPROFILE%\.claude` 未被创建或修改（系统临时目录可能有缓存）。检查 U 盘 `state/claude/` 和案例目录中没有明文密钥或会话文件。
9. 额外场景：拔网线后启动（应在网络预检处停止）、U 盘改为其它盘符、中文用户名、拒绝 UAC 后继续只读诊断。
10. 完成后把结果（版本、最终参数、通过/失败项、任何回退）记到本文件末尾。

到目前（编写时代码版本）为止，第 1–2 项的“干净宿主机零安装/无残留”、第 3–6 项仍未执行，请勿视为已通过。第 1–2 项在本机已通过的部分仅限参数解析、工具可见性、技能可见性和在线鉴权。

## 如参数组合不兼容的回退方案

只调整启动参数，不要放开 shell：

- 如果 `--bare` 与 `--restricted` 不能同时使用：保留 `--bare`，去掉 `--restricted`；仍保留 `--tools Skill`、`--strict-mcp-config` 和独立 `CLAUDE_CONFIG_DIR`。
- 如果 `--bare` 导致兼容网关的 `ANTHROPIC_AUTH_TOKEN` 不可用：保留 `--restricted` + `--setting-sources ""`（如被接受）+ `--strict-mcp-config` + `--tools Skill`，并确认宿主机用户配置未加载。
- 如果技能不能自动加载：先把技能清单写进 `config/system-prompt.md`，验证模型是否会调用 `Skill`；仍不行再评估是否需要在隔离配置目录中放置技能副本。不要改成允许通用 Bash 或文件工具。
- 任何回退后重新跑完上面的 1–9 项，并把最终参数写回本文件。

## 结论

- **开发态验证**：通过（pytest 32 项、打包后 MCP stdio、本机真实采集、修复确认流程、GUI 辅助函数/清单校验与 SDK 会话流程）。
- **本机在线验证**：通过（隔离参数下 6 个 MCP 工具 + Skill 可见、8 个技能可见、兼容网关鉴权成功、只读端到端演练成功、state/reports 未检出 Token）。
- **现场可用性**：待干净机器完成上述剩余检查（尤其零安装/无宿主机残留、自动更新、交互式 UAC）后再确认。

## 验证结果记录

| 日期 | 机器/系统 | 运行时版本 | 最终参数 | 结果 | 备注 |
|---|---|---|---|---|---|
| 2026-12-21 | 本机 Win11 26H2（已安装 Claude Code） | 2.1.335 | `--bare --restricted --strict-mcp-config --tools Skill --no-session-persistence` | 通过 | 在线冒烟 + `-p` 只读端到端；使用环境中的兼容网关 Token |
|  |  |  |  |  | 待干净 Win10/Win11 验证 |