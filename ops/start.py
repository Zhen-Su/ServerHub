"""Local-only Linux containers. Use --preview for disposable SSH targets."""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.request
from preview import seed

ROOT = Path(__file__).resolve().parents[1]
PROJECT = 'serverhub-next'
RUNTIME = ROOT / '.runtime'
PUBLIC = ROOT / '.env'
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


def setup(preview):
    RUNTIME.mkdir(exist_ok=True)
    mounted = subprocess.check_output(['docker', 'volume', 'ls', '-q', '--filter',
                                       'label=com.docker.compose.project='+PROJECT]).strip()
    if mounted and not (PUBLIC.is_file() and PRIVATE.is_file()):
        raise SystemExit('存在数据卷，请恢复原来的 .env 和 .runtime/compose.env 后再启动。')
    config = read(PUBLIC if PUBLIC.exists() else ROOT / '.env.example')
    changed = not PUBLIC.exists()
    for key in (['ADMIN_PASSWORD', 'PREVIEW_PASSWORD'] if preview else ['ADMIN_PASSWORD']):
        value = config.get(key)
        if not value:
            if mounted and key == 'ADMIN_PASSWORD':
                raise SystemExit('已有数据库，请填写原管理员密码或设置新的密码。')
            config[key] = 'Sh8!' + secrets.token_hex(12)
            changed = True
        elif not 8 <= len(value) <= 128 or value != value.strip():
            raise SystemExit(f'请检查 {key}，长度为 8 至 128 且首尾无空白。')
    ports = {name: config[name] for name in ['APP_PORT', 'SSH_PORT']}
    if (any(not val.isdecimal() or not 1024 <= int(val) <= 65535 for val in ports.values())
            or len(set(map(int, ports.values()))) != 2):
        raise SystemExit('两个端口必须不同，范围为 1024 至 65535。')
    if changed:
        save(PUBLIC, config)
    internal = read(PRIVATE) if PRIVATE.exists() else {k: secrets.token_hex(24) for k in KEYS}
    if any(not internal.get(k) for k in KEYS):
        raise SystemExit('内部配置不完整，请从备份恢复 .runtime/compose.env。')
    save(PRIVATE, dict(**ports, **{k: internal[k] for k in KEYS}))
    return config


def exists(tag):
    return not subprocess.run(['docker', 'image', 'inspect', tag], capture_output=True).returncode


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument('--preview', action='store_true', help='创建两个普通成员与四台隔离预览主机')
    args = parser.parse_args()
    config = setup(args.preview)
    env = {k: v for k, v in os.environ.items()
           if k not in KEYS + ['APP_PORT', 'SSH_PORT'] and not k.startswith('COMPOSE_')}
    compose = ['docker', 'compose', '--env-file', str(PRIVATE), '-p', PROJECT, '-f', 'compose.yaml']
    if args.preview:
        compose += ['-f', 'compose.preview.yaml']
        if not exists('serverhub-next-target:local'):
            subprocess.run(['docker', 'build', '-t', 'serverhub-next-target:local',
                            '-f', 'ops/Dockerfile.target', 'ops'], check=True)
    if not exists('sh-lab521-core-stock:local'):
        subprocess.run([sys.executable, '-B', 'ops/build_stock.py'], check=True)
    subprocess.run(compose + ['build', 'core', 'web'], env=env, check=True)
    # Recreate only this project's Core to apply the current admin password.
    subprocess.run(compose + ['up', '-d', '--no-build', '--force-recreate', '--no-deps', 'core'],
                   env=env, check=True)
    subprocess.run(compose + ['up', '-d', '--no-build'], env=env, check=True)
    origin = 'http://127.0.0.1:' + config['APP_PORT']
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
        raise SystemExit('工作台未就绪，请查看 docker logs serverhub-next-core-1')
    if args.preview:
        seed(config)
    print(f'工作台 {origin}/   SSH 127.0.0.1:{config["SSH_PORT"]}   管理员 admin，密码在 .env 中。')


if __name__ == '__main__':
    main()
