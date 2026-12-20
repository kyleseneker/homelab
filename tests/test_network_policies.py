from pathlib import Path
import unittest

import yaml

POLICIES = Path(__file__).parents[1] / 'k8s/clusters/homelabk8s01/infrastructure/network-policies'


def wave(document):
    return int(document['metadata'].get('annotations', {}).get('argocd.argoproj.io/sync-wave', 0))


class SyncOrderTest(unittest.TestCase):
    def test_argocd_keeps_its_access_before_the_baseline_denies(self):
        [baseline] = yaml.safe_load_all((POLICIES / 'baseline.yml').read_text())
        policies = list(yaml.safe_load_all((POLICIES / 'argocd.yml').read_text()))
        self.assertTrue(policies)
        for policy in policies:
            with self.subTest(policy['metadata']['name']):
                self.assertLess(wave(policy), wave(baseline))


if __name__ == '__main__':
    unittest.main()
