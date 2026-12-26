"""使用已获授权的临时 Keycloak 工号检查本机 SSO 和 SSH。依赖 requests、paramiko。"""
import argparse
from contextlib import ExitStack
from getpass import getpass, GetPassWarning
from html.parser import HTMLParser
import logging
import re
import secrets
import socket
import time
from urllib.parse import urljoin, urlsplit
import warnings

import paramiko
import requests


WEB = 'http://127.0.0.1:18090'
REALM = WEB + '/identity/realms/serverhub/'
API = WEB + '/api/v1/serverhub'
REDIRECTS = (302, 303)
logging.getLogger('paramiko').setLevel(logging.CRITICAL)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def employee(value):
    if not re.fullmatch('[a-zA-Z][0-9]{8}', value):
        raise argparse.ArgumentTypeError('请指定一位字母和八位数字组成的临时工号')
    return value.lower()


class LoginForm(HTMLParser):
    action = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == 'form' and fields.get('id') == 'kc-form-login':
            self.action = fields.get('action')


class Browser:
    def __init__(self, stack, name):
        self.name = name
        self.http = stack.enter_context(requests.Session())
        self.http.trust_env = False
        require(self.call('/me').get('sso_enabled'), '本机未启用 SSO')
        if name != 'admin':
            self.login()

    def request(self, url, method='GET', expected=200, **kwargs):
        u = urlsplit(url)
        require(f'{u.scheme}://{u.netloc}' == WEB, '拒绝访问本地测试站点以外的地址')
        # Chrome accepts Keycloak's Secure cookies on loopback. Python's
        # cookie jar does not. Match that behavior only in this local test
        # client, which checks every destination and follows no redirects.
        if url.startswith(REALM):
            for cookie in self.http.cookies:
                if cookie.domain == '127.0.0.1' and cookie.path == urlsplit(REALM).path:
                    cookie.secure = False
        headers = {'Origin': WEB, 'Referer': WEB + '/'}
        if url.startswith(API + '/') and method != 'GET':
            headers.update({'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': self.http.cookies.get('sh_sso_csrf', '')})
        try:
            r = self.http.request(method, url, headers=headers, timeout=12, allow_redirects=False, **kwargs)
        except requests.RequestException as exc:
            raise RuntimeError(f'{method} {u.path} 请求失败，{type(exc).__name__}') from None
        allowed = expected if isinstance(expected, tuple) else (expected,)
        require(r.status_code in allowed, f'{method} {u.path} 预期 {allowed}，实际 {r.status_code}')
        return r

    def call(self, path, method='GET', data=None, expected=200):
        r = self.request(API + path, method, expected, json=data)
        return r.json() if r.content else None

    def login(self, code=''):
        start = self.request(API + '/sso/start' + ('?code=' + code if code else ''), expected=REDIRECTS)
        url = urljoin(WEB, start.headers['Location'])
        require(url.startswith(REALM + 'protocol/openid-connect/auth?'), '未进入本机指定 Keycloak 域')
        response = self.request(url, expected=(200, *REDIRECTS))
        if response.status_code == 200:
            require(not code, 'Keycloak 会话已结束，请重新运行并登录')
            form = LoginForm()
            form.feed(response.text)
            action = urljoin(url, form.action or '')
            require(action.startswith(REALM + 'login-actions/authenticate?'), '未找到可信的本机 Keycloak 表单')
            with warnings.catch_warnings():
                warnings.simplefilter('error', GetPassWarning)
                password = getpass(f'请输入临时工号 {self.name} 的 Keycloak 密码：')
            require(password, '密码不能为空')
            response = self.request(action, 'POST', REDIRECTS, data={
                'username': self.name, 'password': password, 'credentialId': '',
            })
            del password
        callback = urljoin(WEB, response.headers['Location'])
        require(callback.startswith(API + '/sso/callback?'), '身份回调地址不匹配')
        result = self.request(callback, expected=REDIRECTS)
        target = urljoin(WEB, result.headers['Location'])
        require(urlsplit(target).path == ('/ssh' if code else '/') and 'sso_error=' not in target, 'SSO 登录失败')
        self.request(target)
        user = self.call('/me')['user']
        require(user and user['username'] == self.name and user['sso'] and not user['is_admin'],
                '请使用普通临时工号验证')
        self.id = user['id']

    def logout(self):
        self.call('/logout', 'POST', {})
        self.call('/dashboard', expected=401)


