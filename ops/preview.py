"""Seed only the private preview. Do not mix its credentials with real servers."""
import http.cookiejar
import json
from pathlib import Path
import secrets
import subprocess
import urllib.request
from urllib.error import HTTPError


def seed(config):
    origin = 'http://127.0.0.1:' + config['APP_PORT']
    jar = http.cookiejar.CookieJar()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))

    def api(path, data=None):
        token = next((item.value for item in jar if item.name == 'sh_csrf'), '')
        request = urllib.request.Request(
            origin + '/api/v1/serverhub/' + path,
            None if data is None else json.dumps(data).encode(),
            {'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest',
             'Origin': origin, 'X-CSRFToken': token},
        )
        try:
            with client.open(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as exc:
            raise RuntimeError(f'{path} 返回 HTTP {exc.code}') from None

    api('me')
    api('login', dict(username='admin', password=config['ADMIN_PASSWORD']))
    state = Path('.runtime/preview.json')
    if not state.exists():
        state.write_text(json.dumps({f'node{i}': secrets.token_hex(24) for i in range(1, 5)}))
    passwords = json.loads(state.read_text())
    members = {row['username'] for row in api('users')}
    for username, name in [('alice', '林晓'), ('bob', '陈宇')]:
        if username not in members:
            api('users', dict(username=username, name=name, password=config['PREVIEW_PASSWORD']))
    board = api('dashboard')
    groups = {g['name']: g['id'] for g in board['groups']}
    addresses = {a['ip'] for a in board['assets']}
    for i, name in enumerate(['dev-01', 'dev-02', 'test-01', 'test-02'], 1):
        node = f'node{i}'
        container = f'serverhub-next-{node}-1'
        label = subprocess.check_output(['docker', 'inspect', '-f',
            '{{ index .Config.Labels "com.docker.compose.project" }}', container]).decode().strip()
        if label != 'serverhub-next':
            raise RuntimeError('预览容器项目不符')
        subprocess.run(['docker', 'exec', '-i', container, 'chpasswd'], check=True,
                       input=f'root:{passwords[node]}\n'.encode())
        group = '开发环境' if i < 3 else '测试环境'
        if group not in groups:
            groups[group] = api('groups', {'name': group})['id']
        if node not in addresses:
            api('inventory', dict(name=name, address=node, port=22,
                                  password=passwords[node], group_id=groups[group]))
    api('sync', {})
    api('logout', {})
    print('隔离预览账号和四台测试机已就绪。')
