"""SSO-only SSH ingress. KoKo remains the only path to the managed host."""
import logging
import os
import re
import select
import socket
import tempfile
import threading
import time
from io import StringIO
from pathlib import Path

import paramiko
from django.conf import settings
from django.db import connections
from orgs.utils import set_to_default_org

from . import sso_ssh


logger = logging.getLogger(__name__)
# Protocol errors can contain data from the peer. Log only the failed stage.
TRANSPORT_LOG = __name__ + '.transport'
logging.getLogger(TRANSPORT_LOG).disabled = True
HOST_KEY = Path('/opt/data/jumpserver/serverhub_ssh_key')
LOGIN = re.compile(
    r'([a-zA-Z][0-9]{8})(?:#ssh#root#'
    r'([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}))?'
)
AUTH_SECONDS = 120
SHELL_SECONDS = 10
MAX_CONNECTIONS = 64


def _host_key():
    # Keep the key outside static/ and media/. Never publish a partial file.
    HOST_KEY.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not HOST_KEY.exists():
        with tempfile.NamedTemporaryFile(mode='w', dir=HOST_KEY.parent) as stream:
            paramiko.RSAKey.generate(3072).write_private_key(stream)
            stream.flush()
            try:
                os.link(stream.name, HOST_KEY)
            except FileExistsError:
                pass
    if HOST_KEY.is_symlink() or not HOST_KEY.is_file() or HOST_KEY.stat().st_mode & 0o077:
        raise RuntimeError('SSH 入口主机密钥文件权限不安全')
    return paramiko.RSAKey.from_private_key_file(str(HOST_KEY))


def _koko_public_key():
    # Core provisions the RSA host key used by the bundled KoKo.
    pem = settings.TERMINAL_HOST_KEY
    if not pem:  # A fresh deployment may have just generated it in Core.
        from settings.models import Setting
        pem = Setting.objects.get(name='TERMINAL_HOST_KEY').cleaned_value
    key = paramiko.RSAKey.from_private_key(StringIO(pem))
    return paramiko.RSAKey(data=key.asbytes())


class Login(paramiko.ServerInterface):
    """One keyboard-interactive login and exactly one interactive PTY."""

    def __init__(self):
        self.step = 'new'
        self.target_ready = threading.Event()
        self.link_ready = threading.Event()
        self.poll = threading.Event()
        self.approved = threading.Event()
        self.shell = threading.Event()
        self.shell_deadline = 0
        self.channel_id = None
        self.term = None
        self.size = None

    def get_allowed_auths(self, username):
        return 'keyboard-interactive'

    def check_auth_interactive(self, username, submethods):
        match = LOGIN.fullmatch(username)
        if self.step != 'new' or not match:
            return paramiko.AUTH_FAILED
        self.username, target = match.groups()
        self.username = self.username.lower()
        if target:
            return self._request(target)
        self.step = 'target'
        return paramiko.InteractiveQuery('ServerHub', '', ('服务器名称或 ID: ', True))

    def _request(self, target):
        if not target or len(target) > 100 or not target.isprintable():
            return paramiko.AUTH_FAILED
        self.target = target
        self.target_ready.set()
        if not self.link_ready.wait(5):
            return paramiko.AUTH_FAILED
        self.step = 'confirm'
        return paramiko.InteractiveQuery(
            'ServerHub SSO',
            f'请在浏览器打开以下地址，核对工号、服务器和授权码。请勿输入密码。\r\n'
            f'{self.url}\r\n授权码 {self.code}（120 秒内有效）',
            ('确认登录后按回车继续: ', True),
        )

    def check_auth_interactive_response(self, responses):
        if self.step == 'target' and len(responses) == 1:
            return self._request(responses[0].strip())
        if self.step == 'confirm' and len(responses) == 1:
            self.step = 'waiting'
            self.poll.set()
        elif self.step != 'waiting' or responses:
            return paramiko.AUTH_FAILED
        # RFC 4256 permits zero questions. Keep the transport responsive if
        # Enter was pressed before the browser approved the request.
        if not self.approved.wait(0.8):
            return paramiko.InteractiveQuery()
        self.step = 'done'
        if time.monotonic() >= self.shell_deadline:
            return paramiko.AUTH_FAILED
        return paramiko.AUTH_SUCCESSFUL

    def check_channel_request(self, kind, chanid):
        if (kind != 'session' or self.channel_id is not None
                or time.monotonic() >= self.shell_deadline):
            return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        self.channel_id = chanid
        return paramiko.OPEN_SUCCEEDED

    def check_channel_pty_request(self, channel, term, width, height, pixelwidth, pixelheight, modes):
        if self.term or not re.fullmatch(rb'[A-Za-z0-9_.+-]{1,64}', term):
            return False
        self.term = term.decode('ascii')
        self.size = (width or 80, height or 24)
        return True

    def check_channel_shell_request(self, channel):
        if not self.term or self.shell.is_set() or time.monotonic() >= self.shell_deadline:
            return False
        self.shell.set()
        return True

    def check_channel_window_change_request(self, channel, width, height, pixelwidth, pixelheight):
        if self.term and width and height:
            self.size = (width, height)
            return True
        return False


