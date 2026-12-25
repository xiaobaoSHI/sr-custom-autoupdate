"""Convert an audited V2Fly geosite:cn text snapshot to classical YAML."""
import hashlib
import re
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
REV = "b124ee7bd0a9d6012ad6dadd5b1528464f134d6e"
DIGEST = "18974b91962c67e10754b28c4cddb83fd2c9af0f4d0bd398d29bc7f672dbdcff"
URL = f"https://raw.githubusercontent.com/v2fly/domain-list-community/{REV}/cn.txt"
TYPES = {"domain": "DOMAIN-SUFFIX", "full": "DOMAIN", "regexp": "DOMAIN-REGEX"}


def render(data):
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("Review the upstream snapshot before changing REV and DIGEST")
    output = [f"# Source: {URL}", f"# SHA-256: {DIGEST}"]
    output.extend("# " + line if line else "#" for line in
                  (ROOT / "LICENSE.v2fly").read_text(encoding="utf-8").splitlines())
    output.append("payload:")
    seen = set()
    for line in data.decode("utf-8").splitlines():
        kind, _, value = line.partition(":@")[0].partition(":")
        if kind not in TYPES or not value or any(c in value for c in ",'\r\n"):
            raise ValueError(f"Unsupported CN record: {line}")
        if kind != "regexp" and not re.fullmatch(r"[a-z0-9.-]+", value):
            raise ValueError(f"Invalid domain: {line}")
        rule = f"{TYPES[kind]},{value}"
        if rule not in seen:
            seen.add(rule)
            output.append(f"  - '{rule}'")
    if not {"DOMAIN-SUFFIX,baidu.com", "DOMAIN-SUFFIX,cn"} <= seen:
        raise ValueError("Missing CN controls")
    return "\n".join(output) + "\n"


if __name__ == "__main__":
    if len(sys.argv) == 2:
        source = Path(sys.argv[1]).read_bytes()
    elif len(sys.argv) == 1:
        with urlopen(URL, timeout=30) as response:
            source = response.read(2 << 20)
    else:
        raise SystemExit("usage: python3 nas/build_cn.py [cn.txt]")
    (ROOT / "cn.yaml").write_bytes(render(source).encode("utf-8"))
