"""Additional restrictions for claims on managed assets. This never grants access."""
import logging

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from users.models import User

from .common import lock_asset
from .health import health_data
from .models import AccessDenial, Lease, PoolAsset, QueueEntry, SSOIdentity


logger = logging.getLogger(__name__)


def check_access(asset, user, stage):
    def deny(detail):
        logger.warning('Reservation denied at %s for asset %s: %s', stage, asset.pk, detail)
        raise PermissionDenied(detail, code='asset_reserved')

    if stage == 'session':
        # SessionSerializer holds this transaction until the INSERT commits.
        # A concurrent claim either sees this session or blocks its creation.
        # Lock the user first, in the same order as booking/deactivation.
        user = User.objects.select_for_update(no_key=True).filter(pk=user.pk).first()
        asset = lock_asset(asset.pk)
    pool = PoolAsset.objects.filter(asset_id=asset.pk).first()
    if not pool or not asset.is_active:
        deny('服务器不在可用资源池')
    if not user or not user.is_valid:
        deny('该账号已停用或过期')
    if user.username != 'admin':
        from . import sso
        if not sso.enabled() or not SSOIdentity.objects.filter(user=user, issuer=sso.ISSUER).exists():
            deny('请使用统一身份登录')
    if AccessDenial.objects.filter(user=user, asset=asset).exists():
        deny('这台服务器的访问权限已收回')
    pool.asset = asset
    if health_data(pool)['host'] != 'online':
        deny('服务器离线或暂时无法确认在线，请等待恢复后重试')

    lease = Lease.objects.filter(asset_id=asset.pk).first()
    if lease:
        if lease.status != 'busy' or lease.expires_at <= timezone.now():
            deny('服务器正在交接，请稍后重试')
        if lease.user_id != user.pk:
            deny('服务器已被其他成员独占')
    elif QueueEntry.objects.filter(asset_id=asset.pk).exists():
        # Existing terminals continue running while the first waiter waits.
        deny('已有成员等待独占，暂不接受新的共享连接')
