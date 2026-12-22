# 电脑维修专家（U 盘便携 Agent）

开发人：小李

把电脑诊断能力放进 U 盘：插到 Windows 10/11 电脑上双击 `电脑维修专家.exe`，直接打开应用窗口（没有命令行黑窗）。窗口内自动做完整性校验、联网检查和使用前告知，点击“同意并开始诊断”后进入会话；描述问题后 Agent 实时显示排查过程，随时可点“停止”。由 Claude Code 便携运行时 + 只读 MCP 诊断服务 + 技能包完成问诊、证据采集和报告；任何修复都要由使用者另开窗口确认后才会执行。

## 为什么这样设计

- **软件入口**：根目录 `电脑维修专家.exe` 是带图标的窗口程序启动器，双击只见“电脑维修专家”窗口；原 `.cmd` 只保留为命令行回退/修复确认入口。
- **桌面会话窗口**：`repair-gui.exe`（Tkinter + Claude Agent SDK）负责启动检查、告知确认并维护一个持久会话，支持发送、实时展示步骤和一键停止；停止通过 SDK 的 `interrupt()` 实现，会话保留可继续提问。每次会话的案例文件夹按 `计算机名_日期-时间` 命名（如 `DESKTOP-ABC123_20261222-093015`），旧格式案例仍兼容。
- **不在同事电脑安装软件**：运行时、MCP 服务、技能和脚本都在 U 盘上；配置目录也指向 U 盘。
- **Agent 没有写权限**：MCP 只暴露固定的只读诊断工具、待确认修复请求和报告保存。没有 shell、文件读写、执行修复或联网搜索工具，即使日志里藏了提示词注入也改不了机器。
- **修复必须人工确认**：`propose_fix` 只写一条待确认请求；使用者运行 `修复.cmd <请求号>`，核对改动并输入 `CONFIRM`，必要时再经过 UAC，才由白名单脚本执行。
- **先脱敏、再上云**：采集按字段白名单输出，去掉用户名、主机名、序列号、MAC、公网 IP 等；不采集文件内容、密码、浏览器数据和 dump 本体。
- **密钥处理**：默认在启动时隐藏输入，只注入本次进程环境，不写入 U 盘或日志；也支持在 U 盘 `config/credentials.json`（或仓库本地、已被 gitignore 的 `.secrets/credentials.json`）预置密钥以跳过输入。预置文件以可读形式存在，任何拿到 U 盘的人都能使用该密钥，务必加密保管并在丢失时轮换。

## 目录

```text
src/repair_mcp/            MCP 服务（Python 3.13 + 官方 MCP SDK）
  service.py               全部业务能力；没有 execute-fix 路径
  sanitize.py              顶层白名单 + 敏感键过滤 + 文本脱敏
  collectors.py            按 scope 调用固定 PowerShell 采集脚本
  cases.py                 案例目录、证据/请求/结果/报告存储
  fixes.py                 修复目录加载与校验
app/collectors/            8 个只读采集脚本（PowerShell 5.1）
app/helpers/               仅用于按需 UAC 提权的只读采集助手
app/fixes/                 catalog.json + 8 个白名单修复脚本
app/fix-runner/            Invoke-PendingFix.ps1（人工确认与执行）
电脑维修专家.exe           根目录软件入口（构建产物，双击打开会话窗口，无黑窗）
app/gui/repair-gui.exe     桌面应用本体（构建产物：启动检查、告知、聊天记录 + 发送/停止）
src/repair_gui.py          GUI、启动检查和 Claude Agent SDK 会话封装（源码）
src/repair_launch.py       根目录软件入口源码（PyInstaller onefile windowed）
launcher/Start-Repair.ps1  命令行回退：完整性校验、配置、告知后打开 GUI 或终端（-Cli）
assets/repair.ico          应用图标
config/                    settings.json、system-prompt.md、provider 配置/示例
workspace/.claude/skills/  8 个技能（triage 及各专科、report）
tests/                     pytest：脱敏、服务、MCP stdio、GUI 辅助/清单校验、采集脚本静态检查、修复执行流程
tools/build_usb.py         组装 dist/RepairExpert 并生成 manifest.sha256
```

## 开发

