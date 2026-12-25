"""PR smoke tests: replay DNS outages and IPv6 routes with local recorders.

Only the two versioned release archives are downloaded. No node credentials,
external proxy, privileged TUN, system DNS changes or real DNS answers needed.
Run explicitly on Linux amd64 with TEST_NATIVE_DNS=1. Daily builds stay offline
during testing. Binary digests are from the official GitHub release metadata.
"""
import gzip
import io
import json
import os
import platform
import socket
import ssl
import subprocess
import tempfile
import time
import unittest
import zipfile
from functools import cache
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread, Event
from contextlib import ExitStack, contextmanager
from socketserver import BaseRequestHandler, ThreadingTCPServer
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
LOOP = "127.0.0.1"
PROBE = "transport-test.oaistatic.com"
CONTROL = "www.baidu.com"
TARGETS = {"1.1.1.1:443", "1.0.0.1:443"}
ENABLED = os.getenv("TEST_NATIVE_DNS") == "1" or (
    os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_EVENT_NAME") == "pull_request"
)
RELEASES = {
    "xray": ("XTLS/Xray-core/releases/download/v26.12.22/Xray-linux-64.zip",
             "70d9c5eaee8950b117c1a00ee118ae1e65d3bfd4217c7447a4b37b0cb9d7d34e"),
    "mihomo": ("MetaCubeX/mihomo/releases/download/v1.19.36/mihomo-linux-amd64-compatible-v1.19.36.gz",
               "fd5dffb1d8b3a9428fc63b42dc31c7620165cb46a76e0fe313eb1d41ef4d0f69"),
}


@cache
def release(name):
    asset, digest = RELEASES[name]
    with urlopen("https://github.com/" + asset, timeout=60) as response:
        data = response.read(40 << 20)
    if sha256(data).hexdigest() != digest:
        raise RuntimeError(f"{name}: release SHA-256 mismatch")
    return data


def install(name, directory):
    data = release(name)
    binary = directory / name
    if name == "xray":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            binary.write_bytes(archive.read("xray"))
    else:
        binary.write_bytes(gzip.decompress(data))
    binary.chmod(0o700)
    return str(binary)


def xray_routing():
    groups = json.loads((ROOT / "dist/v2rayn_daily.json").read_text())
    rules = [{"type": "field", "inboundTag": ["tun"], "port": "53", "outboundTag": "dns"}]
    for group in groups:
        rules.append({"type": "field", **{k: v for k, v in group.items()
                                         if k in {"ip", "domain", "port", "outboundTag"}}})
    return {"domainStrategy": "AsIs", "rules": rules}


def xray_config(proxy_port, dns_port):
    return json.dumps({
        "dns": json.loads((ROOT / "custom/v2rayn_dns.json").read_text()),
        "inbounds": [{"listen": LOOP, "port": dns_port, "protocol": "tunnel", "tag": "tun",
                      "settings": {"allowedNetwork": "udp", "rewriteAddress": "192.0.2.1",
                                   "rewritePort": 53}}],
        "outbounds": [{"tag": "direct", "protocol": "blackhole"},
                      {"tag": "proxy", "protocol": "http",
                       "settings": {"address": LOOP, "port": proxy_port}},
                      {"tag": "dns", "protocol": "dns"}],
        "routing": xray_routing(),
    })


def mihomo_config(proxy_port, dns_port):
    overlay = (ROOT / "custom/clash_dns.yaml").read_text()
    # Force just the probe to request a real record instead of a synthetic IP.
    overlay = overlay.replace("  fake-ip-filter: [", f'  fake-ip-filter: ["{PROBE}", "{CONTROL}", ', 1)
    overlay = overlay.replace("dns:\n", f"dns:\n  listen: {LOOP}:{dns_port}\n", 1)
    return (overlay + f"""
proxies:
  - {{name: probe, type: http, server: {LOOP}, port: {proxy_port}}}
proxy-groups:
  - {{name: PROXY, type: select, proxies: [probe]}}
""" + (ROOT / "dist/clash_daily.yaml").read_text())


class Reject(BaseHTTPRequestHandler):
    def do_CONNECT(self):
        self.server.observed.add(self.path)
        self.send_error(502, "Simulated outage")

    def log_message(self, *args):
        pass


class Domestic(BaseRequestHandler):
    def handle(self):
        # One TCP connection here during a protected query is a failure.
        self.server.connected.set()


