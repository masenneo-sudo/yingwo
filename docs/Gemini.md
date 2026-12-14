# 用 Gemini 生成写真

在[模型与提示词配置](https://pic.groux.space/admin/studio/pipeline/)打开「默认写真」。仅超级管理员可以修改。列表中可选择的基础渠道由服务器决定，沿用 `AI_MODE`。当前线上基础模式是 `demo`，此时只显示固定样片。

## 第一次启用

1. 在 [Google AI Studio](https://aistudio.google.com/apikey) 选择已启用付费服务的项目，创建专用 API Key。核对服务地区、[数据使用条款](https://aistudio.google.com/docs/terms)、用量限制和价格，限制密钥仅访问所需 API。不要把密钥发到聊天或提交到 Git。
2. 选择「Google 官方」和 Nano Banana 3，在「Gemini API Key」填写密钥，首次配置时点击「仅保存 Google 配置」，保留原渠道。新密钥会自动查询生图和解析模型的元数据。已有密钥可用「保存时测试 Google 连接」复查。此检查不上传照片，不发起生成，也无法证明有可用付费额度。失败时旧配置保持不变。
3. 初测建议将「每日最多出片项」设为 4，选择「Google 官方」，核对接收方和费用后勾选「确认切换渠道或模型」，点击「切换到 Google 官方」。对整个工作室生效。选回原来的基础渠道并确认即可恢复，不需要重启。切换前先等在途任务结束，尚未发送的真实任务如遇服务商变化会停止并退回对应额度。
4. 仅向已当面或通过可信渠道核验身份的本人签发登录码。当前线上采用管理员签发和邀请码，不自动验证邮箱归属。上线前核对所有既有账号的归属，不向公众开放签发。详见[登录说明](线上部署.md)。
5. 在新版 iPhone 客户端重新打开「拍同款」，用已获授权的非私人测试图先验证参考图解析，再用本人照片测试写真。确认授权文字显示 Google Gemini。旧版客户端会被拒绝，请升级后重试。每组预占两张额度，失败返还对应张数。网络超时会等待确认，不自动重复请求。
6. 在后台的「创作任务」看模型快照，在「出片明细与反馈」看单张状态和 Google 返回的用量。每日解析尝试次数与出片张数分别计数，各自使用相同的上限值，按 UTC 日期重置。用户额度退款不会撤销上游费用。请在 Google 另行检查账单和配额。

## 数据与实现

- [Gemini 3.6 Flash](https://aistudio.google.com/docs/models/gemini-3.6-flash) 从参考图提取穿搭、姿势、场景、光线、构图。工作室不持久保存参考原图，解析失败时可手填。生图请求只包含选中描述、编辑要求、提示词及本人照。
- 默认用 [Nano Banana 3](https://aistudio.google.com/docs/models/gemini-nano-banana-3)，可在后台选择 Nano Banana 2.1、Nano Banana Pro 或 Nano Banana 2。每组独立请求两次，每次请求一张 1K、3∶4 竖图。按正脸、正面全身、左脸、右脸、侧面全身顺序最多选四张。全身写真必须有正面全身照。输出统一为 PNG。
- Google 使用独立的 `v2-gemini` 授权记录。客户端密钥不参与模型调用。密钥由服务器以派生自 `DJANGO_SECRET` 的 Fernet 密钥加密存储，不回显。轮换服务器密钥前先关闭 Gemini，清除旧密文后重新录入。数据库加密无法防护同时持有服务器密钥的人。
- 也可给 API 和 worker 配置相同的 `GEMINI_API_KEY` 环境变量，重建应用容器后在后台启用。后台保存的密钥优先，清除后回退到环境变量。删除本地配置不会撤销 Google 端的密钥。
- 本地更新依赖后执行 `docker compose build api` 和 `docker compose run --rm api python manage.py migrate`，再执行 `docker compose up -d --no-deps api worker`。仅在本地测试库运行 `python manage.py test studio`，Gemini 用例模拟 HTTP 响应。
