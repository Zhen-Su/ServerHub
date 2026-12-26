"""Loopback-only OIDC provider for the isolated ServerHub preview. No real accounts."""
import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa


ISSUER = os.getenv('MOCK_ISSUER', 'http://127.0.0.1:19090').rstrip('/')
REDIRECT = os.environ['MOCK_REDIRECT_URI']
SECRET = os.environ['MOCK_CLIENT_SECRET']
TTL = int(os.getenv('MOCK_TOKEN_TTL', '300'))
CLIENT = 'serverhub'
USERS = {'a12345678': '林川', 'b12345678': '陈霖', 'c12345678': '周宁'}
DENIED = 'c12345678'
if not SECRET or not 1 <= TTL <= 86400:
    raise ValueError('请检查模拟客户端密钥和令牌有效期')
if not re.fullmatch(r'http://(?:127\.0\.0\.1|localhost):[0-9]+', ISSUER) or not re.fullmatch(
        r'http://(?:127\.0\.0\.1|localhost):[0-9]+/[a-zA-Z0-9_./-]+', REDIRECT):
    raise ValueError('模拟服务只接受本机地址')

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = secrets.token_hex(12)
PUBLIC = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
PUBLIC.update(kid=KID, use='sig', alg='RS256')
METADATA = {
    'issuer': ISSUER, 'authorization_endpoint': ISSUER + '/authorize',
    'token_endpoint': ISSUER + '/token', 'jwks_uri': ISSUER + '/jwks',
    'response_types_supported': ['code'], 'grant_types_supported': ['authorization_code'],
    'code_challenge_methods_supported': ['S256'], 'token_endpoint_auth_methods_supported': ['client_secret_post'],
    'subject_types_supported': ['public'], 'id_token_signing_alg_values_supported': ['RS256'],
    'scopes_supported': ['openid', 'profile', 'groups'],
}

# Single-process preview only. Codes and form challenges are consumed atomically.
entries = {}
lock = threading.Lock()


def issue(kind, value, lifetime):
    token = secrets.token_urlsafe(32)
    now = time.monotonic()
    with lock:
        for key, (expires, _) in list(entries.items()):
            if expires <= now:
                del entries[key]
        entries[kind, token] = now + lifetime, value
    return token


def lookup(kind, token, consume=False):
    with lock:
        read = entries.pop if consume else entries.get
        expires, value = read((kind, token), (0, None))
        if expires > time.monotonic():
            return value


