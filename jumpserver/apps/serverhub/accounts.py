"""Use the native authentication flow and keep its bearer token server-side."""
from django.db import transaction
from django.db.models import Q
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
from .models import Member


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
        if request.data['username'] != 'admin':
            return Response({'detail': '普通成员请使用统一身份登录'}, status=403)
        clear_session(request)
        response = super().create(request, *args, **kwargs)
        token = response.data.get('token')
        user = AccessTokenAuthentication.authenticate_credentials(token)[0] if token else None
        member = Member.objects.filter(user=user).first() if user else None
        if not member or not member.admin or user.username != 'admin' or hasattr(user, 'ssoidentity'):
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
    from .sso import end_session
    end_session(request)
    clear_session(request)
    rotate_token(request)
    return Response({'ok': True})


def provision(username, name):
    user = User(username=username, name=name, email=username+'@serverhub.invalid',
                is_first_login=False, source=User.Source.openid)
    user.set_unusable_password()
    user.save()
    user.system_roles.add(BuiltinRole.system_user.get_role())
    user.org_roles.add(BuiltinRole.org_user.get_role())
    Member.objects.create(user=user)
    grant().users.add(user)
    return user


def current_members():
    from .sso import ISSUER
    return Member.objects.filter(Q(user__username='admin') | Q(user__ssoidentity__issuer=ISSUER))


@endpoint('GET', admin=True)
def users(request):
    members = current_members().select_related('user__ssoidentity').order_by('user__date_joined', 'user_id')
    return Response([public(m.user, m.admin) for m in members])


def target(pk):
    user = User.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if not user or not current_members().filter(user=user).exists():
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
    if not active and user.pk == request.user.pk:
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


urlpatterns = [
    path('me', me), path('login', Login.as_view()), path('logout', logout),
    path('users', users), path('users/<uuid:user_id>', activate),
]
