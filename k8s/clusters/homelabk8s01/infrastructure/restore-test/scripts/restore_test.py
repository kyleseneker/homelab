import datetime
import json
import os
import pathlib
import secrets
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://kubernetes.default.svc"
ACCOUNT = pathlib.Path("/var/run/secrets/kubernetes.io/serviceaccount")
SCRIPTS = pathlib.Path(__file__).resolve().parent
SANDBOX = "restore-sandbox"
VELERO = "backups"
MODIFIERS = "restore-test-modifiers"
STORAGE_CLASS = "nfs-restore-test"
SELECTOR = {"app.kubernetes.io/component": "backup-volume"}
BACKUP_DONE = {"Completed", "PartiallyFailed", "Failed", "FailedValidation"}
RESTORE_DONE = {"Completed", "PartiallyFailed", "Failed", "FailedValidation"}
RESTRICTED = {"readOnlyRootFilesystem": True, "allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}
SMALL = {"requests": {"cpu": "10m", "memory": "64Mi"}, "limits": {"cpu": "500m", "memory": "256Mi"}}
APP_REQUESTS = {"cpu": "50m", "memory": "256Mi"}
CORE_RESOURCES = ("cpu", "memory", "ephemeral-storage")
KEY_TIMEOUT = 180
HOUR = 3600
CANARY = {
    "apiVersion": "arrchitect.dev/v1alpha1",
    "kind": "Sonarr",
    "metadata": {"name": "restore-test-canary", "namespace": SANDBOX},
    "spec": {"connection": {"url": "http://192.0.2.1:8989", "apiKeySecretRef": {"name": "restore-test-canary", "key": "api-key"}}},
}


def app(workload, port, mount, status, probe=None, kind="deployments", api_key_env=None, files=None,
        scratch=(), startup_timeout=600, env=None, extract_to=None):
    return {"workload": workload, "kind": kind, "port": port, "mount": mount, "status": status,
            "probe": probe, "api_key_env": api_key_env, "files": files or {},
            "scratch": list(scratch), "startup_timeout": startup_timeout, "env": env or {},
            "extract_to": extract_to}


def pvr_app(name, port, version, collection, table):
    return app(name, port, "/config", f"/api/{version}/system/status",
               {"path": f"/api/{version}/{collection}", "count_table": table},
               api_key_env=f"{name.upper()}__AUTH__APIKEY")


def target(name, namespace, claim, kind, path, max_dump_age=26 * HOUR, **extra):
    return {"name": name, "namespace": namespace, "claim": claim, "kind": kind, "path": path,
            "max_dump_age": max_dump_age, **extra}


TARGETS = [
    target("sonarr", "media", "config-backups", "sqlite", "sonarr/sonarr.db",
           require=["Series"], report=["Episodes", "EpisodeFiles"], strict_foreign_keys=True,
           app=pvr_app("sonarr", 8989, "v3", "series", "Series")),
    target("radarr", "media", "config-backups", "sqlite", "radarr/radarr.db",
           require=["VersionInfo"], report=["Movies", "MovieFiles"],
           app=pvr_app("radarr", 7878, "v3", "movie", "Movies")),
    target("prowlarr", "media", "config-backups", "sqlite", "prowlarr/prowlarr.db",
           require=["VersionInfo"], report=["Indexers", "Applications"],
           # Prowlarr prunes old History, so that table's size follows recent search activity.
           rolling=["History"],
           app=pvr_app("prowlarr", 9696, "v1", "applications", "Applications")),
    target("bazarr", "media", "config-backups", "sqlite", "bazarr/db/bazarr.db",
           report=["table_shows", "table_movies"],
           app=app("bazarr", 6767, "/config", "/api/system/status",
                   {"path": "/api/series", "count_table": "table_shows"},
                   files={"/config/config/config.yaml": "auth:\n  apikey: {key}\n"}, startup_timeout=900)),
    target("jellyfin", "media", "config-backups", "sqlite", "jellyfin/data/data/jellyfin.db",
           app=app("jellyfin", 8096, "/config", "/System/Info/Public",
                   {"path": "/System/Info/Public", "field": "StartupWizardCompleted", "equals": True})),
    target("seerr", "media", "config-backups", "sqlite", "seerr/db/db.sqlite3",
           app=app("seerr", 5055, "/app/config", "/api/v1/settings/public",
                   {"path": "/api/v1/settings/public", "field": "initialized", "equals": True},
                   kind="statefulsets")),
    target("tdarr", "media", "config-backups", "zip", "tdarr/latest.zip", max_dump_age=50 * HOUR,
           inner="DB2/SQL/database.db",
           report=["librarysettingsjsondb", "flowsjsondb", "variablesjsondb", "filejsondb"],
           app=app("tdarr", 8265, "/app/server", "/api/v2/status",
                   {"path": "/api/v2/cruddb", "count_table": "librarysettingsjsondb",
                    "body": {"data": {"collection": "LibrarySettingsJSONDB", "mode": "getAll"}}},
                   env={"internalNode": "false", "cronPluginUpdate": ""}, extract_to="/app/server/Tdarr")),
    target("uptime-kuma", "monitoring", "uptime-kuma-backups", "sqlite", "kuma.db",
           app=app("uptime-kuma", 3001, "/app/data", "/api/entry-page", scratch=["/tmp"])),
    target("authentik", "auth", "authentik-backups", "pgdump", "authentik.dump",
           stamp="completed-at", image_from={"namespace": "auth", "cronjob": "authentik-backup", "container": "dump"},
           database={"server_from": {"namespace": "auth", "statefulset": "authentik-postgresql"},
                     "tables": ["authentik_core_user", "authentik_core_group", "authentik_core_application",
                                "authentik_flows_flow"]}),
    target("home-assistant", "home-automation", "home-assistant-backups", "hatar", "", max_dump_age=40 * HOUR,
           image_from={"namespace": "home-automation", "deployment": "home-assistant", "container": "main"},
           key={"secret": "restore-test-home-assistant", "key": "backup-encryption-key"}),
]


def log(message):
    print(f"{datetime.datetime.now(datetime.timezone.utc):%H:%M:%S} {message}", flush=True)


def parse_time(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


class Api:
    def __init__(self):
        self.context = ssl.create_default_context(cafile=str(ACCOUNT / "ca.crt"))

    def call(self, method, path, body=None, query=None):
        url = API + path + ("?" + urllib.parse.urlencode(query) if query else "")
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", "Bearer " + (ACCOUNT / "token").read_text().strip())
        if data is not None:
            kind = "application/merge-patch+json" if method == "PATCH" else "application/json"
            request.add_header("Content-Type", kind)
        try:
            with urllib.request.urlopen(request, context=self.context, timeout=60) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def json(self, method, path, body=None, query=None):
        status, text = self.call(method, path, body, query)
        if status not in (200, 201):
            raise RuntimeError(f"{method} {path} returned HTTP {status}")
        return json.loads(text) if text else {}


def wait_for(check, timeout, what, interval=5):
    deadline = time.monotonic() + timeout
    while True:
        result = check()
        if result:
            return result
        if time.monotonic() >= deadline:
            raise TimeoutError(f"timed out waiting for {what}")
        time.sleep(interval)


def restore_body(name, schedule, namespaces):
    return {
        "apiVersion": "velero.io/v1",
        "kind": "Restore",
        "metadata": {"name": name, "namespace": VELERO, "labels": {"app.kubernetes.io/name": "restore-test"}},
        "spec": {
            "scheduleName": schedule,
            "includedNamespaces": sorted(namespaces),
            "namespaceMapping": {namespace: SANDBOX for namespace in sorted(namespaces)},
            "includedResources": ["pods", "persistentvolumeclaims", "persistentvolumes"],
            "includeClusterResources": False,
            "labelSelector": {"matchLabels": dict(SELECTOR)},
            "existingResourcePolicy": "none",
            "resourceModifier": {"kind": "ConfigMap", "name": MODIFIERS},
        },
    }


def backup_pod(name, target, containers, init=None, scratch=("config", "work")):
    volumes = [{"name": "backup", "persistentVolumeClaim": {"claimName": target["claim"], "readOnly": True}}]
    volumes += [{"name": volume, "emptyDir": {}} for volume in scratch]
    spec = {
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "securityContext": {"seccompProfile": {"type": "RuntimeDefault"}},
        "containers": containers,
        "volumes": volumes,
    }
    if init:
        spec["initContainers"] = init
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": SANDBOX, "labels": {"app.kubernetes.io/name": "restore-test-check"}},
        "spec": spec,
    }


def helper(name, user, image, command, mounts, env=None):
    uid, gid = user
    return {
        "name": name,
        "image": image,
        "command": command,
        "securityContext": {**RESTRICTED, "runAsNonRoot": True, "runAsUser": uid, "runAsGroup": gid},
        "resources": SMALL,
        "volumeMounts": mounts,
        "env": [{"name": "PYTHONDONTWRITEBYTECODE", "value": "1"}, *(env or [])],
    }


BACKUP_MOUNT = {"name": "backup", "mountPath": "/backup", "readOnly": True}
COPY = """
import json, os, shutil, sys, zipfile
spec = json.loads(sys.argv[1])
if spec.get("extract_to"):
    with zipfile.ZipFile(spec["source"]) as archive:
        for member in archive.infolist():
            if (member.filename.startswith("/") or ".." in member.filename.split("/")
                    or (member.external_attr >> 16) & 0o170000 == 0o120000):
                sys.exit(f"refusing archive member {member.filename}")
        archive.extractall(spec["extract_to"])
else:
    for root, _, files in os.walk(spec["source"]):
        folder = os.path.join(spec["mount"], os.path.relpath(root, spec["source"]))
        os.makedirs(folder, exist_ok=True)
        for name in files:
            shutil.copyfile(os.path.join(root, name), os.path.join(folder, name))
for path, content in spec["files"].items():
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(content)
for root, directories, files in os.walk(spec["mount"]):
    for name in files:
        os.chmod(os.path.join(root, name), 0o666)
    for name in directories:
        os.chmod(os.path.join(root, name), 0o777)
"""
WORK_MOUNT = {"name": "work", "mountPath": "/work"}
KEY_MOUNT = {"name": "key", "mountPath": "/key", "readOnly": True}


def check_command(target, scripts):
    path = "/backup/" + target["path"]
    if target["kind"] == "sqlite":
        return ["python3", "-c", scripts["check_sqlite"], path, ",".join(target.get("require", [])),
                ",".join(target.get("report", [])), "1" if target.get("strict_foreign_keys") else "0",
                json.dumps(target.get("queries", {})), ",".join(target.get("rolling", []))]
    if target["kind"] == "zip":
        return ["python3", "-c", scripts["check_zip"], path, target["inner"], "/work",
                ",".join(target.get("report", []))]
    if target["kind"] == "hatar":
        key = [KEY_MOUNT["mountPath"] + "/" + target["key"]["key"]] if "key" in target else []
        return ["python3", "-c", scripts["check_ha"], "/backup", *key]
    if target["kind"] == "pgdump":
        return ["sh", "-c", scripts["check_pgdump"], "check", path, "/backup/" + target["stamp"]]
    raise ValueError(f"unknown target kind {target['kind']}")


def integrity_pod(target, image, user, scripts):
    command = check_command(target, scripts)
    mounts = [BACKUP_MOUNT, WORK_MOUNT] + ([KEY_MOUNT] if "key" in target else [])
    pod = backup_pod(f"check-{target['name']}", target, [helper("check", user, image, command, mounts)])
    if "key" in target:
        pod["spec"]["volumes"].append({"name": "key", "secret": {"secretName": target["key"]["secret"]}})
    return pod


def dump_root(target):
    head, _, rest = target["path"].partition("/")
    return "/backup/" + head if rest else "/backup"


def resolve(value, values):
    if not isinstance(value, str):
        return value
    try:
        return value.format(**{name: found for name, found in values.items() if found is not None})
    except KeyError:
        return None


def app_pod(target, workload, image, user, key, script, values=None):
    app = target["app"]
    template = workload["spec"]["template"]["spec"]
    live = template["containers"][0]
    env = [item for item in live.get("env", [])
           if "value" in item and item["name"] != app["api_key_env"] and item["name"] not in app["env"]]
    env += [{"name": name, "value": value} for name, value in app["env"].items()]
    if app["api_key_env"]:
        env.append({"name": app["api_key_env"], "value": key})
    if app["extract_to"]:
        spec = {"source": "/backup/" + target["path"], "extract_to": app["extract_to"]}
    else:
        spec = {"source": dump_root(target)}
    spec.update(mount=app["mount"], files={path: content.format(key=key) for path, content in app["files"].items()})
    limits = live.get("resources", {}).get("limits", SMALL["limits"])
    config_mount = {"name": "config", "mountPath": app["mount"]}
    copy = helper("copy", user, image, ["python3", "-c", COPY, json.dumps(spec)], [BACKUP_MOUNT, config_mount])
    scratch = [f"scratch-{index}" for index in range(len(app["scratch"]))]
    application = {
        "name": "app",
        "image": live["image"],
        "env": env,
        "securityContext": live.get("securityContext", {}),
        "resources": {"requests": dict(APP_REQUESTS),
                      "limits": {name: value for name, value in limits.items() if name in CORE_RESOURCES}},
        "volumeMounts": [config_mount] + [{"name": name, "mountPath": path} for name, path in zip(scratch, app["scratch"])],
    }
    probe = {name: resolve(value, values or {}) for name, value in app["probe"].items()} if app["probe"] else None
    check_spec = {"port": app["port"], "status": app["status"], "probe": probe}
    env = [{"name": "STARTUP_TIMEOUT", "value": str(app["startup_timeout"])}]
    if app["api_key_env"] or app["files"]:
        env.append({"name": "API_KEY", "value": key})
    check = helper("check", user, image, ["python3", "-c", script, json.dumps(check_spec)], [], env)
    pod = backup_pod(f"app-{target['name']}", target, [application, check], init=[copy],
                     scratch=("config", "work", *scratch))
    pod["spec"]["securityContext"] = {"seccompProfile": {"type": "RuntimeDefault"}, **template.get("securityContext", {})}
    return pod


POSTGRES_USER = (999, 999)
SERVER_REQUESTS = {"cpu": "50m", "memory": "256Mi"}
SERVER_LIMITS = {"cpu": "1", "memory": "1Gi"}


def postgres_pod(target, server_image, client_image, user, script):
    uid, gid = POSTGRES_USER
    server = {
        "name": "server",
        "image": server_image,
        "env": [{"name": "POSTGRES_HOST_AUTH_METHOD", "value": "trust"},
                {"name": "PGDATA", "value": "/var/lib/postgresql/data/pgdata"}],
        "securityContext": {**RESTRICTED, "runAsNonRoot": True, "runAsUser": uid, "runAsGroup": gid},
        "resources": {"requests": dict(SERVER_REQUESTS), "limits": dict(SERVER_LIMITS)},
        "volumeMounts": [{"name": "data", "mountPath": "/var/lib/postgresql/data"},
                         {"name": "run", "mountPath": "/var/run/postgresql"},
                         {"name": "server-tmp", "mountPath": "/tmp"}],
    }
    command = ["sh", "-c", script, "check", "/backup/" + target["path"], *target["database"]["tables"]]
    check = helper("check", user, client_image, command, [BACKUP_MOUNT, {"name": "work", "mountPath": "/tmp"}])
    return backup_pod(f"database-{target['name']}", target, [server, check],
                      scratch=("data", "run", "server-tmp", "work"))


def dump_time(report):
    if report.get("mtime") is not None:
        return float(report["mtime"])
    if report.get("timestamp"):
        try:
            return parse_time(report["timestamp"])
        except ValueError:
            return None
    return None


def fresh(backup_started, dump_written, now, max_backup_age, max_dump_age):
    if dump_written is None:
        return False
    dump_age = backup_started - dump_written
    return now - backup_started <= max_backup_age and 0 <= dump_age <= max_dump_age


def metrics(result, now):
    lines = [
        f"restore_test_last_attempt_timestamp_seconds {now:.0f}",
        f"restore_test_duration_seconds {result['duration']:.0f}",
    ]
    for name, key in (("data_age_seconds", "data_age"), ("dump_age_seconds", "dump_age"),
                      ("restored_bytes", "bytes"), ("foreign_key_violations", "foreign_key_violations"),
                      ("total_rows", "total_rows")):
        if result.get(key) is not None:
            lines.append(f"restore_test_{name} {result[key]:.0f}")
    for tier, passed in result["tiers"].items():
        lines.append(f'restore_test_tier_passed{{tier="{tier}"}} {int(passed)}')
    for fence, passed in result["fences"].items():
        lines.append(f'restore_test_fence_passed{{fence="{fence}"}} {int(passed)}')
    for table, count in result.get("rows", {}).items():
        lines.append(f'restore_test_rows{{table="{table}"}} {count}')
    expected = result.get("expected", {})
    for name, keep in (("expected_failure", True), ("expected_failure_resolved", False)):
        series = [f'restore_test_{name}{{tier="{tier}"}} 1' for tier, failing in expected.items() if failing == keep]
        lines.extend(series or [f'restore_test_{name}{{tier="none"}} 0'])
    if result["passed"]:
        lines.append(f"restore_test_last_success_timestamp_seconds {now:.0f}")
    return "\n".join(lines) + "\n"


def passed(result):
    expected = result.get("expected", {})
    tiers = [ok for tier, ok in result["tiers"].items() if not expected.get(tier)]
    return bool(result["tiers"]) and all(tiers) and all(result["fences"].values())


def apply_register(name, result, entries, today):
    result["expected"] = {}
    for entry in entries:
        if entry["target"] != name or entry["tier"] not in result["tiers"]:
            continue
        if datetime.date.fromisoformat(entry["expires"]) < today:
            continue
        result["expected"][entry["tier"]] = not result["tiers"][entry["tier"]]


class Run:
    def __init__(self, api, environ):
        self.api = api
        self.source = environ["SOURCE"]
        self.schedule = environ["SCHEDULE"]
        self.max_age = int(environ["MAX_BACKUP_AGE_SECONDS"])
        self.pushgateway = environ["PUSHGATEWAY_URL"]
        self.image = environ["CHECK_IMAGE"]
        self.keep = environ.get("KEEP_SANDBOX") == "true"
        self.register = json.loads((SCRIPTS / "expected_failures.json").read_text())
        self.scripts = {name: (SCRIPTS / file).read_text() for name, file in (
            ("check_sqlite", "check_sqlite.py"), ("check_zip", "check_zip.py"), ("check_ha", "check_ha.py"),
            ("check_api", "check_api.py"), ("check_pgdump", "check_pgdump.sh"),
            ("check_postgres", "check_postgres.sh"))}
        self.restore = None
        self.restore_started = None
        self.created = False
        self.results = {target["name"]: {"tiers": {}, "fences": {}, "rows": {}} for target in TARGETS}

    def backups(self):
        items = self.api.json("GET", f"/apis/velero.io/v1/namespaces/{VELERO}/backups",
                              query={"labelSelector": f"velero.io/schedule-name={self.schedule}"})["items"]
        if not items:
            raise RuntimeError(f"no backups from {self.schedule}")
        return sorted(items, key=lambda item: item["metadata"]["creationTimestamp"], reverse=True)

    def latest_finished(self):
        latest = self.backups()[0]
        return latest.get("status", {}).get("phase") in BACKUP_DONE

    def newest_completed(self):
        for item in self.backups():
            if item.get("status", {}).get("phase") == "Completed":
                return item["metadata"]["name"]
        raise RuntimeError(f"no completed backup from {self.schedule}")

    def fences(self):
        deployment = self.api.json("GET", "/apis/apps/v1/namespaces/arrchitect/deployments/arrchitect")
        args = [arg for container in deployment["spec"]["template"]["spec"]["containers"] for arg in container.get("args", [])]
        status, text = self.api.call("POST", f"/apis/arrchitect.dev/v1alpha1/namespaces/{SANDBOX}/sonarrs",
                                     CANARY, query={"dryRun": "All"})
        refused = status in (400, 403, 422) and "deny-arrchitect-in-restore-sandbox" in text
        return {"watch_namespace": "--watch-namespace=media" in args, "arrchitect_refused": refused}

    def arrchitect_absent(self):
        resources = self.api.json("GET", "/apis/arrchitect.dev/v1alpha1")["resources"]
        for resource in resources:
            if "/" in resource["name"]:
                continue
            status, text = self.api.call("GET", f"/apis/arrchitect.dev/v1alpha1/namespaces/{SANDBOX}/{resource['name']}")
            if status == 403:
                continue
            if status != 200 or json.loads(text)["items"]:
                return False
        return True

    def create_sandbox(self):
        labels = {
            "pod-security.kubernetes.io/enforce": "baseline",
            "pod-security.kubernetes.io/warn": "restricted",
            "pod-security.kubernetes.io/audit": "restricted",
        }
        self.api.json("POST", "/api/v1/namespaces",
                      {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": SANDBOX, "labels": labels}})
        self.created = True
        wait_for(lambda: self.api.call("GET", f"/api/v1/namespaces/{SANDBOX}/serviceaccounts/default")[0] == 200,
                 120, "the sandbox's default ServiceAccount", 2)

    def run_restore(self):
        name = f"restore-test-{self.source}-{datetime.datetime.now(datetime.timezone.utc):%Y%m%d%H%M%S}"
        namespaces = {target["namespace"] for target in TARGETS}
        self.restore_started = time.time()
        self.api.json("POST", f"/apis/velero.io/v1/namespaces/{VELERO}/restores",
                      restore_body(name, self.schedule, namespaces))
        self.restore = name
        path = f"/apis/velero.io/v1/namespaces/{VELERO}/restores/{name}"

        def finished():
            current = self.api.json("GET", path)
            return current if current.get("status", {}).get("phase") in RESTORE_DONE else None

        restore = wait_for(finished, 1800, "the restore to finish", 10)
        status = restore.get("status", {})
        log(f"restore {name}: {status.get('phase')}, {status.get('errors', 0)} errors, {status.get('warnings', 0)} warnings")
        return restore

    def release_volumes(self):
        released = 0
        for volume in self.api.json("GET", "/api/v1/persistentvolumes")["items"]:
            spec = volume["spec"]
            if spec.get("storageClassName") != STORAGE_CLASS or spec.get("claimRef", {}).get("namespace") != SANDBOX:
                continue
            if spec.get("persistentVolumeReclaimPolicy") != "Delete":
                self.api.json("PATCH", f"/api/v1/persistentvolumes/{volume['metadata']['name']}",
                              {"spec": {"persistentVolumeReclaimPolicy": "Delete"}})
                released += 1
        return released

    def volume_restores(self):
        return self.api.json("GET", f"/apis/velero.io/v1/namespaces/{VELERO}/podvolumerestores",
                             query={"labelSelector": f"velero.io/restore-name={self.restore}"})["items"]

    def restored_volume(self, target, pods, volume_restores):
        for pod in pods:
            for volume in pod["spec"].get("volumes", []):
                if volume.get("persistentVolumeClaim", {}).get("claimName") != target["claim"]:
                    continue
                context = pod["spec"].get("securityContext", {})
                user = (context.get("runAsUser", 65534), context.get("runAsGroup", context.get("fsGroup", 65534)))
                for item in volume_restores:
                    if item["spec"]["pod"]["name"] == pod["metadata"]["name"] and item["spec"]["volume"] == volume["name"]:
                        status = item.get("status", {})
                        return status.get("phase"), status.get("progress", {}).get("totalBytes", 0), user
                return None, 0, user
        return None, 0, None

    def run_pod(self, pod, container, timeout):
        name = pod["metadata"]["name"]
        self.api.json("POST", f"/api/v1/namespaces/{SANDBOX}/pods", pod)
        path = f"/api/v1/namespaces/{SANDBOX}/pods/{name}"

        def finished():
            current = self.api.json("GET", path)
            if current.get("status", {}).get("phase") == "Failed":
                return current
            for status in current.get("status", {}).get("containerStatuses", []):
                if status["name"] == container and "terminated" in status.get("state", {}):
                    return current
            return None

        current = wait_for(finished, timeout, f"{name} to finish", 5)
        code = next((s["state"]["terminated"]["exitCode"] for s in current["status"].get("containerStatuses", [])
                     if s["name"] == container and "terminated" in s.get("state", {})), None)
        status, text = self.api.call("GET", f"{path}/log", query={"container": container})
        if not self.keep:
            self.api.call("DELETE", path)
        report = {}
        if status == 200 and text.strip():
            try:
                report = json.loads(text.strip().splitlines()[-1])
            except ValueError:
                report = {}
        return code == 0, report

    def check_image(self, target):
        source = target.get("image_from")
        if not source:
            return self.image
        if "deployment" in source:
            deployment = self.api.json(
                "GET", f"/apis/apps/v1/namespaces/{source['namespace']}/deployments/{source['deployment']}")
            spec = deployment["spec"]["template"]["spec"]
        else:
            cronjob = self.api.json(
                "GET", f"/apis/batch/v1/namespaces/{source['namespace']}/cronjobs/{source['cronjob']}")
            spec = cronjob["spec"]["jobTemplate"]["spec"]["template"]["spec"]
        containers = spec.get("initContainers", []) + spec["containers"]
        return next(c["image"] for c in containers if c["name"] == source["container"])

    def server_image(self, target):
        source = target["database"]["server_from"]
        statefulset = self.api.json("GET", f"/apis/apps/v1/namespaces/{source['namespace']}/statefulsets/{source['statefulset']}")
        return statefulset["spec"]["template"]["spec"]["containers"][0]["image"]

    def check_database(self, target, user, client_image):
        result = self.results[target["name"]]
        tiers = result["tiers"]
        pod = postgres_pod(target, self.server_image(target), client_image, user, self.scripts["check_postgres"])
        ran, report = self.run_pod(pod, "check", 900)
        rows = report.get("rows", {})
        tiers["usable"] = bool(report.get("restored"))
        tiers["answers"] = ran and set(rows) == set(target["database"]["tables"]) and all(v > 0 for v in rows.values())
        result["rows"].update(rows)
        log(f"{target['name']}: usable={tiers['usable']} answers={tiers['answers']} "
            f"version={report.get('version')} {json.dumps(rows)}")

    def key_synced(self, target):
        path = f"/apis/external-secrets.io/v1/namespaces/{SANDBOX}/externalsecrets/{target['key']['secret']}"
        seen = {}

        def ready():
            status, text = self.api.call("GET", path)
            if status != 200:
                seen["message"] = f"HTTP {status}"
                return False
            for condition in json.loads(text).get("status", {}).get("conditions", []):
                if condition.get("type") == "Ready":
                    seen["message"] = condition.get("message", "")
                    return condition.get("status") == "True"
            return False

        try:
            wait_for(ready, KEY_TIMEOUT, "the backup key", 5)
        except TimeoutError:
            raise RuntimeError(f"backup key not synced: {seen.get('message')}") from None

    def check(self, target, user, backup_started):
        result = self.results[target["name"]]
        tiers = result["tiers"]
        image = self.check_image(target)
        if "key" in target:
            self.key_synced(target)
        pod = integrity_pod(target, image, user, self.scripts)
        intact, report = self.run_pod(pod, "check", 900)
        tiers["intact"] = intact
        result["rows"] = report.get("rows", {})
        for key in ("foreign_key_violations", "total_rows"):
            if key in report:
                result[key] = report[key]
        written = dump_time(report)
        result["dump_age"] = None if written is None else backup_started - written
        tiers["fresh"] = fresh(backup_started, written, time.time(), self.max_age, target["max_dump_age"])
        log(f"{target['name']}: intact={intact} fresh={tiers['fresh']} {json.dumps(report)}")
        if intact and "database" in target:
            self.check_database(target, user, image)
        if not intact or "app" not in target:
            return
        app = target["app"]
        workload = self.api.json("GET", f"/apis/apps/v1/namespaces/{target['namespace']}/{app['kind']}/{app['workload']}")
        key = secrets.token_hex(16)
        values = report.get("values", {})
        pod = app_pod(target, workload, self.image, user, key, self.scripts["check_api"], values)
        ran, report = self.run_pod(pod, "check", app["startup_timeout"] + 300)
        tiers["usable"] = bool(report.get("started"))
        if app["probe"] is None:
            detail = "(no data probe)"
        elif "count_table" in app["probe"]:
            expected = result["rows"].get(app["probe"]["count_table"])
            tiers["answers"] = ran and expected is not None and report.get("count") == expected
            detail = f"count={report.get('count')} expected={expected}"
        else:
            tiers["answers"] = ran and report.get("matches") is True
            detail = f"value={report.get('value')!r}"
        problems = {key: report[key] for key in ("error", "probe_error") if key in report}
        log(f"{target['name']}: usable={tiers['usable']} answers={tiers.get('answers', 'n/a')} {detail} "
            f"version={report.get('version')}{' ' + json.dumps(problems) if problems else ''}")

    def push(self, name, result, now):
        url = f"{self.pushgateway}/metrics/job/restore_test/target/{name}/source/{self.source}"
        request = urllib.request.Request(url, data=metrics(result, now).encode(), method="POST")
        with urllib.request.urlopen(request, timeout=30):
            pass

    def cleanup(self):
        if self.keep:
            log("keeping the sandbox for inspection")
            return
        self.release_volumes()
        self.api.call("DELETE", f"/api/v1/namespaces/{SANDBOX}")
        wait_for(lambda: self.api.call("GET", f"/api/v1/namespaces/{SANDBOX}")[0] == 404, 900, "the sandbox to go", 10)
        if self.restore:
            self.api.call("DELETE", f"/apis/velero.io/v1/namespaces/{VELERO}/restores/{self.restore}")
        log("sandbox removed")

    def execute(self):
        try:
            if self.api.call("GET", f"/api/v1/namespaces/{SANDBOX}")[0] != 404:
                raise RuntimeError(f"{SANDBOX} already exists")
            wait_for(self.latest_finished, 2700, "the latest backup to finish", 30)
            self.create_sandbox()
            fences = self.fences()
            restore = self.run_restore()
            log(f"set {self.release_volumes()} restored volumes to be deleted with the sandbox")
            backup_name = restore["spec"].get("backupName") or self.newest_completed()
            backup = self.api.json("GET", f"/apis/velero.io/v1/namespaces/{VELERO}/backups/{backup_name}")
            backup_started = parse_time(backup["status"]["startTimestamp"])
            log(f"backup {backup_name}, {(time.time() - backup_started) / HOUR:.1f} hours old")
            fences["arrchitect_absent"] = self.arrchitect_absent()
            log(f"fences: {json.dumps(fences)}")
            status = restore.get("status", {})
            restore_clean = status.get("phase") == "Completed" and not status.get("errors")
            pods = self.api.json("GET", f"/api/v1/namespaces/{SANDBOX}/pods")["items"]
            volume_restores = self.volume_restores()
            for target in TARGETS:
                result = self.results[target["name"]]
                result["fences"] = dict(fences)
                result["data_age"] = time.time() - backup_started
                phase, size, user = self.restored_volume(target, pods, volume_restores)
                result["bytes"] = size
                result["tiers"]["restored"] = restore_clean and phase == "Completed" and size > 0
                log(f"{target['name']}: restored={result['tiers']['restored']} ({phase}, {size} bytes)")
                if result["tiers"]["restored"]:
                    try:
                        self.check(target, user, backup_started)
                    except Exception as error:
                        log(f"{target['name']}: check failed: {error}")
                        for tier in ("intact", "fresh"):
                            result["tiers"].setdefault(tier, False)
                        if "app" in target or "database" in target:
                            for tier in ("usable", "answers"):
                                result["tiers"].setdefault(tier, False)
                result["duration"] = time.time() - self.restore_started
        except Exception as error:
            log(f"run failed: {error}")
            for result in self.results.values():
                result["tiers"].setdefault("restored", False)
        finally:
            now = time.time()
            failures = 0
            today = datetime.datetime.now(datetime.timezone.utc).date()
            for name, result in self.results.items():
                result.setdefault("duration", now - (self.restore_started or now))
                apply_register(name, result, self.register, today)
                result["passed"] = passed(result)
                failures += not result["passed"]
                try:
                    self.push(name, result, now)
                except OSError as error:
                    log(f"{name}: could not push results: {error}")
                    failures += 1
                known = [tier for tier, failing in result["expected"].items() if failing]
                log(f"{name}: {'passed' if result['passed'] else 'FAILED'} {json.dumps(result['tiers'])}"
                    + (f" expected failures: {', '.join(known)}" if known else ""))
            if self.created:
                try:
                    self.cleanup()
                except Exception as error:
                    log(f"cleanup failed: {error}")
                    failures += 1
        return 1 if failures else 0


def main():
    return Run(Api(), os.environ).execute()


if __name__ == "__main__":
    sys.exit(main())
