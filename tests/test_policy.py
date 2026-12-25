"""Cross-client routing and DNS regressions. No third-party Python modules."""
from pathlib import Path
import ipaddress
import json
import unittest
from urllib.parse import urlsplit

from scripts.build import split_rules
from tests.routing_oracle import route

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
CUSTOM = ROOT / "custom"
REMOTE = ["https://1.1.1.1/dns-query", "https://1.0.0.1/dns-query"]
DOMESTIC = "https://223.5.5.5/dns-query"
DIRECT = ["+.amazon.cn", "+.qq.com", "+.taobao.com", "+.alipay.com", "+.jd.com",
          "+.bilibili.com", "www.baidu.com", "baidu.com", "ai.172flying.com"]
PROXY_HOSTS = """
chatgpt.com ws.chatgpt.com auth.openai.com api.openai.com cdn.oaistatic.com
files.oaiusercontent.com nested.example.oaiusercontent.com events.oaistatsig.com
cdn.openaimerge.com sora.com challenges.cloudflare.com dash.cloudflare.com
gemini.google.com oauth2.googleapis.com generativelanguage.googleapis.com
cloudcode-pa.googleapis.com antigravity.google antigravity-unleash.goog
accounts.google.com aistudio.google.com ai.google.dev fonts.gstatic.com forms.gle
claude.ai api.anthropic.com assets.claudeusercontent.com auth.claude.com
api2.cursor.sh marketplace.cursorapi.com downloads.cursor.com cursor-cdn.com
github.com raw.githubusercontent.com api.githubcopilot.com huggingface.co hf.co
amazon.com s3.amazonaws.com foo.blogspot.com phobos.apple.com
dns.google cloudflare-dns.com stun.l.google.com
net.coffee ip.net.coffee browserleaks.com ipleak.net dnsleaktest.com test-ipv6.com
openai.com oaiusercontent.com oaistatic.com claude.com claude.app anthropic.com
anthropic.auth0.com claudeusercontent.com claudemcpcontent.com
gemini.google antigravity.google.com daily-cloudcode-pa.googleapis.com
autopush-cloudcode-pa.googleapis.com aicode.googleapis.com cloudaicompanion.googleapis.com
aistudio-pa.googleapis.com gemini-pa.googleapis.com aisandbox-pa.googleapis.com
""".split()
DIRECT_HOSTS = """
amazon.cn www.amazon.cn www.jd.com baidu.com www.baidu.com qq.com www.taobao.com
ai.172flying.com nas.lan printer.local nas.home.arpa
single.example.cn claws.example.cn notgoogle.example amazon-shop.example
phobos.example fakeblogspot.example notchatgpt.com openai.com.invalid
oaistatic.com.invalid googleapis.com.example foo.example.invalid
notnet.coffee net.coffee.example
""".split()


def shadow(name):
    source = (DIST / f"sr_top500_banlist_custom_{name}.conf").read_text(encoding="utf8")
    head, body = source.split("[Rule]")
    settings = {}
    for line in head.splitlines():
        if line and not line.startswith(("#", "[")):
            key, value = line.split(" = ", 1)
            if key in settings:
                raise ValueError(f"Duplicate setting {key}")
            settings[key] = value
    rules = [line for line in body.splitlines() if line and not line.startswith(("#", ";", "//"))]
    return settings, rules


def domain_action(lines, host):
    for line in lines:
        kind, target, *args = line.split(",")
        if kind in {"MATCH", "FINAL"}:
            return target
        if kind == "DOMAIN" and host == target or (
            kind == "DOMAIN-SUFFIX" and (host == target or host.endswith("." + target))
        ):
            return args[0].upper()
    raise AssertionError("Missing fallback")


class PolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.daily, cls.sr = shadow("daily")
        cls.privacy, cls.strict = shadow("privacy")
        cls.xray = json.loads((DIST / "v2rayn_daily.json").read_text())
        clash = (DIST / "clash_daily.yaml").read_text()
        cls.mihomo = [json.loads(line[4:]) for line in clash.splitlines() if line.startswith("  - ")]

    def test_shared_host_matrix(self):
        for expected, hosts in (("PROXY", PROXY_HOSTS), ("DIRECT", DIRECT_HOSTS)):
            for host in hosts:
                with self.subTest(host=host):
                    self.assertEqual(route(self.xray, host=host), expected.lower())
                    for rules in (self.sr, self.strict, self.mihomo):
                        self.assertEqual(domain_action(rules, host), expected)

    def test_blacklist_not_truncated_or_unreviewed(self):
        for rules in (self.sr, self.strict, self.mihomo):
            self.assertGreater(sum(r.startswith("DOMAIN-SUFFIX,") for r in rules), 25000)
            self.assertFalse(any(r.startswith("DOMAIN-KEYWORD,") for r in rules))
            self.assertEqual([r for r in rules if r.startswith(("FINAL,", "MATCH,"))], [rules[-1]])
            self.assertIn(rules[-1], {"FINAL,DIRECT", "MATCH,DIRECT"})
            first_ip = next(i for i, r in enumerate(rules) if r.startswith("IP-CIDR"))
            self.assertTrue(all(r.startswith("IP-CIDR") and r.endswith(",no-resolve")
                                for r in rules[first_ip:-1]))
        first_ip = next(i for i, r in enumerate(self.sr) if r.startswith("IP-CIDR"))
        self.assertEqual(self.strict, self.sr[:first_ip] + ["IP-CIDR6,::/0,REJECT,no-resolve"]
                         + self.sr[first_ip:])

    def test_upstream_filter_and_fail_closed(self):
        rows = ["DOMAIN-KEYWORD,gle,Proxy", "IP-CIDR,2001:db8::/32,Proxy",
                "DOMAIN-SUFFIX,example.org,Proxy", "FINAL,Proxy"]
        self.assertEqual(split_rules(rows, upstream=True),
                         (["DOMAIN-SUFFIX,example.org,Proxy"], ["IP-CIDR6,2001:db8::/32,Proxy,no-resolve"]))
        for row in ["DOMAIN-KEYWORD,unknown,PROXY", "IP-CIDR,1.1.1.1/32,DIRECT,unknown",
                    "DOMAIN,example.org,DIRECT,no-resolve", "IP-CIDR6,1.1.1.1/32,DIRECT"]:
            with self.assertRaises(ValueError):
                split_rules([row], upstream=True)

    def test_ipv6_literals_respect_blacklist_scope(self):
        def ip_action(lines, address):
            for line in lines:
                kind, target, *args = line.split(",")
                if kind in {"MATCH", "FINAL"}:
                    return target.upper()
                if kind == "IP-CIDR6" and address in ipaddress.ip_network(target):
                    return args[0].upper()
            raise AssertionError("Missing fallback")

        # No DNS or SNI. The adjacent address must not inherit this host's policy.
        for literal, expected in [
            ("2604:a880:800:10::e6:b001", "PROXY"),
            ("2604:a880:800:10::e6:b002", "DIRECT"),
            ("2400:3200::1", "DIRECT"),
            ("fd00::1234", "DIRECT"),
        ]:
            with self.subTest(literal=literal):
                addr = ipaddress.ip_address(literal)
                self.assertEqual(route(self.xray, ip=addr.exploded), expected.lower())
                for rules in (self.sr, self.mihomo):
                    self.assertEqual(ip_action(rules, addr), expected)
                self.assertEqual(ip_action(self.strict, addr), "REJECT")

    def test_shadowrocket_dns_and_no_udp_direct_downgrade(self):
        for settings in (self.daily, self.privacy):
            self.assertEqual([settings[k] for k in ("dns-server", "fallback-dns-server")],
                             [url + "#proxy" for url in REMOTE])
            self.assertEqual(settings["hijack-dns"], "*:53")
            self.assertEqual(settings["dns-direct-system"], "false")
            self.assertEqual(settings["udp-policy-not-supported-behaviour"], "REJECT")
            self.assertEqual(settings["ipv6"], "false")
        self.assertNotIn("direct-dns-server", self.privacy)
        self.assertEqual(self.daily["direct-dns-server"], DOMESTIC)

    def test_xray_no_domestic_fallback_and_resolver_routes(self):
        config = json.loads((CUSTOM / "v2rayn_dns.json").read_text())
        self.assertTrue(config["disableFallbackIfMatch"])
        self.assertFalse(config["enableParallelQuery"])
        domestic, *remote = config["servers"]
        self.assertEqual(remote, REMOTE)
        self.assertEqual(domestic["address"], DOMESTIC.replace("https:", "https+local:"))
        self.assertTrue(domestic["skipFallback"])
        self.assertCountEqual(domestic["domains"], ["domain:" + h[2:] if h.startswith("+.")
                                                   else "full:" + h for h in DIRECT])
        for url in remote:
            ip = urlsplit(url).hostname
            self.assertEqual(route(self.xray, ip=ip), "proxy")
            self.assertIn(f"IP-CIDR,{ip}/32,PROXY,no-resolve", self.sr)
        for address in ["100.66.1.3", "192.168.1.5", "10.1.2.3", "204.141.236.16", "23.238.39.237"]:
            self.assertEqual(route(self.xray, ip=address), "direct")

    def test_mihomo_only_scoped_direct_dns_and_both_transports(self):
        # Exact allowlist also catches new fallback, direct-nameserver and policy overrides.
        lines = [l for l in (CUSTOM / "clash_dns.yaml").read_text(encoding="utf8").splitlines()
                 if l.strip() and not l.lstrip().startswith("#")]
        self.assertEqual([l for l in lines if not l.startswith(" ")], ["dns:", "tun:"])
        self.assertIn("  enable: true", lines)
        self.assertIn('  dns-hijack: ["any:53", "tcp://any:53"]', lines)
        self.assertIn("  strict-route: true", lines)
        self.assertFalse(any("fallback" in l or "direct-nameserver" in l for l in lines))
        endpoints = [l for l in lines if "https:" in l or "://system" in l]
        self.assertEqual(endpoints, [
            f'  default-nameserver: ["{DOMESTIC}"]', f'  proxy-server-nameserver: ["{DOMESTIC}"]',
            "  nameserver: " + json.dumps([u + "#PROXY" for u in REMOTE]),
            *(f'    "{host}": "{DOMESTIC}"' for host in DIRECT)
        ])
        for pattern in DIRECT:
            host = pattern.removeprefix("+.")
            self.assertEqual(route(self.xray, host=host), "direct")
            if pattern.startswith("+."):
                self.assertEqual(route(self.xray, host="sub." + host), "direct")


if __name__ == "__main__":
    unittest.main()
