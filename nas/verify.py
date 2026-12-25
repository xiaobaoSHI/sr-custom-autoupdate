"""Local-only native integration test. Usage: python3 nas/verify.py /path/to/mihomo"""
import ipaddress
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.request import ProxyHandler, Request, build_opener

import yaml

HERE = Path(__file__).resolve().parent
RAW = "https://raw.githubusercontent.com/xiaobaoSHI/sr-custom-autoupdate/main/nas/"
LOOP = "127.0.0.1"
SETS = ("lan", "services", "cn", "proxy")
FILES = {f"/{k}.yaml": (HERE / f"{k}.yaml").read_bytes() for k in SETS}
EXAMPLES = {
    "lan": """127.0.0.1 10.0.0.5 172.16.0.1 172.31.255.254 192.168.1.2
              100.64.0.1 100.127.255.254 169.254.1.1 ::1 fd00::12 fe80::5
              localhost nas.local printer.lan router.home.arpa""",
    "services": """ai.172flying.com 204.141.236.16 23.238.39.237 api.tokenriver.cn
                   api.sgroup.qq.com bots.qq.com qq.com a.b.qq.com img.ugcimg.cn
                   music.163.com www.bilibili.com i0.hdslb.com bing.com www.bing.com
                   cn.bing.com www.kugou.com www.kuwo.cn""",
    "cn": """www.baidu.com taobao.com jd.com api.deepseek.com example.cn
             login.mihomo-test.cn account-cn.alibabacloud.com test-mihayo.akamaized.net""",
    "proxy": """html.duckduckgo.com gemini.google.com www.google.com api.github.com
                raw.githubusercontent.com objects.githubusercontent.com api.search.brave.com
                api.openai.com ws.chatgpt.com""",
    "": """example.org unrelated.example notgoogle.com google.com.example
           notgithub.com github.com.invalid api.search.brave.com.example
           204.141.236.17 23.238.39.238 172.32.0.1 100.128.0.1 2001:db8::42""",
}


