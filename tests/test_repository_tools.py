import importlib.util
import json
import os
from pathlib import Path
import re
import select
import subprocess
import tempfile
import time
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("contract", ROOT / "scripts/check-appset-contract.py")
contract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)


class ApplicationSetContractTests(unittest.TestCase):
    def setUp(self):
        self.directory = ROOT / "k8s/clusters/homelabk8s01/apps/media/sonarr"
        self.data = yaml.safe_load((self.directory / "config.yml").read_text())

    def test_actual_generator_contract(self):
        self.assertFalse(contract.main())

    def test_quoted_false_cannot_enable_namespace_or_resource_source(self):
        self.data.update(createNamespace="false", hasResources="false")
        errors = contract.validate(self.data, self.directory)
        self.assertTrue(any("createNamespace must be a YAML boolean" in e for e in errors))
        self.assertTrue(any("hasResources must be a YAML boolean" in e for e in errors))

    def test_unreferenced_supporting_resources_are_rejected(self):
        self.data["hasResources"] = False
        self.assertTrue(any("hasResources must match" in e for e in contract.validate(self.data, self.directory)))

    def test_unknown_source_cannot_silently_become_git(self):
        self.data["sourceType"] = "heml"
        self.assertTrue(any("sourceType" in e for e in contract.validate(self.data, self.directory)))


class BootstrapDependencyTests(unittest.TestCase):
    def local_resources(self, directory):
        """Walk local Kustomize resources without fetching the upstream install."""
        kustomization = next(directory / name for name in ("kustomization.yml", "kustomization.yaml")
                             if (directory / name).is_file())
        documents = []
        for resource in yaml.safe_load(kustomization.read_text())["resources"]:
            if resource.startswith("https://"):
                self.assertRegex(resource, r"^https://raw\.githubusercontent\.com/argoproj/argo-cd/v[0-9]+\.[0-9]+\.[0-9]+/manifests/install\.yaml$")
                continue
            path = directory / resource
            if path.is_dir():
                documents.extend(self.local_resources(path))
            else:
                documents.extend(document for document in yaml.safe_load_all(path.read_text()) if document)
        return documents

    def test_bootstrap_never_requires_a_controller_it_has_yet_to_install(self):
        # Kubernetes built-ins, Gateway CRDs installed by Ansible, and Argo CRDs
        # from the pinned upstream install are available before the ApplicationSet.
        builtin_groups = {
            "", "apps", "batch", "rbac.authorization.k8s.io", "networking.k8s.io",
            "policy", "autoscaling", "apiextensions.k8s.io", "apiregistration.k8s.io",
            "admissionregistration.k8s.io", "scheduling.k8s.io", "storage.k8s.io",
        }
        custom_apis = {("argoproj.io/v1alpha1", "ApplicationSet"),
                       ("argoproj.io/v1alpha1", "Application"),
                       ("argoproj.io/v1alpha1", "AppProject")}
        for path in (ROOT / "k8s/components/gateway-api").glob("*.yml"):
            for crd in yaml.safe_load_all(path.read_text()):
                for version in crd["spec"]["versions"]:
                    if version.get("served"):
                        custom_apis.add((f"{crd['spec']['group']}/{version['name']}", crd["spec"]["names"]["kind"]))
        documents = self.local_resources(ROOT / "k8s/bootstrap/argocd")
        documents += self.local_resources(ROOT / "k8s/bootstrap/applicationsets")
        self.assertTrue(documents)
        for document in documents:
            api, kind = document["apiVersion"], document["kind"]
            group = api.partition("/")[0] if "/" in api else ""
            self.assertTrue(group in builtin_groups or (api, kind) in custom_apis,
                            f"Bootstrap requires {api} {kind} before its controller can be installed")

    def test_argo_cd_manages_its_bootstrap_without_cascading_deletes(self):
        documents = self.local_resources(ROOT / "k8s/bootstrap/applicationsets")
        applications = {d["metadata"]["name"]: d for d in documents if d["kind"] == "Application"}
        self.assertEqual({name: app["spec"]["source"]["path"] for name, app in applications.items()},
                         {"argocd": "k8s/bootstrap/argocd", "cluster-apps": "k8s/bootstrap/applicationsets"})
        for app in applications.values():
            self.assertNotIn("finalizers", app["metadata"])
            self.assertIn("ServerSideApply=true", app["spec"]["syncPolicy"]["syncOptions"])
        appset = next(d for d in documents if d["kind"] == "ApplicationSet")
        self.assertEqual(appset["metadata"]["annotations"]["argocd.argoproj.io/sync-options"], "Delete=false,Prune=false")
        kustomization = yaml.safe_load((ROOT / "k8s/bootstrap/argocd/kustomization.yml").read_text())
        protected = {p["target"]["kind"] for p in kustomization["patches"]
                     if "argocd.argoproj.io/sync-options: Delete=false,Prune=false" in p["patch"]}
        self.assertEqual(protected, {"CustomResourceDefinition", "Namespace"})

    def test_merged_secrets_keep_their_owners_tracking_annotation(self):
        merged = []
        for path in (ROOT / "k8s/clusters").rglob("*external-secret.yml"):
            for document in yaml.safe_load_all(path.read_text()):
                if document and document["kind"] == "ExternalSecret" and document["spec"]["target"].get("creationPolicy") == "Merge":
                    merged.append(path)
                    self.assertIn("template", document["spec"]["target"], f"{path} copies its tracking annotation without a template")
        self.assertTrue(merged)

    def test_notification_secret_is_reachable_through_the_applicationset(self):
        directory = ROOT / "k8s/clusters/homelabk8s01/infrastructure/argocd-notifications"
        path = directory / "config.yml"
        config = yaml.safe_load(path.read_text())
        appset = yaml.safe_load((ROOT / "k8s/bootstrap/applicationsets/cluster-apps.yml").read_text())
        discovered = {match for generator in appset["spec"]["generators"]
                      for pattern in generator["git"]["files"]
                      for match in ROOT.glob(pattern["path"])}
        self.assertIn(path, discovered)
        self.assertEqual(config["sourceType"], "git")
        self.assertEqual(config["namespace"], "argocd")
        self.assertFalse(contract.validate(config, directory))
        documents = self.local_resources(ROOT / config["gitPath"])
        secrets = [document for document in documents if document["kind"] == "ExternalSecret"
                   and document["metadata"]["name"] == "argocd-notifications-slack"]
        self.assertEqual(len(secrets), 1)
        self.assertEqual(secrets[0]["metadata"]["namespace"], "argocd")
        self.assertEqual(secrets[0]["spec"]["target"]["name"], "argocd-notifications-secret")


