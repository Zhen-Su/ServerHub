# ServerHub

基于 [JumpServer Core v5.2.1](https://github.com/jumpserver/jumpserver/tree/v5.2.1) 的服务器共享与独占工作台。网页保留 ServerHub 的服务器池、我的使用、使用记录、成员管理和内置终端。用户、主机、托管密码、授权和 SSH 会话统一由 Core 管理，工作台通过同一数据库中的 Django 应用维护资源池、分组、排队和独占记录。

## 本机启动

需要 Python 3.11 或更高版本，以及启用 Linux 容器和 BuildKit 的 Docker。在仓库根目录运行以下命令。再次运行会重建 Core，并断开本工作台的 SSH 连接，请先保存工作。

```sh
python -B ops/start.py
```

打开 [ServerHub](http://127.0.0.1:18090/)。普通成员点「统一身份登录」，用工号和密码登录。管理员点「管理员登录」，账号固定为 `admin`，使用本地管理员密码。管理员不在 SSO 中，普通成员不能通过管理员入口或本地登录接口登录。

单个 Compose 项目 `serverhub-sso` 提供工作台、Core、Keycloak 及独立的身份数据库。浏览器只需要工作台入口。身份服务管理 API 和数据库不发布宿主机端口。首次本机部署会导入 [身份域配置](ops/serverhub-realm.json) 并生成内部密钥，不会创建任何普通成员。后续启动复用已有身份域，修改导入文件不会覆盖已存储的配置。

运行配置位于 `.runtime/sso/.env`。首次启动按 [默认配置](.env.example) 生成。若希望在第一次启动时指定端口，可预先在该目录创建配置文件。

| 配置项 | 含义 |
|---|---|
| APP_PORT | 工作台端口，默认 18090。本机身份域的颁发者和回调地址绑定此端口，初始化后修改前需要迁移身份域配置 |
| SERVERHUB_SSO_SSH_PORT | 普通成员的 SSH 键盘交互入口，默认 12224 |
| SSH_PORT | 本地管理员 SSH 密码入口，默认 12223 |
| ADMIN_PASSWORD | 本地管理员密码，初次留空时随机生成，修改后重新执行启动脚本 |
| WITH_TARGETS | 设为 1 时接入四台隔离 SSH 主机，默认 0。已有主机和数据不会因省略选项自动删除 |

## 在本机身份服务开通账号

在仓库根目录运行以下命令，将示例工号和姓名替换为实际值。根据终端提示输入两次密码，密码无需作为命令行参数或环境变量提供。管理命令只连接本项目的 Keycloak，不会操作企业目录。

```sh
python -B ops/identity.py add x12345678 张三
python -B ops/identity.py passwd x12345678
```

工号为一个英文字母和八位数字。新账号自动加入资源池授权组，在首次成功登录后出现在「成员管理」。之后由管理员在工作台管理停用和单机权限。成员密码由 Keycloak 校验，工作台不设置本地成员密码。账号数据保存在独立的 PostgreSQL 卷中。

## SSH 连接

Xshell 的主机填 `127.0.0.1`，端口填 `12224`，用户名填工号，认证方式选键盘交互（Keyboard Interactive）。也可以在终端执行以下命令。

```sh
ssh -p 12224 -l x12345678 127.0.0.1
```

输入目标服务器名称，也可以从工作台复制指定主机的命令。打开终端给出的链接，或在 [SSH 授权页](http://127.0.0.1:18090/ssh) 输入 8 位授权码。登录后核对工号、目标和授权码，点击「确认连接」，回到终端按回车。授权码有效期 120 秒，只能用于本次连接。不要批准他人发来的请求。

## 对接企业身份平台

内置 Keycloak 仅用于回环地址。若已有企业 OIDC 平台，先登记固定回调 `https://你的工作台域名/api/v1/serverhub/sso/callback`，在 `.runtime/sso/.env` 填写以下配置，使用 `python -B ops/start.py` 启动。指定外部颁发者后，启动脚本使用外部身份平台。切换平台前应先停止旧服务并迁移账号绑定。工作台使用 OIDC 授权码、PKCE S256、RS256 和 client_secret_post。外部部署需配置 HTTPS 和可信 SSH 入口，Compose 默认只在本机监听。

| 配置项 | 含义 |
|---|---|
| SERVERHUB_SITE_URL | 浏览器使用的工作台 HTTPS 地址，根路径 |
| SERVERHUB_SSO_SSH_PORT | SSH 交互式入口端口，默认 12224，与本地密码入口分开 |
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

1. 管理员可启停成员和管理每台服务器的访问权限。还可以接入 Linux 主机、导入已托管主机、维护分组或批量分组。移出资源池会保留 Core 中的主机和托管账号。分组仅用于整理和筛选。
2. 服务器默认共享。点击连接可以复制 SSH 命令、查看 Xshell 等客户端参数或直接打开内置终端。本地管理员在客户端输入自己的密码，SSO 账号通过浏览器授权。托管的 root 密码不会发往浏览器。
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
- 在独立验证环境中，安装 Python 包 `requests` 和 `paramiko`，为测试开通专用普通成员。执行 `python -B scripts/check_sso.py <工号>` 验证登录与 SSH。执行 `python -B scripts/check_lease.py <工号一> <工号二>` 验证共享、独占、排队和交接。只在隔离主机空闲时使用。

## 运维与范围

执行 `python -B ops/start.py --stop` 停止服务并保留数据，执行 `python -B ops/start.py` 恢复服务。请一起备份 `.runtime/sso/` 中的配置、内部密钥和主机凭据，以及项目的数据卷，尤其是 Core 与身份数据库。丢失密钥后可能无法解密已托管的账号。不要上传这些文件。

本版本适用于本机单组织、单资源池、Linux 托管 root 账号的交互式 SSH。默认向所有有效成员共享池内主机，管理员可按成员和主机单独撤销授权。独占约束适用于通过该网关的新连接，直接访问目标机 SSH 不在控制范围内。SSO 入口仅支持一个交互式 SSH 终端，不支持 SFTP、端口转发或批量命令。没有验证多组织部署。生产接入前应限制其他直连路径，并另行配置 HTTPS、访问范围和管理权限。
