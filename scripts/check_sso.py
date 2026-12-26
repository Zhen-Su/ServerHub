"""只验证独立的模拟 SSO 环境。主机直接运行，或从容器标准输入运行并传 --docker。

依赖 requests 和 paramiko。加 --wait-expiry 会实际等待本轮登录到期。
仅在 dev-01、test-02 空闲时运行。会临时撤权、停用模拟成员并恢复原状。
"""
import argparse
from contextlib import ExitStack
import logging
import os
from pathlib import Path
import re
import secrets
import socket
import time
from urllib.parse import urljoin, urlsplit

import paramiko
import requests


WEB = 'http://127.0.0.1:18090'
MOCK = 'http://127.0.0.1:19090'
API = WEB + '/api/v1/serverhub'
ALICE, BOB, OUTSIDER = 'a12345678', 'b12345678', 'c12345678'
REDIRECTS = (302, 303)
REJECTED = (401, 403, 404, 409, 410)
logging.getLogger('paramiko').setLevel(logging.CRITICAL)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def passed(message):
    print('通过　' + message, flush=True)


def admin_password(docker):
    path = Path('/run/serverhub.env') if docker else Path(__file__).resolve().parents[1] / '.runtime/sso/.env'
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key, _, value = line.partition('=')
        if key == 'ADMIN_PASSWORD' and value:
            return value
    raise RuntimeError('请先初始化独立的 SSO 测试环境')


class Browser:
    def __init__(self, stack, docker):
        self.http = stack.enter_context(requests.Session())
        self.http.trust_env = False
        self.destinations = {WEB: 'http://web:80', MOCK: 'http://mock-sso:9000'} if docker else {WEB: WEB, MOCK: MOCK}
        self.check_mock()

    def request(self, url, method='GET', expected=(200,), **kwargs):
        u = urlsplit(url)
        origin = f'{u.scheme}://{u.netloc}'
        require(origin in self.destinations, '拒绝请求测试环境以外的地址')
        target = self.destinations[origin] + u.path + ('?' + u.query if u.query else '')
        headers = {'Host': u.netloc, 'Origin': origin, 'Referer': origin + '/'}
        if origin == WEB and u.path.startswith('/api/v1/serverhub/') and method != 'GET':
            headers.update({'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': self.http.cookies.get('sh_sso_csrf', '')})
        try:
            r = self.http.request(method, target, headers=headers, timeout=12, allow_redirects=False, **kwargs)
        except requests.RequestException as exc:
            raise RuntimeError(f'{method} {u.path} 请求失败，{type(exc).__name__}') from None
        require(r.status_code in expected, f'{method} {u.path} 预期 {expected}，实际 {r.status_code}')
        return r

    def api(self, path, method='GET', data=None, expected=(200,)):
        r = self.request(API + path, method, expected, json=data)
        return r.json() if r.content and r.ok else None

    def check_mock(self):
        me = self.api('/me')
        require(me.get('sso_mock') is True and me.get('sso_enabled'), '仅允许在模拟 SSO 环境运行')
        return me

    @staticmethod
    def csrf(page):
        field = re.search(r'name="csrf" value="([^"]+)"', page.text)
        require(field, '未找到模拟认证表单')
        return field.group(1)

    def login(self, username, code='', denied=False, picker=False, url=None):
        if not url:
            path = API + '/sso/start' + ('?code=' + code if code else '')
            start = self.request(path, expected=REDIRECTS)
            url = urljoin(WEB, start.headers['Location'])
        require(url.startswith(MOCK + '/authorize?'), '授权请求未指向本机模拟服务')
        response = self.request(url, expected=(200, *REDIRECTS))
        if picker:
            require(response.status_code == 200, '会话失效后未要求重新登录')
        if response.status_code == 200:
            form = {'csrf': self.csrf(response), 'employee_number': username}
            response = self.request(MOCK + '/authorize', 'POST', REDIRECTS, data=form)
        callback = urljoin(MOCK, response.headers['Location'])
        require(callback.startswith(API + '/sso/callback?'), '模拟登录回调地址不匹配')
        result = self.request(callback, expected=(*REDIRECTS, 401, 403) if denied else REDIRECTS)
        if result.is_redirect:
            self.request(urljoin(WEB, result.headers['Location']))
        user = self.check_mock()['user']
        if denied:
            require(not user, '不具备访问权限的模拟成员获得了登录会话')
            self.api('/dashboard', expected=(401,))
        else:
            require(user and user['username'] == username and user['sso'] and not user['is_admin'],
                    '登录后返回的模拟成员身份不匹配')
            return user

    def logout(self):
        self.api('/logout', 'POST', {})
        self.api('/dashboard', expected=(401,))
        self.logout_provider()

    def logout_provider(self):
        home = self.request(MOCK + '/')
        if 'name="csrf"' in home.text:
            self.request(MOCK + '/logout', 'POST', REDIRECTS, data={'csrf': self.csrf(home)})


