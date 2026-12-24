"""Apply version-specific hooks to a BUILD COPY, keeping upstream archives intact."""
from pathlib import Path
import difflib, sys
root=Path(sys.argv[1])
changes=[]
def edit(name, before, after):
    f=root/name
    v=f.read_text(encoding='utf-8')
    if v.count(before)!=1: raise SystemExit(f"unexpected source: {name}")
    updated=v.replace(before, after)
    changes.extend(difflib.unified_diff(v.splitlines(True), updated.splitlines(True),
                   fromfile='a/apps/'+name,tofile='b/apps/'+name))
    if '--preview' not in sys.argv: f.write_text(updated,encoding='utf-8')
edit("jumpserver/settings/base.py","INSTALLED_APPS = [\n","INSTALLED_APPS = [\n    'serverhub',\n")
edit("jumpserver/settings/base.py","CSRF_COOKIE_NAME = '{}csrftoken'.format(SESSION_COOKIE_NAME_PREFIX)",
     "CSRF_COOKIE_NAME = 'sh_csrf'")
edit("jumpserver/settings/base.py","SESSION_COOKIE_NAME = '{}sessionid'.format(SESSION_COOKIE_NAME_PREFIX)",
     "SESSION_COOKIE_NAME = 'sh_sessionid'")
edit("jumpserver/urls.py","api_v1 = resource_api + [", """api_v1 = resource_api + [
    path('serverhub/', include('serverhub.urls')),""")
key="        data['acl_context'] = self._validate_acl(user, asset, account, connect_method, protocol)"
edit("authentication/api/connection_token.py",key,"""        from serverhub.policy import check_access
        check_access(asset, user, 'issue')
"""+key)
key="        token.is_valid(include_personal_secret=True)"
edit("authentication/services/connection_token.py",key,key+"""
        from serverhub.policy import check_access
        check_access(token.asset, token.user, 'consume')""")
key="        return super().create(validated_data)"
edit("terminal/serializers/session.py",key,"""        from django.db import transaction
        from serverhub.policy import check_access
        with transaction.atomic():
            check_access(asset, user, 'session')
            return super().create(validated_data)""")
sys.stdout.write(''.join(changes))
