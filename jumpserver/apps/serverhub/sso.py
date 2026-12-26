"""OIDC authorization-code login. Only a verified, entitled identity becomes a member."""
import base64
import hashlib
import logging
import os
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit

import jwt
import requests
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.urls import path
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from orgs.utils import set_to_default_org
from users.models import User

from . import accounts, access
from .common import endpoint, fail, log
from .models import Member, SSOIdentity, SSHApproval

logger = logging.getLogger(__name__)
ISSUER = os.getenv('SERVERHUB_OIDC_ISSUER', '')
BUILTIN = os.getenv('SERVERHUB_BUILTIN_IDP') == '1'
CLIENT = os.getenv('SERVERHUB_OIDC_CLIENT_ID', '')
SECRET = os.getenv('SERVERHUB_OIDC_CLIENT_SECRET', '')
GROUP = os.getenv('SERVERHUB_OIDC_GROUP', '')
SITE = os.getenv('SITE_URL', '').rstrip('/')
CALLBACK = SITE + '/api/v1/serverhub/sso/callback'
EMPLOYEE = re.compile(r'[a-z][0-9]{8}')


def enabled():
    return bool(ISSUER and CLIENT and SECRET and GROUP)


def flags():
    return {'sso_enabled': enabled()}


def ssh_address():
    return urlsplit(SITE).hostname, int(os.getenv('SERVERHUB_SSO_SSH_PORT', '2224'))


def provider_url(name):
    url = os.environ['SERVERHUB_OIDC_' + name]
    if BUILTIN:
        # Only the bundled, loopback-bound stack may use HTTP. Its issuer
        # and internal back channel cannot be overridden independently.
        prefix = '/identity/realms/serverhub'
        endpoint = prefix + '/protocol/openid-connect/'
        expected = {'AUTHORIZE': SITE + endpoint + 'auth',
                    'TOKEN': 'http://identity:8080' + endpoint + 'token',
                    'JWKS': 'http://identity:8080' + endpoint + 'certs'}
        if (not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{4,5}', SITE) or
                ISSUER != SITE + prefix or url != expected[name]):
            raise ValueError('Invalid local provider configuration')
    elif any(urlsplit(u).scheme != 'https' or not urlsplit(u).hostname or urlsplit(u).username
             for u in (SITE, ISSUER, url)):
        raise ValueError('HTTPS required')
    return url


def redirect_to(url):
    response = HttpResponseRedirect(url)
    response['Referrer-Policy'] = 'no-referrer'
    return response


def destination(code, error=None):
    params = {'code': code} if code else {}
    if error:
        params['sso_error'] = error
    return redirect_to(('/ssh' if code else '/') + ('?' + urlencode(params) if params else ''))


def pairing_code(value):
    code = value.replace('-', '').upper() if isinstance(value, str) else ''
    return code if re.fullmatch(r'[A-Z0-9]{8}', code) else ''


@endpoint('GET', public=True)
def start(request):
    if not enabled():
        fail(404, '未启用 SSO')
    code = pairing_code(request.GET.get('code'))
    challenge = None
    if 'code' in request.GET:
        challenge = SSHApproval.objects.filter(code=code, status='pending', expires_at__gt=timezone.now()).first()
        if not challenge:
            return destination(code, 'expired')
    try:
        url = begin_flow(request, code, str(challenge.pk) if challenge else '')
    except (KeyError, ValueError):
        return destination(code, 'unavailable')
    response = redirect_to(url)
    # The only external destination is the fixed, validated IdP endpoint.
    response.serverhub_oidc_redirect = True
    return response


def begin_flow(request, code='', challenge='', terminal=''):
    url = provider_url('AUTHORIZE')
    verifier = secrets.token_urlsafe(48)
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    request.session['hub_flow'] = dict(state=state, nonce=nonce, verifier=verifier,
                                       created=time.time(), code=code,
                                       challenge=challenge, terminal=terminal,
                                       user_id=str(request.user.pk) if terminal else '')
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    params = dict(client_id=CLIENT, response_type='code', redirect_uri=CALLBACK, state=state,
                  nonce=nonce, scope=os.getenv('SERVERHUB_OIDC_SCOPES', 'openid profile groups'),
                  code_challenge=digest, code_challenge_method='S256')
    return url + ('&' if '?' in url else '?') + urlencode(params)