class Gateway:
    def __init__(self, stack, docker):
        self.stack = stack
        self.port = 2224 if docker else 12224
        self.key = None

    def connect(self, browser, asset, other=None, picker=False):
        ssh = self.stack.enter_context(paramiko.Transport(socket.create_connection(('127.0.0.1', self.port), 6)))
        ssh.auth_timeout = 90
        ssh.start_client(timeout=10)
        if self.key is None:
            self.key = ssh.get_remote_server_key()
        require(ssh.get_remote_server_key() == self.key, '本轮测试的 SSH 网关主机公钥发生变化')
        approved = None
        challenge = None
        failure = None

        def handler(title, instructions, prompts):
            nonlocal approved, challenge, failure
            if not prompts and approved:
                return []
            try:
                text = '\n'.join([title, instructions] + [p for p, _ in prompts])
                match = re.search(r'/ssh\?code=([0-9A-Z]{8})\b', text)
                require(match and not approved, '未收到有效的 SSH 交互式授权提示')
                code = match.group(1)
                challenge = {'code': code, 'action': 'approve'}
                if other:
                    other.api('/ssh/approval', 'POST', challenge, REJECTED)
                browser.api('/ssh/approval?code=' + code, expected=(401,))
                browser.login(ALICE, code, picker=picker)
                pending = browser.api('/ssh/approval?code=' + code)
                require(pending['status'] == 'pending' and pending['username'] == ALICE
                        and pending['asset_name'] == asset['name'], 'SSH 请求的工号、目标或状态不匹配')
                approved = browser.api('/ssh/approval', 'POST', challenge)
                require(approved['status'] == 'approved', '浏览器未成功批准本次 SSH 请求')
                return [''] * len(prompts)
            except Exception as exc:
                failure = exc
                raise paramiko.AuthenticationException('浏览器授权失败') from None

        try:
            ssh.auth_interactive(f'{ALICE}#ssh#root#{asset["id"]}', handler)
        except (paramiko.SSHException, EOFError):
            if failure:
                raise failure from None
            raise
        require(approved and ssh.is_authenticated(), '网关未使用预期的交互式认证')
        channel = ssh.open_session(timeout=8)
        channel.get_pty(term='xterm', width=110, height=28)
        channel.invoke_shell()
        channel.settimeout(.6)
        check_shell(channel)
        browser.api('/ssh/approval', 'POST', challenge, REJECTED)
        return channel


def check_shell(channel):
    # 计算结果只出现在目标 shell 执行后的输出中，终端原样回显不算成功。
    marker = secrets.token_hex(5)
    cmd = f'echo HUB_{marker}_$((121+222))_$(id -u)_END\r'.encode()
    output = b''
    end = time.monotonic() + 18
    while time.monotonic() < end and not channel.closed:
        try:
            chunk = channel.recv(8192)
        except socket.timeout:
            channel.sendall(cmd)
            continue
        if not chunk:
            break
        output += chunk
        if f'HUB_{marker}_343_0_END'.encode() in output:
            return
    raise RuntimeError('SSH 终端未在目标机执行命令并返回预期结果')


def wait_closed(*channels):
    end = time.monotonic() + 35
    while time.monotonic() < end:
        if all(c.closed or not c.get_transport().is_active() for c in channels):
            return
        time.sleep(.3)
    raise TimeoutError('等待 SSH 会话断开超时')