def _wait(event, transport, deadline):
    while transport.is_active() and time.monotonic() < deadline:
        if event.wait(0.25):
            return
    raise TimeoutError


def _authorize(transport, login, address):
    # All database access stays in this connection's worker, not in Paramiko's
    # packet processing thread. Always cancel abandoned or timed-out requests.
    deadline = time.monotonic() + AUTH_SECONDS
    _wait(login.target_ready, transport, deadline)
    set_to_default_org()
    challenge, login.code, login.url = sso_ssh.create_challenge(login.username, login.target, address)
    try:
        login.link_ready.set()
        connections.close_all()
        _wait(login.poll, transport, deadline)
        while transport.is_active() and time.monotonic() < deadline:
            token = sso_ssh.take_approval(challenge)
            if token and time.monotonic() < deadline:
                return token
            time.sleep(0.65)
        raise TimeoutError
    finally:
        sso_ssh.cancel_challenge(challenge)


def _relay(client, backend, login):
    size = login.size
    backend.get_pty(login.term, *size)
    backend.invoke_shell()
    client.settimeout(12)
    while not client.closed:
        if size != login.size:
            size = login.size
            backend.resize_pty(*size)
        readable, _, _ = select.select([client, backend], [], [], 0.5)
        for src in readable:
            data = src.recv(32768)
            if not data:
                if src is backend and backend.exit_status_ready():
                    status = backend.recv_exit_status()
                    if status >= 0:
                        client.send_exit_status(status)
                return
            (backend if src is client else client).sendall(data)


def _handle(sock, host_key, koko_key):
    stage = '认证'
    try:
        with sock, paramiko.Transport(sock) as transport:
            # Detect abandoned TCP connections without imposing an SSH idle
            # timeout. Active sessions do not depend on a web login cookie.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 60)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 15)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 4)
            transport.set_log_channel(TRANSPORT_LOG)
            transport.add_server_key(host_key)
            login = Login()
            transport.start_server(event=threading.Event(), server=login)
            try:
                token_id, token_value = _authorize(transport, login, sock.getpeername()[0])
            finally:
                connections.close_all()

            stage = '终端请求'
            login.shell_deadline = time.monotonic() + SHELL_SECONDS
            login.approved.set()
            _wait(login.shell, transport, login.shell_deadline)
            client = transport.accept(0)
            if not client or client.closed:
                return

            stage = '网关连接'
            with socket.create_connection(('127.0.0.1', 2222), timeout=5) as upstream:
                with paramiko.Transport(upstream) as backend:
                    backend.set_log_channel(TRANSPORT_LOG)
                    backend.banner_timeout = backend.handshake_timeout = backend.auth_timeout = 10
                    backend.connect(hostkey=koko_key, username=f'JMS-{token_id}', password=token_value)
                    del token_value
                    with backend.open_session(timeout=10) as channel:
                        stage = '终端转发'
                        channel.settimeout(12)
                        _relay(client, channel, login)
    except Exception as exc:
        logger.info('SSO SSH %s结束 (%s)', stage, type(exc).__name__)


def start_gateway():
    host_key = _host_key()
    koko_key = _koko_public_key()
    listener = socket.create_server(('0.0.0.0', 2224), backlog=32)
    slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def serve(sock):
        try:
            _handle(sock, host_key, koko_key)
        finally:
            slots.release()

    def accept():
        with listener:
            while True:
                sock, _ = listener.accept()
                if not slots.acquire(blocking=False):
                    sock.close()
                    continue
                threading.Thread(target=serve, args=(sock,), daemon=True).start()

    threading.Thread(target=accept, name='serverhub-ssh', daemon=True).start()
