"""Start the single ServerHub deployment with a bundled or company OIDC provider."""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import time
import urllib.request
from urllib.parse import urlsplit
from targets import seed

ROOT = Path(__file__).resolve().parents[1]
PROJECT = 'serverhub-sso'
RUNTIME = ROOT / '.runtime' / 'sso'
PUBLIC = RUNTIME / '.env'
PRIVATE = RUNTIME / 'compose.env'
KEYS = ['CORE_SECRET', 'CORE_TOKEN', 'DB_PASSWORD', 'REDIS_PASSWORD']


def read(path):
    return dict(line.split('=', 1) for line in path.read_text(encoding='utf-8-sig').splitlines()
                if '=' in line and not line.lstrip().startswith('#'))


def save(path, values):
    with path.open('w', encoding='utf-8', newline='\n') as stream:
        os.chmod(path, 0o600)
        for key, value in values.items():
            stream.write(f'{key}={value}\n')


def setup():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    mounted = subprocess.check_output(['docker', 'volume', 'ls', '-q', '--filter',
                                       'label=com.docker.compose.project='+PROJECT]).strip()
    if mounted and not (PUBLIC.is_file() and PRIVATE.is_file()):
        raise SystemExit('已有数据卷，请先恢复 .runtime/sso 中的 .env 和 compose.env。')
    config = read(PUBLIC if PUBLIC.exists() else ROOT / '.env.example')
    if not config.get('ADMIN_PASSWORD'):
        if mounted:
            raise SystemExit('请填写 ADMIN_PASSWORD。')
        config['ADMIN_PASSWORD'] = 'Sh8!' + secrets.token_hex(12)
    password = config['ADMIN_PASSWORD']
    if not 8 <= len(password) <= 128 or password != password.strip():
        raise SystemExit('请检查 ADMIN_PASSWORD，长度为 8 至 128 且首尾无空白。')
    if not PUBLIC.exists():
        save(PUBLIC, config)
    ports = {key: config.get(key, default) for key, default in
             [('APP_PORT', '18090'), ('SSH_PORT', '12223'), ('SERVERHUB_SSO_SSH_PORT', '12224')]}
    if (any(not val.isdecimal() or not 1024 <= int(val) <= 65535 for val in ports.values())
            or len(set(map(int, ports.values()))) != len(ports)):
        raise SystemExit('三个端口必须不同，范围为 1024 至 65535。')
    internal = read(PRIVATE) if PRIVATE.exists() else {k: secrets.token_hex(24) for k in KEYS}
    if any(not internal.get(k) for k in KEYS):
        raise SystemExit('内部配置不完整，请从备份恢复 .runtime/sso/compose.env。')
    options = dict(**ports, **{k: internal[k] for k in KEYS})
    for key in ('IDP_DB_PASSWORD', 'IDP_DIRECTORY_SECRET', 'IDP_CLIENT_SECRET'):
        if not internal.get(key) and b'serverhub-sso_identity-db' in mounted:
            raise SystemExit('身份服务密钥不完整，请恢复 .runtime/sso/compose.env。')
        options[key] = internal.get(key) or secrets.token_hex(32)
    options['SERVERHUB_DEACTIVATION_SECRET'] = internal.get('SERVERHUB_DEACTIVATION_SECRET') or secrets.token_hex(32)
    if config.get('SERVERHUB_OIDC_ISSUER'):
        options.update({k: v for k, v in config.items() if k.startswith('SERVERHUB_')})
        required = ('SITE_URL', 'OIDC_ISSUER', 'OIDC_AUTHORIZE', 'OIDC_TOKEN', 'OIDC_JWKS')
        if any(urlsplit(options.get('SERVERHUB_' + k, '')).scheme != 'https' for k in required):
            raise SystemExit('外部身份平台和工作台需要填写 HTTPS 地址。')
    else:
        site = 'http://127.0.0.1:' + ports['APP_PORT']
        prefix = '/identity/realms/serverhub'
        ep = prefix + '/protocol/openid-connect/'
        options.update(
            SERVERHUB_SITE_URL=site, SERVERHUB_OIDC_ISSUER=site + prefix,
            SERVERHUB_OIDC_AUTHORIZE=site + ep + 'auth',
            SERVERHUB_OIDC_TOKEN='http://identity:8080' + ep + 'token',
            SERVERHUB_OIDC_JWKS='http://identity:8080' + ep + 'certs',
            SERVERHUB_OIDC_CLIENT_ID='serverhub', SERVERHUB_OIDC_GROUP='serverhub',
            SERVERHUB_OIDC_SCOPES='openid', SERVERHUB_OIDC_CLIENT_SECRET=options['IDP_CLIENT_SECRET'],
        )
        if (b'serverhub-sso_identity-db' in mounted and
                internal.get('SERVERHUB_SITE_URL') != site and
                internal.get('SERVERHUB_OIDC_TOKEN', '').startswith('http://identity:')):
            raise SystemExit('本机身份平台已绑定回调地址，请恢复原 APP_PORT 或先迁移身份平台配置。')
    options['SERVERHUB_SITE_HOST'] = urlsplit(options['SERVERHUB_SITE_URL']).netloc
    save(PRIVATE, options)
    return config, options


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument('--stop', action='store_true', help='停止本工作台并保留数据')
    args = parser.parse_args()
    config, options = setup()
    env = {k: v for k, v in os.environ.items()
           if k not in options and not k.startswith(('COMPOSE_', 'SERVERHUB_', 'IDP_'))}
    compose = ['docker', 'compose', '--env-file', str(PRIVATE), '-p', PROJECT, '-f', 'compose.yaml',
               '-f', 'compose.sso.yaml']
    builtin = not config.get('SERVERHUB_OIDC_ISSUER')
    targets = config.get('WITH_TARGETS') == '1'
    if builtin:
        compose += ['-f', 'compose.identity.yaml']
    if targets:
        compose += ['-f', 'compose.targets.yaml']

    def run(*cmd):
        subprocess.run(compose + list(cmd), env=env, check=True)

    if args.stop:
        run('stop')
        return
    if targets and subprocess.run(['docker', 'image', 'inspect', 'serverhub-next-target:local'],
                                  capture_output=True).returncode:
        subprocess.run(['docker', 'build', '-t', 'serverhub-next-target:local',
                        '-f', 'ops/Dockerfile.target', 'ops'], check=True)
    run('build', 'core', 'web')
    run('up', '-d', '--no-build', '--force-recreate', '--no-deps', 'core')
    run('up', '-d', '--no-build')
    origin = 'http://127.0.0.1:' + options['APP_PORT']
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(125):
        try:
            with http.open(origin+'/api/v1/serverhub/me', timeout=4) as response:
                if response.status == 200:
                    break
        except OSError:
            pass
        time.sleep(2)
    else:
        raise SystemExit('工作台未就绪，请查看 docker logs serverhub-sso-core-1')
    if builtin:
        from identity import directory
        directory('ready')
    if targets:
        seed(config, PROJECT, RUNTIME)
    print(f"工作台 {options['SERVERHUB_SITE_URL']}/   SSO SSH {options['SERVERHUB_SSO_SSH_PORT']}")
    print('管理员 admin，配置位于 .runtime/sso/.env')


if __name__ == '__main__':
    main()