class SecretWriteTests(unittest.TestCase):
    def test_failed_patch_cannot_overwrite_existing_secret(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            vault = directory / "vault"
            vault.write_text('''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["CALL_LOG"], "a") as out:
    out.write(json.dumps({"args":sys.argv[1:], "payload":json.load(sys.stdin)})+"\\n")
if sys.argv[2] == "patch":
    print("patch refused: permission denied", file=sys.stderr)
    sys.exit(2)
# Simulate the server refusing CAS=0 because the secret already exists.
sys.exit(2 if "-cas=0" in sys.argv else 0)
''')
            vault.chmod(0o755)
            value = 'literal $HOME $(touch should-not-exist) `false` "quotes"\nsecond line'
            env = dict(os.environ, PATH=f"{directory}:{os.environ['PATH']}", VAULT_TOKEN="test",
                       SECRET_PATH="apps/media", KEY="sonarr-api-key", VAL=value,
                       CALL_LOG=str(directory / "calls"))
            result = subprocess.run([str(ROOT / "scripts/vault-put-secret.sh")], env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            calls = [json.loads(line) for line in (directory / "calls").read_text().splitlines()]
            self.assertEqual(len(calls), 2)
            self.assertIn("-cas=0", calls[1]["args"])
            self.assertEqual(calls[0]["payload"], {"sonarr-api-key": value})
            self.assertIn(b"patch refused: permission denied", result.stderr)
            self.assertNotIn(value.encode(), result.stdout + result.stderr)

    def test_new_path_is_created_without_the_patch_404(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            vault = directory / "vault"
            vault.write_text('''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["CALL_LOG"], "a") as out:
    out.write(json.dumps({"args":sys.argv[1:], "payload":json.load(sys.stdin)})+"\\n")
if sys.argv[2] == "patch":
    print("Error making API request. Code: 404.", file=sys.stderr)
    sys.exit(2)
''')
            vault.chmod(0o755)
            env = dict(os.environ, PATH=f"{directory}:{os.environ['PATH']}", VAULT_TOKEN="test",
                       SECRET_PATH="apps/media", KEY="sonarr-api-key", VAL="value",
                       CALL_LOG=str(directory / "calls"))
            result = subprocess.run([str(ROOT / "scripts/vault-put-secret.sh")], env=env, capture_output=True)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stderr, b"")
            calls = [json.loads(line) for line in (directory / "calls").read_text().splitlines()]
            self.assertIn("-cas=0", calls[1]["args"])

    def recording_vault(self, directory):
        vault = directory / "vault"
        vault.write_text('''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["CALL_LOG"], "a") as out:
    out.write(json.dumps({"args":sys.argv[1:], "payload":json.load(sys.stdin)})+"\\n")
''')
        vault.chmod(0o755)
        env = dict(os.environ, PATH=f"{directory}:{os.environ['PATH']}", VAULT_TOKEN="test",
                   SECRET_PATH="apps/media", KEY="sonarr-api-key", CALL_LOG=str(directory / "calls"))
        env.pop("VAL", None)
        return env

    def test_prompts_for_the_value_without_echo(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            env = self.recording_vault(directory)
            value = 'typed $HOME $(touch should-not-exist) "quotes"'
            controller, terminal = os.openpty()
            process = subprocess.Popen([str(ROOT / "scripts/vault-put-secret.sh")], env=env,
                                       stdin=terminal, stdout=terminal, stderr=terminal)
            os.close(terminal)
            output = b""
            try:
                while b"sonarr-api-key: " not in output:
                    ready, _, _ = select.select([controller], [], [], 5)
                    self.assertTrue(ready, f"no prompt: {output!r}")
                    output += os.read(controller, 1024)
                os.write(controller, value.encode() + b"\n")
                # Read while the script runs: a closed terminal can discard any echo.
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if select.select([controller], [], [], 0.1)[0]:
                        try:
                            chunk = os.read(controller, 1024)
                        except OSError:
                            break
                        if not chunk:
                            break
                        output += chunk
                    elif process.poll() is not None:
                        break
                self.assertEqual(process.wait(timeout=5), 0)
            finally:
                os.close(controller)
                if process.poll() is None:
                    process.kill()
            calls = [json.loads(line) for line in (directory / "calls").read_text().splitlines()]
            self.assertEqual(calls[0]["payload"], {"sonarr-api-key": value})
            self.assertNotIn(value.encode(), output)

    def test_without_value_or_terminal_writes_nothing(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            env = self.recording_vault(directory)
            result = subprocess.run([str(ROOT / "scripts/vault-put-secret.sh")], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Set VAL", result.stderr)
            self.assertFalse((directory / "calls").exists())

    def test_port_forward_failure_never_runs_vault_command(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            kubectl = directory / "kubectl"
            kubectl.write_text('#!/bin/sh\necho "address already in use" >&2\nexit 1\n')
            kubectl.chmod(0o755)
            marker = directory / "executed"
            result = subprocess.run([str(ROOT / "scripts/with-vault.sh"), "touch", str(marker)],
                                    env=dict(os.environ, PATH=f"{directory}:{os.environ['PATH']}"),
                                    capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(marker.exists())


class RenovateTests(unittest.TestCase):
    def test_every_helm_config_is_discovered_once_with_unquoted_version(self):
        config = json.loads((ROOT / "renovate.json").read_text())
        managers = [m for m in config["customManagers"] if "Helm charts in ApplicationSet" in m["description"]]
        patterns = [(m, re.compile(re.sub(r"\(\?<([a-zA-Z]+)>", r"(?P<\1>", m["matchStrings"][0]))) for m in managers]
        for path in (ROOT / "k8s/clusters").rglob("config.yml"):
            data = yaml.safe_load(path.read_text())
            if data["sourceType"] != "helm":
                continue
            found = [(manager, pattern.search(path.read_text())) for manager, pattern in patterns]
            found = [(manager, match) for manager, match in found if match]
            self.assertEqual(len(found), 1, str(path))
            self.assertEqual(found[0][1]["currentValue"], data["chartVersion"])
            self.assertEqual(found[0][1]["depName"], data["chartName"])


if __name__ == "__main__":
    unittest.main()
