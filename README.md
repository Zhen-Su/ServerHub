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

## 使用方式

1. 管理员可创建成员、设置工作台管理员、重置密码、启停账号；可接入 Linux 主机、导入已托管主机、维护分组或批量分组。移出资源池会保留 Core 中的主机和托管账号。分组仅用于整理和筛选。
2. 服务器默认共享。点击连接可以复制 SSH 命令、查看 Xshell 等客户端参数或直接打开内置终端。客户端输入当前成员自己的密码。托管的 root 密码不会发往浏览器。
3. 申请独占时填写用途和 15 至 480 分钟的时长。存在其他在线人员时，页面会列出使用人。申请人可以选择等待。排队后保留当前终端，暂停新的共享连接。条件满足时，队首自动获得独占权。
4. 独占人可以自行释放，没有人排队时可以续期。管理员可以强制释放。释放及到期会请求网关断开持有人的会话，确认结束后再交接。单独关闭终端不会提前释放独占。
5. 后台每 15 秒探测一次 SSH 端口，连接和申请前会再次检查。在线状态过期、未确认或离线时会阻止操作。会话、独占和排队变化通过 SSE 通知浏览器，断线时自动重连并定时刷新。

## 代码与复验

- [上游构建](ops/build_stock.py) 固定 Core 与 PAM 子模块版本并校验归档。上游源代码按需下载到 `.runtime/upstream`，仓库包含工作台全部自定义代码以及可复现构建的脚本。
- [Core 构建](core/Dockerfile) 使用本地源码编译的 Core 和虚拟环境，官方同版本一体化镜像提供未修改的 KoKo、数据库、缓存和离线资源。[补丁](core/patch.py) 只在构建副本中应用。外部界面由 [Vue 工作台](frontend/src) 提供。
- [共享与独占策略](core/serverhub/policy.py) 在签发连接令牌、取用凭证和登记会话时重复校验。[独占与排队](core/serverhub/leases.py) 和会话登记锁定同一条资产记录。后台任务见 [worker.py](core/serverhub/worker.py)。
- 在空闲的本机预览环境中，安装 Python 包 `requests` 和 `paramiko`，执行 `python -B scripts/check_lease.py`。脚本使用预览账号在 `test-02` 验证真实 SSH 登录、共享、冲突提示、排队、续期、强制释放和并发申请。默认需要端口 8090 和 2223，测试期间不要在该主机上进行其他操作。

## 运维与范围

预览和本机空池共用项目名 `serverhub-next`。查看状态或暂停预览可以执行下列命令。再次运行启动脚本即可恢复。

```sh
docker compose --env-file .runtime/compose.env -p serverhub-next -f compose.yaml -f compose.preview.yaml ps
docker compose --env-file .runtime/compose.env -p serverhub-next -f compose.yaml -f compose.preview.yaml stop
```

请一起备份 `.env`、`.runtime/compose.env`、预览使用的 `.runtime/preview.json` 和项目的数据卷。内部配置中含有加密密钥，丢失后可能无法解密已托管的账号。不要上传这些文件。

本版本适用于本机单组织、单资源池、Linux 托管 root 账号的交互式 SSH。所有工作台成员共享池内主机。独占约束适用于通过该网关的新连接，直接访问目标机 SSH 不在控制范围内。没有验证 SFTP、端口转发、批量作业或多组织部署。生产接入前应限制其他直连路径，并另行配置 HTTPS、访问范围和管理权限。
