"""Only pool-specific state. Assets, users, credentials and sessions live in Core."""
import uuid
from django.db import models
from django.utils.timezone import now


class Member(models.Model):
    user = models.OneToOneField('users.User', primary_key=True, on_delete=models.CASCADE)
    admin = models.BooleanField(default=False)
    session_version = models.PositiveIntegerField(default=1)


class PoolGroup(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    name = models.CharField(max_length=48, unique=True)


class PoolAsset(models.Model):
    asset = models.OneToOneField('assets.Asset', primary_key=True, on_delete=models.CASCADE)
    group = models.ForeignKey(PoolGroup, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    host = models.CharField(max_length=12, default='unknown')
    reason = models.CharField(max_length=24, default='pending')
    checked_at = models.DateTimeField(null=True)
    checked_endpoint = models.CharField(max_length=800, default='')


class SSOIdentity(models.Model):
    user = models.OneToOneField('users.User', primary_key=True, on_delete=models.CASCADE)
    issuer = models.CharField(max_length=512)
    subject = models.CharField(max_length=255)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['issuer', 'subject'], name='serverhub_oidc_identity')]


class AccessDenial(models.Model):
    user = models.ForeignKey('users.User', on_delete=models.CASCADE)
    asset = models.ForeignKey('assets.Asset', on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'asset'], name='serverhub_denied_asset')]


class SSHApproval(models.Model):
    # Only the gateway knows id. The browser has a separate, short-lived pairing code.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=8, unique=True)
    username = models.CharField(max_length=9)
    target = models.ForeignKey(PoolAsset, on_delete=models.CASCADE)
    source_ip = models.GenericIPAddressField()
    expires_at = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=12, default='pending')
    user = models.ForeignKey('users.User', null=True, on_delete=models.CASCADE)
    version = models.PositiveIntegerField(null=True)


class Booking(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    asset = models.ForeignKey('assets.Asset', on_delete=models.CASCADE)
    user = models.ForeignKey('users.User', on_delete=models.PROTECT)
    purpose = models.CharField(max_length=200, blank=True)
    minutes = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class Lease(Booking):
    started_at = models.DateTimeField(default=now)
    expires_at = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=16, default='busy')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['asset'], name='serverhub_lease_one_holder')]


class QueueEntry(Booking):
    class Meta:
        constraints = [models.UniqueConstraint(fields=['asset', 'user'], name='serverhub_queue_one_entry')]


class Event(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    at = models.DateTimeField(default=now, db_index=True)
    asset_name = models.CharField(max_length=256, default='系统')
    user_id = models.UUIDField(null=True)
    user_name = models.CharField(max_length=256)
    action = models.CharField(max_length=64)
    detail = models.TextField(blank=True)
