import uuid

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('serverhub', '0002_member_session_version')]
    operations = [
        migrations.CreateModel(
            name='SSOIdentity',
            fields=[
                ('user', models.OneToOneField(to=settings.AUTH_USER_MODEL, primary_key=True,
                                             serialize=False, on_delete=models.CASCADE)),
                ('issuer', models.CharField(max_length=512)),
                ('subject', models.CharField(max_length=255)),
            ],
            options={'constraints': [models.UniqueConstraint(
                fields=['issuer', 'subject'], name='serverhub_oidc_identity')]},
        ),
        migrations.CreateModel(
            name='AccessDenial',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False, auto_created=True, verbose_name='ID')),
                ('user', models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=models.CASCADE)),
                ('asset', models.ForeignKey(to='assets.asset', on_delete=models.CASCADE)),
            ],
            options={'constraints': [models.UniqueConstraint(
                fields=['user', 'asset'], name='serverhub_denied_asset')]},
        ),
        migrations.CreateModel(
            name='SSHApproval',
            fields=[
                ('id', models.UUIDField(primary_key=True, serialize=False, default=uuid.uuid4, editable=False)),
                ('code', models.CharField(max_length=8, unique=True)),
                ('username', models.CharField(max_length=9)),
                ('target', models.ForeignKey(to='serverhub.poolasset', on_delete=models.CASCADE)),
                ('source_ip', models.GenericIPAddressField()),
                ('expires_at', models.DateTimeField(db_index=True)),
                ('status', models.CharField(max_length=12, default='pending')),
                ('user', models.ForeignKey(to=settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)),
                ('version', models.PositiveIntegerField(null=True)),
            ],
        ),
    ]
