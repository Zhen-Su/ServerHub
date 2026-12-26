# ServerHub

基于 [JumpServer Core v5.2.1](https://github.com/jumpserver/jumpserver/tree/v5.2.1) 的服务器共享与独占工作台。网页保留 ServerHub 的服务器池、我的使用、使用记录、成员管理和内置终端。用户、主机、托管密码、授权和 SSH 会话统一由 Core 管理，工作台通过同一数据库中的 Django 应用维护资源池、分组、排队和独占记录。

## 本机启动

需要 Python 3.11 或更高版本，以及启用 Linux 容器和 BuildKit 的 Docker。首次构建需要访问 GitHub、Docker Hub、Debian、Go、PyPI 和 npm。请在仓库根目录执行。

```sh
python -B ops/start.py --preview
```

打开 [本机工作台](http://127.0.0.1:8090/)。登录名为 `admin`，随机密码保存在本机 `.env` 的 `ADMIN_PASSWORD` 中。`alice` 和 `bob` 是普通预览用户，首次创建时使用 `PREVIEW_PASSWORD`。用两个独立的浏览器配置或一个普通窗口和一个隐私窗口，可分别体验管理员和成员。

预览模式会额外创建四台隔离的 Linux SSH 测试机、两个分组和两名普通成员。它们用于操作演示，不要将预览账号用于真实资产。首次部署空资源池时去掉 `--preview`。同一项目后续运行会复用数据库，去掉参数不会删除已有测试数据。

| 配置项 | 用途 |
| --- | --- |
| APP_PORT | 工作台端口，默认 8090 |
| SSH_PORT | 客户端连接网关端口，默认 2223 |
| ADMIN_PASSWORD | 管理员登录和 SSH 密码。保存后重新运行启动命令，或单独重启本项目的 Core 容器 |
| PREVIEW_PASSWORD | 仅用于首次创建普通预览账号，后续可在成员管理中改密 |

本地配置文件每行填写一个 `名称=值`，密码不需要加引号。网页及 SSH 都只绑定 127.0.0.1。数据库和缓存不发布端口。启动脚本重建本项目的 Core，会断开它的在线终端。请先保存工作。

## 模拟 SSO 和 SSH 联调

运行 `python -B ops/start.py --mock-sso` 创建名为 `serverhub-sso` 的独立 Compose 项目，包含专用数据库卷、四台 SSH 测试机和一个模拟 OIDC 身份服务。配置及随机管理员密码在 `.runtime/sso/.env`，内部密钥在 `.runtime/sso/compose.env`。请勿对外开放这个环境或加入真实资产，模拟身份选择页没有密码保护。

1. 打开 [SSO 工作台](http://127.0.0.1:18090/)，选择“模拟 SSO 登录”。`a12345678` 与 `b12345678` 属于允许的组，`c12345678` 用于验证拒绝访问。访问 [模拟认证服务](http://127.0.0.1:19090/) 可退出模拟身份。默认会话为 300 秒。在独立环境的 `.runtime/sso/.env` 设置 `MOCK_TOKEN_TTL=60` 并重新运行启动命令，可缩短到期测试的等待时间。
2. Xshell 的主机填 `127.0.0.1`，端口填 `12224`，用户名填工号，认证方式选 Keyboard Interactive（键盘交互）。按提示输入服务器名称，例如 `dev-01`。使用 OpenSSH 时运行 `ssh -p 12224 -l a12345678 127.0.0.1`。也可复制工作台里的完整用户名，直接指定目标。
3. 用浏览器打开 SSH 提示中的链接，或者在 [SSH 授权页](http://127.0.0.1:18090/ssh) 输入 8 位授权码。确认工号、目标和授权码与自己发起的连接一致，完成 SSO 并批准，返回终端按回车。授权有效期 120 秒，一次授权只允许一个交互式终端。不要批准别人发来的链接。
4. 本地管理员可在工作台用账号密码登录，在成员管理中停用账号或收回单台服务器的权限。普通密码 SSH 入口为 `127.0.0.1:12223`，SSO 成员没有本地密码。
5. 要运行端到端测试，先确保模拟成员 a12345678 没有在使用服务器，dev-01 与 test-02 均空闲。安装 requests 和 paramiko 后运行 `python -B scripts/check_sso.py --wait-expiry`。脚本会在隔离环境临时停用并恢复该模拟账号和授权。也可在 PowerShell 执行下方命令，复用容器内的依赖。

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -Raw -Encoding utf8 scripts/check_sso.py | docker exec -i serverhub-sso-core-1 /opt/py3/bin/python -uB - --docker --wait-expiry
```

停止独立测试环境并保留数据卷可执行以下命令。

```sh
docker compose --env-file .runtime/sso/compose.env -p serverhub-sso -f compose.yaml -f compose.preview.yaml -f compose.sso.yaml -f compose.mock-sso.yaml stop
```

## 接入真实身份平台

默认不启用 SSO。已实现 OIDC 授权码流程，使用 PKCE S256、RS256、client_secret_post。先在身份平台登记固定回调 `https://你的工作台域名/api/v1/serverhub/sso/callback`，将以下值加入正式环境的 `.env`，使用 `python -B ops/start.py` 启动。正式环境必须提供 HTTPS 和可信的 SSH 入口，当前 Compose 只绑定回环地址，需要按网络规划设置反向代理与 TCP 转发。不要在正式部署中加载 `compose.mock-sso.yaml`。

| 配置项 | 含义 |
|---|---|
| SERVERHUB_SITE_URL | 浏览器使用的工作台 HTTPS 地址，根路径 |
| SERVERHUB_SSO_SSH_PORT | SSH 交互式入口端口，默认 2224，与本地密码入口分开 |
| SERVERHUB_OIDC_ISSUER | 身份服务颁发者，必须与签名 ID Token 一致 |
| SERVERHUB_OIDC_AUTHORIZE、SERVERHUB_OIDC_TOKEN、SERVERHUB_OIDC_JWKS | 身份服务提供的授权、换取令牌及签名公钥的 HTTPS 地址 |
| SERVERHUB_OIDC_CLIENT_ID、SERVERHUB_OIDC_CLIENT_SECRET | 注册应用取得的标识和密钥 |
| SERVERHUB_OIDC_SCOPES | 默认 `openid profile groups`，按公司平台配置 |
| SERVERHUB_OIDC_EMPLOYEE_CLAIM | 工号字段，默认 `employee_number`。签名 ID Token 还需带 name、sub 和 groups 数组 |
| SERVERHUB_OIDC_GROUP | 允许访问资源池的唯一用户组，必填。组内成员首次登录自动开通普通账号，默认共享池内全部主机 |
| SERVERHUB_DEACTIVATION_SECRET | 可选的高强度随机密钥，至少 32 个字符，用于可信身份服务发出停用通知 |

工号格式为一个英文字母和八位数字，统一转为小写。身份以 issuer 和 sub 绑定，同名本地账号不会自动合并。保留本地管理员作为应急入口。网页登录、每次 SSH 客户端连接和内置终端新建或重连都会经过身份平台。若身份平台仍有登录会话，可自动完成认证。SSH 客户端还需在浏览器确认本次目标。网页会话最长 8 小时，且不超过 ID Token 有效期。退出工作台、身份平台会话过期或暂时不可用都不会触发 SSH 断开。身份平台退出后，其他尚未到期的工作台会话不会自动注销。已有独占到期及主动释放规则保持不变。

身份平台若支持停用通知，可通过 HTTPS 向 `POST /api/v1/serverhub/sso/deactivate` 发送 JSON `{"iss":"配置的颁发者","sub":"用户的稳定标识"}`，请求头 `Authorization: Bearer <专用密钥>`。只在账号停用或明确撤销全局访问权时调用，普通退出不要调用。未接入通知时，平台侧变更不能即时同步。SSO 重新认证时如签名的 groups 明确缺少授权组，将停用已绑定账号。管理员也可以直接在本地停用。单机撤权仅影响该台服务器。本地停用或收回权限时，系统会立即请求网关断开对应终端并取消相关排队和独占。后台约每 5 秒复查有连接、排队或独占的成员与服务器授权。

## 使用方式

1. 管理员可创建成员、设置工作台管理员、重置本地密码、启停账号和管理成员的服务器权限。还可以接入 Linux 主机、导入已托管主机、维护分组或批量分组。移出资源池会保留 Core 中的主机和托管账号。分组仅用于整理和筛选。
2. 服务器默认共享。点击连接可以复制 SSH 命令、查看 Xshell 等客户端参数或直接打开内置终端。本地账号在客户端输入自己的密码，SSO 账号通过浏览器授权。托管的 root 密码不会发往浏览器。
3. 申请独占时填写用途和 15 至 480 分钟的时长。存在其他在线人员时，页面会列出使用人。申请人可以选择等待。排队后保留当前终端，暂停新的共享连接。条件满足时，队首自动获得独占权。
4. 独占人可以自行释放，没有人排队时可以续期。管理员可以强制释放。释放及到期会请求网关断开持有人的会话，确认结束后再交接。单独关闭终端不会提前释放独占。
5. 后台每 15 秒探测一次 SSH 端口，连接和申请前会再次检查。在线状态过期、未确认或离线时会阻止操作。会话、独占和排队变化通过 SSE 通知浏览器，断线时自动重连并定时刷新。

## 源码目录

本仓库基于 v5.2.1，PAM 客户端已经展开到 Core 目录。各组件保留上游许可证和版权声明。原始导入版本见提交 `b68311a`，可在该版本查阅上游的发布流程和多语言项目介绍。

| 本地源码 | 官方版本 | 工作台用途 |
| --- | --- | --- |
| [jumpserver](jumpserver) | [Core · b68e5c3](https://github.com/jumpserver/jumpserver/tree/b68e5c3c48de3296a666f56d73cd9f4dcc44b7a6) | 在原生 Django 项目内直接开发和构建 |
| [apps/accounts/clients](jumpserver/apps/accounts/clients) | [PAM · 64cd281](https://github.com/jumpserver/pam-clients/tree/64cd2816569916df50330e0deb60bcb53a63e9ba) | 随 Core 从本地源码编译 |
| [koko](koko) | [KoKo · 488a6b7](https://github.com/jumpserver/koko/tree/488a6b7d500a8d2209b481a8bb51f1071e215761) | 保留网关源码。当前部署使用同版本官方二进制 |
| [lina](lina) | [Lina · b955643](https://github.com/jumpserver/lina/tree/b955643dae4ddb840e135b5720db301b9d8248ef) | 官方管理前端源码，供独立开发 |
| [luna](luna) | [Luna · 6b1d838](https://github.com/jumpserver/luna/tree/6b1d83812929c0cd4048f1ac410f7357a2a2e0de) | 官方网页终端源码，供独立开发 |
| [frontend](frontend/src) | ServerHub | 对外提供的 Vue 工作台与内置终端 |

[工作台后端](jumpserver/apps/serverhub) 位于 Core 的 `apps` 下，包含成员权限、分组、主机检测、使用记录和排队交接。修改 [设置](jumpserver/apps/jumpserver/settings/base.py) 和 [路由](jumpserver/apps/jumpserver/urls.py) 即可调整应用注册。

[共享与独占策略](jumpserver/apps/serverhub/policy.py) 由 Core 在[签发令牌](jumpserver/apps/authentication/api/connection_token.py)、[取用凭证](jumpserver/apps/authentication/services/connection_token.py)及[登记会话](jumpserver/apps/terminal/serializers/session.py)时调用。[申请独占](jumpserver/apps/serverhub/leases.py)和登记会话锁定同一条资产记录。[后台任务](jumpserver/apps/serverhub/worker.py)负责回收、交接、健康检测和实时同步。

## 源码构建与复验

Compose 使用 [jumpserver/Dockerfile](jumpserver/Dockerfile) 的 `serverhub` 阶段，构建上下文为本地 `jumpserver/`。Core、PAM 及工作台都直接从仓库编译。同版本一体化基础镜像提供数据库、缓存、网关和初始化数据。改动源文件后重新运行相应的启动命令即可应用修改，依赖未变化时 Docker 可复用缓存。

- 查看上游原始 Core 可以执行 `git show 5d98818:jumpserver/apps/jumpserver/urls.py`。用 `git diff b68311a HEAD -- jumpserver/apps` 查看基于完整源码导入版本的应用改动。
- 在空闲的本机预览环境中，安装 Python 包 `requests` 和 `paramiko`，执行 `python -B scripts/check_lease.py`。脚本使用预览账号在 `test-02` 验证真实 SSH 登录、共享、冲突提示、排队、续期、强制释放和并发申请。默认需要端口 8090 和 2223，测试期间不要在该主机上进行其他操作。

## 运维与范围

预览和本机空池共用项目名 `serverhub-next`。查看状态或暂停预览可以执行下列命令。再次运行启动脚本即可恢复。

```sh
docker compose --env-file .runtime/compose.env -p serverhub-next -f compose.yaml -f compose.preview.yaml ps
docker compose --env-file .runtime/compose.env -p serverhub-next -f compose.yaml -f compose.preview.yaml stop
```

请一起备份 `.env`、`.runtime/compose.env`、预览使用的 `.runtime/preview.json` 和项目的数据卷。内部配置中含有加密密钥，丢失后可能无法解密已托管的账号。不要上传这些文件。

本版本适用于本机单组织、单资源池、Linux 托管 root 账号的交互式 SSH。默认向所有有效成员共享池内主机，管理员可按成员和主机单独撤销授权。独占约束适用于通过该网关的新连接，直接访问目标机 SSH 不在控制范围内。SSO 入口仅支持一个交互式 SSH 终端，不支持 SFTP、端口转发或批量命令。没有验证多组织部署。生产接入前应限制其他直连路径，并另行配置 HTTPS、访问范围和管理权限。
