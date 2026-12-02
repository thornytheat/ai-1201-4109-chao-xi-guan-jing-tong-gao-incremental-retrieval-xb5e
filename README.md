> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 潮汐观景通告增量检索

海岸景点信息值班员维护观景栈道预约通告，生成附修订游标的观景开放索引页。先验证通告修订、海湾范围和签核时间，再生成观景通告索引。

## 快速运行

在工程根目录执行以下命令。Python 使用 3.11，运行只需要标准库。

```sh
PYTHONPATH=src python3 -m tide_visits demo
PYTHONPATH=src python3 -m tide_visits seed
PYTHONPATH=src python3 -m tide_visits request sample_data/request.json
PYTHONPATH=src python3 -m unittest
```

`demo` 单次输出正常请求、增量变更、异常结果和回滚结果，使用临时目录。演示查询为 `tide path`。观景通告撤下或有效期异常时，目录等待发布。

容器启动后可查看服务状态及当前发布版。

```sh
docker compose up -d --build
curl -sf http://127.0.0.1:18208/healthz
curl -sf http://127.0.0.1:18208/routes
curl -sf http://127.0.0.1:18208/api/bays/notices \
  -H 'Content-Type: application/json' --data-binary @sample_data/request.json
```

`seed`、`request`、`publish`、`rollback`、`health`、`routes`、`serve` 可通过 `python3 -m tide_visits --help` 查看。`--db` 指定持久化位置，默认 `var/catalog.sqlite`。Compose 数据存放在命名卷中，重建服务容器后仍有效。支持具备 pytest 的环境直接执行 `pytest -q`。

## 使用说明

- [接口、数据和发布约定](docs/SPEC.md)
- [接驳站栈道名单同步协议](docs/RELAY-SYNC.md)
- [业务模块与边界操作](docs/DEPTH.md)
- [实际演练步骤](docs/OPERATIONS.md)
- [维护时的隐私与权限约定](docs/ACCESS.md)
