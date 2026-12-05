import datetime
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import restore_test as harness
import restore_test_etcd as etcd

ADDRESS = "http://127.0.0.1:8200"
CANARY = "homelab/data/infrastructure/restore-test-canary"
OUT_OF_SCOPE = ("sys/mounts", "homelab/metadata/?list=true")
MAX_SNAPSHOT_AGE = 26 * 3600
CONFIG = """disable_mlock = true
api_addr = "http://127.0.0.1:8200"
cluster_addr = "http://127.0.0.1:8201"

listener "tcp" {{
  address         = "127.0.0.1:8200"
  cluster_address = "127.0.0.1:8201"
  tls_disable     = true
}}

storage "raft" {{
  path    = "{data}"
  node_id = "restore-test"
}}

seal "awskms" {{}}
"""


def newest_snapshot(directory):
    snapshots = sorted(pathlib.Path(directory).glob("vault-*.snap"))
    return snapshots[-1] if snapshots else None


def snapshot_time(snapshot):
    stamp = snapshot.name.removeprefix("vault-").removesuffix(".snap")
    moment = datetime.datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=datetime.timezone.utc)
    return moment.timestamp()


def recorded_digest(snapshot):
    record = snapshot.with_name(snapshot.name + ".sha256")
    return record.read_text().split()[0] if record.is_file() else None


def secret_keys(binary, snapshot):
    completed = subprocess.run([str(binary), "operator", "raft", "snapshot", "inspect", "-format=json", str(snapshot)],
                               capture_output=True, text=True)
    if completed.returncode:
        return None
    stats = json.loads(completed.stdout).get("StatsKV") or []
    return sum(item["Count"] for item in stats if item["Name"].startswith("logical/"))


