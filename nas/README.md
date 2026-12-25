# NAS 上的 mihomo 分流

下载 [config.fragment.yaml](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/nas/config.fragment.yaml)。这份片段只包含 `rule-providers` 和 `rules`，适用于 `mode: rule` 且已有 `Proxy` 出口的 mihomo。保留现有入站、节点、代理组、认证、DNS 和控制器设置。

## 加载顺序

| 顺序 | Raw YAML | 条数 | 出口与范围 |
| --- | --- | ---: | --- |
| 1 | [lan.yaml](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/nas/lan.yaml) | 18 | DIRECT，局域网、环回、Tailscale、链路本地、IPv6 内网等 |
| 2 | [services.yaml](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/nas/services.yaml) | 12 | DIRECT，原有节点域名和两个 /32、TokenRiver、QQ、音乐、哔哩哔哩、Bing 等 |
| 3 | [cn.yaml](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/nas/cn.yaml) | 6,860 | DIRECT，V2Fly 的 CN 域名列表 |
| 4 | [proxy.yaml](https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/nas/proxy.yaml) | 65 | Proxy，DuckDuckGo、Brave 搜索 API、Google、GitHub、OpenAI 等精选域名 |
| 5 | `MATCH,DIRECT` | 1 | 其余目标直连 |

`DOMAIN-SUFFIX` 同时覆盖根域和子域。例如 `qq.com` 覆盖 `api.sgroup.qq.com`、`bots.qq.com`，`duckduckgo.com` 覆盖 `html.duckduckgo.com`。Brave 仅指定 `api.search.brave.com`。IP 规则使用 `no-resolve`，匹配已知目标 IP 时无需为域名额外查址。四个 provider 都是 `classical` YAML，无需 geosite.dat 或 geoip.dat。

## 部署与回退

1. 备份当前完整配置。确认 `Proxy` 大小写一致且已选可用节点，四个 provider 都经此出口下载 GitHub Raw。若组名不同，同步修改四个 `proxy` 值和第四条规则的出口。
2. 将四个 `fly-nas-*` 键并入现有 `rule-providers`。用片段的五条规则**替换**旧四条，勿在旧 `MATCH,Proxy` 后追加。只保留一份顶层 `rules` 和一份 `rule-providers`。将完整配置持久化到挂载目录。
3. 首次部署建议将四份 Raw 文件预先下载到 mihomo 工作目录中与 `path` 对应的 `ruleset/172fly-nas/`，确认内容为 YAML 且目录可写、可持久化。尤其要确认代理名单可用，否则未匹配的请求会直连。
4. 在容器内用实际工作目录和配置路径运行 `mihomo -t -d <工作目录> -f <完整配置路径>`。校验成功后向受信任的控制器发送 `PUT /configs?force=true`，JSON 请求体使用 `{"path":"/容器内的完整配置文件路径"}`。使用密钥时加 `Authorization: Bearer <secret>`。无需重启容器。控制器只向管理端开放，局域网客户端只需要代理端口。
5. 确认 `GET /providers/rules` 中四个 `ruleCount` 与表中一致，再查 `GET /rules` 核对顺序及出口。用新连接复测下表。下载报错、规则缺失或关键域名误命中时，恢复备份并再次热加载。

### 应用验证

| 用原代理客户端新发请求 | 预期命中 |
| --- | --- |
| `api.tokenriver.cn`、`bots.qq.com`、`cn.bing.com` | fly-nas-services → DIRECT |
| `www.baidu.com`、`www.taobao.com` | fly-nas-cn → DIRECT |
| `html.duckduckgo.com`、`api.search.brave.com`、`raw.githubusercontent.com`、`gemini.google.com` | fly-nas-proxy → Proxy |
| `example.org` | MATCH → DIRECT |

观察连接日志中的规则与出口。HTTP 状态码还受鉴权、限流和上游服务影响。SOCKS5 客户端应传入域名，例如 curl 使用 `socks5h://`。若客户端先解析、只传 IP 且内核无法识别域名，连接通常会落到默认直连。此片段不接管局域网设备本地的 DNS，直连规则也不会建立到 NAS 或 Tailscale 的系统路由。实际可达性取决于容器网络和访问控制。

## 维护与验证

每 86,400 秒检查本目录的 GitHub 文件更新。国内列表采用[固定上游快照](https://github.com/v2fly/domain-list-community/blob/b124ee7bd0a9d6012ad6dadd5b1528464f134d6e/cn.txt)，保留 [MIT 许可](LICENSE.v2fly)。6,813 条后缀、44 条精确域名和 3 条正则分别转换。更新快照时审查源文件并调整 [build_cn.py](build_cn.py) 的版本及 SHA-256，随后运行下方命令并提交审查后的文件。精选清单单独维护，原有客户端的自动构建不会覆盖此目录。

在仓库根目录运行。重建 CN 只需 Python 3，也可用 `python3 nas/build_cn.py /path/to/cn.txt` 离线转换。回归验证额外使用 PyYAML 和 mihomo v1.19.33。

```sh
python3 nas/build_cn.py
python3 nas/verify.py /path/to/mihomo
```

[验证脚本](verify.py) 使用临时目录和回环端口，从旧四条规则热加载到新配置。四份文件由本机 HTTP 服务提供。随后将两个出口都指向本地拒绝策略，分别通过 HTTP CONNECT、SOCKS5 发起请求，读取内核命中计数。此测试没有连接生产节点或实际搜索服务。