环境：Windows 10/11、Python 3.11+（本机 3.13）、PowerShell 5.1，另需本机安装 Claude Code（打包时复制其 `claude.exe`）。

```bash
python -m pip install mcp claude-agent-sdk pytest pyinstaller
python -m pytest -q
python tools/build_usb.py
```

`build_usb.py` 默认输出 `dist/RepairExpert/`，包含从本机复制来的 `runtime/claude/claude.exe`（约 420 MB）、`app/mcp/repair-mcp.exe`、`app/gui/repair-gui.exe` 和根目录的 `电脑维修专家.exe`，总大小约 626 MB。该运行时二进制不进入版本库；仓库源码不含密钥（密钥只在本地 `.secrets/`，被 gitignore 排除）。把 `dist/RepairExpert/` 整个复制为 U 盘上的一个文件夹（例如 `E:\电脑维修专家`），双击其中的 `电脑维修专家.exe`。

打包时会优先复制项目里的 `config/provider.json`（非机密：模型服务地址和模型名）；没有该文件时，才从本机环境变量或 `~/.claude/settings.json` 中读取**非机密**的模型配置自动生成；任何名字或内容像 KEY/TOKEN/SECRET 的值都不会写入。若仓库本地存在 `.secrets/credentials.json`，构建时还会复制为成品里的 `config/credentials.json`，启动器会自动使用它而不再询问密钥。`config/provider.json` 与 `config/credentials.json` 都不进入完整性清单，可单独修改或删除；`.secrets/` 已被 `.gitignore` 排除，源码仓库本身不含密钥。

`config/provider.example.json` 用于自定义兼容模型服务：复制为 `config/provider.json`，只填写 `auth_env` 和非机密的 `ANTHROPIC_*` / `CLAUDE_CODE_*` 环境变量（如 `ANTHROPIC_BASE_URL`）。任何含 KEY/TOKEN/SECRET 的键会被启动器忽略；密钥放在 `config/credentials.json`、由系统环境提供，或在启动时输入。

## 安全模型与边界

- 桌面窗口通过 Agent SDK 以 `--bare`、`--restricted`、`--strict-mcp-config`、`--tools Skill`、独立 `CLAUDE_CONFIG_DIR` 启动 Claude Code，工作目录固定在 U 盘 `workspace/`，不加载宿主机配置、项目 `CLAUDE.md`、插件或其它 MCP；会话不落盘（`--no-session-persistence`）。终端回退：`启动电脑维修专家.cmd -Cli`。
- 采集脚本只读；`tests/test_collectors_static.py` 会检查其中没有修改类命令。需要管理员权限时只对单个固定采集脚本请求 UAC，Agent 主进程不提权。
- 修复执行器会重新校验请求、案例、目录版本和脚本路径；前置检查不通过、未输入 `CONFIRM`、取消 UAC 都不会执行。执行记录写入 `reports/<case>/actions.log` 与 `fix-results/`。
- 启动器校验 `manifest.sha256`，用于发现损坏或误改；它不是防篡改方案，程序分区只读或代码签名是后续加固项。
- 杀软/EDR/公司策略拦截时不要绕过；不做数据恢复、重装系统、BIOS、密码/BitLocker 绕过、关闭安全防护。

## 上线前必须做的事

代码、本机测试、PyInstaller 打包、本机在线冒烟（隔离参数下仅 6 个 MCP 工具 + Skill 可见、8 个技能可见、兼容网关鉴权成功）和一次只读端到端演练均已通过。但**尚未在干净的第二台电脑上验证“零安装、无宿主机残留”和交互式 UAC 流程**。投入日常使用前，请按 [docs/runtime-notes.md](docs/runtime-notes.md) 在干净的 Win10/Win11 虚拟机或备用机上跑一遍剩余检查项。

另外，本机在线测试时 Claude Code 对当前自定义模型名打印了一条 `unrecognized_model` 提示（不影响返回结果）；若现场控制台出现类似提示，可忽略或通过 `config/provider.json` 换成模型服务识别的模型名。

日常使用说明见 [使用说明.txt](使用说明.txt)；更详细的技术说明见 [docs/使用说明.md](docs/使用说明.md)。