def call(path, method="GET", body=None, token=None, timeout=30):
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    outgoing = urllib.request.Request(ADDRESS + "/v1/" + path, data=data, method=method)
    if token:
        outgoing.add_header("X-Vault-Token", token)
    try:
        with urllib.request.urlopen(outgoing, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as error:
        return error.code, {}


def health():
    try:
        return call("sys/health", timeout=5)
    except (OSError, urllib.error.URLError, ValueError):
        return None, {}


def wait_for(ready, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, body = health()
        if ready(status, body):
            return body
        time.sleep(2)
    return None


def serve(binary, work):
    data = work / "raft"
    data.mkdir(parents=True, exist_ok=True)
    config = work / "vault.hcl"
    config.write_text(CONFIG.format(data=data))
    log = (work / "vault.log").open("w")
    process = subprocess.Popen([str(binary), "server", f"-config={config}"], stdout=log, stderr=subprocess.STDOUT)
    if wait_for(lambda status, body: status == 501, 60) is None:
        process.kill()
        return None
    return process


def restore(snapshot):
    status, body = call("sys/init", "PUT", {"recovery_shares": 1, "recovery_threshold": 1})
    token = body.get("root_token")
    if status != 200 or not token:
        harness.log(f"vault: init returned {status}")
        return False
    scratch = wait_for(lambda status, body: status == 200, 120)
    if scratch is None:
        harness.log("vault: the scratch Vault did not unseal with the KMS key")
        return False
    status, _ = call("sys/storage/raft/snapshot-force", "POST", snapshot.read_bytes(), token, timeout=300)
    if status not in (200, 204):
        harness.log(f"vault: snapshot restore returned {status}")
        return False
    restored = wait_for(lambda status, body: status == 200 and body.get("cluster_id") != scratch["cluster_id"], 180)
    if restored is None:
        harness.log("vault: the restored data did not unseal with the KMS key")
        return False
    return True


def login(role_id, secret_id):
    status, body = call("auth/approle/login", "POST", {"role_id": role_id, "secret_id": secret_id})
    return (body.get("auth") or {}).get("client_token") if status == 200 else None


def answers(token, expected):
    status, body = call(CANARY, token=token)
    value = ((body.get("data") or {}).get("data") or {}).get("value")
    return status == 200 and value == expected


def canary_only(token):
    return all(call(path, token=token)[0] == 403 for path in OUT_OF_SCOPE)


def server_errors(work):
    log = work / "vault.log"
    lines = log.read_text(errors="replace").splitlines() if log.is_file() else []
    return [line[:200] for line in lines if "[ERROR]" in line][-5:]


def check(environ, snapshots, work, now):
    result = {"tiers": {}, "fences": {}, "rows": {}}
    snapshot = newest_snapshot(snapshots)
    result["tiers"]["restored"] = snapshot is not None
    if snapshot is None:
        harness.log("vault: no snapshot found")
        return result
    binary = pathlib.Path(environ["VAULT_BIN"])
    keys = secret_keys(binary, snapshot)
    digest = recorded_digest(snapshot)
    result["bytes"] = snapshot.stat().st_size
    result["data_age"] = now - snapshot_time(snapshot)
    matches = digest is not None and etcd.sha256(snapshot) == digest
    result["tiers"]["intact"] = keys is not None and matches
    result["tiers"]["fresh"] = 0 <= result["data_age"] <= MAX_SNAPSHOT_AGE
    if keys is not None:
        result["rows"] = {"secret_keys": keys}
    harness.log(f"vault: {snapshot.name}, {result['data_age'] / 3600:.1f} hours old, "
                f"checksum {'matches' if matches else 'does not match'}, {keys} secret-engine keys")
    result["tiers"]["usable"] = result["tiers"]["answers"] = False
    result["fences"]["canary_only"] = False
    if not result["tiers"]["intact"]:
        return result
    process = serve(binary, work)
    if process is None:
        harness.log("vault: the scratch Vault did not start")
        return result
    try:
        result["tiers"]["usable"] = restore(snapshot)
        token = login(environ["VAULT_ROLE_ID"], environ["VAULT_SECRET_ID"]) if result["tiers"]["usable"] else None
        if token:
            result["tiers"]["answers"] = answers(token, environ["VAULT_CANARY"])
            result["fences"]["canary_only"] = canary_only(token)
        elif result["tiers"]["usable"]:
            harness.log("vault: the canary AppRole login failed")
        harness.log(f"vault: canary {'matches' if result['tiers']['answers'] else 'does not match'}, "
                    f"login {'limited to the canary' if result['fences']['canary_only'] else 'NOT limited to the canary'}")
    finally:
        if not (result["tiers"]["usable"] and result["tiers"]["answers"]):
            for line in server_errors(work):
                harness.log(f"vault server: {line}")
        process.terminate()
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
    return result


def download(bucket, prefix, target):
    target.mkdir(parents=True, exist_ok=True)
    listing = etcd.aws(bucket, ["list-objects-v2", "--prefix", prefix + "vault-"])
    keys = sorted(item["Key"] for item in listing.get("Contents", []) if item["Key"].endswith(".snap"))
    if not keys:
        return
    snapshot = target / keys[-1].removeprefix(prefix)
    metadata = etcd.aws(bucket, ["get-object", "--key", keys[-1], str(snapshot)]).get("Metadata", {})
    if metadata.get("sha256"):
        snapshot.with_name(snapshot.name + ".sha256").write_text(f"{metadata['sha256']}  {snapshot.name}\n")


def push(pushgateway, source, result, now):
    url = f"{pushgateway}/metrics/job/restore_test/target/vault/source/{source}"
    outgoing = urllib.request.Request(url, data=harness.metrics(result, now).encode(), method="POST")
    with urllib.request.urlopen(outgoing, timeout=30):
        pass


def main(environ):
    started = time.time()
    try:
        snapshots, work = pathlib.Path(environ["SNAPSHOTS"]), pathlib.Path(environ["WORK"])
        if environ.get("BUCKET"):
            download(environ["BUCKET"], environ["PREFIX"], snapshots)
        result = check(environ, snapshots, work, started)
    except Exception as error:
        harness.log(f"vault: check failed: {type(error).__name__}: {error}")
        result = {"tiers": {"restored": False}, "fences": {}, "rows": {}}
    now = time.time()
    result["duration"] = now - started
    result["passed"] = harness.passed(result)
    harness.log(f"vault: {'passed' if result['passed'] else 'FAILED'} {json.dumps(result['tiers'])}")
    push(environ["PUSHGATEWAY_URL"], environ["SOURCE"], result, now)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(os.environ))
