# 接驳站栈道名单同步协议

接驳站（relay station）从海湾通告目录检索各湾口的栈道名单。目录换版后，服务端开具更正单，
接驳站用收妥回执确认；协议保证重连安全、迟到更正不覆盖新版、部分回执不丢撤下通告。

## 角色与分区

- **目录服务**：唯一事实来源，保存版本化发布（revision）与每个接驳站已收妥的湾口游标。
- **接驳站**：以 `station` 标识的客户端，各自持久化一份按湾口分区的完整栈道名单。
- **湾口（bay）**：通告行的 `area` 字段；没有 `area` 的行归入 `unassigned`，不会被静默丢弃。
- **名单 manifest**：对某个湾口当前完整名单（按行 `id` 排序后的规范 JSON）计算的内容哈希，
  用于"查法不变，站内名单对得上新版检索结果"的对账。

每个更正单条目都携带该湾口的**完整当前名单**（撤光时为空名单墓碑 `withdrawn: true`），
因此只补已知差额会漏掉的撤下通告，在这里被整名单替换天然覆盖；而服务端只重发实际变化的湾口，
仍在接客的湾口不会被重新清点。

## 接口（均为 POST，需接驳站令牌）

| 路径 | 作用 |
| --- | --- |
| `/api/relay/fetch` | 服务端裁定重核范围并开具更正单 |
| `/api/relay/acknowledgements` | 接驳站回传收妥回执，推进湾口游标 |
| `/api/relay/readback` | 接驳站回读站内名单，服务端按当前版对账 |

### 1. 领更正单 `fetch`

请求：`{"station", "order_id", "bays"?: [...]}`。

- 服务端比对该站每个湾口已收妥游标与当前版，把版本或 manifest 不一致的湾口列入 `recheck_scope`，
  并在 `corrections` 中给出这些湾口的完整名单与 manifest。**重核范围由服务端裁定**。
- `(station, order_id)` 持久化。断线后用同一 `order_id` 重试，原样返回同一张更正单，**只生效一次**；
  同号但不同请求体返回 409 `order-id-in-use`。
- `bays` 可把重核限定在指定湾口；未知湾口返回 404 `unknown-bay`。

### 2. 收妥回执 `acknowledgements`

请求：`{"station", "order_id", "operation_id", "receipts": [{bay, revision, manifest}]}`。

- 回执可以是更正单的**子集**（部分湾口先回）。服务端只推进这些湾口，其余湾口进入 `pending_bays`，
  下一次 `fetch` 自动重发，不影响其他仍在接客的湾口。
- `operation_id` 幂等：同号同体重放返回原结果；同号不同体返回 409 `operation-id-in-use`。
- 回执的 `revision`/`manifest` 与更正单不符返回 `stale-correction`；站内已有更新游标时返回
  `newer-roster-acknowledged`。**迟到的更正记录无法盖掉已收妥的新版**，游标不会回退。
- 向未开具过的更正单回执返回 404 `unknown-order`。

### 3. 回读对账 `readback`

请求：`{"station", "observed": [{bay, revision, manifest}]}`。

服务端按当前版逐湾核对，返回 `state`（`roster-current` / `roster-drift`）、`matched`、`drift`、
`missing_bays` 与下一轮 `recheck_scope`。接驳站在每次同步应用更正后回读，确认站内名单与新版检索结果一致。

## 持久化与并发

同步状态与目录共用一个 SQLite（WAL）库，新增 `relay_cursors`、`relay_orders`、`relay_acks` 三张表，
写入走 `BEGIN IMMEDIATE` 事务。同一 `order_id` 的并发 `fetch` 只会落一张更正单；进程重启后游标与单据仍在。

接驳站本地另有独立状态库（`relay_roster`、`relay_journal`、`relay_ack_log`），应用更正按湾口整名单
原子替换，并在写入前校验 manifest，损坏的更正不会落到站内名单。

## 授权

- `SERVICE_STATION_KEYS` 是 JSON 对象，键为接驳站令牌、值为 `station` 标识。
- 三个 `/api/relay/*` 接口只接受接驳站令牌；普通读者令牌或无凭据返回 403 `station-required`。
- 发布与回滚仍只接受 `SERVICE_ADMIN_KEY` 操作员令牌。

## 命令行演练

```sh
PYTHONPATH=src python3 -m tide_visits --db var/catalog.sqlite seed
PYTHONPATH=src python3 -m tide_visits --db var/catalog.sqlite relay station-east
PYTHONPATH=src python3 -m tide_visits --db var/catalog.sqlite publish sample_data/amendment.json
PYTHONPATH=src python3 -m tide_visits --db var/catalog.sqlite relay station-east
```

对接已部署服务时改用 HTTP 传输：

```sh
python3 -m tide_visits --db var/catalog.sqlite relay station-east \
  --origin http://127.0.0.1:18208 --token "$STATION_TOKEN"
```
