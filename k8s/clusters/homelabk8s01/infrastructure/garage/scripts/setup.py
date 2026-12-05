#!/usr/bin/env python3
"""Configure single-node Garage for Velero and Loki; every step is idempotent (ADR-025, ADR-038)."""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

ADMIN = os.environ.get('GARAGE_ADMIN_URL', 'http://garage.backups.svc.cluster.local:3903')
S3 = os.environ.get('GARAGE_S3_URL', 'http://garage.backups.svc.cluster.local:3900')
ZONE = os.environ.get('GARAGE_ZONE', 'homelab')
CAPACITY = int(os.environ.get('GARAGE_CAPACITY_BYTES', str(50 * 10**9)))
# max_size None leaves a bucket without a quota.
TENANTS = (
    {'bucket': 'velero', 'env': 'VELERO', 'max_size': None},
    {'bucket': 'loki', 'env': 'LOKI', 'max_size': 20 * 2**30},
)


class NotFound(Exception):
    pass


def call(token, method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(ADMIN + path, data=data, method=method,
                                     headers={'Authorization': 'Bearer ' + token,
                                              'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read().decode()
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise PermissionError(f'{method} {path}: admin token rejected (HTTP {error.code})') from error
        if error.code in (400, 404) and method == 'GET':
            raise NotFound(path) from error
        raise RuntimeError(f'{method} {path}: HTTP {error.code} {error.read().decode()[:300]}') from error
    return json.loads(text) if text else {}


def wait_for_admin(token, attempts=60, delay=5):
    for _ in range(attempts):
        try:
            return call(token, 'GET', '/v2/GetClusterStatus')
        except (urllib.error.URLError, ConnectionError, RuntimeError):
            time.sleep(delay)
    raise RuntimeError('Garage admin API did not become reachable')


def ensure_layout(token, status):
    nodes = status['nodes']
    if len(nodes) != 1:
        raise RuntimeError(f'expected one Garage node, found {len(nodes)}')
    node = nodes[0]
    if node.get('role'):
        return False
    call(token, 'POST', '/v2/UpdateClusterLayout',
         {'roles': [{'id': node['id'], 'zone': ZONE, 'capacity': CAPACITY, 'tags': []}]})
    layout = call(token, 'GET', '/v2/GetClusterLayout')
    call(token, 'POST', '/v2/ApplyClusterLayout', {'version': layout['version'] + 1})
    return True


def ensure_bucket(token, name):
    try:
        return call(token, 'GET', '/v2/GetBucketInfo?globalAlias=' + name), False
    except NotFound:
        return call(token, 'POST', '/v2/CreateBucket', {'globalAlias': name}), True


def ensure_quota(token, bucket, max_size):
    if (bucket.get('quotas') or {}).get('maxSize') == max_size:
        return False
    call(token, 'POST', '/v2/UpdateBucket?id=' + bucket['id'],
         {'quotas': {'maxSize': max_size, 'maxObjects': None}})
    return True


def ensure_key(token, key_id, secret, name):
    try:
        call(token, 'GET', '/v2/GetKeyInfo?id=' + key_id)
        return False
    except NotFound:
        call(token, 'POST', '/v2/ImportKey',
             {'accessKeyId': key_id, 'secretAccessKey': secret, 'name': name})
        return True


def allow(token, bucket_id, key_id):
    call(token, 'POST', '/v2/AllowBucketKey',
         {'bucketId': bucket_id, 'accessKeyId': key_id,
          'permissions': {'read': True, 'write': True, 'owner': False}})


def verify_s3(bucket, key_id, secret):
    # The AWS CLI sends CRC32 request checksums, like Velero's AWS plugin.
    env = dict(os.environ, AWS_ACCESS_KEY_ID=key_id, AWS_SECRET_ACCESS_KEY=secret,
               AWS_DEFAULT_REGION='garage', HOME='/tmp')
    probe = 'garage-setup-probe'
    base = ['aws', '--endpoint-url', S3, 's3api']
    with open('/tmp/probe', 'w') as handle:
        handle.write('ok\n')
    for args in (['put-object', '--bucket', bucket, '--key', probe, '--body', '/tmp/probe'],
                 ['get-object', '--bucket', bucket, '--key', probe, '/tmp/probe.out'],
                 ['delete-object', '--bucket', bucket, '--key', probe]):
        subprocess.run(base + args, env=env, check=True, stdout=subprocess.DEVNULL)


def configure_tenant(token, tenant, key_id, secret):
    name = tenant['bucket']
    bucket, created = ensure_bucket(token, name)
    print(('created' if created else 'found') + f' bucket {name}')
    if ensure_quota(token, bucket, tenant['max_size']):
        print(f'set {name} quota to {tenant["max_size"]} bytes')
    print(f'imported {name} key' if ensure_key(token, key_id, secret, name) else f'{name} key already present')
    allow(token, bucket['id'], key_id)


def main():
    token = os.environ['GARAGE_ADMIN_TOKEN']
    status = wait_for_admin(token)
    print('layout applied' if ensure_layout(token, status) else 'layout already assigned')
    for tenant in TENANTS:
        key_id = os.environ[tenant['env'] + '_ACCESS_KEY_ID']
        secret = os.environ[tenant['env'] + '_SECRET_ACCESS_KEY']
        configure_tenant(token, tenant, key_id, secret)
        verify_s3(tenant['bucket'], key_id, secret)
        print(f'{tenant["bucket"]}: S3 put/get/delete verified')
    return 0


if __name__ == '__main__':
    sys.exit(main())