class Mirror(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in FILES:
            return self.send_error(404)
        data = FILES[self.path]
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def port():
    with socket.socket() as sock:
        sock.bind((LOOP, 0))
        return sock.getsockname()[1]


def probe(host, port, socks):
    with socket.create_connection((LOOP, port), timeout=3) as sock:
        if socks:
            sock.sendall(b"\x05\x01\x00")
            if sock.recv(2, socket.MSG_WAITALL) != b"\x05\x00":
                raise RuntimeError("SOCKS5 handshake failed")
            try:
                ip = ipaddress.ip_address(host)
                dst = (b"\x01" if ip.version == 4 else b"\x04") + ip.packed
            except ValueError:
                dst = bytes([3, len(host)]) + host.encode()
            sock.sendall(b"\x05\x01\x00" + dst + b"\x01\xbb")
        else:
            target = f"[{host}]:443" if ":" in host else f"{host}:443"
            sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        sock.recv(256)


def verify(binary, tmp, mirror):
    fragment = yaml.safe_load((HERE / "config.fragment.yaml").read_bytes())
    assert set(fragment) == {"rule-providers", "rules"}
    providers = fragment["rule-providers"]
    assert set(providers) == {"fly-nas-" + k for k in SETS}
    counts = {}
    tests = {key: set(hosts.split()) for key, hosts in EXAMPLES.items()}
    for key in SETS:
        name = "fly-nas-" + key
        item = providers[name]
        assert item == dict(type="http", behavior="classical", format="yaml",
                            interval=86400, proxy="Proxy", url=RAW + key + ".yaml",
                            path=f"./ruleset/172fly-nas/{key}.yaml")
        item["url"] = f"http://{LOOP}:{mirror.server_port}/{key}.yaml"
        rules = yaml.safe_load(FILES[f"/{key}.yaml"])["payload"]
        assert len(set(rules)) == len(rules) > 0
        counts[name] = len(rules)
        for entry in rules:
            kind, value, *args = entry.split(",")
            if kind in ("IP-CIDR", "IP-CIDR6"):
                assert key in ("lan", "services") and args == ["no-resolve"]
                ipaddress.ip_network(value)
            else:
                assert not args and kind in ("DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-REGEX")
            if key == "proxy":
                tests[key].add(value)
                if kind == "DOMAIN-SUFFIX":
                    tests[key].add("test." + value)

    mixed, socks, api = port(), port(), port()
    secret = secrets.token_hex(24)
    opener = build_opener(ProxyHandler({}))
    config = tmp / "config.yaml"

    def call(path, reload=False):
        req = Request(f"http://{LOOP}:{api}/{path}", method="PUT" if reload else "GET",
                      headers={"Authorization": "Bearer " + secret, "Content-Type": "application/json"},
                      data=json.dumps({"path": str(config)}).encode() if reload else None)
        with opener.open(req, timeout=10) as resp:
            return json.loads(resp.read() or "{}")

    settings = {"mode": "rule", "mixed-port": mixed, "socks-port": socks, "allow-lan": False,
                "external-controller": f"{LOOP}:{api}", "secret": secret, "log-level": "warning",
                "proxy-groups": [{"name": "Proxy", "type": "select", "proxies": ["DIRECT"]}]}
    old = ["DOMAIN,ai.172flying.com,DIRECT", "IP-CIDR,204.141.236.16/32,DIRECT",
           "IP-CIDR,23.238.39.237/32,DIRECT", "MATCH,Proxy"]
    config.write_text(json.dumps({**settings, "rules": old}))
    cmd = [binary, "-d", str(tmp), "-f", str(config)]
    proc = subprocess.Popen(cmd, env={"PATH": os.defpath, "HOME": str(tmp)})
    try:
        for _ in range(100):
            try:
                print("Kernel", call("version"))
                break
            except OSError:
                if proc.poll() is not None:
                    raise
                time.sleep(0.05)
        assert len(call("rules")["rules"]) == 4
        config.write_text(json.dumps({**settings, **fragment}))
        call("configs?force=true", reload=True)
        live = call("providers/rules")["providers"]
        assert {k: v["ruleCount"] for k, v in live.items()} == counts
        for key in SETS:
            assert (tmp / providers["fly-nas-" + key]["path"]).read_bytes() == FILES[f"/{key}.yaml"]
        actual = [(r["type"], r["payload"], r["proxy"]) for r in call("rules")["rules"]]
        assert actual == [("RuleSet", "fly-nas-" + k, "Proxy" if k == "proxy" else "DIRECT")
                          for k in SETS] + [("Match", "", "DIRECT")]
        print("Hot reload and HTTP cache OK", counts)

        # Isolate both exits before any test request. Read real first-match counters.
        settings["proxy-groups"] = [{"name": k, "type": "select", "proxies": ["REJECT"]}
                                     for k in ("Proxy", "DirectProbe")]
        fragment["rules"] = [r.replace(",DIRECT", ",DirectProbe") for r in fragment["rules"]]
        config.write_text(json.dumps({**settings, **fragment}))
        call("configs?force=true", reload=True)
        assert all(r["proxy"] in ("DirectProbe", "Proxy") for r in call("rules")["rules"])
        assert all(call("proxies/" + name)["now"] == "REJECT" for name in ("DirectProbe", "Proxy"))

        def counters():
            return {r["payload"]: r["extra"]["hitCount"] for r in call("rules")["rules"]}

        for protocol, listen in (("HTTP CONNECT", mixed), ("SOCKS5", socks)):
            before = counters()
            for key, hosts in tests.items():
                for host in sorted(hosts):
                    probe(host, listen, listen == socks)
                    for _ in range(60):
                        after = counters()
                        if before != after:
                            break
                        time.sleep(0.01)
                    expected = dict(before)
                    expected["fly-nas-" + key if key else ""] += 1
                    assert after == expected, (protocol, host, key, before, after)
                    before = after
            print(protocol, sum(map(len, tests.values())), "routes OK")
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Run without -O: python3 nas/verify.py /path/to/mihomo")
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer((LOOP, 0), Mirror) as mirror:
        Thread(target=mirror.serve_forever, daemon=True).start()
        try:
            verify(str(Path(sys.argv[1]).resolve()), Path(tmp), mirror)
        finally:
            mirror.shutdown()