def test(args, stack):
    admin, alice, bob, outsider = [Browser(stack, args.docker) for _ in range(4)]
    admin.api('/login', 'POST', {'username': 'admin', 'password': admin_password(args.docker)})
    stack.callback(admin.api, '/logout', 'POST', {})
    require(admin.check_mock()['user']['is_admin'], '本地管理员不可用')
    outsider.login(OUTSIDER, denied=True)
    member = alice.login(ALICE)
    bob.login(BOB)
    passed('本机模拟 OIDC 登录、成员绑定、未授权组拒绝')

    rows = admin.api('/dashboard')['assets']
    targets = []
    for name, node in [('dev-01', 'node1'), ('test-02', 'node4')]:
        matches = [r for r in rows if r['name'] == name and r['ip'] == node and r['status'] == 'free'
                   and not r['lease'] and not r['queue'] and not r['sessions'] and r['health']['host'] == 'online']
        require(len(matches) == 1, f'请先确认模拟主机 {name} 空闲且在线')
        targets.append(matches[0])
    primary, secondary = targets
    uid = member['id']
    for row in rows:
        require(not any(s['user_id'] == uid for s in row['sessions'] + row['queue'] + [row['lease']] if s),
                '测试成员正在使用资源，请先结束原有会话、独占和排队')
    path = '/users/' + uid
    require(any(a['id'] == primary['id'] and a['effective'] for a in admin.api(path + '/access')['assets']),
            '测试成员初始权限不完整，已取消测试')

    def change(active=None, allowed=None):
        admin.check_mock()
        current = next((u for u in admin.api('/users') if u['id'] == uid), None)
        require(current and current['username'] == ALICE and current['sso'] and not current['is_admin'],
                '只允许修改指定的模拟普通成员')
        if active is not None:
            admin.api(path, 'PATCH', {'active': active})
        else:
            admin.api(path + '/access', 'PATCH', {'asset_id': primary['id'], 'allowed': allowed})

    gateway = Gateway(stack, args.docker)
    first = gateway.connect(alice, primary, other=bob)
    passed('SSH 交互式 SSO、阻止其他用户代批、阻止授权码重放、真实 PTY 命令执行')
    if args.wait_expiry:
        expires = float(alice.check_mock()['sso_expires_at'])
        delay = expires - time.time() + 1
        require(0 < delay < 86402, '模拟会话有效期异常')
        print(f'等待实际 SSO 会话过期，约 {int(delay)} 秒', flush=True)
        time.sleep(delay)
        alice.api('/dashboard', expected=(401,))
        check_shell(first)
        alice.login(ALICE, picker=True)
        passed('SSO 到期后网页需重新认证，已建立的 SSH 可继续执行命令')

    alice.logout_provider()
    alice.api('/dashboard')
    web_path = '/assets/' + primary['id'] + '/terminal'
    alice.api(web_path, 'POST', {'resume': True}, expected=(403,))
    challenge = alice.api(web_path, 'POST', {})
    require(challenge.get('sso_url') and not challenge.get('ticket'), '新网页终端未要求 SSO 认证')
    alice.login(ALICE, picker=True, url=challenge['sso_url'])
    ticket = alice.api(web_path, 'POST', {'resume': True})
    require(ticket.get('ticket'), '认证后未取得网页终端凭据')
    alice.api(web_path, 'POST', {'resume': True}, expected=(403,))
    check_shell(first)
    passed('单独退出身份平台后新网页终端要求重新认证，不能复用确认，原 SSH 仍可用')

    alice.logout()
    check_shell(first)
    second = gateway.connect(alice, secondary, picker=True)
    passed('退出工作台和模拟 SSO 不影响原 SSH，新连接需再次完成 SSO')

    try:
        change(allowed=False)
        wait_closed(first)
        check_shell(second)
        if not alice.check_mock()['user']:
            alice.login(ALICE)
        require(all(row['id'] != primary['id'] for row in alice.api('/dashboard')['assets']),
                '单台撤权后仍能在工作台查看该服务器')
        require(not any(event['asset_name'] == primary['name'] for event in alice.api('/history')),
                '单台撤权后仍能查看该服务器的使用记录')
        alice.api('/assets/' + primary['id'] + '/connect', 'POST', {}, expected=(403, 404))
        passed('单台撤权断开对应 SSH，保留其他主机连接并阻止重新连接')
    finally:
        change(allowed=True)

    third = gateway.connect(alice, primary)
    passed('恢复授权后可以重新建立 SSH')
    try:
        change(active=False)
        wait_closed(second, third)
        alice.api('/dashboard', expected=(401,))
        Browser(stack, args.docker).login(ALICE, denied=True)
        passed('停用后全部 SSH 断开，旧网页失效且无法通过 SSO 重新登录')
    finally:
        change(active=True)
    alice.login(ALICE)
    if args.docker:
        # Only the isolated Core container has the notification credential.
        require(os.environ.get('SERVERHUB_SSO_MOCK') == '1', '停用通知测试仅限模拟环境')
        secret = os.environ['SERVERHUB_DEACTIVATION_SECRET']
        require(len(secret) >= 32, '模拟停用通知未配置')

        def notify(token, expected):
            with requests.Session() as client:
                client.trust_env = False
                response = client.post(
                    'http://web/api/v1/serverhub/sso/deactivate',
                    json={'iss': MOCK, 'sub': 'mock-' + ALICE},
                    headers={'Host': urlsplit(WEB).netloc, 'Authorization': 'Bearer ' + token},
                    allow_redirects=False, timeout=10)
                require(response.status_code == expected, f'停用通知返回 {response.status_code}，预期 {expected}')

        fourth = gateway.connect(alice, primary)
        try:
            notify('invalid', 403)
            check_shell(fourth)
            notify(secret, 200)
            wait_closed(fourth)
            alice.api('/dashboard', expected=(401,))
            notify(secret, 200)
            passed('停用通知拒绝无效凭据，可信通知关闭旧会话，重复通知可安全处理')
        finally:
            change(active=True)
        alice.login(ALICE)
    passed('已恢复模拟成员状态及授权')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--docker', action='store_true', help='从独立测试环境 Core 容器内执行')
    parser.add_argument('--wait-expiry', action='store_true', help='等待真实的 OIDC 过期时间')
    try:
        with ExitStack() as cleanup:
            test(parser.parse_args(), cleanup)
    except Exception as error:
        # 不输出请求 URL、认证码、会话内容或服务端异常文本。
        detail = str(error) if type(error) in (RuntimeError, TimeoutError) else type(error).__name__
        raise SystemExit('验证失败，' + detail) from None
