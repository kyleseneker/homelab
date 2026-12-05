import hashlib
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).parents[1]
SCRIPTS = ROOT / 'k8s/clusters/homelabk8s01/infrastructure/restore-test/scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('restore_test_vault', SCRIPTS / 'restore_test_vault.py')
vault_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vault_check)

STAMP = '20261205T013000Z'


def documents(path):
    return [doc for doc in yaml.safe_load_all(path.read_text()) if doc]


def pod_spec(path):
    for doc in documents(path):
        if doc.get('kind') == 'CronJob':
            return doc['spec']['jobTemplate']['spec']['template']['spec']


def write_snapshot(root, stamp=STAMP, digest=True, tampered=False):
    snapshot = root / f'vault-{stamp}.snap'
    snapshot.write_bytes(b'raft snapshot')
    if digest:
        snapshot.with_name(snapshot.name + '.sha256').write_text(
            f'{hashlib.sha256(snapshot.read_bytes()).hexdigest()}  {snapshot.name}\n')
    if tampered:
        snapshot.write_bytes(b'tampered')
    return snapshot


class Manifest(unittest.TestCase):
    def setUp(self):
        self.test = pod_spec(SCRIPTS.parent / 'cronjob-vault.yml')
        self.container = self.test['containers'][0]
        self.env = {e['name']: e.get('value') or e['valueFrom']['secretKeyRef'] for e in self.container['env']}

    def test_restores_with_the_vault_image_production_runs(self):
        values = yaml.safe_load((ROOT / 'k8s/clusters/homelabk8s01/infrastructure/vault/values.yml').read_text())
        image = values['server']['image']
        volume = next(v for v in self.test['volumes'] if v['name'] == 'vault')
        self.assertEqual(volume['image']['reference'], f"{image['repository']}:{image['tag']}")

    def test_downloads_what_the_snapshot_job_uploads_with_its_aws_cli_and_the_read_only_key(self):
        backup = pod_spec(ROOT / 'k8s/clusters/homelabk8s01/infrastructure/vault/backup.yml')
        upload = next(c for c in backup['containers'] if c['name'] == 'upload')
        upload_env = {e['name']: e['value'] for e in upload['env']}
        self.assertEqual(self.container['image'], upload['image'])
        self.assertEqual(self.env['BUCKET'], upload_env['S3_BUCKET'])
        self.assertEqual(self.env['PREFIX'], upload_env['S3_PREFIX'] + '/')
        self.assertEqual(self.env['SOURCE'], 'offsite')
        self.assertEqual(self.env['AWS_ACCESS_KEY_ID'], {'name': 'restore-test-aws', 'key': 'aws_access_key_id'})

    def test_the_canary_login_comes_from_its_own_secret(self):
        secret = documents(SCRIPTS.parent / 'restore-test-vault-external-secret.yml')[0]
        keys = {d['secretKey'] for d in secret['spec']['data']}
        for name in ('VAULT_ROLE_ID', 'VAULT_SECRET_ID', 'VAULT_CANARY'):
            self.assertEqual(self.env[name]['name'], secret['spec']['target']['name'])
            self.assertIn(self.env[name]['key'], keys)

    def test_the_canary_path_matches_the_external_secret(self):
        secret = documents(SCRIPTS.parent / 'restore-test-vault-external-secret.yml')[0]
        canary = next(d for d in secret['spec']['data'] if d['secretKey'] == 'canary')['remoteRef']
        self.assertEqual(vault_check.CANARY, f"homelab/data/{canary['key']}")

    def test_the_script_ships_in_the_scripts_config_map(self):
        kustomization = yaml.safe_load((SCRIPTS.parent / 'kustomization.yml').read_text())
        files = kustomization['configMapGenerator'][0]['files']
        self.assertIn('restore_test_vault.py=scripts/restore_test_vault.py', files)
        self.assertIn('cronjob-vault.yml', kustomization['resources'])

    def test_missing_and_stale_results_alert_on_a_monthly_cadence(self):
        rules = [r for g in documents(SCRIPTS.parent / 'prometheusrule.yml')[0]['spec']['groups'] for r in g['rules']]
        missing = [r for r in rules if r.get('alert') == 'RestoreTestMissing' and 'target="vault"' in r['expr']]
        self.assertEqual([r['for'] for r in missing], ['32d'])
        weekly = next(r for r in rules if r.get('alert') == 'RestoreTestStale' and '15 * 86400' in r['expr'])
        self.assertIn('target!="vault"', weekly['expr'])


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_the_newest_snapshot_is_chosen_by_its_timestamp(self):
        write_snapshot(self.root, '20261204T013000Z')
        write_snapshot(self.root, '20261205T013000Z')
        self.assertEqual(vault_check.newest_snapshot(self.root).name, 'vault-20261205T013000Z.snap')

    def test_snapshot_time_is_utc(self):
        self.assertEqual(vault_check.snapshot_time(Path('vault-19700101T000100Z.snap')), 60.0)

    def test_the_recorded_digest_is_read_from_the_sidecar(self):
        snapshot = write_snapshot(self.root)
        self.assertEqual(vault_check.recorded_digest(snapshot), hashlib.sha256(b'raft snapshot').hexdigest())

    def test_a_snapshot_without_a_recorded_digest_has_none(self):
        self.assertIsNone(vault_check.recorded_digest(write_snapshot(self.root, digest=False)))


