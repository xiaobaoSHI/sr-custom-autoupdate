# 小火箭、v2rayN 与 Clash 共用黑名单

**原有链接全部保留。** 命中名单走代理，其他连接默认直连。先备份当前配置，更新时保留原节点和代理组。不要把路由地址填进节点订阅。

**NAS / Docker 的独立 mihomo 服务** 使用 [四份 HTTP 规则集及热加载说明](nas/README.md)，可直接取用 [配置片段](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/nas/config.fragment.yaml)。此入口针对已有 `Proxy` 组的服务端，和下方的客户端订阅分开维护。

| 客户端 | 固定文件 | 已订阅时怎么更新 |
| --- | --- | --- |
| Shadowrocket 日常版 | [原地址](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/dist/sr_top500_banlist_custom_daily.conf) | 更新正在使用的配置文件，重新启用，选择「配置」模式 |
| Shadowrocket 隐私版 | [原地址](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/dist/sr_top500_banlist_custom_privacy.conf) | 同上。两版选一份即可 |
| v2rayN 7.25.6 / Xray | [路由 JSON](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/dist/v2rayn_daily.json) | 原规则集从订阅 URL 导入，询问是否追加时选「否」，策略选 `AsIs` |
| 3X-UI → Clash Verge Rev / Mihomo | [路由 YAML](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/dist/clash_daily.yaml) | 保持面板原 URL，等缓存更新后刷新客户端原订阅，使用规则模式，PROXY 选择真实节点 |

## 首次启用 DNS 保护

- 小火箭的两份配置都包含主备 DoH、53 端口接管和不支持 UDP 时拒绝直连降级。日常版为明确直连的域名另设国内加密解析。隐私版不设直连 DNS，并拒绝 IPv6 字面地址。
- v2rayN 的路由更新不替换 DNS。按 [Xray 一次性设置](docs/v2rayn.md) 填入 [DNS 配置](custom/v2rayn_dns.json)，普通和 TUN 两栏都要填。更新节点订阅不会刷新这份路由。
- Clash 的 3X-UI 远程路由入口只接受路由相关字段。按 [Mihomo 一次性设置](docs/dns.md#clash-verge-rev) 将 [DNS 扩展](custom/clash_dns.yaml) 用在该订阅上。保留现有节点、代理组与 TUN 开关。
- **既有 DNS 覆写、浏览器安全 DNS、应用自带 DoH、其他 VPN 及系统旁路都可能改变结果。** 请看 [验证、故障排查和回退](docs/dns.md)。路由文件本身无法控制终端上的所有解析。

## 分流原则

[公共规则](custom/rules_prepend.conf) 在 [Johnshall 上游](https://johnshall.github.io/Shadowrocket-ADBlock-Rules-Forever/sr_top500_banlist.conf) 前生效。包括 OpenAI、Gemini、Antigravity、Claude、Cursor、GitHub、Hugging Face、Cloudflare 和解析器地址。域名规则优先，网段规则只检查已有 IP，不为查名单额外发起 DNS。Apple News 在小火箭保留远程引用，在另外两端构建时展开。

用后缀和精确域名替代七个宽泛关键词。例如 `forms.gle` 走代理，`single.example.cn` 直连。局域网、组网地址和原自建节点例外保留。域名未命中时，即使 DNS 走代理，业务连接依然可以直连。只有 IP、缺少可识别域名且未命中代理网段的连接会直连，这是黑名单模式的边界。

## 构建与验证

北京时间每天 08:30 计划构建，实际启动可能延后。[工作流](.github/workflows/build.yml) 使用同一次上游快照生成两份小火箭配置，再依次生成 v2rayN 和 Clash 路由。检查全部通过后在 main 同一提交更新五个 dist 文件。[转换记录](dist/v2rayn_daily.meta.json) 仅供审计。请修改源文件，直接改 dist 会被下次构建覆盖。

```bash
python3 scripts/build.py
python3 scripts/build_v2rayn.py
node scripts/build_clash.mjs
node --test tests/test_clash.mjs
python3 -m unittest discover -s tests -v
```

本地离线构建可给第一个命令加 `--upstream-file 路径`，提供含 `[Rule]` 的原始上游文件。第二个命令可加 `--ruleset-file https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Shadowrocket/AppleNews/AppleNews.list=tests/fixtures/AppleNews.list`。

PR 另在 Linux x86_64 下载 [固定版本与 SHA-256](tests/test_native_dns.py) 的官方 Xray、Mihomo 内核，用本机拒绝连接的代理观察两个 DoH 目标。可执行 `TEST_NATIVE_DNS=1 python3 -m unittest tests.test_native_dns -v` 复测。普通每日构建不下载内核。该测试不启动系统 TUN，也不验证生产节点或手机网络。
