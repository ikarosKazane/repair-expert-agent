---
name: network
description: 诊断无法上网、网页打不开、DNS 解析失败、网络时断时续、代理/VPN 异常、IP 地址获取失败（169.254）等问题。适用于网络连接类故障排查。
---

# 网络故障排查

## 采集

1. `collect("overview")` 复用或执行。
2. `collect("network")`，按需读取 `adapters`、`ipv4_addresses`、`default_gateways`、`dns_servers`、`proxy`、`hosts_entries`、`vpn_connections`、`probes`。
3. 只读探测需要几秒；`probes.gateway_ping_ok` 为 false 时先看 `notes`：ICMP 可能被网关禁用，不能仅凭它判定断网。

## 排查顺序（从下往上）

1. **网卡是否连上**：`adapters` 里物理网卡/WLAN 的 `status` 是否为 `Up`/`Disconnected`；虚拟网卡（WSL、VPN、虚拟机）可能干扰判断，优先看物理适配器和当前有默认网关的那个。
2. **是否有可用 IPv4**：`ipv4_addresses` 中是否出现 `169.254.x.x`（自动私有地址，表示 DHCP 没拿到地址）；`default_gateways` 是否为空或指向异常。
3. **网关是否可达**：`probes.gateway_ping_ok`，结合上一步。能 ping 网关但网页打不开，问题多在 DNS/代理；连网关都 ping 不通，先查 Wi-Fi/网线和路由器。
4. **DNS 是否正常**：`dns_servers` 是否为空、是否被改成不认识的地址；`probes.dns_resolve_ok` 为 false 而 IP 连接正常，指向 DNS。公网 DNS 在脱敏后显示为 `[public-ip]`，这表示“公共解析器”，不一定是问题。
5. **代理 / VPN / hosts**：`proxy.proxy_enabled` 为 true 或存在 `proxy_server`，询问是否是使用者有意配置；`vpn_connections` 是否有连接残留；`hosts_entries` 是否把常用域名指到了异常 IP。`proxy_server` 在代理未启用时仍可能有历史值，不要仅凭该值判断被劫持。
6. **TCP 连通性**：`probes.internet_tcp_443_ok` 为 false 而 DNS 正常，说明到外网的 TCP 连接失败，可能是出口防火墙、代理、路由器或运营商。

## 可以提出的修复（按证据选一个最匹配的）

- DNS 解析异常且其他正常：`list_fixes("network")` → `propose_fix("flush-dns", ...)`。影响最小，先试它。
- 拿到 169.254 地址或 DHCP 明显失败：`renew-dhcp`（需管理员，网络会短暂中断）。
- 多种网络异常、代理/VPN 残留、ping 网关正常但几乎全部应用异常，且已排除 DNS 和代理：才考虑 `reset-network-stack`。必须强调需要重启，VPN/静态 IP 可能要重配。
- 一次只提一个；先低风险后高风险。使用者拒绝或没时间重启时，给出手动步骤。

## 人工步骤示例

- 关闭再打开 Wi-Fi/网线；重启路由器（提醒会影响同网其他人）。
- 在“设置 → 网络和 Internet → 代理”核对代理；在浏览器里关闭不需要的代理扩展。
- 用 `ipconfig /all` 核对 DHCP 和 DNS（让使用者自己运行，你不要声称已运行）。
- 公司网络/需要认证的 Wi-Fi：先完成认证或联系 IT，不要建议绕过。

## 收尾

- 修复后需要复查时，请使用者运行修复并回报，再用 `get_fix_status` 看结果；可以再 `collect("network")` 验证，但最多复查一次。
- 最后用 `report` 技能保存记录。