def fields(raw):
    pairs = parse_qsl(raw, keep_blank_values=True, max_num_fields=32)
    params = dict(pairs)
    if len(params) != len(pairs):
        raise ValueError
    return params


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ServerHub · 模拟登录</title>
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f3f6fa;
font:15px/1.6 system-ui,sans-serif;color:#1e3050;padding:20px}
main{width:min(100%,420px);background:white;padding:30px;border:1px solid #dee6f0;
border-radius:18px;box-shadow:0 14px 45px #2a456512}
header,button{display:flex;justify-content:space-between;align-items:center;gap:12px}
header{font-weight:700;color:#2155b0}small{font-size:13px;font-weight:400;color:#526684}
header small{background:#fff4de;color:#90601c;padding:3px 10px;border-radius:20px}
h1{font-size:23px;margin:23px 0 4px}p{color:#526684;margin:4px 0 22px}
button{width:100%;color:inherit;padding:12px 15px;border-radius:10px;border:1px solid #d7e0ee;
background:white;margin:12px 0 0;cursor:pointer;font:inherit;text-align:left}
button:hover,button:focus-visible{background:#f0f6ff;border-color:#3771d2}
button small{display:block}button span{color:#2155b0;font-size:14px}
</style><main><header>ServerHub <small>仅限本机测试</small></header>"""


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # Never log authorization URLs, codes or cookies.

    def reply(self, status, data=None, *, location=None, session=None):
        html = isinstance(data, str)
        body = (data if html else json.dumps(data)).encode() if data is not None else b''
        self.send_response(status)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        self.send_header('Content-Type', 'text/html; charset=utf-8' if html else 'application/json')
        self.send_header('Content-Length', str(len(body)))
        if session is not None:
            age = max(120, TTL) if session else 0
            self.send_header('Set-Cookie', f'hub_mock={session}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax')
        if location:
            self.send_header('Location', location)
        self.end_headers()
        self.wfile.write(body)

    def cookie(self):
        cookie = SimpleCookie(self.headers.get('Cookie', '')).get('hub_mock')
        return cookie.value if cookie else ''

    def page(self, params=None):
        sid = self.cookie()
        user = lookup('session', sid)
        if not user:
            sid = secrets.token_urlsafe(32)
        csrf = issue('form', (sid, params), 120)
        if params is not None:
            content = '<h1>选择模拟身份</h1><p>请选择测试账号登录，无需输入真实密码。</p>'
            buttons = ''.join(
                f'<button name="employee_number" value="{number}"><b>{name}<small>{number}</small></b>'
                f'<span>{"无访问权限" if number == DENIED else "已授权"} →</span></button>'
                for number, name in USERS.items())
            action = '/authorize'
        elif user:
            content = f'<h1>模拟登录会话</h1><p>{USERS[user]} · {user}</p>'
            buttons = '<button>退出模拟账号</button>'
            action = '/logout'
        else:
            return self.reply(200, PAGE + '<h1>模拟登录服务已就绪</h1><p>请从 ServerHub 发起登录。</p></main>')
        form = f'<form action="{action}" method="post"><input type="hidden" name="csrf" value="{csrf}">'
        self.reply(200, PAGE + content + form + buttons + '</form></main>', session=sid)

    def authorize(self, params, user, session=None):
        result = {'state': params['state']}
        if user:
            result['code'] = issue('code', (user, params['nonce'], params['code_challenge']), 60)
        else:
            result['error'] = 'login_required'
        self.reply(303, location=REDIRECT + '?' + urlencode(result), session=session)

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == '/.well-known/openid-configuration':
            return self.reply(200, METADATA)
        if path.path == '/jwks':
            return self.reply(200, {'keys': [PUBLIC]})
        if path.path == '/':
            return self.page()
        if path.path != '/authorize':
            return self.reply(404)
        try:
            args = fields(path.query)
        except ValueError:
            return self.reply(400, {'error': 'invalid_request'})
        if (args.get('client_id') != CLIENT or args.get('response_type') != 'code'
                or args.get('redirect_uri') != REDIRECT or 'openid' not in args.get('scope', '').split()
                or not args.get('nonce') or not args.get('state') or args.get('code_challenge_method') != 'S256'
                or not re.fullmatch('[A-Za-z0-9_-]{43}', args.get('code_challenge', ''))):
            return self.reply(400, {'error': 'invalid_request'})
        user = lookup('session', self.cookie())
        if args.get('prompt') == 'none':
            return self.authorize(args, user)
        if user and args.get('prompt') not in ('login', 'select_account') and args.get('max_age') != '0':
            return self.authorize(args, user)
        self.page(args)

    def token(self, form):
        if form.get('client_id') != CLIENT or not secrets.compare_digest(
                form.get('client_secret', '').encode(), SECRET.encode()):
            return self.reply(401, {'error': 'invalid_client'})
        if form.get('grant_type') != 'authorization_code' or form.get('redirect_uri') != REDIRECT:
            return self.reply(400, {'error': 'invalid_request'})
        grant = lookup('code', form.get('code'), consume=True)
        verifier = form.get('code_verifier', '')
        if not grant or not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}', verifier):
            return self.reply(400, {'error': 'invalid_grant'})
        user, nonce, challenge = grant
        digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=')
        if not secrets.compare_digest(digest, challenge.encode()):
            return self.reply(400, {'error': 'invalid_grant'})
        now = int(time.time())
        claims = dict(iss=ISSUER, aud=CLIENT, sub='mock-' + user, name=USERS[user], employee_number=user,
                      groups=[] if user == DENIED else ['serverhub'], nonce=nonce, iat=now, exp=now + TTL)
        token = jwt.encode(claims, KEY, algorithm='RS256', headers={'kid': KID})
        self.reply(200, dict(id_token=token, access_token=secrets.token_urlsafe(32),
                             token_type='Bearer', expires_in=TTL))

    def do_POST(self):
        if self.path not in ('/authorize', '/logout', '/token'):
            return self.reply(404)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 8192 or self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                raise ValueError
            form = fields(self.rfile.read(size).decode())
        except ValueError:
            return self.reply(400, {'error': 'invalid_request'})
        if self.path == '/token':
            return self.token(form)
        if self.headers.get('Origin', ISSUER) != ISSUER:
            return self.reply(403)
        sid = self.cookie()
        entry = lookup('form', form.get('csrf'), consume=True)
        if not entry or not sid or entry[0] != sid:
            return self.reply(403, PAGE + '<h1>验证已过期</h1><p>请返回 ServerHub 重新登录。</p></main>')
        params = entry[1]
        if self.path == '/logout' and params is None:
            lookup('session', sid, consume=True)
            return self.reply(303, location='/', session='')
        user = form.get('employee_number')
        if self.path != '/authorize' or not params or user not in USERS:
            return self.reply(400, {'error': 'invalid_request'})
        lookup('session', sid, consume=True)
        self.authorize(params, user, issue('session', user, TTL))


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 9000), Provider).serve_forever()
