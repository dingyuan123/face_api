# ADR-0062：APK 发布托管和稳定下载链接

- 状态：已实施
- 日期：2026-12-24
- 决策人：项目负责人

## 背景

安卓安装包需要由服务端托管并生成可分发下载链接，不能把 APK 提交到 Git，也不能复用图片/视频媒体的尺寸和用途约束。

## 决策

- `[DESIGN]` 新增独立 `app_releases` 模块，保存 APK 版本、文件存储键、SHA-256、大小、启用状态和上传审计。
- `[DESIGN]` 管理员通过 `POST /admin/v1/app-releases/` 上传 APK，校验 `.apk` 扩展名、ZIP 结构和 `AndroidManifest.xml`。
- `[DESIGN]` 公开接口提供 latest、指定版本信息和稳定下载链接；下载响应使用 APK MIME 和附件头。
- `[DESIGN]` 文件保存在服务端 `app-releases/` 存储目录，数据库不保存文件本体；后续可替换为 OSS/COS 或 Nginx 直链。
- `[DESIGN]` 上传支持 `Idempotency-Key`，管理端修改启用状态和更新说明使用 `expected_version` 乐观锁。
- `[DESIGN]` `is_active=false` 的版本不进入 latest，但历史版本信息和下载链接保留。

## 影响

- 新增 `backend.appreleases` 应用、数据表、公开 API、管理端 API 和迁移。
- 生产环境需要持久化 `MEDIA_ROOT` 或切换安装包存储适配器。
- 下载链接公开可访问；如果后续需要登录、灰度或强制升级，应新增分发策略而不是修改 APK 文件内容。

## 风险与缓解

- `[CONFIRM]` APK 大文件下载流量和断点续传可由 Nginx/CDN 承担；当前 Django FileResponse 先满足基础托管。
- `[CONFIRM]` 下载次数、版本灰度、强制升级、签名证书校验和 AAB 分发尚未纳入本期。

## 验证

- `tests/test_app_releases.py` 覆盖上传、公开下载、幂等、非法 APK、停用版本和历史下载。
- 迁移检查、OpenAPI、pytest、Ruff 和 Django check 必须通过。
