"""Supervisor starts this in the Core container after database migrations."""
import logging
import os
import time
from pathlib import Path
os.environ.update(DJANGO_SETTINGS_MODULE='jumpserver.settings', DB_ENGINE='postgresql',
                  DB_PORT='5432', DB_HOST='127.0.0.1', DB_USER='postgres', DB_NAME='jumpserver',
                  REDIS_HOST='127.0.0.1', REDIS_PORT='6379')
import django
django.setup()
from django.db import close_old_connections, transaction
from django.core.cache import cache
from orgs.utils import set_to_default_org
from perms.models import AssetPermission
from users.models import User
from terminal.models import Session
from . import leases, health, access, sso
from .common import RULE
from .models import Member, Event, PoolAsset, Lease, SSHApproval
from django.utils import timezone

logger = logging.getLogger(__name__)


@transaction.atomic
def bootstrap():
    data = Path('/run/serverhub.env').read_text(encoding='utf-8-sig').splitlines()
    secret = next((s.partition('=')[2] for s in data if s.startswith('ADMIN_PASSWORD=')), '')
    if not 8 <= len(secret) <= 128 or secret.strip() != secret:
        raise ValueError('请检查 .env 中的 ADMIN_PASSWORD')
    user = User.objects.select_for_update().get(username='admin')
    if not user.check_password(secret) or user.is_first_login:
        user.is_first_login = False
        user.name = '管理员'
        user.reset_password(secret)
    Member.objects.update_or_create(user=user, defaults={'admin': True})
    rule, created = AssetPermission.objects.get_or_create(
        name=RULE, defaults={'accounts': ['root'], 'protocols': ['ssh']})
    if created:
        rule.users.set(Member.objects.filter(user__is_active=True).values_list('user_id', flat=True))
        rule.assets.set(PoolAsset.objects.values_list('asset_id', flat=True))


def notify():
    last = Event.objects.order_by('-at').values_list('pk', flat=True).first()
    sessions = tuple(Session.objects.filter(is_finished=False).order_by('id').values_list('pk', flat=True))
    health_state = tuple(PoolAsset.objects.order_by('pk').values_list('pk', 'host', 'checked_at'))
    held = tuple(Lease.objects.order_by('pk').values_list('pk', 'status', 'expires_at'))
    cache.set('hub:revision', hash((last, sessions, health_state, held)), timeout=120)


if __name__ == '__main__':
    set_to_default_org()
    bootstrap()
    if sso.enabled():
        from .ssh_gateway import start_gateway
        start_gateway()
    check_at = access_at = 0
    while True:
        close_old_connections()
        try:
            if time.monotonic() >= access_at:
                access_at = time.monotonic() + 5
                SSHApproval.objects.filter(expires_at__lte=timezone.now()).delete()
                access.reconcile_access()
            if time.monotonic() >= check_at:
                health.refresh()
                check_at = time.monotonic() + 15
            leases.tick()
            notify()
        except Exception:
            logger.exception('ServerHub 状态更新失败，将重试')
        time.sleep(1)
