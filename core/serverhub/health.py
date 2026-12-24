"""Check only registered, directly reachable SSH endpoints. Never send credentials."""
import asyncio
import errno
import ipaddress
import socket
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .common import fail
from .models import PoolAsset


MAX_AGE = timedelta(seconds=90)


def allowed_ip(ip):
    ip = getattr(ip, 'ipv4_mapped', None) or ip
    return not (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_link_local)


def ssh_port(asset):
    ports = [p.port for p in asset.protocols.all() if p.name == 'ssh']
    if len(ports) == 1 and 1 <= ports[0] <= 65535:
        return ports[0]


def endpoint_key(asset):
    if not asset.is_active or asset.zone_id or not asset.address:
        return ''
    port = ssh_port(asset)
    return f'{port}@{asset.address}' if port else ''


async def connect(family, address):
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.setblocking(False)
            await asyncio.wait_for(asyncio.get_running_loop().sock_connect(sock, address), 2)
        return 'online'
    except (ConnectionRefusedError, TimeoutError):
        return 'offline'
    except OSError as error:
        if error.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ECONNRESET):
            return 'offline'
        return 'unknown'


async def measure(key):
    if not key:
        return 'unknown', 'unsupported'
    port, address = key.split('@', 1)
    try:
        destinations = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(address, int(port), type=socket.SOCK_STREAM), 2
        )
        if not destinations:
            return 'unknown', 'dns'
        # Resolve once. Never follow a host name to a loopback or metadata endpoint.
        targets = []
        for family, _, _, _, resolved in destinations:
            if not allowed_ip(ipaddress.ip_address(resolved[0])):
                return 'unknown', 'unsupported'
            targets.append((family, resolved))
        results = await asyncio.gather(*(connect(*target) for target in targets[:4]))
        if 'online' in results:
            return 'online', 'online'
        if 'unknown' in results:
            return 'unknown', 'unavailable'
        return 'offline', 'offline'
    except (TimeoutError, socket.gaierror, UnicodeError):
        return 'unknown', 'dns'
    except (ValueError, OSError):
        return 'unknown', 'unavailable'


async def batch(keys):
    return await asyncio.gather(*(measure(key) for key in keys))


def save_result(asset_id, key, at, sample):
    # A slower worker must not overwrite a newer check or a re-imported host.
    host, reason = sample
    return PoolAsset.objects.filter(
        Q(checked_at__isnull=True) | Q(checked_at__lte=at),
        asset_id=asset_id, created_at__lte=at,
    ).update(host=host, reason=reason, checked_endpoint=key, checked_at=at)


def refresh(asset_id=None):
    rows = PoolAsset.objects.select_related('asset').prefetch_related('asset__protocols')
    if asset_id is not None:
        rows = rows.filter(asset_id=asset_id)
    assets = list(rows.order_by('asset_id'))
    for start in range(0, len(assets), 32):
        chunk = assets[start:start + 32]
        keys = [endpoint_key(row.asset) for row in chunk]
        at = timezone.now()
        samples = asyncio.run(batch(keys))
        for row, key, sample in zip(chunk, keys, samples):
            save_result(row.asset_id, key, at, sample)
    return len(assets)


def require_online(asset):
    if not PoolAsset.objects.filter(asset_id=asset.pk).exists():
        fail(409, '服务器不在可用资源池')
    key = endpoint_key(asset)
    at = timezone.now()
    sample = asyncio.run(measure(key))
    if not save_result(asset.pk, key, at, sample) or sample[0] != 'online':
        fail(409, '服务器离线或暂时无法确认在线，请等待恢复后重试')


def health_data(row):
    key = endpoint_key(row.asset)
    if not row.asset.is_active:
        return {'host': 'unknown', 'reason': 'inactive', 'checked_at': None}
    if not row.checked_at or key != row.checked_endpoint:
        return {'host': 'unknown', 'reason': 'pending', 'checked_at': None}
    if timezone.now() - row.checked_at > MAX_AGE:
        return {'host': 'unknown', 'reason': 'stale', 'checked_at': row.checked_at}
    return {'host': row.host, 'reason': row.reason, 'checked_at': row.checked_at}