class Gateway:
    def __init__(self, stack):
        self.stack = stack
        self.key = None

    def connect(self, browser, asset, denied=False):
        ssh = self.stack.enter_context(paramiko.Transport(socket.create_connection(('127.0.0.1', 12224), 6)))
        ssh.auth_timeout = 90
        ssh.start_client(timeout=10)
        if self.key is None:
            self.key = ssh.get_remote_server_key()
        require(ssh.get_remote_server_key() == self.key, '本轮测试的 SSH 网关主机公钥发生变化')
        challenge = None
        failure = None
        blocked = False

        def handler(title, instructions, prompts):
            nonlocal challenge, failure, blocked
            if not prompts and challenge:
                return []
            try:
                text = '\n'.join([title, instructions] + [p for p, _ in prompts])
                match = re.search(r'/ssh\?code=([0-9A-Z]{8})\b', text)
                require(match and not challenge, '未收到有效的 SSH 交互式授权提示')
                code = match.group(1)
                challenge = {'code': code, 'action': 'approve'}
                browser.call('/ssh/approval?code=' + code, expected=401)
                browser.login(code)
                pending = browser.call('/ssh/approval?code=' + code)
                require(pending['status'] == 'pending' and pending['username'] == browser.name
                        and pending['asset_name'] == asset['name'], 'SSH 工号、目标或状态不匹配')
                reply = browser.call('/ssh/approval', 'POST', challenge, 409 if denied else 200)
                if denied:
                    require(any(s in reply['detail'] for s in ('独占', '排队')), 'SSH 并非因独占或排队被拒绝')
                    blocked = True
                    browser.call('/ssh/approval', 'POST', {'code': code, 'action': 'deny'})
                else:
                    require(reply['status'] == 'approved', '浏览器未批准本次 SSH 请求')
                return [''] * len(prompts)
            except Exception as exc:
                failure = exc
                raise paramiko.AuthenticationException('浏览器授权失败') from None

        try:
            ssh.auth_interactive(f'{browser.name}#ssh#root#{asset["id"]}', handler)
        except (paramiko.SSHException, EOFError):
            if failure:
                raise failure from None
            if denied and blocked:
                ssh.close()
                return None
            raise
        require(not denied and challenge and ssh.is_authenticated(), 'SSH 交互式认证结果不符合预期')
        channel = ssh.open_session(timeout=8)
        channel.get_pty(term='xterm', width=110, height=28)
        channel.invoke_shell()
        channel.settimeout(.6)
        check_shell(channel)
        browser.call('/ssh/approval', 'POST', challenge, (401, 403, 404, 409, 410))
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


def test_asset(client):
    targets = [a for a in client.call('/dashboard')['assets']
               if a['name'] == 'test-02' and a['ip'] == 'node4' and a['status'] == 'free'
               and a['health']['host'] == 'online' and not a['lease'] and not a['sessions'] and not a['queue']]
    require(len(targets) == 1, '需要一台已授权且空闲在线的本机 test-02 测试服务器')
    return targets[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('employee', type=employee, help='仅使用本机临时测试工号')
    args = parser.parse_args()
    with ExitStack() as stack:
        user = Browser(stack, args.employee)
        user.call('/login', 'POST', {'username': user.name, 'password': secrets.token_urlsafe(20)}, 403)
        print('通过　Keycloak 登录、工号绑定及普通成员本地入口拒绝', flush=True)
        channel = Gateway(stack).connect(user, test_asset(user))
        print('通过　SSH 二次授权、拒绝重放及 PTY 命令执行', flush=True)
        user.logout()
        check_shell(channel)
        print('通过　退出登录后工作台失效，已有 SSH 连接仍可使用', flush=True)


def execute(fn):
    try:
        fn()
    except Exception as error:
        # 不输出带有认证码或会话内容的请求 URL 和服务端响应。
        detail = str(error) if type(error) in (RuntimeError, TimeoutError) else type(error).__name__
        raise SystemExit('验证失败，' + detail) from None


if __name__ == '__main__':
    execute(main)
