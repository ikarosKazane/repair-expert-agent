---
name: disk-health
description: 诊断磁盘空间不足、硬盘报错、SMART 健康异常、BitLocker 状态、文件系统问题或系统盘快满导致的卡顿。适用于磁盘与存储类故障排查。
---

# 磁盘与存储健康

## 采集

1. `collect("overview")` 复用或执行，先看各卷剩余空间。
2. `collect("disk")`，读取 `physical_disks`、`volumes`、`bitlocker`。
3. 非管理员运行时，`bitlocker` 往往返回“拒绝访问”，`physical_disks` 的 `reliability_available` 可能为 false。这**不是磁盘坏的证据**。如果 BitLocker 状态或 SMART 计数器对判断很关键，先告诉使用者会弹出 UAC，再调用 `collect("disk", elevate=True)`；对方拒绝就基于现有证据说明局限。

## 怎么解读

- `physical_disks.health` 为 `Healthy` 只代表 Windows 存储栈报告健康；为 `Warning`/`Unhealthy` 时风险更高。`operational` 含 `Lost Communication`、`Predictive Failure` 等要重点关注。
- `reliability_available=false` 或计数为 `null`：常见于 NVMe/USB 桥接/RAID 驱动不支持，也可能只是没管理员权限。不能据此说“没有坏道”或“盘要坏了”。
- 有数值时：`wear_percent` 很高（如 >80%）、`read_errors`/`write_errors` 持续增长、`temperature_c` 异常高，结合使用年限和症状才有意义。单次高温也可能是刚高负载完。
- `volumes.free_percent`：系统盘低于 10% 会明显影响更新、虚拟内存、休眠和程序运行；低于 5% 属于紧急。建议先备份/清理个人文件、移动大文件、运行存储感知、清理 Windows 更新缓存（后者让使用者自行操作）。
- `volumes.health`/`operational` 出现 `Warning`、`Unhealthy` 时记录并按下面处理。
- BitLocker：看 `volume_status`、`protection_status`、`encryption_percent`。不要索要恢复密钥；如果系统盘在解密中或 BitLocker 报错，建议先备份恢复密钥到安全位置并联系 IT，不要自动挂起/关闭 BitLocker。

## 可以提出的修复

- 磁盘类问题**没有**自动的“修坏道”修复。`list_fixes` 里没有磁盘修复条目是正常的，不要硬套网络或打印修复。
- 文件系统检查属于人工步骤，并且可能耗时或需要重启：
  - 只读扫描：在管理员终端运行 `chkdsk C: /scan`；
  - 需要修复时由使用者决定是否运行 `chkdsk C: /offline:scan` 或安排重启修复，**先备份重要数据**。
- 如果 `health` 为 Unhealthy、SMART 明确报故障、或出现异响/频繁掉盘：建议立即备份并停止写入，转人工更换硬盘，不要反复跑压力测试。
- 可以提供的安全建议：使用厂商磁盘工具做进一步检测（只读或由使用者启动）、确认备份是否可用。

## 人工步骤的写法

给使用者可执行的命令时，注明“在你自己的管理员终端里运行”，例如：

```text
chkdsk C: /scan
```

并说明它只扫描不修复（`/scan` 在线扫描）。不要声称你已经运行过。

## 收尾

- 在报告里明确：哪些结论有数据支持、哪些因为权限/驱动缺失无法确认。
- 用 `report` 技能保存。