class Check(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.now = vault_check.snapshot_time(Path(f'vault-{STAMP}.snap')) + 1800
        self.environ = {'VAULT_BIN': '/bin/vault', 'VAULT_ROLE_ID': 'role', 'VAULT_SECRET_ID': 'secret',
                        'VAULT_CANARY': 'expected'}
        names = ('secret_keys', 'serve', 'restore', 'login', 'answers', 'canary_only')
        self.saved = {name: getattr(vault_check, name) for name in names}
        self.addCleanup(lambda: [setattr(vault_check, k, v) for k, v in self.saved.items()])
        self.served = []

    def run_check(self, keys=42, served=True, restored=True, token='token', canary=True, scoped=True):
        class Process:
            def terminate(self):
                pass

            def wait(self, timeout=None):
                pass

        vault_check.secret_keys = lambda binary, snapshot: keys
        vault_check.serve = lambda binary, work: self.served.append(work) or (Process() if served else None)
        vault_check.restore = lambda snapshot: restored
        vault_check.login = lambda role_id, secret_id: token
        vault_check.answers = lambda token, expected: canary
        vault_check.canary_only = lambda token: scoped
        return vault_check.check(self.environ, self.root, self.root, self.now)

    def test_a_restorable_snapshot_with_its_canary_passes(self):
        write_snapshot(self.root)
        result = self.run_check()
        self.assertEqual(result['tiers'], {'restored': True, 'intact': True, 'fresh': True, 'usable': True,
                                           'answers': True})
        self.assertEqual(result['fences'], {'canary_only': True})
        self.assertEqual(result['rows'], {'secret_keys': 42})
        self.assertTrue(vault_check.harness.passed(result))

    def test_a_changed_snapshot_is_never_restored(self):
        write_snapshot(self.root, tampered=True)
        result = self.run_check()
        self.assertFalse(result['tiers']['intact'])
        self.assertEqual((result['tiers']['usable'], result['tiers']['answers']), (False, False))
        self.assertEqual(self.served, [])

    def test_a_snapshot_vault_cannot_inspect_is_not_intact(self):
        write_snapshot(self.root)
        result = self.run_check(keys=None)
        self.assertFalse(result['tiers']['intact'])
        self.assertEqual(result['rows'], {})

    def test_an_old_snapshot_is_stale(self):
        write_snapshot(self.root)
        self.now += 26 * 3600
        self.assertFalse(self.run_check()['tiers']['fresh'])

    def test_a_snapshot_vault_cannot_restore_fails(self):
        write_snapshot(self.root)
        result = self.run_check(restored=False)
        self.assertEqual((result['tiers']['usable'], result['tiers']['answers']), (False, False))
        self.assertFalse(result['fences']['canary_only'])

    def test_a_failed_canary_login_fails_the_answers_tier(self):
        write_snapshot(self.root)
        result = self.run_check(token=None)
        self.assertTrue(result['tiers']['usable'])
        self.assertFalse(result['tiers']['answers'])

    def test_a_wrong_canary_fails_the_answers_tier(self):
        write_snapshot(self.root)
        self.assertFalse(self.run_check(canary=False)['tiers']['answers'])

    def test_a_login_that_reaches_beyond_the_canary_fails(self):
        write_snapshot(self.root)
        result = self.run_check(scoped=False)
        self.assertFalse(result['fences']['canary_only'])
        self.assertFalse(vault_check.harness.passed(result))

    def test_no_snapshot_fails_the_first_tier(self):
        self.assertEqual(self.run_check()['tiers'], {'restored': False})

    def test_a_crash_is_still_reported(self):
        pushed = []
        saved = vault_check.check, vault_check.push
        self.addCleanup(lambda: (setattr(vault_check, 'check', saved[0]), setattr(vault_check, 'push', saved[1])))
        vault_check.check = lambda *args: 1 / 0
        vault_check.push = lambda gateway, source, result, now: pushed.append(result)
        code = vault_check.main({'SNAPSHOTS': '/s', 'WORK': '/w', 'PUSHGATEWAY_URL': 'http://p', 'SOURCE': 'offsite'})
        self.assertEqual(code, 1)
        self.assertEqual(pushed[0]['tiers'], {'restored': False})


class Download(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        saved = vault_check.etcd.aws
        self.addCleanup(lambda: setattr(vault_check.etcd, 'aws', saved))
        self.objects = {
            'vault-raft-snapshots/vault-20261204T013000Z.snap': b'older',
            'vault-raft-snapshots/vault-20261205T013000Z.snap': b'newest',
        }

        def aws(bucket, args):
            if args[0] == 'list-objects-v2':
                return {'Contents': [{'Key': key} for key in self.objects if key.startswith(args[2])]}
            key, destination = args[2], Path(args[3])
            destination.write_bytes(self.objects[key])
            return {'Metadata': {'sha256': hashlib.sha256(self.objects[key]).hexdigest()}}

        vault_check.etcd.aws = aws

    def test_the_newest_snapshot_is_downloaded_with_its_recorded_digest(self):
        target = self.root / 'download'
        vault_check.download('bucket', 'vault-raft-snapshots/', target)
        self.assertEqual(sorted(p.name for p in target.iterdir()),
                         ['vault-20261205T013000Z.snap', 'vault-20261205T013000Z.snap.sha256'])
        snapshot = target / 'vault-20261205T013000Z.snap'
        self.assertEqual(vault_check.recorded_digest(snapshot), hashlib.sha256(b'newest').hexdigest())

    def test_an_empty_bucket_downloads_nothing(self):
        vault_check.etcd.aws = lambda bucket, args: {}
        target = self.root / 'download'
        vault_check.download('bucket', 'vault-raft-snapshots/', target)
        self.assertEqual(list(target.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
