---
name: printer-devices
description: 诊断打印机无法打印、打印任务卡住、打印服务异常、设备管理器报错、没有声音、蓝牙/USB 外设异常等问题。适用于打印机和外围设备类故障排查。
---

# 打印机与外设

## 采集

1. `collect("overview")` 复用或执行。
2. `collect("devices")`：`printers`、`print_environment`、`problem_devices`、`sound_devices`、`bluetooth_devices`、`usb_host_controllers`。
3. 打印问题可以再 `collect("performance")` 看 `key_services`（Spooler 状态）和 `startup`；但通常 `print_environment` 已经够用。

## 打印机怎么判断

- `print_environment.spooler_status`：
  - `Stopped`/`missing` → 先考虑 `restart-spooler`（若启动类型为 Disabled，修复会拒绝并建议人工处理启动类型）。
  - `Running` 但无法打印 → 看打印队列是否卡住：`spool_queue_files` 大于 0（大于 0 表示有滞留文件；`null` 表示当前权限读不到队列目录）。
- `printers`：`work_offline=true` 常见于“脱机使用打印机”被勾选或连接中断；`status` 是 Windows 的数值状态，不要强行翻译成具体硬件故障。默认打印机 `default=true` 是否和纸面打印机一致，也是常见“打错机器/找不到打印机”的原因。
- 打印任务卡住、无法取消、`spool_queue_files` 有文件：可以提出 `clear-print-queue`。**必须明确告知队列里的任务会被永久删除，需要重新提交**。
- 驱动/端口/网络打印机 IP 问题：给人工步骤（核对打印机 IP、重新添加打印机、从厂商装驱动）。不要建议删除所有打印机或改注册表。
- 能打印但乱码/偏色：更可能是驱动或硬件，重启 Spooler 无效，优先人工。

## 声音与设备

- `sound_devices`：`status` 非 OK、`error_code` 非 0 表示设备有问题码，可建议在设备管理器查看或重装驱动/重启。没有声音且音频服务停止/异常时，可提出 `restart-audio-service`。
- `problem_devices` 的 `problem_code` 是 Windows 设备问题码（如 28 缺驱动、43 设备报告问题、10 无法启动）。结合设备名称给人工步骤：重新插拔、换 USB 口、重装驱动、断电重启。不要编造代码含义，拿不准就描述“设备管理器报告问题码 N”。
- 蓝牙/USB 设备列表只包含当前连接/存在的问题设备；看不到某个设备不代表驱动一定坏了，先问是否配对/插好。
- 一次只提出一个最匹配的修复。若重启 Spooler 后仍有队列卡住，再让使用者确认清理队列；不要一开始就提 `clear-print-queue`。

## 收尾

- 修复后请使用者回报，并用 `get_fix_status` 查看结果；必要时请对方再打印一张测试页。
- 用 `report` 技能保存记录。