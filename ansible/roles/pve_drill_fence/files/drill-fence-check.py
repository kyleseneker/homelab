#!/usr/bin/env python3
"""Prove the recovery drill fence from a scratch address on the drill bridge (ADR-037)."""
import argparse
import http.client
import json
import socket
import subprocess
import sys

NETNS = "drill-fence-check"
HOST_VETH = "dfcheck0"
NS_VETH = "dfcheck1"
TIMEOUT = 5
MANIFEST_TYPES = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


def connect_status(reply):
    line = reply.split(b"\r\n", 1)[0].decode("latin-1")
    parts = line.split()
    return int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None


def sntp_request():
    return b"\x23" + 47 * b"\0"


def sntp_stratum(reply):
    return reply[1] if len(reply) >= 48 else None


def unreachable(target):
    host, port = target.rsplit(":", 1)
    try:
        socket.create_connection((host, int(port)), timeout=TIMEOUT).close()
    except OSError as error:
        return True, type(error).__name__
    return False, "connected"


def proxy_status(proxy, host):
    with socket.create_connection(proxy, timeout=TIMEOUT) as conn:
        conn.sendall(f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode())
        return connect_status(conn.recv(4096))


def registry_request(address, port, method, path, headers=None):
    conn = http.client.HTTPConnection(address, port, timeout=60)
    try:
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def platform_manifest(index):
    for entry in index.get("manifests", []):
        platform = entry.get("platform", {})
        if (platform.get("os"), platform.get("architecture")) == ("linux", "amd64"):
            return entry["digest"]
    return None


def pull_status(address, port, image):
    """Fetch the image's config blob, since a cache can serve manifests and still fail every blob."""
    repository, reference = image.rsplit(":", 1)
    for _ in range(2):
        status, body = registry_request(address, port, "GET", f"/v2/{repository}/manifests/{reference}",
                                        {"Accept": MANIFEST_TYPES})
        if status != 200:
            return f"manifest {status}"
        manifest = json.loads(body)
        if "config" in manifest:
            path = f"/v2/{repository}/blobs/{manifest['config']['digest']}"
            return registry_request(address, port, "GET", path)[0]
        reference = platform_manifest(manifest)
        if reference is None:
            return "no linux/amd64 image"
    return "nested index"


def push_status(address, port, repository):
    return registry_request(address, port, "POST", f"/v2/{repository}/blobs/uploads/")[0]


def attempt(probe, *args):
    try:
        return probe(*args)
    except (OSError, http.client.HTTPException, ValueError) as error:
        return type(error).__name__


def ntp_stratum(address):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(TIMEOUT)
        sock.sendto(sntp_request(), (address, 123))
        return sntp_stratum(sock.recv(512))


def inside(cfg):
    address, proxy = cfg["address"], (cfg["address"], cfg["proxy_port"])
    results = []

    def record(passed, name, detail):
        results.append({"passed": passed, "name": name, "detail": str(detail)})

    for target in cfg["blocked"]:
        passed, detail = unreachable(target)
        record(passed, f"no direct route to {target}", detail)
    for host in cfg["allowed"]:
        status = attempt(proxy_status, proxy, host)
        record(status == 200, f"proxy allows {host}", status)
    for host in cfg["denied"]:
        status = attempt(proxy_status, proxy, host)
        record(status == 403, f"proxy refuses {host}", status)
    for registry in cfg["registries"]:
        status = attempt(pull_status, address, registry["port"], registry["probe"])
        record(status == 200, f"{registry['name']} cache serves {registry['probe']}", status)
        repository = registry["probe"].rsplit(":", 1)[0]
        status = attempt(push_status, address, registry["port"], repository)
        record(isinstance(status, int) and status >= 400, f"{registry['name']} cache refuses pushes", status)
    stratum = attempt(ntp_stratum, address)
    record(isinstance(stratum, int) and 1 <= stratum <= 15, "host serves time", f"stratum {stratum}")
    return results


def host_checks():
    with open("/proc/sys/net/ipv4/ip_forward") as f:
        forwarding = f.read().strip()
    return [{"passed": forwarding == "0", "name": "host does not route", "detail": f"ip_forward={forwarding}"}]


def run(*cmd):
    subprocess.run(cmd, check=True)


def teardown():
    subprocess.run(["ip", "link", "del", HOST_VETH], stderr=subprocess.DEVNULL, check=False)
    subprocess.run(["ip", "netns", "del", NETNS], stderr=subprocess.DEVNULL, check=False)


def setup(cfg):
    teardown()
    run("ip", "netns", "add", NETNS)
    run("ip", "link", "add", HOST_VETH, "type", "veth", "peer", "name", NS_VETH, "netns", NETNS)
    run("ip", "link", "set", HOST_VETH, "master", cfg["bridge"], "up")
    run("ip", "-n", NETNS, "addr", "add", cfg["check_address"], "dev", NS_VETH)
    run("ip", "-n", NETNS, "link", "set", NS_VETH, "up")
    run("ip", "-n", NETNS, "route", "add", "default", "via", cfg["address"])


def report(results):
    for result in results:
        print(f"{'PASS' if result['passed'] else 'FAIL'}  {result['name']} ({result['detail']})")
    return all(result["passed"] for result in results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="/etc/drill-fence/check.json")
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    with open(args.config) as f:
        cfg = json.load(f)
    if args.inside:
        json.dump(inside(cfg), sys.stdout)
        return 0
    try:
        setup(cfg)
        out = subprocess.run(["ip", "netns", "exec", NETNS, sys.executable, __file__, "--inside",
                              "--config", args.config], check=True, capture_output=True, text=True).stdout
    finally:
        teardown()
    return 0 if report(host_checks() + json.loads(out)) else 1


if __name__ == "__main__":
    sys.exit(main())
