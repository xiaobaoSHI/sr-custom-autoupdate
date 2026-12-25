# v2rayN 7.25.6 / Xray 设置

保留原节点、原路由 URL 和黑名单模式。先导出现有路由，复制保存旧 DNS 设置。下面的 JSON 只适用于 **Xray**，使用 sing-box 的节点不要照填。

## 更新已有路由

1. 进入「路由设置」，编辑正在使用的黑名单规则集。核对 [原路由地址](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/dist/v2rayn_daily.json)，点击「从订阅 URL 中导入规则」。
2. 询问是否追加时选 **否**，完整替换。若在该规则集手工加过规则，先单独备份。
3. 将该规则集的 **Domain Strategy** 从旧建议 `IPOnDemand` 改为 **`AsIs`**。检查最后一组为 `0-65535 → direct`，保存并选中此规则集。

以后更新继续用同一个 URL。节点的定时更新只刷新节点。详见 [URL 导入代码](https://github.com/2dust/v2rayN/blob/7.25.6/v2rayN/ServiceLib/ViewModels/RoutingRuleSettingViewModel.cs#L294-L341) 和 [后台任务](https://github.com/2dust/v2rayN/blob/7.25.6/v2rayN/ServiceLib/Manager/TaskManager.cs#L87-L129)。

## 一次性设置加密 DNS

进入「DNS 设置」的 Xray 自定义 DNS 页面。保留旧配置副本，按表设置。

| 位置 | 填写内容 |
| --- | --- |
| 启用自定义 DNS | 开 |
| HTTP/SOCKS | 复制 [v2rayn_dns.json 全文](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/custom/v2rayn_dns.json) |
| TUN | 同一份 JSON 全文 |
| 直连出站域名策略 / Freedom | `UseIPv4`，让直连出站优先使用内置解析。此处与路由的 AsIs 是不同设置 |
| 节点域名解析 DNS / DomainDNSAddress | `https+local://223.5.5.5/dns-query`，单独解析代理节点域名，避免启动时互相依赖 |

保存并重新连接。检查实际运行的 Xray 配置中 `dns.servers` 已变更。已有自定义 hosts 时先合并，避免丢失 NAS 或公司内部域名。需要整机接管时启用 TUN，确认 DNS 请求确实进入内核。HTTP/SOCKS 模式下，应用应把目标域名交给代理，例如选择 SOCKS5 远端解析。

## 检查纯 TUN 模式下的 IPv6 分流

保持同一节点，开启 TUN，选择「清除系统代理」。在新窗口打开 [BrowserLeaks](https://browserleaks.com/webrtc)，核对本次刷新时间之后的日志。为排查 IPv6 字面地址，可用 `2604:a880` 筛选。测试其他网站前记得清空筛选。

- `[2604:a880:800:10::e6:b001]:443` 是已观察到的探测目标。直接使用 IP 时可能没有可供分流的域名。日常版用单地址 `/128` 将它交给代理，应看到 `[tun -> proxy]`。若节点没有 IPv6 出口，探测可能失败。页面没有显示 IPv6 时仍要查看日志。
- `[tun -> direct]` 表示 Xray 收到连接后选择了直连。直接访问 IP 无需先查询域名，调整 DNS 的 `UseIPv4` 无法阻断这种访问。页面上方的远端 IPv6、WebRTC 公网地址与 DNS 解析器需分别核对。
- 保留黑名单的默认直连。未命中规则的其他纯 IP 仍可能看到本机公网地址。请另测实际使用的代理服务、国内站点和 NAS。排查新目标时，核实服务归属后只添加必要的**目标**地址，不要提交个人地址或整个托管商网段。

## 为什么要改两个地方

- 路由 JSON 是 [RulesItem 数组](https://github.com/2dust/v2rayN/blob/7.25.6/v2rayN/ServiceLib/Models/Entities/RulesItem.cs)。它只表达分流。客户端开启 TUN 后还会 [提前插入内置 IP 和 53 端口规则](https://github.com/2dust/v2rayN/blob/7.25.6/v2rayN/ServiceLib/Services/CoreConfig/V2ray/V2rayRoutingService.cs#L5-L64)。`AsIs` 避免仅为检查网段而提前查址。原始 IP 及可见的嗅探域名仍可匹配。纯域名不会因后来解析到某个网段而改变分流。
- [简单 DNS 的直连兜底](https://github.com/2dust/v2rayN/blob/7.25.6/v2rayN/ServiceLib/Services/CoreConfig/V2ray/V2rayDnsService.cs#L300-L333) 可能把直连 DNS 用作备用。这里改用独立的 [自定义 DNS](https://github.com/2dust/v2rayN/blob/7.25.6/v2rayN/ServiceLib/Services/CoreConfig/V2ray/V2rayDnsService.cs#L432-L523)。仅明确列出的国内站点和节点使用本地 DoH，`skipFallback` 将它从公众域名的备用解析中排除。其余查询使用两条经代理的 HTTPS 路径。不要把公网解析地址改成 `https+local`。
- 这里只限制该 DNS 配置返回的地址族，未修改 Windows 网卡。直连出站解析失败、应用自带 DoH、系统多网卡、IPv6 和其他虚拟网络仍须按 [验收方法](dns.md) 复核。仅更新路由不能取代这些步骤。

参考 [Xray 路由语义](https://xtls.github.io/config/routing.html) 与 [Xray 内置 DNS](https://xtls.github.io/config/dns.html)。
