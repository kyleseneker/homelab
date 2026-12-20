from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).parents[1]
PRODUCTION = ROOT / 'k8s/bootstrap/applicationsets'
DRILL = ROOT / 'k8s/drills'
VALUE_FILES = '''      helm:
        valueFiles:
          - "$values/{{ .path.path }}/values.yml"
'''
DRILL_VALUE_FILES = '''      helm:
        ignoreMissingValueFiles: true
        valueFiles:
          - "$values/{{ .path.path }}/values.yml"
          - "$values/k8s/drills/values/{{ .appName }}.yml"
'''


def patches(target_kind, target_name):
    kustomization = yaml.safe_load((DRILL / 'bootstrap/kustomization.yml').read_text())
    for patch in kustomization['patches']:
        target = patch['target']
        if target['kind'] == target_kind and target['name'] == target_name:
            return yaml.safe_load(patch['patch'])
    raise AssertionError(f'no patch for {target_kind}/{target_name}')


def helm_apps():
    apps = {}
    for path in (ROOT / 'k8s/clusters/homelabk8s01').glob('**/config.yml'):
        config = yaml.safe_load(path.read_text())
        if config.get('sourceType') == 'helm':
            apps[config['appName']] = path.parent
    return apps


class DrillOverlayTest(unittest.TestCase):
    def test_application_set_matches_production_but_for_drill_values(self):
        production = yaml.safe_load((PRODUCTION / 'cluster-apps.yml').read_text())['spec']['templatePatch']
        [replace] = [op for op in patches('ApplicationSet', 'cluster-apps') if op['path'] == '/spec/templatePatch']
        self.assertEqual(replace['op'], 'replace')
        self.assertEqual(production.count(VALUE_FILES), 1, 'production valueFiles changed; update the drill overlay')
        self.assertEqual(replace['value'], production.replace(VALUE_FILES, DRILL_VALUE_FILES))

    def test_proxmox_csi_is_left_out_with_a_local_path_stand_in(self):
        production = yaml.safe_load((PRODUCTION / 'cluster-apps.yml').read_text())
        self.assertEqual(production['spec']['generators'][0]['git']['files'][0]['path'],
                         'k8s/clusters/homelabk8s01/**/config.yml')
        csi = helm_apps()['proxmox-csi']
        self.assertIn({
            'op': 'add',
            'path': '/spec/generators/0/git/files/-',
            'value': {'path': str((csi / 'config.yml').relative_to(ROOT)), 'exclude': True},
        }, patches('ApplicationSet', 'cluster-apps'))
        [production_class] = yaml.safe_load((csi / 'values.yml').read_text())['storageClass']
        local_path = DRILL / 'local-path-provisioner'
        stand_in = yaml.safe_load((local_path / 'storageclass.yml').read_text())
        self.assertIn('storageclass.yml', yaml.safe_load((local_path / 'kustomization.yml').read_text())['resources'])
        self.assertEqual(stand_in['metadata']['name'], production_class['name'])
        self.assertEqual(stand_in['provisioner'], 'rancher.io/local-path')
        self.assertEqual(stand_in['reclaimPolicy'], production_class['reclaimPolicy'])
        self.assertIn('local-path-application.yml', yaml.safe_load((DRILL / 'bootstrap/kustomization.yml').read_text())['resources'])
        application = yaml.safe_load((DRILL / 'bootstrap/local-path-application.yml').read_text())
        self.assertEqual(application['spec']['source']['path'], str(local_path.relative_to(ROOT)))

    def test_production_has_no_local_path_provisioner(self):
        for path in (ROOT / 'k8s').glob('**/*.yml'):
            if DRILL in path.parents:
                continue
            for document in yaml.safe_load_all(path.read_text()):
                if isinstance(document, dict) and document.get('kind') == 'StorageClass':
                    with self.subTest(str(path.relative_to(ROOT))):
                        self.assertNotEqual(document.get('provisioner'), 'rancher.io/local-path')

    def test_fence_policies_only_add_egress(self):
        policies = list(yaml.safe_load_all((DRILL / 'fence/networkpolicies.yml').read_text()))
        self.assertTrue(policies)
        for policy in policies:
            with self.subTest(policy['metadata']['name']):
                self.assertIs(policy['spec']['enableDefaultDeny']['egress'], False)

    def test_self_managing_applications_follow_the_overlay(self):
        for name, path in (('argocd', 'k8s/drills/argocd'), ('cluster-apps', 'k8s/drills/bootstrap')):
            with self.subTest(name):
                [replace] = patches('Application', name)
                self.assertEqual(replace, {'op': 'replace', 'path': '/spec/source/path', 'value': path})
                self.assertTrue((ROOT / path / 'kustomization.yml').exists())

    def test_drill_values_name_production_helm_apps(self):
        apps = helm_apps()
        for path in sorted((DRILL / 'values').glob('*.yml')):
            with self.subTest(path.name):
                self.assertIn(path.stem, apps)

    def test_velero_drill_values_keep_production_local_location(self):
        production = yaml.safe_load((helm_apps()['velero'] / 'values.yml').read_text())
        drill = yaml.safe_load((DRILL / 'values/velero.yml').read_text())
        locations = {bsl['name']: bsl for bsl in drill['configuration']['backupStorageLocation']}
        expected = {bsl['name']: bsl for bsl in production['configuration']['backupStorageLocation']}
        self.assertEqual(locations.keys(), expected.keys())
        self.assertEqual(locations['local'], expected['local'])
        self.assertEqual(locations['offsite']['accessMode'], 'ReadOnly')
        self.assertNotIn('amazonaws.com', locations['offsite']['config']['s3Url'])


if __name__ == '__main__':
    unittest.main()
