# 业务接口与发布契约

`POST /assign` 接收对象。`text` 为查询内容，`context` 包含业务参数，`limit` 限制返回条数。
`session` 与正整数 `turn` 必须一起出现。只有运营角色可以显式回放 `at`。时间为 UTC Unix 秒，区间左闭右开。
请求中的角色字段不参与授权。HTTP 角色由凭证分配，CLI 的 `--role` 由已获本地数据库访问权限的操作员传入。

### 连续追问（会话接续）

同一 `session` 内按 `turn` 顺序追问时，服务只接续同一凭证下「上一问（`turn-1`）已出牌」的结果：

- `context.walked_minutes`（可选，0–120）表示旅客沿上一张牌已走的分钟数；缺省按上一张牌签发时间与请求 `at` 的差估算，并以上一张牌全程时长封顶。
- 裁决在「当前牌剩余路程」与「备选牌全程路程」之间比较：只有备选全程严格更短才换牌；相等或更长则保留当前牌，避免旅客折返。被规则撤下的上一张牌对新答复立即失效，按 `prior-sign-withdrawn` 改派或转人工。
- 跳问（缺少 `turn-1` 的已出牌锚点）从本问重新判断；重试已答过的同一 `turn` 幂等返回原回执，不重复派牌并保留接续位置；转人工的一问不产生可接续锚点。
- 每条 `/assign` 回执与 `/assign/inspect` 诊断都带 `continuation` 块（`decision`、`previous_sign`、`reason_code`、`walked_minutes`、`remaining_minutes`、`switched`、`explanation`），换牌/保留缘由写入其中。

`GET /healthz` 返回健康状态和当前发布游标。`GET /routes` 列出所有路由。
`POST /assign/batch` 接收最多 30 个无会话请求，返回逐条结果与汇总。
`POST /assign/inspect` 返回查询归一、来源、许可过滤、召回和排序的统计，需要运营角色。

## 发布与回滚

`POST /publications` 需要 `expected_cursor`、`effective` 和 `patch`。
`records` 用于全量档案，`changes` 接收包含 `action`、`id`、`at` 的记录级事件。`upsert` 另带 `record`。
档案记录需要 `id`、`label`，可带 `begin`、`until`、`updated`、`text`、`tags`、`roles` 与 `meta`。
发布游标单调递增。SQLite 事务并发比较当前游标。冲突返回 409，运营员可查看 `GET /versions` 后重提。
回滚请求提供 `expected_cursor`、`generation`、`effective`。回滚产生新游标，保留中间发布历史。
回执包含游标、来源摘要、原因码、匹配证据和实际业务行动。需要转人工时 `status` 为 `manual-review`。

## 身份与部署

`OPERATOR_KEY` 提供运营密钥。`READER_KEYS` 为 JSON 对象，键是读取密钥，值形如 `{"id":"reader-01","roles":["membership"]}`。
`--sample` 会加载演示角色和固定时钟，供本机操作。服务接收最大 512 KB 的请求体。持久化文件启用 SQLite WAL。
具体的档案字段、查询、变更与业务状态可以查看本工程自带的数据文件。
