"""Manage local SSO users without exposing the Keycloak management API to the host."""
import argparse
from getpass import getpass
import json
import re
import subprocess


def inside():
    import os
    import sys
    import time
    import requests

    if os.getenv('SERVERHUB_BUILTIN_IDP') != '1':
        raise SystemExit('当前未使用内置身份平台')
    data = json.load(sys.stdin)
    server = 'http://identity:8080/identity'
    base = server + '/admin/realms/serverhub/users'
    token_url = server + '/realms/serverhub/protocol/openid-connect/token'
    client = requests.Session()
    client.trust_env = False

    def send(method, url, status, **kwargs):
        r = client.request(method, url, timeout=12, allow_redirects=False, **kwargs)
        if r.status_code == 409:
            raise SystemExit('此工号已存在。如需重置密码，请使用 passwd。')
        if r.status_code != status:
            raise SystemExit(f'身份服务拒绝操作，HTTP {r.status_code}。')
        return r

    action = data['action']
    for _ in range(60 if action == 'ready' else 1):
        try:
            result = client.post(token_url, data={
                'grant_type': 'client_credentials', 'client_id': 'directory',
                'client_secret': data['secret'],
            }, timeout=5, allow_redirects=False)
            if result.status_code == 200:
                break
            if result.status_code not in (404, 502, 503):
                raise SystemExit(f'身份服务管理凭据不可用，HTTP {result.status_code}。')
        except requests.RequestException:
            pass
        time.sleep(2)
    else:
        raise SystemExit('身份服务未就绪。')
    client.headers['Authorization'] = 'Bearer ' + result.json()['access_token']
    if action == 'ready':
        send('GET', base + '/count', 200)
        return
    user = data['user']
    credential = {'type': 'password', 'value': data['password'], 'temporary': False}
    if action == 'add':
        profile = {'username': user, 'enabled': True, 'firstName': data['name'],
                   'lastName': user, 'email': user+'@serverhub.invalid', 'emailVerified': False,
                   'groups': ['/serverhub'], 'credentials': [credential]}
        send('POST', base, 201, json=profile)
        return
    rows = send('GET', base, 200, params={'username': user, 'exact': 'true'}).json()
    if len(rows) != 1 or rows[0]['username'] != user:
        raise SystemExit('未找到该工号。')
    send('PUT', base + '/' + rows[0]['id'] + '/reset-password', 204, json=credential)


def directory(action, user='', name='', password=''):
    from inspect import getsource
    from start import PRIVATE, read
    options = read(PRIVATE)
    if not options.get('SERVERHUB_OIDC_TOKEN', '').startswith('http://identity:'):
        raise SystemExit('外部身份平台请通过所属组织管理账号。')
    data = dict(action=action, user=user, name=name, password=password,
                secret=options['IDP_DIRECTORY_SECRET'])
    # Values travel over stdin only. Neither process arguments nor source files
    # contain the member's password or the service account credential.
    code = 'import json\n' + getsource(inside) + '\ninside()\n'
    result = subprocess.run(['docker', 'exec', '-i', 'serverhub-sso-core-1',
                             '/opt/py3/bin/python', '-B', '-c', code],
                            input=json.dumps(data).encode('utf-8'))
    if result.returncode:
        raise SystemExit('身份服务操作未完成。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('add', 'passwd'))
    parser.add_argument('employee')
    parser.add_argument('name', nargs='?', default='')
    args = parser.parse_args()
    user = args.employee.lower()
    name = args.name.strip()
    if not re.fullmatch('[a-z][0-9]{8}', user):
        raise SystemExit('工号为一个英文字母和八位数字。')
    if args.action == 'add' and (not 1 <= len(name) <= 48 or not name.isprintable()):
        raise SystemExit('请输入 1 至 48 个字符的姓名。')
    pw = getpass('请输入 SSO 密码: ')
    if not 8 <= len(pw) <= 128 or pw != getpass('再次输入密码: '):
        raise SystemExit('密码需为 8 至 128 位，且两次输入一致。')
    directory(args.action, user, name, pw)
    print('SSO 成员已创建。' if args.action == 'add' else 'SSO 密码已更新。')
