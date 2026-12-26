"""Shared authentication and the default organization's pool grant."""
from functools import wraps
import time
from secrets import compare_digest
from django.http import Http404
from django.utils.timezone import now
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from authentication.backends.drf import AccessTokenAuthentication
from authentication.models import ConnectionToken
from accounts.models import Account
from assets.models import Asset
from perms.models import AssetPermission
from orgs.utils import set_to_default_org
from .models import AccessDenial, Event, Member, PoolAsset, SSOIdentity

RULE = 'ServerHub · 资源池默认共享'


class HubError(Exception):
    def __init__(self, status, detail, **extra):
        super().__init__(detail)
        self.status = status
        self.data = dict(detail=detail, **extra)


def fail(status, detail, **extra):
    raise HubError(status, detail, **extra)


def session_user(session):
    bearer = session.get('hub_bearer')
    if not bearer:
        return None
    try:
        user, _ = AccessTokenAuthentication.authenticate_credentials(bearer)
    except AuthenticationFailed:
        return None
    if not user or not compare_digest(user.get_session_auth_hash(), session.get('hub_key', '')):
        return None
    if session.get('hub_sso_until', float('inf')) <= time.time():
        return None
    if not Member.objects.filter(user=user, session_version=session.get('hub_version')).exists():
        return None
    issuer = SSOIdentity.objects.filter(user=user).values_list('issuer', flat=True).first()
    if issuer:
        from . import sso
        if not sso.enabled() or issuer != sso.ISSUER or 'hub_sso_until' not in session:
            return None
    elif user.username != 'admin' or 'hub_sso_until' in session:
        return None
    return user


def endpoint(*methods, admin=False, public=False):
    def decorate(fn):
        @api_view(list(methods))
        @authentication_classes([])
        @permission_classes([AllowAny])
        @wraps(fn)
        def view(request, *args, **kwargs):
            set_to_default_org()
            try:
                if request.method not in ('GET', 'HEAD', 'OPTIONS'):
                    SessionAuthentication().enforce_csrf(request)
                    if request.headers.get('X-Requested-With') != 'XMLHttpRequest':
                        fail(403, '请从管理页面操作')
                user = session_user(request.session)
                if not public and not user:
                    fail(401, '登录已失效，请重新登录')
                if admin and not is_admin(user):
                    fail(403, '仅管理员可执行此操作')
                if user:
                    request.user = user
                if request.method in ('POST', 'PATCH') and not isinstance(request.data, dict):
                    fail(422, '请提交有效的表单')
                response = fn(request, *args, **kwargs)
            except HubError as exc:
                response = Response(exc.data, status=exc.status)
            except Http404:
                response = Response({'detail': '记录不存在'}, status=404)
            response['Cache-Control'] = 'private, no-store'
            return response
        return view
    return decorate


def is_admin(user):
    return bool(user and Member.objects.filter(user=user, admin=True).exists())


def log(user, action, detail='', asset=None):
    Event.objects.create(user_id=user.pk if user else None, user_name=user.name if user else '系统',
                         asset_name=asset.name if asset else '系统', action=action, detail=detail)


def grant():
    return AssetPermission.objects.get(name=RULE)


def lock_asset(asset_id):
    obj = Asset.objects.select_for_update().filter(pk=asset_id).first()
    if not obj:
        fail(404, '找不到该服务器')
    return obj


def require_access(asset, user):
    if not asset.is_active or not user.is_valid or not PoolAsset.objects.filter(asset=asset).exists():
        fail(403, '该服务器或用户不可用')
    if AccessDenial.objects.filter(user=user, asset=asset).exists():
        fail(403, '这台服务器的访问权限已收回')
    target = Account.objects.filter(asset=asset, username='root', name='root', is_active=True).first()
    if target:
        account = ConnectionToken.get_user_permed_account(user, asset, str(target.id), 'ssh')
        if ConnectionToken.has_account_permission(account, 'ssh') and account.date_expired > now():
            return target
    fail(403, '请检查当前成员的 SSH 授权与托管账号')
