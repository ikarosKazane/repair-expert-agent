---
name: security-check
description: 只读检查 Windows 安全状态：Defender、防火墙、威胁历史、可疑启动项、安全启动/TPM 线索，以及证书过期提醒。适用于“安全体检”、怀疑中毒、杀毒软件被关闭等情况；不提供绕过或关闭安全防护的建议。
---

# 安全状态检查

## 采集

1. `collect("overview")` 复用或执行，看系统版本、启动时间、安全启动/TPM 字段（可能为 null）。
2. `collect("security")`：`defender`、`threats`、`firewall`、`startup`、`expiring_certificates`。
3. 部分 Defender/防火墙字段在非管理员下可能不完整；`elevation_hint` 为 true 且有字段缺失时，可说明原因后调用 `collect("security", elevate=True)` 做一次只读重采。

## 怎么解读

- `defender.antivirus_enabled`、`real_time_protection_enabled`、`am_service_enabled` 是核心项；任何一项为 false 都需要重视。但安装了第三方安全软件时，Defender 主动关闭属于常见现象，先问使用者电脑上装了什么安全软件，不要直接判定中毒。
- `antivirus_signature_age_days` 很大或为 null：可能很久没更新，也可能是内网/第三方接管。建议先连接到公司网络并检查 Windows 更新，不要建议下载来源不明的“专杀工具”。
- `threats`: `active_threats > 0` 或 `active=true` 说明有未清除的威胁，优先交给 IT/安全人员处理；`recent_detections` 里 `action_success=true, active=false` 表示 Defender 已处理。`threat_id` 是数字编号，不要凭空解释成某个病毒名。
- `firewall`：三个配置文件（Domain/Private/Public）都应为 `enabled=true`。`default_inbound_action=NotConfigured` 不等于关闭；只看 `enabled`。如果防火墙被禁用，询问是否有公司安全软件接管，并建议开启或联系 IT。
- `startup`：只显示名称、可执行文件和来源。不认识的启动项不等于恶意软件，先问使用者是否认识/是否是公司软件。不要建议直接删除注册表项；可以建议在任务管理器禁用并观察。
- `expiring_certificates`：列出本机计算机证书存储中 30 天内到期（或 90 天内刚过期）的证书；很多与日常使用无关。只有和 VPN、Wi-Fi 企业认证、打印机/驱动签名等相关时才需要提醒，不要夸大。
- `overview.security_boot` 里 `secure_boot_enabled=null`、`tpm=null` 通常只是当前权限/固件接口读不到，不要直接说“安全启动没开”。

## 边界

- 本工具不提供：杀毒扫描、清除恶意软件、关闭/绕过 Defender、修改防火墙规则、改启动项、改 UAC、解锁 BitLocker、查看浏览器密码或聊天记录。
- 发现可疑迹象时，给安全的人工步骤：断开可疑网络共享/不要插入陌生 U 盘、不要安装来源不明的“驱动更新器”、联系 IT 做进一步扫描、从备份恢复重要文件。
- 可以提出的修复目录里通常没有安全相关项（`list_fixes` 返回什么就以什么为准）；不要为了“处理安全问题”硬套 `resets` 或重启服务。

## 收尾

- 报告里分开写“确认正常”“异常/需关注”“无法确认（权限/第三方软件）”。
- 用 `report` 技能保存。