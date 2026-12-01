# 见面聊后端项目交接说明

更新时间：2026-12-01

## 1. 项目位置和分支

- 仓库：`https://github.com/dingyuan123/face_api.git`
- 当前开发分支：`codex/coupons-membership`
- 主分支：`main`
- 服务器部署目录：`/www/wwwroot/faceTo_api`
- 本地项目目录：`D:\即享\face_api`

当前主要提交：

```text
5797269 fix: stabilize video poster generation
d330069 feat: complete video moments and media poster support
8cc6568 fix: harden coupon and membership settlement flows
999f9a7 feat: expand admin and platform operations
```

后续开发优先继续使用 `codex/coupons-membership`，完成验收后再合并回 `main`。

## 2. 技术架构

- Python 3.12
- Django + Django REST Framework
- PostgreSQL
- Redis
- Celery Worker + Celery Beat
- Django Channels + Daphne，支持 HTTP 和 WebSocket
- pytest、Ruff
- 宝塔 Linux + Nginx 部署

项目采用模块化单体：

- `accounts`：登录、注册、账号安全、注销、Apple/微信登录
- `providers`：服务者资料、入驻、审核、数据看板
- `catalog`：服务、类目、服务者服务项目、销量
- `scheduling`：服务者排期、可预约时段
- `orders`：报价、下单、支付、履约、取消、退款
- `payments`：余额、微信 App、支付宝 App 支付和回调
- `reviews`：用户评价、服务者评价管理
- `wallets`、`payouts`：余额、收益、收款方式、提现
- `content`：图文/视频动态、资讯、内容审核
- `coupons`、`memberships`：优惠券、会员购买和权益
- `messaging`：基于订单的 WebSocket 实时聊天
- `adminops`：管理后台 API、RBAC、审计、系统设置
- `support`、`moderation`：客服工单、敏感词和内容举报

## 3. 已完成的核心能力

### 账号与安全

- 手机验证码登录、开发账号密码登录、正式密码登录
- Apple 登录、微信 App 登录、手机号绑定和账号合并
- 设置/修改密码、忘记密码、更换手机号
- 账号注销条件检查、验证码、强制注销和余额清空
- 登录失败锁定、会话管理、安全审计

### 用户、服务者和交易

- 用户资料、兴趣标签、城市配置、首页服务者卡片
- 服务者申请、实名认证、服务创建/审核/上下架
- 服务者排期、小时预约、订单报价、下单和支付
- 订单详情、双方联系方式、订单进度、取消和退款
- 服务者收入、订单销量、推广奖励、提现和收款方式

### 内容和互动

- 图文动态、视频动态、发布、审核、删除、公开查询
- 动态点赞、收藏、评论、关注、挂载服务
- 图片动态 1–9 张；视频动态支持 MP4
- 视频限制：H.264+AAC、最大 200 MB、最长 60 秒
- 非 faststart 视频使用 FFmpeg 无损重封装
- 视频自动生成首帧海报；用户也可以指定封面
- 视频和海报返回短期签名地址，支持 HTTP Range

### 管理和接口

- 管理端独立 Bearer 认证、角色权限和操作审计
- 用户、服务者、订单、财务、提现、优惠券、会员、客服、内容管理
- 公司简介、营业执照和公开查询
- OpenAPI 已按 `App端｜模块`、`管理端｜模块`、`系统｜模块` 分组
- 用户服务协议和隐私政策公开页面

## 4. 新电脑开发环境

### Mac 上拉取项目

```bash
git clone https://github.com/dingyuan123/face_api.git
cd face_api
git checkout codex/coupons-membership

python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
```

如果 `requirements-dev.txt` 不含完整运行依赖，再执行：

```bash
python -m pip install -r requirements.txt
```

### 配置环境

```bash
cp .env.example .env
```

开发环境至少准备：

- PostgreSQL 16 或兼容版本
- Redis 7.x
- Python 3.12
- FFmpeg（Mac 推荐 `brew install ffmpeg`）

视频配置：

```env
MOMENT_VIDEO_FFMPEG_PATH=/opt/homebrew/bin/ffmpeg
```

Intel Mac 可能是：

```env
MOMENT_VIDEO_FFMPEG_PATH=/usr/local/bin/ffmpeg
```

不要把真实生产密钥、生产数据库密码或支付凭据写入 Git。

### 初始化数据库

```bash
export DJANGO_ENV=development
export DJANGO_SETTINGS_MODULE=backend.config.settings.dev

python manage.py migrate --noinput
python manage.py check
```

### 启动服务

HTTP + WebSocket：

```bash
python -m daphne -b 0.0.0.0 -p 8000 backend.config.asgi:application
```

Celery Worker：

```bash
python -m celery -A backend.config worker --pool=solo --loglevel=INFO
```

Celery Beat：

```bash
python -m celery -A backend.config beat --loglevel=INFO
```

本地接口：

- Swagger：`http://localhost:8000/api/v1/docs/`
- OpenAPI：`http://localhost:8000/api/v1/schema/`
- 健康检查：`http://localhost:8000/api/v1/health/ready/`

## 5. 开发前检查

```bash
ruff check backend tests
ruff format --check backend tests
python manage.py check
python manage.py makemigrations --check --dry-run
python -m pytest -q
python manage.py spectacular --file openapi.yaml
```

当前完整测试已通过 `633 passed`，但服务者数据看板有一个顺序相关的测试需要 Mac 端继续排查：

```text
test_provider_dashboard_returns_today_range_and_funnel_metrics
```

该测试单独运行通过，完整测试中偶尔/稳定出现 `funnel[4].count == 0` 的断言失败，建议优先检查测试隔离、事件幂等和时区边界。

## 6. 重要业务规则

- 订单完成即增加服务累计销量，退款不回退累计销量。
- 平台佣金和服务者收入按优惠后实付金额计算。
- 会员购买不允许退款。
- 固定金额优惠券一单一张，不支持叠加；订单退款不自动返券。
- 视频动态先审后发，管理员审核通过后才公开。
- 视频签名地址默认 30 分钟；图片地址默认 10 分钟。
- 视频媒体和海报必须支持 HTTP Range，iOS 需要 `206 Partial Content`。
- 宝塔 Nginx 必须为 `/api/v1/media/` 配置 Range 转发；配置详见 `docs/baota-deployment.md`。

## 7. 尚未完成和后续 TODO

- HLS、多清晰度、视频 CDN 和完整视频转码
- 视频内容审核供应商接入
- 生成视频首帧的运营替换/管理能力
- 真实微信支付、支付宝支付回调验收
- 正式推广奖励、税务、结算和提现规则
- 推荐算法权重、专属客服 SLA
- 会员正式价格、自动续费和会员券生产规则
- PostgreSQL 并发抢券、会员续费压力测试
- 账号注销后优惠券、会员、视频和备份清理规则

## 8. 给 Mac Codex 的工作建议

1. 先阅读仓库根目录 `AGENTS.md`、`见面聊_PRD_v6_后端完整版.md`。
2. 继续使用 `codex/coupons-membership` 分支，不要直接在 `main` 修改。
3. 每个开发任务先写明目标、非目标、涉及模块、PRD/DESIGN/CONFIRM、验收标准、迁移和风险。
4. 所有数据库变化必须生成 Django migration。
5. 金额继续使用最小货币单位整数，禁止 Float。
6. 密钥、支付凭据、身份证、手机号、位置和令牌不得写入日志或 Git。
7. 修改接口后同步 OpenAPI、错误码、权限和幂等说明。
8. 修改后按第 5 节执行测试、迁移检查和文档检查。
