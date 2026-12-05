import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

import yaml

ROOT = Path(__file__).parents[1]
SCRIPTS = ROOT / 'k8s/clusters/homelabk8s01/infrastructure/restore-test/scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('restore_test_etcd', SCRIPTS / 'restore_test_etcd.py')
etcd_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(etcd_check)


def pod_spec(path):
    for doc in yaml.safe_load_all(path.read_text()):
        if doc and doc.get('kind') == 'CronJob':
            return doc['spec']['jobTemplate']['spec']['template']['spec']


def write_set(root, stamp='20261127-020000', skip=None, corrupt=None):
    files = []
    for name in (f'snapshot-{stamp}.db', f'pki-{stamp}.tar.gz', f'control-plane-{stamp}.tar.gz'):
        if name.startswith('snapshot'):
            (root / name).write_bytes(b'snapshot')
        else:
            with tarfile.open(root / name, 'w:gz') as archive:
                info = tarfile.TarInfo('pki/ca.crt')
                info.size = 7
                archive.addfile(info, io.BytesIO(b'fixture'))
        data = (root / name).read_bytes()
        files.append({'name': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
    if corrupt:
        next(root.glob(f'{corrupt}-{stamp}*')).write_bytes(b'tampered')
    if skip:
        files = [f for f in files if not f['name'].startswith(skip)]
    record = root / f'recovery-{stamp}.json'
    record.write_text(json.dumps({'schema': 1, 'timestamp': stamp, 'files': files}))
    return record


class Manifest(unittest.TestCase):
    def test_uses_the_etcd_image_the_backup_job_snapshots_with(self):
        backup = pod_spec(ROOT / 'k8s/clusters/homelabk8s01/infrastructure/etcd-backup/cronjob.yml')
        snapshot = next(c for c in backup['initContainers'] if c['name'] == 'snapshot')
        test = pod_spec(ROOT / 'k8s/clusters/homelabk8s01/infrastructure/restore-test/cronjob-etcd.yml')
        volume = next(v for v in test['volumes'] if v['name'] == 'etcd')
        self.assertEqual(volume['image']['reference'], snapshot['image'])

    def test_reads_the_snapshot_volume_on_the_backup_job_s_node(self):
        backup = pod_spec(ROOT / 'k8s/clusters/homelabk8s01/infrastructure/etcd-backup/cronjob.yml')
        test = pod_spec(ROOT / 'k8s/clusters/homelabk8s01/infrastructure/restore-test/cronjob-etcd.yml')
        claim = next(v for v in test['volumes'] if v['name'] == 'snapshots')['persistentVolumeClaim']
        self.assertEqual(claim, {'claimName': 'etcd-snapshots', 'readOnly': True})
        self.assertEqual(test['nodeSelector'], backup['nodeSelector'])
        self.assertEqual(test['securityContext']['runAsGroup'], 1000)

    def test_a_missing_result_alerts(self):
        rules = yaml.safe_load((SCRIPTS.parent / 'prometheusrule.yml').read_text())
        exprs = ' '.join(r['expr'] for g in rules['spec']['groups'] for r in g['rules']
                         if r.get('alert') == 'RestoreTestMissing')
        self.assertIn('target="etcd", source="local"', exprs)
        self.assertIn('target="etcd", source="offsite"', exprs)

    def test_the_offsite_run_downloads_with_the_backup_job_s_aws_cli_and_read_only_key(self):
        backup = pod_spec(ROOT / 'k8s/clusters/homelabk8s01/infrastructure/etcd-backup/cronjob.yml')
        upload = next(c for c in backup['containers'] if c['name'] == 'upload-offsite')
        local = pod_spec(ROOT / 'k8s/clusters/homelabk8s01/infrastructure/restore-test/cronjob-etcd.yml')
        offsite = pod_spec(ROOT / 'k8s/clusters/homelabk8s01/infrastructure/restore-test/cronjob-etcd-offsite.yml')
        container = offsite['containers'][0]
        env = {e['name']: e.get('value') or e['valueFrom']['secretKeyRef'] for e in container['env']}
        self.assertEqual(container['image'], upload['image'])
        self.assertEqual(env['SOURCE'], 'offsite')
        self.assertEqual(env['PREFIX'], 'etcd-snapshots/')
        self.assertEqual(env['AWS_ACCESS_KEY_ID'], {'name': 'restore-test-aws', 'key': 'aws_access_key_id'})
        self.assertNotIn('snapshots', {v['name'] for v in offsite['volumes']})
        self.assertEqual(next(v for v in offsite['volumes'] if v['name'] == 'etcd'),
                         next(v for v in local['volumes'] if v['name'] == 'etcd'))


class RecoverySet(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_a_complete_matching_set_has_no_problems(self):
        snapshot, problems = etcd_check.verify_set(write_set(self.root))
        self.assertEqual(problems, [])
        self.assertEqual(snapshot.name, 'snapshot-20261127-020000.db')

    def test_a_changed_file_is_caught(self):
        snapshot, problems = etcd_check.verify_set(write_set(self.root, corrupt='pki'))
        self.assertEqual(problems, ['pki-20261127-020000.tar.gz does not match its checksum'])

    def test_a_set_without_its_control_plane_archive_is_incomplete(self):
        snapshot, problems = etcd_check.verify_set(write_set(self.root, skip='control-plane'))
        self.assertIn('no control-plane file', problems)

    def test_the_newest_set_is_chosen_by_its_timestamp(self):
        write_set(self.root, '20261126-020000')
        write_set(self.root, '20261127-020000')
        self.assertEqual(etcd_check.newest_record(self.root).name, 'recovery-20261127-020000.json')

    def test_set_time_is_utc(self):
        record = write_set(self.root, '19700101-000100')
        self.assertEqual(etcd_check.set_time(record), 60.0)


class Check(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        write_set(self.root)
        self.now = etcd_check.set_time(self.root / 'recovery-20261127-020000.json') + 1800
        self.saved = {name: getattr(etcd_check, name) for name in ('restore', 'serve', 'count', 'secret_values')}
        self.addCleanup(lambda: [setattr(etcd_check, k, v) for k, v in self.saved.items()])

    def run_check(self, restored=True, served=True, keys=1234, known=True, secrets=(b'plain',)):
        class Process:
            def terminate(self):
                pass

            def wait(self, timeout=None):
                pass

        etcd_check.restore = lambda binaries, snapshot, data: restored
        etcd_check.serve = lambda binaries, data: Process() if served else None
        etcd_check.count = lambda key, end=None: keys if end else (1 if known else 0)
        etcd_check.secret_values = lambda: iter(secrets)
        return etcd_check.check(self.root, Path('/bin'), self.root, self.now)

    def test_a_restorable_snapshot_with_its_keys_passes(self):
        result = self.run_check()
        self.assertEqual(result['tiers'], {'restored': True, 'intact': True, 'fresh': True, 'usable': True, 'answers': True})
        self.assertEqual(result['rows'], {'keys': 1234})

    def test_plaintext_secrets_alone_add_no_fence(self):
        self.assertEqual(self.run_check(secrets=(b'k8s\x00plain', b'plain'))['fences'], {})

    def test_secrets_all_encrypted_pass_the_fence(self):
        result = self.run_check(secrets=(etcd_check.ENCRYPTED + b'one', etcd_check.ENCRYPTED + b'two'))
        self.assertEqual(result['fences'], {'secrets_encrypted': True})

    def test_one_plaintext_secret_among_encrypted_ones_fails_the_fence(self):
        result = self.run_check(secrets=(etcd_check.ENCRYPTED + b'one', b'plain'))
        self.assertEqual(result['fences'], {'secrets_encrypted': False})

    def test_a_secret_encrypted_by_another_provider_counts_as_plaintext(self):
        result = self.run_check(secrets=(etcd_check.ENCRYPTED + b'one', b'k8s:enc:kms:v2:other:two'))
        self.assertEqual(result['fences'], {'secrets_encrypted': False})

    def test_a_snapshot_etcd_cannot_restore_fails(self):
        result = self.run_check(restored=False)
        self.assertEqual((result['tiers']['usable'], result['tiers']['answers']), (False, False))

    def test_a_missing_namespace_fails_the_answers_tier(self):
        self.assertFalse(self.run_check(known=False)['tiers']['answers'])

    def test_an_old_set_is_stale(self):
        self.now += 26 * 3600
        self.assertFalse(self.run_check()['tiers']['fresh'])

    def test_no_set_fails_the_first_tier(self):
        result = etcd_check.check(self.root / 'empty', Path('/bin'), self.root, self.now)
        self.assertEqual(result['tiers'], {'restored': False})

    def test_a_crash_is_still_reported(self):
        pushed = []
        saved = etcd_check.check, etcd_check.push
        self.addCleanup(lambda: (setattr(etcd_check, 'check', saved[0]), setattr(etcd_check, 'push', saved[1])))
        etcd_check.check = lambda *args: 1 / 0
        etcd_check.push = lambda gateway, source, result, now: pushed.append(result)
        code = etcd_check.main({'SNAPSHOTS': '/s', 'ETCD_BIN': '/b', 'WORK': '/w', 'PUSHGATEWAY_URL': 'http://p', 'SOURCE': 'local'})
        self.assertEqual(code, 1)
        self.assertEqual(pushed[0]['tiers'], {'restored': False})


class SecretValues(unittest.TestCase):
    def setUp(self):
        saved = etcd_check.request
        self.addCleanup(lambda: setattr(etcd_check, 'request', saved))

    def test_every_page_of_secrets_is_read(self):
        def encode(text):
            return etcd_check.encode(text)

        pages = [
            {'kvs': [{'key': encode('/registry/secrets/a/one'), 'value': encode('first')}], 'more': True},
            {'kvs': [{'key': encode('/registry/secrets/b/two'), 'value': encode('second')}]},
        ]
        starts = []

        def request(path, body=None, timeout=10):
            starts.append(etcd_check.base64.b64decode(body['key']).decode())
            return pages[len(starts) - 1]

        etcd_check.request = request
        self.assertEqual(list(etcd_check.secret_values()), [b'first', b'second'])
        self.assertEqual(starts, ['/registry/secrets/', '/registry/secrets/a/one\0'])

    def test_the_prefix_names_the_provider_the_control_plane_configures(self):
        template = ROOT / 'ansible/roles/k8s_control_plane/templates/encryption-config.yml.j2'
        config = yaml.safe_load('\n'.join(line for line in template.read_text().splitlines() if not line.startswith('{%')))
        kms = config['resources'][0]['providers'][0]['kms']
        self.assertEqual(kms['apiVersion'], 'v2')
        self.assertEqual(etcd_check.ENCRYPTED, f"k8s:enc:kms:v2:{kms['name']}:".encode())


class Download(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'bucket'
        self.source.mkdir()
        write_set(self.source, '20261126-020000')
        write_set(self.source, '20261127-020000')
        saved = etcd_check.aws
        self.addCleanup(lambda: setattr(etcd_check, 'aws', saved))
        self.calls = []

        def aws(bucket, args):
            self.calls.append(args)
            if args[0] == 'list-objects-v2':
                return {'Contents': [{'Key': 'etcd-snapshots/' + p.name} for p in self.source.iterdir()
                                     if p.name.startswith(args[2].removeprefix('etcd-snapshots/'))]}
            key, destination = args[2], Path(args[3])
            destination.write_bytes((self.source / key.removeprefix('etcd-snapshots/')).read_bytes())
            return {}

        etcd_check.aws = aws

    def test_the_newest_set_is_downloaded_whole(self):
        target = self.root / 'download'
        etcd_check.download('bucket', 'etcd-snapshots/', target)
        self.assertEqual(sorted(p.name for p in target.iterdir()), [
            'control-plane-20261127-020000.tar.gz', 'pki-20261127-020000.tar.gz',
            'recovery-20261127-020000.json', 'snapshot-20261127-020000.db'])
        self.assertEqual(etcd_check.verify_set(target / 'recovery-20261127-020000.json')[1], [])

    def test_an_empty_bucket_downloads_nothing(self):
        etcd_check.aws = lambda bucket, args: {}
        target = self.root / 'download'
        etcd_check.download('bucket', 'etcd-snapshots/', target)
        self.assertEqual(list(target.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
