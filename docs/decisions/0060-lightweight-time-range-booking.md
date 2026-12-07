# ADR 0060：轻量化时间区间预约与服务者接单开关

- 状态：Accepted
- 日期：2026-12-03
- 范围：预约下单、服务者接单开关、旧版小时排期兼容和未来可约/不可约时间预留

## 背景

原预约流程要求服务者维护小时级 `schedule_slots`，用户选择起始时段，服务时长超过一小时时还要锁定连续多个时段。该模式数据库写入量大、服务者维护复杂，用户下单流程也要求理解排期日历。

产品确认改为：用户选择开始时间和预约时长，服务者只控制是否接受新预约。

## 决策

- `[DESIGN]` 新订单使用 `scheduled_start_at/scheduled_end_at/duration_minutes` 保存时间区间，不再创建 `schedule_slots` 或 `order_schedule_slots`。
- `[DESIGN]` 订单报价和下单请求支持 `start_at + duration_minutes`，保留 `slot_id/expected_slot_version` 作为历史订单兼容路径。
- `[DESIGN]` 服务者资料新增 `accept_orders` 接单开关；关闭后只阻止新预约，不影响已有订单和售后。
- `[DESIGN]` 新订单创建在同一事务内锁定服务者用户并检查有效订单时间区间重叠，避免同一服务者被重复预约。
- `[DESIGN]` 新订单仍按小时价格计算，预约时长必须是 60 分钟倍数；时长上限继续使用现有配置。
- `[DESIGN]` 旧版 `schedule_slots`、`provider_schedule_rules`、`schedule_overrides` 和 `order_schedule_slots` 保留用于历史订单读取和兼容，不再作为新版下单入口。
- `[DESIGN]` 服务者资料预留 `availability_mode` 和 `availability_overrides` 字段，用于未来可约/不可约时间段；本期不消费这些字段，也不改变下单校验。

## 影响

- 用户下单只需选择开始时间和时长，不再选择多个时段。
- 服务者只需开启或关闭接单，不维护精细排期。
- 数据库不再为新订单生成小时级时段关联，降低排期和预约写入压力。
- 时间区间冲突由订单服务统一处理；并发实现必须继续依赖事务锁和后续 PostgreSQL 区间约束增强。

## 待确认

- `[CONFIRM]` 预约时长允许的最小值、最大值和粒度。
- `[CONFIRM]` 待支付订单超时时间和待接单订单占用时间策略。
- `[CONFIRM]` 未来可约/不可约时间段的具体数据结构和优先级。
- `[CONFIRM]` 是否保留旧版排期接口给服务者过渡使用。

## 验证

- `tests/test_time_range_booking.py` 覆盖开始时间/时长、预约重叠和接单开关。
- `tests/test_booking_flow.py` 继续覆盖旧版时段预约、支付和履约兼容路径。
