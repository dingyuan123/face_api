# 宝塔面板部署指南

本文适用于将见面聊后端部署到宝塔 Linux 服务器。示例项目目录为 `/www/wwwroot/faceTo_api`，API 内部监听 `127.0.0.1:8000`，由 Nginx 反向代理 HTTPS 域名。

## 1. 服务器准备

在宝塔安装并确认以下组件：

- Python 3.12 项目环境
- PostgreSQL 16 或兼容版本
- Redis 7.x
- Nginx
- FFmpeg

FFmpeg 用于动态视频 faststart 无损重封装和首帧海报生成：

```bash
ffmpeg -version
```

如果使用自编译路径，稍后在 `.env` 设置 `MOMENT_VIDEO_FFMPEG_PATH`。

## 2. 创建项目目录和 Python 环境

```bash
cd /www/wwwroot
git clone https://github.com/dingyuan123/face_api.git faceTo_api
cd /www/wwwroot/faceTo_api
python3.12 -m venv .venv
/www/wwwroot/faceTo_api/.venv/bin/python -m pip install --upgrade pip
/www/wwwroot/faceTo_api/.venv/bin/python -m pip install -r requirements.txt
```

如果是已有项目更新代码：

```bash
cd /www/wwwroot/faceTo_api
git fetch --all --prune
git checkout main
git pull --ff-only
/www/wwwroot/faceTo_api/.venv/bin/python -m pip install -r requirements.txt
```

## 3. 创建 PostgreSQL 数据库

创建专用数据库和账号，例如：

```sql
CREATE ROLE jianmianliao LOGIN PASSWORD '替换为强密码';
CREATE DATABASE jianmianliao OWNER jianmianliao;
```

不要使用 root 账号连接业务数据库。

## 4. 配置生产环境变量

复制示例配置后修改：

```bash
cd /www/wwwroot/faceTo_api
cp .env.example .env
```

生产环境至少需要正确配置：

```env
DJANGO_ENV=production
DJANGO_SETTINGS_MODULE=backend.config.settings.prod
DJANGO_SECRET_KEY=生产随机密钥
DJANGO_ALLOWED_HOSTS=你的域名
DJANGO_CSRF_TRUSTED_ORIGINS=https://你的域名
CORS_ALLOW_ALL_ORIGINS=false
CORS_ALLOWED_ORIGINS=https://你的域名

POSTGRES_DB=jianmianliao
POSTGRES_USER=jianmianliao
POSTGRES_PASSWORD=数据库强密码
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=5432

REDIS_URL=redis://127.0.0.1:6379/0
CELERY_BROKER_URL=redis://127.0.0.1:6379/1
CELERY_RESULT_BACKEND=redis://127.0.0.1:6379/2

AUTH_TOKEN_SIGNING_KEY=独立生产密钥
PHONE_HASH_KEY=独立生产密钥
IDENTITY_ENCRYPTION_KEY=独立生产密钥
LOCATION_ENCRYPTION_KEY=独立生产密钥
LOCATION_SELECTION_SIGNING_KEY=独立生产密钥
MEDIA_URL_SIGNING_KEY=独立生产密钥
MEDIA_URL_SIGNING_KEY_VERSION=v1

SMS_MOCK_ENABLED=false
IDENTITY_MOCK_ENABLED=false
ENABLE_DEV_PASSWORD_LOGIN=false
ENABLE_DEV_WALLET_TOPUP=false

PAYMENT_MODE=REAL
PAYMENT_GATEWAY_MODE=REAL
PAYOUT_MODE=REAL
PAYOUT_VERIFICATION_MODE=REAL
WITHDRAWAL_MIN_AMOUNT_MINOR=1000
```

微信登录、Apple 登录、微信支付、支付宝支付按已申请的生产资料填写；生产支付还必须配置：

```env
WECHAT_PAY_MCH_ID=
WECHAT_PAY_APP_ID=
WECHAT_PAY_API_V3_KEY=
WECHAT_PAY_MERCHANT_SERIAL_NO=
WECHAT_PAY_PRIVATE_KEY=
WECHAT_PAY_PLATFORM_PUBLIC_KEY=
WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID=
WECHAT_PAY_NOTIFY_URL=https://你的域名/api/v1/payments/wechat/notify/

ALIPAY_APP_ID=
ALIPAY_PRIVATE_KEY=
ALIPAY_PUBLIC_KEY=
ALIPAY_NOTIFY_URL=https://你的域名/api/v1/payments/alipay/notify/
```

视频配置：

```env
MOMENT_VIDEO_MAX_UPLOAD_BYTES=209715200
MOMENT_VIDEO_MAX_DURATION_SECONDS=60
MOMENT_VIDEO_FFMPEG_PATH=/usr/bin/ffmpeg
MOMENT_VIDEO_REMUX_TIMEOUT_SECONDS=120
MOMENT_VIDEO_POSTER_CAPTURE_SECONDS=1
MEDIA_DISPLAY_URL_TTL_SECONDS=600
MOMENT_VIDEO_DISPLAY_URL_TTL_SECONDS=1800
```

`.env`、密钥和数据库密码不得提交 Git。

## 5. 初始化数据库

