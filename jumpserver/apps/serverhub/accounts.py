"""Use the native authentication flow and keep its bearer token server-side."""
import re
from django.db import transaction, IntegrityError
from django.middleware.csrf import get_token, rotate_token
from django.urls import path
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from authentication.api.token import TokenCreateApi
from authentication.backends.drf import AccessTokenAuthentication
from orgs.utils import set_to_default_org
from rbac.builtin import BuiltinRole
from users.models import User
from .common import endpoint, fail, grant, is_admin, log
from .models import Member, SSOIdentity


def public(user, admin=None):
    return dict(id=user.pk, username=user.username, connection_username=user.username, name=user.name,
                active=user.is_active, sso=hasattr(user, 'ssoidentity'), is_admin=is_admin(user) if admin is None else admin,
                password_from_config=user.username == 'admin')


def clear_session(request):
    # Core can reuse a server-only bearer for two sessions from one IP.
    # Only revoke the current session ID. No bearer ever reaches the browser.
    request.session.flush()


class Login(TokenCreateApi):
    authentication_classes = ()

    def create(self, request, *args, **kwargs):
        SessionAuthentication().enforce_csrf(request)
        if request.headers.get('X-Requested-With') != 'XMLHttpRequest':
            return Response({'detail': '请从管理页面登录'}, status=403)
        set_to_default_org()
        if (not isinstance(request.data, dict) or set(request.data) != {'username', 'password'}
                or any(not isinstance(value, str) or not value for value in request.data.values())):
            return Response({'detail': '请填写用户名和密码'}, status=422)
        clear_session(request)
        response = super().create(request, *args, **kwargs)
        token = response.data.get('token')
        user = AccessTokenAuthentication.authenticate_credentials(token)[0] if token else None
        member = Member.objects.filter(user=user).first() if user else None
        if not member or hasattr(user, 'ssoidentity'):
            request.session.flush()
            return Response({'detail': '账号或密码错误，或当前账号不可用'}, status=401)
        open_session(request, member, token)
        return Response({'user': public(user)})


def open_session(request, member, token, age=8 * 3600):
    request.session.cycle_key()
    request.session['hub_bearer'] = token
    request.session['hub_version'] = member.session_version
    request.session['hub_key'] = member.user.get_session_auth_hash()
    request.session.set_expiry(age)
    rotate_token(request)


@endpoint('GET', public=True)
def me(request):
    from .sso import flags
    get_token(request)
    return Response(dict(manage_users=True, **flags(), sso_expires_at=request.session.get('hub_sso_until'),
                         user=public(request.user) if request.user.is_authenticated else None))


@endpoint('POST', public=True)
def logout(request):
    clear_session(request)
    rotate_token(request)
    return Response({'ok': True})


def valid_password(value):
    if (not isinstance(value, str) or not 8 <= len(value) <= 128 or value != value.strip()
            or '\0' in value or value == 'ChangeMe'):
        fail(422, '密码需为 8 至 128 位，不能使用默认密码或首尾空白')
    return value


def provision(username, name, password, admin=False):
    user = User(username=username, name=name, email=username+'@serverhub.invalid', is_first_login=False)
    if password is None:
        user.source = User.Source.openid
        user.set_unusable_password()
    user.save()
    if password is not None:
        user.reset_password(valid_password(password))
    user.system_roles.add(BuiltinRole.system_user.get_role())
    user.org_roles.add(BuiltinRole.org_user.get_role())
    Member.objects.create(user=user, admin=admin)
    grant().users.add(user)
    return user


@endpoint('GET', 'POST', admin=True)
def users(request):
    if request.method == 'GET':
        members = Member.objects.select_related('user__ssoidentity').order_by('user__date_joined', 'user_id')
        return Response([public(m.user, m.admin) for m in members])
    body = request.data
    username, name = body.get('username'), body.get('name')
    admin = body.get('is_admin', False)
    if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}', username):
        fail(422, '用户名支持字母、数字、下划线、点和短横线')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 48 or '\0' in name or type(admin) is not bool:
        fail(422, '请填写有效的成员姓名和权限')
    try:
        with transaction.atomic():
            if User.objects.filter(username__iexact=username).exists():
                fail(409, '该用户名已存在')
            user = provision(username, name.strip(), valid_password(body.get('password')), admin)
            log(request.user, '创建用户', f'{user.name}（{username}）')
    except IntegrityError:
        fail(409, '该用户名或邮箱已存在')
    return Response(public(user), status=201)


def target(pk):
    user = User.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if not user or not Member.objects.filter(user=user).exists():
        fail(404, '未找到该成员')
    if user.username == 'admin':
        fail(409, '内置管理员由部署配置管理')
    return user


@endpoint('PATCH', admin=True)
@transaction.atomic
def activate(request, user_id):
    user = target(user_id)
    active = request.data.get('active')
    if type(active) is not bool:
        fail(422, '请确认启用状态')
    if not active:
        if user.pk == request.user.pk:
            fail(409, '不能停用自己的账号')
    if active:
        user.is_active = True
        user.save(update_fields=['is_active'])
        grant().users.add(user)
    else:
        from .access import deactivate
        deactivate(user, request.user)
    log(request.user, '启用用户' if active else '停用用户', user.name)
    return Response(public(user))


@endpoint('POST')
@transaction.atomic
def password(request, user_id=None):
    if user_id is not None and not is_admin(request.user):
        fail(403, '仅管理员可重置密码')
    user = target(user_id or request.user.pk)
    if user_id is not None and user.pk == request.user.pk:
        fail(409, '请在个人设置中修改自己的密码')
    if user_id is None:
        current = request.data.get('current_password')
        if not isinstance(current, str) or not user.check_password(current):
            fail(403, '当前密码错误')
    if SSOIdentity.objects.filter(user=user).exists():
        fail(409, 'SSO 账号由身份平台管理密码')
    user.is_first_login = False
    user.reset_password(valid_password(request.data.get('password')))
    if user_id is None:
        request.session.cycle_key()
        request.session['hub_key'] = user.get_session_auth_hash()
    log(request.user, '重置密码' if user_id else '修改密码', user.name)
    return Response({'ok': True})


urlpatterns = [
    path('me', me), path('login', Login.as_view()), path('logout', logout),
    path('users', users), path('users/<uuid:user_id>', activate),
    path('password', password), path('users/<uuid:user_id>/password', password),
]
