#!/usr/bin/env python3
"""Build both Shadowrocket profiles from a single upstream snapshot."""
from __future__ import annotations

import argparse
import ipaddress
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

UPSTREAM_URL = "https://johnshall.github.io/Shadowrocket-ADBlock-Rules-Forever/sr_top500_banlist.conf"
ROOT = Path(__file__).resolve().parents[1]
CUSTOM_DIR = ROOT / "custom"
DIST_DIR = ROOT / "dist"

# Drop only these upstream substring matchers. The shared prepend file pins
# replacements on label boundaries. A new upstream keyword requires review.
REPLACED_KEYWORDS = {"amazon", "aws", "gle", "goog", "google", "blogspot", "phobos"}
GENERAL = """[General]
bypass-system = true
skip-proxy = 192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,100.64.0.0/10,localhost,*.local,captive.apple.com
dns-server = https://1.1.1.1/dns-query#proxy
fallback-dns-server = https://1.0.0.1/dns-query#proxy
dns-direct-system = false
dns-direct-fallback-proxy = false
hijack-dns = *:53
udp-policy-not-supported-behaviour = REJECT
ipv6 = false
prefer-ipv6 = false
proxy-test-url = http://www.gstatic.com/generate_204
internet-test-url = http://www.gstatic.com/generate_204"""
DAILY_GENERAL = GENERAL + "\ndirect-dns-server = https://223.5.5.5/dns-query"
PRIVACY_GENERAL = GENERAL


def fetch_text(url: str) -> str:
    req = Request(url, headers={"User-Agent": "sr-custom-autoupdate/1.1"})
    with urlopen(req, timeout=90) as resp:
        return resp.read().decode("utf-8-sig")


def extract_section(text: str, section_name: str) -> list[str]:
    pattern = re.compile(
        r"(?ms)^\[" + re.escape(section_name) + r"\]\s*\n(.*?)(?=^\[|\Z)"
    )
    match = pattern.search(text)
    if not match:
        raise RuntimeError(f"上游配置中没有找到 [{section_name}] 段")
    return match.group(1).splitlines()


def split_rules(lines: list[str], *, upstream: bool = False) -> tuple[list[str], list[str]]:
    """Separate IP-only predicates so earlier CIDRs never pre-resolve listed hosts."""
    domains, ips = [], []
    seen = set()
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("#", ";", "//")):
            domains.append(raw.rstrip())
            continue
        fields = [part.strip() for part in line.split(",")]
        kind = fields[0].upper()
        if upstream and kind == "FINAL":
            continue
        if len(fields) not in (3, 4) or fields[2].upper() not in {"PROXY", "DIRECT", "REJECT"}:
            raise ValueError(f"Invalid rule: {line}")
        if kind == "DOMAIN-KEYWORD":
            if (upstream and len(fields) == 3 and fields[2].upper() == "PROXY"
                    and fields[1].lower() in REPLACED_KEYWORDS):
                continue
            raise ValueError(f"Review new keyword before publishing: {line}")
        if kind in {"IP-CIDR", "IP-CIDR6"}:
            if len(fields) == 4 and fields[3].lower() != "no-resolve":
                raise ValueError(f"Unexpected IP flag: {line}")
            network = ipaddress.ip_network(fields[1], strict=False)
            if kind == "IP-CIDR6" and network.version != 6:
                raise ValueError(f"Invalid IPv6 rule: {line}")
            kind = "IP-CIDR6" if network.version == 6 else "IP-CIDR"
            line = f"{kind},{network},{fields[2]},no-resolve"
            target = ips
        elif kind in {"DOMAIN", "DOMAIN-SUFFIX", "RULE-SET"} and len(fields) == 3:
            target = domains
        else:
            raise ValueError(f"Unexpected rule: {line}")
        if line.upper() not in seen:
            seen.add(line.upper())
            target.append(line)
    return domains, ips


def read_custom_file(name: str) -> list[str]:
    # Missing policy files must stop publication, never silently drop protection.
    return (CUSTOM_DIR / name).read_text(encoding="utf-8-sig").splitlines()


def build_config(profile_name: str, general: str, upstream_rules: list[str],
                 custom_files: list[str]) -> str:
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    upstream_domains, upstream_ips = split_rules(upstream_rules, upstream=True)
    custom_domains, custom_ips = split_rules(
        [rule for name in custom_files for rule in read_custom_file(name)]
    )
    lines = [
        f"# Generated profile: {profile_name}",
        f"# Generated at: {generated_at}",
        f"# Upstream: {UPSTREAM_URL}",
        "# Edit custom/ and scripts/ instead of generated files.", "",
        general.strip(), "", "[Rule]",
        "# ---- custom rules begin ----", *custom_domains,
        "# ---- custom rules end ----", "",
        "# ---- upstream Johnshall rules begin ----", *upstream_domains,
        "# ---- upstream Johnshall rules end ----", "",
        "# ---- custom IP rules (no-resolve) ----", *custom_ips,
        "# ---- upstream IP rules (no-resolve) ----", *upstream_ips,
        "", "FINAL,DIRECT", "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-file", type=Path, help="Offline [Rule] snapshot")
    args = parser.parse_args()
    text = (args.upstream_file.read_text(encoding="utf-8-sig") if args.upstream_file
            else fetch_text(UPSTREAM_URL))
    upstream = extract_section(text, "Rule")
    daily = build_config("daily", DAILY_GENERAL, upstream, ["rules_prepend.conf"])
    privacy = build_config("privacy", PRIVACY_GENERAL, upstream,
                           ["rules_privacy_prepend.conf", "rules_prepend.conf"])
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    for name, content in (("daily", daily), ("privacy", privacy)):
        path = DIST_DIR / f"sr_top500_banlist_custom_{name}.conf"
        path.write_text(content, encoding="utf-8", newline="\n")
        print(f"OK: wrote {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