def authorize_terminal(request, asset_id):
    # A browser tab may still have a valid local session after IdP logout.
    # Start a fresh OIDC flow on each new connection, including reconnects.
    if request.data.get('resume') is not True:
        try:
            url = begin_flow(request, terminal=str(asset_id))
        except (KeyError, ValueError):
            fail(503, '暂时无法完成统一认证')
        return Response({'sso_url': url})
    grant = request.session.pop('hub_terminal', None)
    # Concurrent requests may have loaded the same session before the pop.
    if (not grant or grant['asset'] != str(asset_id) or grant['until'] <= time.time() or
            not cache.add('hub:terminal-used:' + grant['nonce'], 1, timeout=60)):
        fail(403, '网页终端授权已失效，请重新连接')
    return None


def claims_for(code, flow):
    with requests.Session() as client:
        client.trust_env = False
        response = client.post(provider_url('TOKEN'), data=dict(
            client_id=CLIENT, client_secret=SECRET, grant_type='authorization_code',
            code=code, redirect_uri=CALLBACK, code_verifier=flow['verifier']
        ), timeout=8, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError('Token rejected')
        response_token = response.json()
        token = response_token['id_token']
        kid = jwt.get_unverified_header(token)['kid']
        response = client.get(provider_url('JWKS'), timeout=8, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError('Key service unavailable')
        key, = [entry for entry in response.json()['keys'] if entry.get('kid') == kid
                and entry.get('kty') == 'RSA' and entry.get('use', 'sig') == 'sig'
                and entry.get('alg', 'RS256') == 'RS256']
        claims = jwt.decode(token, jwt.PyJWK.from_dict(key).key, algorithms=['RS256'],
                            audience=CLIENT, issuer=ISSUER,
                            options={'require': ['iss', 'sub', 'exp', 'aud', 'iat', 'nonce']})
    if claims['nonce'] != flow['nonce'] or claims.get('azp', CLIENT) != CLIENT:
        raise ValueError('Incorrect ID token binding')
    if isinstance(claims['aud'], list) and len(claims['aud']) > 1 and claims.get('azp') != CLIENT:
        raise ValueError('Missing authorized party')
    # Only the local provider supports this backend logout contract. Keep
    # the refresh credential in Django's server-side session, never in JS.
    logout_token = response_token.get('refresh_token') if BUILTIN else None
    return claims, logout_token


def end_session(request):
    refresh = request.session.get('hub_logout_token')
    if not BUILTIN or not refresh:
        return
    try:
        with requests.Session() as client:
            client.trust_env = False
            url = provider_url('TOKEN').removesuffix('token') + 'logout'
            response = client.post(url, data=dict(client_id=CLIENT, client_secret=SECRET,
                                                   refresh_token=refresh), timeout=4, allow_redirects=False)
            if response.status_code not in (200, 204):
                logger.warning('身份服务未确认退出 (%s)', response.status_code)
    except (ValueError, KeyError, requests.RequestException):
        logger.warning('身份服务暂时不可用，仅退出当前工作台会话')


@transaction.atomic
def identify(claims):
    subject = claims['sub']
    username = claims.get(os.getenv('SERVERHUB_OIDC_EMPLOYEE_CLAIM', 'employee_number'))
    groups = claims.get('groups')
    name = claims.get('name')
    if not isinstance(subject, str) or not 1 <= len(subject) <= 255:
        return None
    identity = SSOIdentity.objects.filter(issuer=ISSUER, subject=subject).first()
    user = User.objects.select_for_update(no_key=True).get(pk=identity.user_id) if identity else None
    if not isinstance(groups, list) or GROUP not in groups:
        # Only explicit removal from the authoritative group is a revocation.
        if user and user.is_active and isinstance(groups, list):
            access.deactivate(user, 'SSO')
            log(None, 'SSO 授权已收回', user.username)
        return None
    if (not isinstance(username, str) or not EMPLOYEE.fullmatch(username.lower())
            or not isinstance(name, str) or not 1 <= len(name.strip()) <= 48 or '\0' in name):
        return None
    username = username.lower()
    if not user:
        # Never link by username, email, or name alone.
        if User.objects.filter(username__iexact=username).exists():
            return None
        user = accounts.provision(username, name.strip())
        SSOIdentity.objects.create(user=user, issuer=ISSUER, subject=subject)
        log(user, '首次 SSO 登录', username)
    if not user.is_valid or user.username != username:
        return None
    if user.name != name.strip():
        user.name = name.strip()
        user.save(update_fields=['name'])
    return Member.objects.filter(user=user).first()


@endpoint('GET', public=True)
def callback(request):
    flow = request.session.pop('hub_flow', None)
    if (not enabled() or not flow or time.time() - flow['created'] > 300 or
            not secrets.compare_digest(flow['state'].encode(), request.GET.get('state', '').encode())):
        return destination('', 'expired')
    code = flow['code']
    if 'error' in request.GET or not request.GET.get('code'):
        return destination(code, 'denied')
    try:
        claims, logout_token = claims_for(request.GET['code'], flow)
        lifetime = min(int(claims['exp']) - int(time.time()), 8 * 3600)
        if lifetime <= 0:
            return destination(code, 'expired')
        member = identify(claims)
    except (ValueError, TypeError, KeyError, AttributeError, jwt.PyJWTError, IntegrityError,
            requests.RequestException) as exc:
        logger.warning('OIDC 登录失败 (%s)', type(exc).__name__)
        return destination(code, 'unavailable')
    if not member:
        return destination(code, 'denied')
    user = member.user
    terminal = flow.get('terminal')
    if terminal and flow['user_id'] != str(user.pk):
        return destination('', 'denied')
    if code and not SSHApproval.objects.filter(
        id=flow['challenge'], username=user.username, status='pending', expires_at__gt=timezone.now()
    ).exists():
        return destination(code, 'denied')
    accounts.clear_session(request)
    bearer, _ = user.create_bearer_token(request, age=lifetime)
    accounts.open_session(request, member, bearer, lifetime)
    request.session['hub_sso_until'] = min(int(claims['exp']), int(time.time()) + lifetime)
    if logout_token:
        request.session['hub_logout_token'] = logout_token
    request.session['hub_challenge'] = flow['challenge']
    User.objects.filter(pk=user.pk).update(last_login=timezone.now())
    if terminal:
        request.session['hub_terminal'] = dict(asset=terminal, nonce=flow['nonce'], until=time.time() + 30)
        return redirect_to('/?' + urlencode({'terminal': terminal}))
    return destination(code)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@transaction.atomic
def deactivate(request):
    """IdP lifecycle webhook, distinct from a browser logout."""
    secret = os.getenv('SERVERHUB_DEACTIVATION_SECRET', '')
    header = request.headers.get('Authorization', '')
    if not enabled() or len(secret) < 32 or not secrets.compare_digest(
            header.encode(), ('Bearer ' + secret).encode()):
        return Response(status=403)
    data = request.data
    if not isinstance(data, dict) or data.get('iss') != ISSUER or not isinstance(data.get('sub'), str):
        return Response(status=400)
    set_to_default_org()
    identity = SSOIdentity.objects.filter(issuer=ISSUER, subject=data['sub']).first()
    if identity:
        user = User.objects.select_for_update(no_key=True).get(pk=identity.user_id)
        if user.is_active:
            access.deactivate(user, 'SSO')
            log(None, 'SSO 停用用户', user.username)
    return Response({'ok': True})


urlpatterns = [
    path('sso/start', start), path('sso/callback', callback), path('sso/deactivate', deactivate),
]
