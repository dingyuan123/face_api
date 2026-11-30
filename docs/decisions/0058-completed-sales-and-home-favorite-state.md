# 0058. 完成订单销量与首页收藏状态

## 状态

Accepted（2026-11-27）

## 背景

订单完成后 `provider_services.sold_count` 没有维护，首页服务者卡片也没有返回当前用户是否已收藏服务者，导致前端无法正确展示累计销量和收藏状态。

## 决策

- `[PRD]` 订单首次进入已完成状态时，对应服务 `sold_count` 加 1，统计累计完成销售量。
- `[DESIGN]` 订单后续退款不回退累计完成销量；服务删除或订单丢失服务引用时不伪造历史销量。
- `[DESIGN]` 提供 `rebuild_service_sold_counts` 管理命令，按已完成订单幂等回填历史服务销量。
- `[PRD]` 首页服务者卡片的收藏状态指服务者收藏，响应使用 `viewer_state.is_favorited`；未登录用户返回 `false`。
- `[DESIGN]` 首页列表批量读取收藏关系，避免按卡片逐条查询数据库。

## 后果

- 订单完成事务需要同步维护服务销量，历史数据通过管理命令修复。
- 前端首页卡片直接读取 `viewer_state.is_favorited`；动态点赞继续使用既有 `viewer_state.is_liked`。
