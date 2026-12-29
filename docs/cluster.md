# NexusAI 双实例与云端演示

## 两种运行方式

| 组成 | 本机 Compose 叠加配置 | Render 免费演示配置 |
| --- | --- | --- |
| 入口 | Nginx 仅绑定回环地址，按最少连接分发 | 同源 HTTPS，FastAPI 提供 Vue 静态文件 |
| 后端 | 两个独立 API 容器 | 一个 Web 实例 |
| 推理 | BGE 编码与交叉编码重排 | BGE 编码与规则重排，节约内存 |
| 存储 | PostgreSQL 数据卷 | 免费 PostgreSQL 有到期时间 |
| 共享状态 | 限流 Redis 与可淘汰向量缓存分离 | 免费 Key Value 只存限流与在线快照，向量缓存留在进程内 |

两种配置默认均不需要外部生成服务。云端模板没有写入付费模型密钥，模型对话走离线演示，知识检索和本地统计工具独立运行。免费镜像没有下载交叉编码模型，实验室会显示规则重排提示，不能把完整模型的历史评测当作这个镜像的实时效果。

## 本机双实例

需要 Docker Compose v2 和可下载模型的网络。在仓库根目录运行以下命令，首次构建需下载两个模型。

```sh
python deploy/init.py
docker compose --env-file .env.docker --env-file .env.cluster -f compose.yaml -f compose.cluster.yaml config --quiet
docker compose --env-file .env.docker --env-file .env.cluster -f compose.yaml -f compose.cluster.yaml up -d --build --wait
python deploy/monitor.py --watch
```

默认地址为 http://127.0.0.1:8080 。如更改了端口，监控命令加 --url 指定本机地址。初始化脚本仅在缺少文件时生成随机值。两个环境文件均被 Git 忽略。与基础 Compose 使用同一个项目和数据卷，切换模式会重新创建相关容器，签名密钥改变后需要重新登录。

停止服务并保留数据卷。

```sh
docker compose --env-file .env.docker --env-file .env.cluster -f compose.yaml -f compose.cluster.yaml down
```

## 一次请求如何跨实例处理

1. 两个进程共用 SESSION_SECRET 和用户表。登录后浏览器带回签名 Cookie，任一实例都核对 JWT 以及数据库中的当前会话编号。退出会清空该编号，随后请求在另一实例也会失效。
2. 登录与注册共用 AUTH_PER_MINUTE。上传、检索、聊天与智能体任务共用 WORK_PER_MINUTE。每次请求用 Redis 服务器时间和原子脚本清理 60 秒前的记录、检查余量、登记请求。超额返回 429 和 Retry-After。分钟额度按请求尝试统计，包含随后校验失败或本地并发已满的请求。
3. MAX_ACTIVE_WORK 仍单独保护每个进程，流式请求完成或取消才释放。双实例默认上限合计 8 个在途工作请求，不保证平均分配。控制库不可用时工作和登录停止接收，健康检查返回 503。向量缓存故障时允许本地计算。
4. PostgreSQL 事务级咨询锁串行化首次建表。并发首次建索引时允许重复编码，写入前对文档行加锁并复查，删除采用相同锁顺序。多次并发修改同一对话仍需调用方串行化。
5. 每个进程每 5 秒上报一次统计，快照 20 秒后过期。GET /api/metrics 需要独立的 METRICS_TOKEN 作为 Bearer 令牌。命令行只显示进程随机标识、活跃请求、样本数、P95、限流、5xx 和未完成次数。P95 使用各进程最近 256 条已完成工作请求，不能对各实例 P95 求平均来推算全局 P95。

快照有延迟，重启会重置计数，Redis 数据丢失也会重置窗口。此配置提供实时监控，未接入持久化时序库或外部告警。双进程共享一台主机和单个数据库，无法抵御整台主机宕机。

## 免费云端配置与验收

仓库根目录的 render.yaml 仅声明 free 资源，且关闭自动部署。使用前核对 [免费套餐限制](https://render.com/docs/free) 与 [Blueprint 规范](https://render.com/docs/blueprint-spec)。Render 免费 Web 服务不能横向扩展，空闲后会休眠。免费 PostgreSQL 在创建 30 天后到期，免费 Key Value 重启会丢失状态。只使用虚构材料。若现有工作区超出免费数量、要求付费升级或存在额外计费风险，停止创建。

1. 在已授权的 Render 工作区预览此仓库的 Blueprint。只接受一个免费 Web、一个免费 PostgreSQL 和一个免费 Key Value。数据库和控制库的外部 IP 白名单留空。不要上传本机环境文件。
2. 使用平台提供的 RENDER_EXTERNAL_HOSTNAME。公开模式限定主机名，校验写请求来源并设置 Secure Cookie。SESSION_SECRET、METRICS_TOKEN、REGISTRATION_CODE 分别随机生成。仅把注册邀请码私下提供给体验者。不要将监控令牌或会话密钥放入前端、截图或仓库。
3. 检查 /api/health，成功注册后上传小型测试文档、进行检索、运行本地统计任务、退出并验证旧会话失效。用私密环境变量设置 METRICS_TOKEN 后运行 python deploy/monitor.py --url https://你的服务域名。监控不可用、内存不足或重启时先暂停服务排查，不自动升级。
4. 到期前按需导出测试数据，结束演示时删除不再使用的资源。

## 验证边界

deploy/check_cluster.py 只用于可丢弃的本机 PostgreSQL 和 Redis。准备空白测试库，在隔离进程设置 DATABASE_URL、REDIS_URL 与 NEXUS_DISPOSABLE_TEST=1，运行 python deploy/check_cluster.py 。会启动两个本地进程并创建测试账号，使用 18091、18092 端口。它直接验证两个后端，不覆盖 Docker 构建、云端负载均衡或真实 TLS 链路。
