from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('serverhub', '0001_initial')]
    operations = [
        migrations.AddField(model_name='member', name='session_version',
                            field=models.PositiveIntegerField(default=1)),
    ]
