# 潮汐观景通告增量检索访问管理

部署后，先从 `/routes` 核对开放的 HTTP 路径。服务默认绑定本地地址，Compose 也仅在环回地址发布端口。

- `SERVICE_ADMIN_KEY` 配置操作员令牌，允许发布和回滚。未配置时 HTTP 变更关闭。
- `SERVICE_ACCOUNTS` 是以读者令牌为键的 JSON 对象，每个值包含 `subject` 和 `roles`。授权判定由服务端读取，查询请求本身无法声明角色。
- `SERVICE_STATION_KEYS` 是以接驳站令牌为键、`station` 标识为值的 JSON 对象。`/api/relay/fetch`、`/api/relay/acknowledgements`、`/api/relay/readback` 只接受这里登记的接驳站令牌，协议细节见 [RELAY-SYNC.md](RELAY-SYNC.md)。
- 本机 CLI 直接打开数据文件，应由持有该文件操作权限的海岸景点信息值班员执行。`--subject` 和 `--role` 用于指定本机调用者身份。
- 目录状态与回执保存在数据目录。备份包括持久化文件和同版本的有效发布来源。
