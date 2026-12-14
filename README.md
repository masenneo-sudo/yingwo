# 映时 STILL · 私人写真工作室

iPhone 原生客户端、Django 管理后台、PostgreSQL 和独立生图进程。项目与工程名为暂定名。已部署[线上邀请内测版](https://pic.groux.space/)，当前使用固定样片。详见[登录和部署说明](docs/线上部署.md)。

[创作首页](docs/screenshots/home.png) · [参考图编辑](docs/screenshots/editor.png) · [作品详情](docs/screenshots/work.png) · [工作室概览（测试数据）](docs/screenshots/workspace.png)

## 本机运行

1. 在 Mac 启动 Docker Desktop 和 Xcode。进入本项目目录执行 `./scripts/start.sh`。首次启动会生成私有的 `.env`，构建容器，建表并创建本地管理账号。开发服务只绑定本机 8765 端口。
2. 打开 [Still.xcodeproj](ios/Still.xcodeproj)，选择 **Still** 和 iPhone 模拟器，按 ⌘R。项目已经生成，无需安装 XcodeGen。最低系统版本为 iOS 17。修改 [project.yml](ios/project.yml) 后才需要重新生成。
3. 点首页「书店的午后」→「体验固定样片」→「确认体验」，等待作品出现，打开详情可保存、反馈、删除。也可以从相册选图或手动描述。「我的」里可体验本人照片导入和端侧检查。模拟器没有实体相机，拍照需要真机。
4. 打开 [本机管理后台](http://127.0.0.1:8765/admin/)。首次生成的管理员和邀请码保存在 `data/access.txt`，不要提交或外发。后台可补发额度、切换生成模型、改提示词和每日出片数量上限、停用模型并查看任务和反馈。
5. 使用 `docker compose stop` 停止服务，`docker compose start` 恢复。不要添加删除数据卷的选项。服务端源码以目录挂载，修改后执行 `docker compose restart api worker`。

默认使用 **demo**，首次打开自动创建有 10 张额度的本地演示账号。演示解析返回固定标签，演示出片返回两张内置的虚构成年人物样片。修改描述会保存在任务中，不会改变演示图。本人照仅在 App 内预览，参考图在 App 演示模式下只在设备端展示。演示账号与邮箱账号分开，退出演示后可用邀请码激活邮箱账号。开发环境验证码仅输出至 `docker compose logs api`，不向外发送邮件。

无 Docker 时可用 Python 3.13 执行 `./scripts/local.sh` 启动单进程开发服务和 worker。它使用独立的 SQLite 数据库、照片目录及 `data/local-access.txt`，与 Docker 不共享数据，两者不能同时占用 8765。可用 `STILL_DATA_DIR` 指定开发数据目录。

服务端容器运行 Python 3.13，依赖范围见 [requirements.txt](server/requirements.txt)，本次验证环境的实际版本见 [requirements.lock](server/requirements.lock)。

## 运行检查

```sh
docker compose run --rm -T api python manage.py test studio
docker compose run --rm -T api python manage.py makemigrations --check --dry-run
docker compose exec -T api python scripts/smoke.py
```

集成检查仅在本地 demo 模式运行，创建临时账号、解析项目样片、重复提交同一任务、读取两张成片、检查额度、反馈、删除作品并注销。它会消耗本地演示任务计数。另可在 Xcode 中用 ⌘U 执行 StillUITests，需先启动 demo 服务，测试会使用当前模拟器的 2 张演示额度。

## 配置真实模型

**第三方中转站**　支持 OpenAI 图片编辑与 Gemini generateContent 两种格式。先[保存中转站配置](https://pic.groux.space/admin/studio/relay/)，再从模型配置中切换。详见[接口要求和操作说明](docs/第三方中转站.md)。

**Google Gemini**　从后台配置密钥并选择 Nano Banana 3 等模型。保存密钥和启用真实出片是两个独立操作，详见[配置与验证步骤](docs/Gemini.md)。

**OpenAI**　按以下步骤配置服务器基础模式。选用 Google 官方时，解析和生图均使用 Google。

仅限已确认服务地区、用户授权、接收方和留存条件的测试。使用前核对账号对候选模型的访问权限、价格和预算。接口由 [provider.py](server/studio/provider.py) 实现，开发版尚未验证付费请求的实际出片效果。

- 在本机私有 `.env` 设置 `AI_MODE=openai` 和 `OPENAI_API_KEY`，保留已有两项密钥。执行 `docker compose up -d --force-recreate api worker`，客户端退出演示再使用邮箱和邀请码登录。恢复演示时改回 `AI_MODE=demo` 并重建这两个容器。
- 解析通过 Responses API 提取五项风格字段。生成通过 Images Edits 发送本人照与所选文字，单张一次请求，每组两张。解析与生成均可能收费。每日张数限制覆盖生成项，不能替代供应商的费用限制。先用获授权的非私人样片试跑。
- 照片默认存放在私有 Docker 卷。服务端支持以环境变量配置 S3 存储后端，尚未连接真实云资源。当前为鉴权 API 传图，App 前台提交完成后才由 worker 独立处理。
- 真机和 Release 默认使用线上 HTTPS API，可用 Xcode Scheme 环境变量 `STILL_API` 指定带 `/v1/` 的地址。Debug 模拟器默认访问本机 127.0.0.1。勿将本地开发服务直接开放到公网。

## 当前范围与下一步

首版使用系统相机、PhotosPicker、Vision 和 Keychain。已保存的本人档案可复用，未提交的编辑草稿只在内存中。上传重试、带倒计时的实时拍摄引导、本地持久化草稿、姿态示意图对照、精确费用统计、管理员多因素认证、隐私审查、发行签名和 TestFlight 仍待完成。系统相机、照片保存权限与实际效果需真机验证。

[产品需求](docs/产品需求.md) · [技术选型与目标架构](docs/技术选型.md) · [出片验证方案](docs/出片验证.md)