```bash
cd /www/wwwroot/faceTo_api
export DJANGO_ENV=production
export DJANGO_SETTINGS_MODULE=backend.config.settings.prod

/www/wwwroot/faceTo_api/.venv/bin/python manage.py check --deploy
/www/wwwroot/faceTo_api/.venv/bin/python manage.py migrate --noinput
```

建议执行历史数据检查：

```bash
/www/wwwroot/faceTo_api/.venv/bin/python manage.py rebuild_service_sold_counts --dry-run
/www/wwwroot/faceTo_api/.venv/bin/python manage.py rebuild_service_sold_counts
/www/wwwroot/faceTo_api/.venv/bin/python manage.py backfill_video_posters
```

## 6. 创建管理员

```bash
/www/wwwroot/faceTo_api/.venv/bin/python manage.py create_admin_user \
  --phone 13800000000 \
  --password '替换为至少12位的强密码'
```

管理后台登录接口为：

```text
POST /admin/v1/auth/login/
```

## 7. 配置 API 启动进程

不要使用 `manage.py runserver`。HTTP 和 WebSocket 必须使用 Daphne/ASGI。

建议创建 `/www/wwwroot/faceTo_api/start-api.sh`：

```bash
#!/bin/bash
set -e
cd /www/wwwroot/faceTo_api
export DJANGO_ENV=production
export DJANGO_SETTINGS_MODULE=backend.config.settings.prod
exec /www/wwwroot/faceTo_api/.venv/bin/python -m daphne -b 127.0.0.1 -p 8000 backend.config.asgi:application
```

然后在宝塔 Python 项目中将启动命令设置为：

```bash
/bin/bash /www/wwwroot/faceTo_api/start-api.sh
```

## 8. 配置 Celery

在宝塔协同任务或 Supervisor 中分别启动：

Worker：

```bash
cd /www/wwwroot/faceTo_api
export DJANGO_ENV=production
export DJANGO_SETTINGS_MODULE=backend.config.settings.prod
/www/wwwroot/faceTo_api/.venv/bin/python -m celery -A backend.config worker --pool=solo --loglevel=INFO
```

Beat：

```bash
cd /www/wwwroot/faceTo_api
export DJANGO_ENV=production
export DJANGO_SETTINGS_MODULE=backend.config.settings.prod
/www/wwwroot/faceTo_api/.venv/bin/python -m celery -A backend.config beat --loglevel=INFO
```

Linux 服务器不要使用 `.venv/Scripts/celery.exe`。

## 9. 配置 Nginx

网站反向代理到 `127.0.0.1:8000`。在 Nginx 的 `http {}` 中添加：

```nginx
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}
```

媒体请求建议单独配置，避免图片、视频被普通代理缓存或丢弃 HTTP Range：

```nginx
location /api/v1/media/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;

    proxy_set_header Range $http_range;
    proxy_force_ranges on;
    proxy_buffering off;
    proxy_request_buffering off;
    proxy_set_header Accept-Encoding "";

    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Host $host;
}
```

网站的 `location /` 使用：

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_read_timeout 300s;
    proxy_send_timeout 300s;

    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

检查并重载：

```bash
nginx -t
nginx -s reload
```

WebSocket 必须返回 `101 Switching Protocols`，否则先检查 Upgrade 头和 Daphne 进程。

### 媒体地址返回 200 而不是 206

现象：视频地址通过正式域名返回 `200` 和全量文件，iOS 无法起播；直接访问 Daphne 并携带 `X-Forwarded-Proto: https` 时返回 `206`。

原因：后端 Range 处理正常，但宝塔 Nginx 没有把 Range 请求正确转发或直接缓存了媒体响应。

处理：

1. 使用上面的 `/api/v1/media/` 专用代理配置。
2. 增加 `proxy_set_header Range $http_range`、`proxy_force_ranges on`、`proxy_buffering off`。
3. 执行 `nginx -t && nginx -s reload`。
4. 如果绕过本机 Nginx 后返回 `206`，但经过 Cloudflare 仍返回 `200`，继续检查 Cloudflare Tunnel、缓存规则或切换 OSS/CDN。

验收命令：

```bash
curl -i -H "Range: bytes=0-1023" \
  "https://你的域名/api/v1/media/display/<media_id>?expires=...&key_version=...&signature=..."
```

必须返回 `206 Partial Content` 和 `Content-Range: bytes 0-1023/<文件大小>`。

## 10. 验收清单

- `GET /api/v1/health/ready/` 返回 `200`
- `GET /api/v1/docs/` 可以打开 Swagger
- `GET /api/v1/schema/` 可以下载 OpenAPI
- HTTPS 媒体 `display_url` 和 `poster_url` 可以加载
- 视频媒体 Range 请求返回 `206 Partial Content`
- 视频上传成功，视频响应包含 `poster_url`
- 视频动态发布进入 `PENDING`，管理员审核后才公开
- WebSocket `/ws/messages/` 握手返回 `101`
- Celery Worker 和 Beat 正常运行
- PostgreSQL、Redis、媒体目录已纳入备份

## 11. 回滚

更新前保存数据库备份和 `MEDIA_ROOT`。出现问题时：

1. 停止 API、Celery Worker、Beat。
2. 回退 Git 代码到上一个稳定提交。
3. 恢复数据库备份。
4. 重新安装依赖。
5. 执行 `migrate` 前先检查迁移计划。
6. 启动 API、Worker、Beat 并检查健康接口。
