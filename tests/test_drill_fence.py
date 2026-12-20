import importlib.util
import json
from pathlib import Path
import re
import unittest
from unittest import mock
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).parents[1]
ROLE = ROOT / 'ansible/roles/pve_drill_fence'
DEFAULTS = yaml.safe_load((ROLE / 'defaults/main.yml').read_text())
ALLOWED = {host for hosts in DEFAULTS['pve_drill_fence_proxy_hosts'].values() for host in hosts}
# Playbooks that build or upgrade cluster nodes, which a drill runs through the proxy.
NODE_PLAYBOOKS = ['k8s-cluster.yml', 'k8s-control-plane.yml', 'k8s-upgrade.yml', 'containerd-upgrade.yml']
FETCHING_MODULES = {'get_url', 'uri', 'apt_repository', 'apt_key', 'deb822_repository', 'shell', 'command'}

spec = importlib.util.spec_from_file_location('drill_fence_check', ROLE / 'files/drill-fence-check.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def url_hosts(text):
    return {urlparse(url).hostname for url in re.findall(r'https?://[^\s"\'}]+', text)}


def playbook_roles(playbook):
    roles = set()
    for play in yaml.safe_load((ROOT / 'ansible/playbooks' / playbook).read_text()) or []:
        for role in play.get('roles', []):
            roles.add(role['role'] if isinstance(role, dict) else role)
    return roles


def tasks(items):
    for task in items or []:
        if not isinstance(task, dict):
            continue
        for key in ('block', 'rescue', 'always'):
            yield from tasks(task.get(key))
        yield task


def fetched_hosts(role):
    hosts = set()
    for path in sorted((ROOT / 'ansible/roles' / role / 'tasks').glob('*.yml')):
        for task in tasks(yaml.safe_load(path.read_text())):
            for key, value in task.items():
                if key.split('.')[-1] in FETCHING_MODULES:
                    hosts |= url_hosts(yaml.safe_dump(value))
    return {host for host in hosts if host and '{' not in host and host not in ('127.0.0.1', 'localhost')}


class ProxyAllowlistTest(unittest.TestCase):
    def test_every_chart_source_is_allowed(self):
        for path in sorted((ROOT / 'k8s/clusters/homelabk8s01').rglob('config.yml')):
            config = yaml.safe_load(path.read_text())
            if config.get('sourceType') != 'helm':
                continue
            repo = config['chartRepo']
            host = urlparse(repo).hostname if '://' in repo else repo.split('/')[0]
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertIn(host, ALLOWED)

    def test_every_remote_kustomize_base_is_allowed(self):
        for path in sorted((ROOT / 'k8s').rglob('kustomization.yml')):
            resources = (yaml.safe_load(path.read_text()) or {}).get('resources', [])
            for resource in resources:
                if '://' in resource:
                    with self.subTest(path=str(path.relative_to(ROOT)), resource=resource):
                        self.assertIn(urlparse(resource).hostname, ALLOWED)

    def test_every_node_download_is_allowed(self):
        roles = set().union(*(playbook_roles(playbook) for playbook in NODE_PLAYBOOKS))
        self.assertIn('k8s_prereqs', roles)
        for role in sorted(roles):
            for host in sorted(fetched_hosts(role)):
                with self.subTest(role=role, host=host):
                    self.assertIn(host, ALLOWED)

    def test_production_endpoints_are_not_allowed(self):
        self.assertFalse(ALLOWED & set(DEFAULTS['pve_drill_fence_denied_probes']))

    def test_the_check_proves_kms_is_allowed(self):
        self.assertEqual(['kms.us-east-1.amazonaws.com'], DEFAULTS['pve_drill_fence_proxy_hosts']['kms'])


class FenceLayoutTest(unittest.TestCase):
    def rule(self, protocol):
        vars_path = ROOT / 'ansible/inventory/homelabpve01/group_vars/all/vars.yml'
        rules = yaml.safe_load(vars_path.read_text())['pve_firewall_host_rules']
        matching = [r['rule'] for r in rules if '-i vmbr1' in r['rule'] and f'-p {protocol}' in r['rule']]
        self.assertEqual(1, len(matching))
        return matching[0]

    @staticmethod
    def ports(rule):
        ports = set()
        for part in re.search(r'-dport (\S+)', rule).group(1).split(','):
            low, _, high = part.partition(':')
            ports |= set(range(int(low), int(high or low) + 1))
        return ports

    def test_host_firewall_admits_exactly_the_fence_services(self):
        registries = DEFAULTS['pve_drill_fence_registries']
        expected = {DEFAULTS['pve_drill_fence_proxy_port']} | {r['port'] for r in registries}
        self.assertEqual(expected, self.ports(self.rule('tcp')))
        self.assertEqual({123}, self.ports(self.rule('udp')))

    def test_registries_have_distinct_names_and_ports(self):
        registries = DEFAULTS['pve_drill_fence_registries']
        self.assertEqual(len(registries), len({r['name'] for r in registries}))
        self.assertEqual(len(registries), len({r['port'] for r in registries}))

    def test_drill_nodes_use_the_fence_as_configured(self):
        node = yaml.safe_load((ROOT / 'ansible/roles/drill_node/defaults/main.yml').read_text())
        fence = {r['name']: r['port'] for r in DEFAULTS['pve_drill_fence_registries']}
        self.assertEqual(fence, node['drill_node_registries'])
        self.assertEqual(DEFAULTS['pve_drill_fence_address'], node['drill_node_fence'])
        self.assertTrue(node['drill_node_proxy'].endswith(f":{DEFAULTS['pve_drill_fence_proxy_port']}"))


CONFIG = {
    'address': '172.26.0.1',
    'proxy_port': 3129,
    'allowed': ['kms.us-east-1.amazonaws.com'],
    'denied': ['hooks.slack.com'],
    'blocked': ['1.1.1.1:443'],
    'registries': [{'name': 'docker.io', 'port': 5001, 'probe': 'library/busybox:1.38.0'}],
}


def fake_proxy(proxy, host):
    return 200 if host in CONFIG['allowed'] else 403


IMAGE = json.dumps({'config': {'digest': 'sha256:c0'}}).encode()
INDEX = json.dumps({'manifests': [
    {'digest': 'sha256:a1', 'platform': {'os': 'linux', 'architecture': 'arm64'}},
    {'digest': 'sha256:a2', 'platform': {'os': 'linux', 'architecture': 'amd64'}},
]}).encode()


def fake_registry(address, port, method, path, headers=None):
    if method != 'GET':
        return 405, b''
    return 200, IMAGE if '/manifests/' in path else b'{}'


class CheckTest(unittest.TestCase):
    def run_inside(self, **overrides):
        probes = {
            'unreachable': lambda target: (True, 'ConnectionRefusedError'),
            'proxy_status': fake_proxy,
            'registry_request': fake_registry,
            'ntp_stratum': lambda address: 3,
        }
        probes.update(overrides)
        with mock.patch.multiple(check, **probes):
            return {r['name']: r['passed'] for r in check.inside(CONFIG)}

    def test_a_sound_fence_passes_every_check(self):
        results = self.run_inside()
        self.assertEqual(6, len(results))
        self.assertTrue(all(results.values()))

    def test_a_proxy_that_lets_production_through_fails(self):
        results = self.run_inside(proxy_status=lambda proxy, host: 200)
        self.assertFalse(results['proxy refuses hooks.slack.com'])
        self.assertTrue(results['proxy allows kms.us-east-1.amazonaws.com'])

    def test_a_direct_route_fails(self):
        results = self.run_inside(unreachable=lambda target: (False, 'connected'))
        self.assertFalse(results['no direct route to 1.1.1.1:443'])

    def test_a_cache_that_accepts_pushes_fails(self):
        results = self.run_inside(registry_request=lambda *args, **kwargs: (202, b''))
        self.assertFalse(results['docker.io cache refuses pushes'])

    def test_a_cache_that_serves_manifests_but_no_blobs_fails(self):
        def no_blobs(address, port, method, path, headers=None):
            return (500, b'') if '/blobs/' in path else fake_registry(address, port, method, path, headers)

        results = self.run_inside(registry_request=no_blobs)
        self.assertFalse(results['docker.io cache serves library/busybox:1.38.0'])

    def test_an_index_is_followed_to_the_amd64_image(self):
        paths = []

        def indexed(address, port, method, path, headers=None):
            paths.append(path)
            if path.endswith('/manifests/1.38.0'):
                return 200, INDEX
            return fake_registry(address, port, method, path, headers)

        with mock.patch.object(check, 'registry_request', indexed):
            self.assertEqual(200, check.pull_status('172.26.0.1', 5001, 'library/busybox:1.38.0'))
        self.assertEqual(['/v2/library/busybox/manifests/1.38.0', '/v2/library/busybox/manifests/sha256:a2',
                          '/v2/library/busybox/blobs/sha256:c0'], paths)

    def test_a_service_that_is_down_fails_instead_of_raising(self):
        def refused(*args, **kwargs):
            raise ConnectionRefusedError

        results = self.run_inside(proxy_status=refused, registry_request=refused, ntp_stratum=refused)
        self.assertFalse(results['proxy allows kms.us-east-1.amazonaws.com'])
        self.assertFalse(results['docker.io cache serves library/busybox:1.38.0'])
        self.assertFalse(results['docker.io cache refuses pushes'])
        self.assertFalse(results['host serves time'])

    def test_status_and_stratum_parsing(self):
        self.assertEqual(200, check.connect_status(b'HTTP/1.1 200 Connection established\r\n\r\n'))
        self.assertEqual(403, check.connect_status(b'HTTP/1.1 403 Forbidden\r\nServer: squid\r\n'))
        self.assertIsNone(check.connect_status(b''))
        self.assertEqual(2, check.sntp_stratum(b'\x24\x02' + 46 * b'\0'))
        self.assertIsNone(check.sntp_stratum(b'\x24'))
        self.assertEqual(48, len(check.sntp_request()))


if __name__ == '__main__':
    unittest.main()
