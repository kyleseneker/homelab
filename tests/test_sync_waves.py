from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).parents[1]
POLICIES = ROOT / 'k8s/clusters/homelabk8s01/infrastructure/network-policies'


def wave(document):
    return int(document['metadata'].get('annotations', {}).get('argocd.argoproj.io/sync-wave', 0))


# Kinds Argo CD reports healthy as soon as they apply. Anything else in an
# early wave can hold its application's sync until a later wave runs: a
# PodDisruptionBudget, for one, stays Progressing until its pods exist.
READY_ON_APPLY = {'Namespace', 'CiliumNetworkPolicy', 'CiliumClusterwideNetworkPolicy', 'CiliumCIDRGroup'}


class SyncOrderTest(unittest.TestCase):
    def test_early_waves_hold_only_kinds_that_are_ready_on_apply(self):
        for path in sorted((ROOT / 'k8s').rglob('*.yml')):
            for document in yaml.safe_load_all(path.read_text()):
                if isinstance(document, dict) and isinstance(document.get('metadata'), dict) and wave(document) < 0:
                    with self.subTest(f"{path.relative_to(ROOT)} {document['kind']}"):
                        self.assertIn(document['kind'], READY_ON_APPLY)

    def test_argocd_keeps_its_access_before_the_baseline_denies(self):
        [baseline] = yaml.safe_load_all((POLICIES / 'baseline.yml').read_text())
        policies = list(yaml.safe_load_all((POLICIES / 'argocd.yml').read_text()))
        self.assertTrue(policies)
        for policy in policies:
            with self.subTest(policy['metadata']['name']):
                self.assertLess(wave(policy), wave(baseline))


if __name__ == '__main__':
    unittest.main()
