"""指定两个不同的临时工号，在本机 Keycloak 环境验证共享、独占、排队和 SSH 交接。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
import time
from uuid import uuid4

from check_sso import Browser, Gateway, check_shell, employee, execute, require, test_asset


def wait(check, label, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(.65)
    raise TimeoutError('等待超时，' + label)


def run(admin, left, right, gateway):
    asset = test_asset(admin)
    asset_id = asset['id']
    for user in (left, right):
        require(test_asset(user)['id'] == asset_id, '两人需要同时拥有目标服务器访问权限')
    route = '/assets/' + asset_id
    purpose = '本机交接验证 ' + uuid4().hex[:8]
    body = {'purpose': purpose, 'minutes': 15}
    shells = []
    entries = set()

    def state():
        return next(row for row in admin.call('/dashboard')['assets'] if row['id'] == asset_id)

    def live_ids():
        return {s['user_id'] for s in admin.call(route + '/sessions')['sessions']}

    def owner():
        return (state()['lease'] or {}).get('user_id')

    def connect(user, denied=False):
        shell = gateway.connect(user, asset, denied)
        if denied:
            require(user.id not in live_ids(), '被拒绝的 SSH 请求仍登记了会话')
        else:
            shells.append(shell)
        return shell

    def enqueue(user):
        entry = user.call(route + '/queue', 'POST', body, 201)['id']
        entries.add(entry)
        return entry

    def release(user, lease_id, expected=200):
        return user.call('/leases/' + lease_id + '/release', 'POST', {}, expected)

    try:
        first = connect(left)
        second = connect(right)
        wait(lambda: live_ids() == {left.id, right.id}, '两人共享')
        conflict = left.call(route + '/claim', 'POST', body, 409)
        require({s['user_id'] for s in conflict['sessions']} == {right.id}, '未正确识别在线使用者')
        print('通过　两人同时登录 root，其他人在线时申请独占返回 409 和使用人', flush=True)

        second.close()
        wait(lambda: live_ids() == {left.id}, '第二位成员 离开')
        entry = enqueue(right)
        connect(right, denied=True)
        check_shell(first)
        left.call('/queue/' + entry, 'DELETE', expected=403)
        right.call('/queue/' + entry, 'DELETE')
        wait(lambda: not state()['queue'], '取消排队')
        print('通过　等待期间保留原终端、阻止新连接，仅本人或管理员可取消排队', flush=True)

        lease = left.call(route + '/claim', 'POST', body, 201)['id']
        require(owner() == left.id, '独占归属不正确')
        check_shell(first)
        extend = '/leases/' + lease + '/extend'
        expires = state()['lease']['expires_at']
        require(left.call(extend, 'POST', {'minutes': 15})['expires_at'] != expires, '续期未生效')
        right.call(route + '/claim', 'POST', body, 409)
        release(right, lease, 403)
        connect(right, denied=True)
        print('通过　升级独占保留本人会话，支持续期，拒绝他人抢占、代释放及 SSH 登录', flush=True)

        enqueue(right)
        left.call(extend, 'POST', {'minutes': 15}, 409)
        right.call(route + '/queue', 'POST', body, 409)
        release(left, lease)
        wait(lambda: first.closed, '释放后自动断开 第一位成员 的旧 SSH 终端')
        wait(lambda: owner() == right.id, '第二位成员 自动获得独占')
        assigned = state()['lease']
        require(assigned['purpose'] == purpose and not state()['queue'], '交接未完成')
        require(not live_ids(), '自动交接后还存在旧会话')
        next_shell = connect(right)
        print('通过　排队后不可续期或重复排队，释放关闭原终端后队首获得独占并登录', flush=True)

        release(admin, assigned['id'])
        wait(lambda: next_shell.closed and state()['status'] == 'free', '管理员强制释放')
        restored = connect(left)
        restored.close()
        wait(lambda: not live_ids(), '共享连接正常退出')
        print('通过　管理员强制释放并断开原终端，默认共享恢复', flush=True)
        gate = Barrier(2)

        def compete(user):
            gate.wait(timeout=8)
            result = user.call(route + '/claim', 'POST', body, (201, 409))
            return user.id, result.get('id')

        with ThreadPoolExecutor(max_workers=2) as pool:
            won = [(uid, pk) for uid, pk in pool.map(compete, (left, right)) if pk]
        current = state()['lease']
        require(current and won == [(current['user_id'], current['id'])], '并发独占结果不一致')
        release(admin, current['id'])
        wait(lambda: state()['status'] == 'free', '恢复空闲')
        print('通过　两人同时申请仅一人获准，独占记录与响应一致', flush=True)
    finally:
        for shell in shells:
            shell.close()
        # 仅回收本轮成功创建的排队记录和带本轮随机用途标识的独占。
        for row in state()['queue']:
            if row['id'] in entries:
                admin.call('/queue/' + row['id'], 'DELETE')
        lease = state()['lease']
        if lease and lease['purpose'] == purpose and lease['status'] == 'busy':
            release(admin, lease['id'])
        wait(lambda: (state()['lease'] or {}).get('purpose') != purpose, '清理本轮独占')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first', type=employee)
    parser.add_argument('second', type=employee)
    args = parser.parse_args()
    require(args.first != args.second, '请指定两个不同的临时工号')
    with ExitStack() as stack:
        users = []
        for name in (args.first, args.second):
            user = Browser(stack, name)
            users.append(user)
            stack.callback(user.logout)
        admin = Browser(stack, 'admin')
        path = Path(__file__).resolve().parents[1] / '.runtime/sso/.env'
        password = next((line.partition('=')[2] for line in path.read_text(encoding='utf-8-sig').splitlines()
                         if line.startswith('ADMIN_PASSWORD=')), '')
        require(password, '本机 SSO 测试环境缺少管理员配置')
        admin.call('/login', 'POST', {'username': 'admin', 'password': password})
        del password
        stack.callback(admin.logout)
        require(admin.call('/me')['user']['is_admin'], '本机管理员不可用')
        run(admin, *users, Gateway(stack))


if __name__ == '__main__':
    execute(main)