@contextmanager
def listener(server_class, handler):
    with server_class((LOOP, 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def packet(host, transaction):
    qname = b"".join(bytes([len(s)]) + s.encode() for s in host.split("."))
    return transaction.to_bytes(2, "big") + bytes.fromhex("01000001000000000000") + qname + bytes.fromhex("0000010001")


def exercise(cmd, directory, proxy, domestic, dns_port):
    with (directory / "core.log").open("w+") as log, socket.socket(type=socket.SOCK_DGRAM) as sock:
        with subprocess.Popen(cmd, cwd=directory, stdout=log, stderr=subprocess.STDOUT,
                              env={"HOME": str(directory), "PATH": os.defpath}) as proc:
            try:
                deadline = time.monotonic() + 12
                while proc.poll() is None and time.monotonic() < deadline:
                    sock.sendto(packet(PROBE, 1234), (LOOP, dns_port))
                    time.sleep(0.25)
                    if TARGETS <= proxy.observed:
                        break
                if proxy.observed != TARGETS:
                    raise AssertionError(f"Proxy targets: {proxy.observed}")
                if domestic.connected.wait(5):
                    raise AssertionError("Protected DNS fell back to domestic endpoint")
                sock.sendto(packet(CONTROL, 1235), (LOOP, dns_port))
                if not domestic.connected.wait(4):
                    raise AssertionError("No positive control at domestic endpoint")
                print(f"{Path(cmd[0]).name}: proxy={sorted(proxy.observed)}, "
                      "no domestic connection during outage, domestic control OK")
            except AssertionError:
                log.seek(0)
                print(log.read()[-3000:])
                raise
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()


@unittest.skipUnless(ENABLED, "Native cores run on PRs or TEST_NATIVE_DNS=1")
class NativeDnsTests(unittest.TestCase):
    def test_xray_ipv6_with_and_without_sni(self):
        # Replay IP destinations through loopback tunnels, without a privileged TUN.
        # Both exits are rejecting local recorders. No public IP is contacted.
        probes = [
            ("2604:a880:800:10::e6:b001", None, "proxy"),
            ("2604:a880:800:10::e6:b002", None, "direct"),
            ("2001:db8::1", "cdn.oaistatic.com", "proxy"),
            ("2001:db8::2", "www.baidu.com", "direct"),
        ]
        with ExitStack() as stack:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            binary = install("xray", directory)
            exits = {tag: stack.enter_context(listener(ThreadingHTTPServer, Reject))
                     for tag in ("proxy", "direct")}
            for server in exits.values():
                server.observed = set()
            config = directory / "ipv6.json"
            with ExitStack() as reservations:
                inbounds = []
                for ip, _, _ in probes:
                    sock = reservations.enter_context(socket.socket())
                    sock.bind((LOOP, 0))
                    port = sock.getsockname()[1]
                    inbounds.append({
                        "listen": LOOP, "port": port, "tag": f"replay-{port}", "protocol": "tunnel",
                        "settings": {"allowedNetwork": "tcp", "rewriteAddress": ip, "rewritePort": 443},
                        "sniffing": {"enabled": True, "destOverride": ["tls"], "routeOnly": True},
                    })
                config.write_text(json.dumps({
                    "inbounds": inbounds,
                    "outbounds": [{"tag": tag, "protocol": "http",
                                   "settings": {"address": LOOP, "port": server.server_port}}
                                  for tag, server in exits.items()],
                    "routing": xray_routing(),
                }))
            with subprocess.Popen([binary, "run", "-c", str(config)], cwd=directory,
                                  env={"HOME": str(directory), "PATH": os.defpath}) as proc:
                try:
                    deadline = time.monotonic() + 12
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    for inbound, (ip, host, tag) in zip(inbounds, probes):
                        outgoing = ssl.MemoryBIO()
                        # Python omits SNI for numeric addresses, as browsers do.
                        tls = context.wrap_bio(ssl.MemoryBIO(), outgoing, server_hostname=host or ip)
                        with self.assertRaises(ssl.SSLWantReadError):
                            tls.do_handshake()
                        hello = outgoing.read()
                        self.assertNotIn(ip.encode(), hello)
                        if host:
                            self.assertIn(host.encode(), hello)
                        while True:
                            try:
                                conn = socket.create_connection((LOOP, inbound["port"]), timeout=2)
                                break
                            except ConnectionRefusedError:
                                if proc.poll() is not None or time.monotonic() >= deadline:
                                    raise
                                time.sleep(0.05)
                        with conn:
                            conn.sendall(hello)
                            target = f"[{ip}]:443"
                            while not any(target in s.observed for s in exits.values()):
                                if proc.poll() is not None or time.monotonic() >= deadline:
                                    self.fail(f"Missing CONNECT for {target} ({host})")
                                time.sleep(0.05)
                            self.assertIn(target, exits[tag].observed)
                            print(f"IPv6 {target}, SNI={host}: {tag}")
                    self.assertFalse(exits["direct"].observed & exits["proxy"].observed)
                finally:
                    proc.terminate()

    def run_probe(self, name):
        self.assertEqual((platform.system(), platform.machine()), ("Linux", "x86_64"))
        with ExitStack() as stack:
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            proxy = stack.enter_context(listener(ThreadingHTTPServer, Reject))
            domestic = stack.enter_context(listener(ThreadingTCPServer, Domestic))
            domestic.connected = Event()
            directory = Path(tmp)
            binary = install(name, directory)
            proxy.observed = set()
            with socket.socket(type=socket.SOCK_DGRAM) as udp:
                udp.bind((LOOP, 0))
                dns_port = udp.getsockname()[1]
            if name == "xray":
                config = directory / "config.json"
                text = xray_config(proxy.server_port, dns_port)
                cmd = [binary, "run", "-c", str(config)]
            else:
                config = directory / "config.yaml"
                text = mihomo_config(proxy.server_port, dns_port)
                cmd = [binary, "-d", tmp, "-f", str(config)]
            # A local sink stands in for the domestic DoH listener. Leave both
            # protected resolver IPs intact to test the actual routing table.
            config.write_text(text.replace("223.5.5.5/dns-query",
                                           f"{LOOP}:{domestic.server_address[1]}/dns-query"))
            exercise(cmd, directory, proxy, domestic, dns_port)

    def test_xray_doh_outage(self):
        self.run_probe("xray")

    def test_mihomo_doh_outage(self):
        self.run_probe("mihomo")
