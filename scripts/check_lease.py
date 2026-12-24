"""用本地隔离预览的 Alice、Bob 实测共享、独占、排队、续期与 SSH 交接。

运行前确保预览环境空闲，安装 requests 和 paramiko。不会改写授权或访问其他端口。
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4
import logging
import socket
import time

import paramiko
import requests


ORIGIN = 'http://127.0.0.1:8090'
BASE = ORIGIN + '/api/v1/serverhub'
SSH = ('127.0.0.1', 2223)
logging.getLogger('paramiko').setLevel(logging.CRITICAL)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait(check, label, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(.65)
    raise TimeoutError('等待超时，' + label)


def config():
    path = Path(__file__).resolve().parents[1] / '.env'
    values = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key, _, value = line.partition('=')
        if key in ('ADMIN_PASSWORD', 'PREVIEW_PASSWORD'):
            values[key] = value
    require(values.get('ADMIN_PASSWORD') and values.get('PREVIEW_PASSWORD'), '请先初始化本机预览')
    return values


class Client:
    def __init__(self, name, password):
        self.name = name
        self.http = requests.Session()
        self.http.trust_env = False
        self.http.headers.update({
            'Origin': ORIGIN, 'Referer': ORIGIN + '/', 'X-Requested-With': 'XMLHttpRequest',
        })
        self.call('/me')
        self.call('/login', 'POST', {'username': name, 'password': password})
        self.id = self.call('/me')['user']['id']

    def call(self, path, method='GET', data=None, expected=200):
        headers = {'X-CSRFToken': self.http.cookies.get('sh_csrf', '')}
        response = self.http.request(method, BASE + path, json=data, headers=headers,
                                     allow_redirects=False, timeout=12)
        allowed = expected if isinstance(expected, tuple) else (expected,)
        require(response.status_code in allowed,
                f'{self.name} {method} {path} 预期 {expected}，收到 {response.status_code}')
        return response.json() if response.content else None

    def close(self):
        try:
            self.call('/logout', 'POST')
        finally:
            self.http.close()


def gateway_key():
    # 固定本轮测试首次读取的本机临时网关公钥，不向系统 known_hosts 写入内容。
    with paramiko.Transport(socket.create_connection(SSH, timeout=6)) as transport:
        transport.start_client(timeout=6)
        return transport.get_remote_server_key()


class Shell:
    def __init__(self, key, asset_id, user, password):
        self.client = paramiko.SSHClient()
        self.client.get_host_keys().add('[127.0.0.1]:2223', key.get_name(), key)
        try:
            self.client.connect(
                SSH[0], port=SSH[1], username=f'{user.name}#ssh#root#{asset_id}', password=password,
                look_for_keys=False, allow_agent=False, timeout=8, auth_timeout=12, banner_timeout=8,
            )
            self.channel = self.client.invoke_shell(term='xterm', width=110, height=28)
            self.channel.settimeout(.7)
        except BaseException:
            self.client.close()
            raise

    def check(self, denied=False):
        marker = uuid4().hex[:8]
        command = f'echo SH_{marker}_$((111+333))_$(id -u)_END\r'.encode()
        result = f'SH_{marker}_444_'.encode()
        data = b''
        until = time.monotonic() + 16
        while time.monotonic() < until:
            try:
                chunk = self.channel.recv(8192)
            except socket.timeout:
                if self.channel.closed:
                    break
                self.channel.sendall(command)
                continue
            if not chunk:
                break
            data += chunk
            if result in data:
                require(not denied, '独占期间其他成员仍进入了目标机')
            if result + b'0_END' in data:
                return
        else:
            raise TimeoutError('SSH 未返回有效结果，不能判定为拒绝')
        require(denied, '目标机未返回 UID 0')

    def close(self):
        self.client.close()


def run(admin, alice, bob, password):
    assets = admin.call('/dashboard')['assets']
    eligible = [row for row in assets if row['name'] == 'test-02' and row['status'] == 'free'
                and row['health']['host'] == 'online'
                and not row['sessions'] and not row['lease'] and not row['queue']]
    require(eligible, '预览需要一台名为 test-02 的空闲在线测试机')
    asset_id = eligible[0]['id']
    key = gateway_key()
    route = '/assets/' + asset_id
    purpose = '本机交接验证 ' + uuid4().hex[:8]
    body = {'purpose': purpose, 'minutes': 15}
    shells = []
    entries = set()

    def state():
        return next(row for row in admin.call('/dashboard')['assets'] if row['id'] == asset_id)

    def live_ids():
        return {s['user_id'] for s in admin.call(route + '/sessions')['sessions']}

    def owner():
        return (state()['lease'] or {}).get('user_id')

    def connect(user, denied=False):
        shell = Shell(key, asset_id, user, password)
        shells.append(shell)
        shell.check(denied)
        if denied:
            require(user.id not in live_ids(), '被拒绝的 SSH 请求仍登记了会话')
            shell.close()
        return shell

    def enqueue(user):
        entry = user.call(route + '/queue', 'POST', body, 201)['id']
        entries.add(entry)
        return entry

    def release(user, lease_id, expected=200):
        return user.call('/leases/' + lease_id + '/release', 'POST', {}, expected)

    try:
        first = connect(alice)
        second = connect(bob)
        wait(lambda: live_ids() == {alice.id, bob.id}, '两人共享')
        conflict = alice.call(route + '/claim', 'POST', body, 409)
        require({s['user_id'] for s in conflict['sessions']} == {bob.id}, '未正确识别在线使用者')
        print('通过　两人同时登录 root，其他人在线时申请独占返回 409 和使用人', flush=True)

        second.close()
        wait(lambda: live_ids() == {alice.id}, 'Bob 离开')
        entry = enqueue(bob)
        connect(bob, denied=True)
        first.check()
        alice.call('/queue/' + entry, 'DELETE', expected=403)
        bob.call('/queue/' + entry, 'DELETE')
        wait(lambda: not state()['queue'], '取消排队')
        print('通过　等待期间保留原终端、阻止新连接，仅本人或管理员可取消排队', flush=True)

        lease = alice.call(route + '/claim', 'POST', body, 201)['id']
        require(owner() == alice.id, '独占归属不正确')
        first.check()
        extend = '/leases/' + lease + '/extend'
        expires = state()['lease']['expires_at']
        require(alice.call(extend, 'POST', {'minutes': 15})['expires_at'] != expires, '续期未生效')
        bob.call(route + '/claim', 'POST', body, 409)
        release(bob, lease, 403)
        connect(bob, denied=True)
        print('通过　升级独占保留本人会话，支持续期，拒绝他人抢占、代释放及 SSH 登录', flush=True)

        enqueue(bob)
        alice.call(extend, 'POST', {'minutes': 15}, 409)
        bob.call(route + '/queue', 'POST', body, 409)
        release(alice, lease)
        wait(lambda: first.channel.closed, '释放后自动断开 Alice 的旧 SSH 终端')
        wait(lambda: owner() == bob.id, 'Bob 自动获得独占')
        assigned = state()['lease']
        require(assigned['purpose'] == purpose and not state()['queue'], '交接未完成')
        require(not live_ids(), '自动交接后还存在旧会话')
        next_shell = connect(bob)
        print('通过　排队后不可续期或重复排队，释放关闭原终端后队首获得独占并登录', flush=True)

        release(admin, assigned['id'])
        wait(lambda: next_shell.channel.closed and state()['status'] == 'free', '管理员强制释放')
        restored = connect(alice)
        restored.close()
        wait(lambda: not live_ids(), '共享连接正常退出')
        print('通过　管理员强制释放并断开原终端，默认共享恢复', flush=True)
        gate = Barrier(2)

        def compete(user):
            gate.wait(timeout=8)
            result = user.call(route + '/claim', 'POST', body, (201, 409))
            return user.id, result.get('id')

        with ThreadPoolExecutor(max_workers=2) as pool:
            won = [(uid, pk) for uid, pk in pool.map(compete, (alice, bob)) if pk]
        current = state()['lease']
        require(current and won == [(current['user_id'], current['id'])], '并发独占结果不一致')
        release(admin, current['id'])
        wait(lambda: state()['status'] == 'free', '恢复空闲')
        print('通过　两人同时申请仅一人获准，独占记录与响应一致', flush=True)
    finally:
        for shell in shells:
            shell.close()
        # 仅回收本轮成功创建的排队记录和带本轮随机用途标识的独占。
        for row in state()['queue']:
            if row['id'] in entries:
                admin.call('/queue/' + row['id'], 'DELETE')
        lease = state()['lease']
        if lease and lease['purpose'] == purpose and lease['status'] == 'busy':
            release(admin, lease['id'])
        wait(lambda: (state()['lease'] or {}).get('purpose') != purpose, '清理本轮独占')


def main():
    env = config()
    clients = []
    try:
        for name in ('admin', 'alice', 'bob'):
            password = env['ADMIN_PASSWORD' if name == 'admin' else 'PREVIEW_PASSWORD']
            clients.append(Client(name, password))
        run(*clients, env['PREVIEW_PASSWORD'])
    finally:
        for client in clients:
            client.close()


if __name__ == '__main__':
    main()
