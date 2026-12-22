---
name: pc-slow
description: 诊断电脑变慢、开机慢、卡顿、高内存/CPU占用、风扇狂转、更新后变慢，以及电池、电源计划和睡眠唤醒问题。适用于性能类故障排查。
---

# 电脑变慢 / 性能 / 电源

## 采集

1. 已有 `overview` 就复用；没有先 `collect("overview")`。
2. 调用 `collect("performance")`。需要看原始进程列表或启动项时 `read_evidence` 的 `top_cpu`、`top_memory`、`startup`、`stopped_auto_services`、`pending_reboot`、`memory`。
3. 如果 `overview` 显示系统盘剩余空间低于 15%，再 `collect("disk")` 看卷和磁盘健康；磁盘健康问题优先于“软件慢”。
4. 电池/睡眠问题调用 `collect("power")`。

## 怎么解读

- `memory.used_percent` 高（例如 >85%）且 `top_memory` 长期是同一批进程，才更像内存压力；单次快照不能证明内存泄漏。重启后是否恢复是关键线索。
- `top_cpu.cpu_seconds` 是进程启动以来的累计 CPU 秒数，**不是**当前 CPU 占用率。启动很久的浏览器/聊天软件累计值大很正常；要看“谁在持续吃 CPU”，需要结合使用者描述和是否刚开机。
- `pending_reboot.any_pending` 只说明有重启待处理；`pending_file_rename` 在日常系统里也常见，不要单独据此下结论。如果是 Windows 更新后变慢，优先建议保存工作后重启再观察。
- `hotfixes` 只列出最近几条补丁；可以说明更新时间线，但不要断言“某个补丁一定导致”。
- `stopped_auto_services` 里很多是触发启动的合法服务（如更新服务），不要把它们都当成故障；只有和症状直接相关的服务才提，例如 `Spooler`、`Audiosrv`、`Dnscache`。
- `startup` 只显示名称、可执行文件和来源。常见的高影响启动项可以建议使用者在“任务管理器 → 启动应用”里自行禁用，并说明影响；目前没有自动禁用启动项的修复。
- 磁盘空间紧张（`volumes.free_percent` 低于 10%）本身就会导致更新、休眠、打印和程序卡顿。可以建议清理个人文件和存储感知；不要未经确认删除文件。

## 电源 / 电池

- `battery.health_percent` 需要设计容量和满充容量都有值才可靠；为 `null` 时说明“固件未提供”，不要编造健康度。
- 电池不耐用先问：使用多久了、是否高性能模式、后台程序、是否长期插电。健康度低于 80% 可以建议评估更换，但最终以厂商工具/实际续航为准。
- 睡眠无法唤醒：看 `sleep_events` 和 `last_wake` 的时间分布；`powercfg /sleepstudy`、`powercfg /energy` 可以让使用者在管理员终端手动运行，工具不会自动运行它们。

## 可以提出的修复

- 仅当有对应证据时才 `list_fixes` 并 `propose_fix`，例如：
  - 内存/CPU 高与打印服务无关时不要提 `restart-spooler`。
  - 本技能可用的修复主要是 `restart-audio-service` 等外围项；性能问题通常没有直接自动修复，以人工操作和观察为主。
- 没有合适的修复条目时，直接给人工步骤（保存工作后重启、禁用具体启动项、清理磁盘空间、更新驱动/BIOS 走厂商工具），不要把不相关的修复硬套上去。