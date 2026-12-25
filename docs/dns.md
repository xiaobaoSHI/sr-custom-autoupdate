# DNS 设置与验收

目标是让受保护域名的 DNS 走代理，远程解析不可用时也不交给国内公共 DNS。业务连接仍按黑名单分流。新配置使用 Cloudflare 的两条加密地址，同一服务商整体不可用时，部分未列入国内解析例外的网站也可能无法解析。

## Shadowrocket

更新现有配置文件，重新启用并选择「配置」模式。节点订阅和配置文件是两个入口。检查生效配置的 [General]，主、备 DNS 均为带 `#proxy` 的 HTTPS 地址；若模块覆盖了 DNS，先处理冲突。日常版为显式直连域名另设国内 DoH。隐私版也保留直连兜底，但不设置国内直连 DNS。需要支持 DNS-over-PROXY 的客户端版本。

两版均要求接管常规 53 端口，关闭直连域名使用系统 DNS，并在代理节点不支持 UDP 时拒绝降级。部分语音、游戏可能需要支持 UDP 的节点。使用代理时还可能由远端节点自行解析域名，节点侧使用的解析器由服务商决定。

## Clash Verge Rev

1. 在 3X-UI 保留原路由地址和现有节点。面板 v3.7.0 的 [远程路由字段限制](https://github.com/MHSanaei/3x-ui/blob/v3.7.0/internal/sub/clash_service.go#L911-L925) 会过滤 DNS。若仍看到旧规则，等面板刷新缓存后再更新客户端订阅。
2. 在 Clash Verge Rev 的「订阅」页，右键**本条订阅**，编辑扩展配置。先保存原文，将 [clash_dns.yaml](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/custom/clash_dns.yaml) 合入。已有 `dns`、`tun` 键要合并或替换，避免重复键。保留必要的局域网路由和 hosts，移除会覆盖本策略的公共 fallback、direct-nameserver 或全局 DNS 覆写。
3. 选择规则模式，确认 `PROXY` 组选中了可用代理节点。打开 TUN 才能接管不遵循系统代理的应用。检查最终运行配置的 `dns.nameserver` 含 `#PROXY`，`tun.dns-hijack` 包含 UDP、TCP 的 53 端口，`strict-route` 为 true，规则最后为 `MATCH,DIRECT`。扩展本身不强行打开 TUN。

使用 Fake-IP 时，常规 A 查询可直接返回映射地址。需要实际查询时由 `#PROXY` 指定出口。节点和明确列出的国内站点使用直连加密 DNS。此策略使用指定的代理组，无需额外打开 respect-rules。严格路由可能影响其他 VPN 或虚拟机。参见 [扩展配置](https://www.clashverge.dev/guide/extend.html)、[Mihomo DNS](https://wiki.metacubex.one/config/dns/) 和 [TUN](https://wiki.metacubex.one/config/inbound/tun/)。

## v2rayN

按 [Xray 一次性设置](v2rayn.md) 操作。确认活动路由为 AsIs，自定义 DNS 同时覆盖普通模式和 TUN。不要在 Clash 与 v2rayN 之间同时启用两个 TUN。

## 如何判断是否生效

| 场景 | 应看到的结果 |
| --- | --- |
| 清缓存后打开 ChatGPT，下载文件或刷新 Gemini | 客户端日志中主站、静态资源、文件和 API 域名都命中代理 |
| 访问百度、京东、未列入名单的网站 | 连接直连。百度和京东可单独使用国内加密 DNS |
| 访问原有 NAS 和组网 IP | IP 仍直连。私有域名依赖原有 hosts、mDNS 或局域网 DNS，若只在内网可解析，应为该私有域名单独保留映射 |
| 代理解析故障 | 受保护域名应失败或继续使用代理解析。清缓存，用新子域复测，不能出现同一域名转到本地解析器的记录 |
| 切换 Wi-Fi、蜂窝、睡眠唤醒、重连 TUN | 每种网络分别重测。确认没有通过另一张网卡或原生 IPv6 绕出 |

要验证 DNS，优先在客户端日志和真实物理网卡上交叉检查。可在自己的电脑用 Wireshark 显示过滤器 `dns || tcp.port == 853 || udp.port == 853` 检查明文查询与常见 DoT/DoQ 连接。对照代理日志和 DoH 目的地址，受保护域名不应产生本机到公网解析器的直连请求。仅看检测网页的出口 IP、单一 DNS 运营商名称或 53 端口没有流量，都不足以证明无泄露。重复测试时先排除浏览器独立安全 DNS、系统加密 DNS 描述文件与其他代理的影响。

黑名单无法识别所有未知 IP、应用自带加密解析、任意 STUN 和系统绕行。两份桌面 DNS 配置仅限制 DNS 的 IPv6 应答，无法阻止所有 IPv6 字面地址；未全局阻断 UDP/443、WebRTC 或修改系统防火墙。若一定要保证设备在代理断开时不从其他接口发送查询，需要额外验证设备侧网络限制。

## 回退

先恢复客户端原先保存的 DNS 配置和路由策略。需要回退规则时，可用 [升级前固定快照](https://github.com/xiaobaoSHI/sr-custom-autoupdate/tree/d08baf3957cd625db5d81d3eeea363d8a5868caf/dist) 临时导入本地文件，原订阅地址无需删除。DNS 扩展是一次性本地配置，仓库升级或回退不会自动替换它。
