# 潮汐观景通告增量检索运行演练

当海岸景点信息值班员验证一次变更时，先用命令行运行 `PYTHONPATH=src python3 -m tide_visits demo`，核对初始回执和异常回执的 `release` 与 `state`。正常请求为 `tide path`。观景通告撤下或有效期异常时，目录等待发布。

随后启动容器并调用 `/api/bays/notices`。用样例请求确认当前版本和 `boardwalk_notice`，再用管理员凭据发布 `sample_data/amendment.json`。正常场景返回 `notice-current`。样例事故后预期状态为 `await-updated-notice`，恢复请求预期为 `notice-current`。

完成时，检查正常与事故状态的原因和观测版本都能对账。重新启动同一数据目录，确认服务继续读取最后版本。遇到 409 时先读取 `/healthz`，审查操作的版本与标识再决定重试。
