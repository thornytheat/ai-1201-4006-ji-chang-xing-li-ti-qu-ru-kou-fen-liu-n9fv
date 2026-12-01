> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 机场行李提取入口分流

机场进港行李协调员处理抵达大厅的运带指引曝光与错误回执。服务产出稳定或实验引导牌分派及熔断依据。
[请求与发布契约](docs/SPEC.md) · [规则和退化场景](docs/DEPTH.md)

## 本地演示

```sh
PYTHONPATH=src python3 -m beltpilot.cli demo
python3 -m unittest
```

演示在临时数据库中执行正常决策、业务变更、退化决策与回滚。`diagnostics` 包含来源版本、过滤原因和排序证据。

## HTTP 服务

```sh
docker compose up -d --build --wait
curl http://127.0.0.1:18215/healthz
curl http://127.0.0.1:18215/routes
```

Compose 使用固定时钟的演示档案，端口只绑定本机。演示请求和变更数据位于 `sample_data/terminal_signs.json`。
决策端点是 `POST /assign`。在本地演示中可用 `Authorization: Bearer field-demo-local`。
接入真实数据时直接启动 `python3 -m beltpilot.api --db state/decisions.sqlite`，通过环境变量配置运营端与读取端身份，按《请求与发布契约》导入档案。

### 连续追问与换牌裁决

进港分流入口支持同一会话内的多轮追问：`session` 与正整数 `turn` 一起提交，`context.walked_minutes` 可上报旅客沿上一张牌已走的分钟数。服务只接续同一凭证下上一问已出的牌，按「当前牌剩余路程 vs 备选全程路程」裁决是否换牌——新路线全程更近但旅客已走一段时不轻易换牌，回执 `continuation.explanation` 写明缘由；规则更新撤下的牌对下一答复立即失效；跳问从本问重判，重试同一 `turn` 取回原回执且不重复派牌。

```sh
curl -s http://127.0.0.1:18215/assign -H 'Authorization: Bearer field-demo-local' \
  -H 'Content-Type: application/json' \
  -d '{"text":"domestic luggage","session":"desk-01","turn":1,"context":{"segments":["domestic"],"language":"en","channel":"display"}}'
```

## 连续操作

`cli seed` 写入初始示例，`cli publish FILE` 发布增量，`cli versions` 查看切换历史。
`cli assign FILE` 执行在线决策，`cli inspect FILE` 查看分模块证据，`cli rollback FILE` 恢复历史快照。
`FILE` 支持 `-` 作为标准输入。CLI 命令通过 `PYTHONPATH=src python3 -m beltpilot.cli` 调用。
