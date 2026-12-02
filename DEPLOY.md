# 公网部署指南

## 当前公网试玩

当前免费公网地址：

[https://b7b6113ceaa68d8c-223-65-111-215.serveousercontent.com/](https://b7b6113ceaa68d8c-223-65-111-215.serveousercontent.com/)

该地址使用 Serveo 免费隧道，本机 Flask 服务和 SSH 隧道必须保持运行。适合临时分享，不适合作为永久生产地址。

重新建立临时隧道：

```powershell
py server.py --host 127.0.0.1 --port 8000
ssh -R 80:127.0.0.1:8000 serveo.net
```

## Render 免费部署

项目已包含 `render.yaml`、`Dockerfile` 和 `/healthz` 健康检查。

1. 把项目上传到 GitHub。
2. 在 Render 选择 **New > Blueprint**。
3. 连接仓库，确认实例计划为 `free`。
4. 创建服务并等待 Docker 构建。
5. 使用 Render 分配的 `https://...onrender.com` 地址访问。

`render.yaml` 会生成 `POKE_DRAW_SECRET_KEY` 并设置 HTTPS Cookie。Render 免费 Web Service 的本地磁盘是临时的，不能保存玩家存档。

## 永久保存玩家数据

线上部署必须配置 PostgreSQL。应用会优先读取
`POKE_DRAW_DATABASE_URL`，也会兼容标准的 `DATABASE_URL`；未配置时才会退回本地 SQLite。

不要使用 Render 免费 PostgreSQL：它会在 30 天后到期，只适合测试。
长期免费方案推荐 Neon；Supabase 免费数据库也可用，但项目长期闲置后可能暂停，
恢复后数据通常仍然保留。

以 Neon 为例：

1. 在 Neon 创建免费 PostgreSQL 项目。
2. 复制带 SSL 参数的连接地址，例如
   `postgresql://user:password@host/database?sslmode=require`。
3. 打开 Render Web Service 的 **Environment**。
4. 新增 `POKE_DRAW_DATABASE_URL`，值填写连接地址。
5. 保存并重新部署。

部署后访问 `/healthz`，应看到：

```json
{"status":"ok","storage":"postgresql","persistent":true}
```

应用启动时会自动创建数据表，无需手动执行 SQL。此前放在 Render `/tmp`
中的存档在实例重启后无法恢复。

## 持久化部署

如需长期保存玩家数据，使用以下任一方案：

- Render 付费持久磁盘，挂载到 `/var/data`。
- Railway/Fly.io 等平台的持久卷。
- 自有 Linux 服务器。
- 配置 `POKE_DRAW_DATABASE_URL` 连接 PostgreSQL。

持久卷环境变量：

```text
POKE_DRAW_DB=/var/data/poke-draw.sqlite3
POKE_DRAW_SECRET_KEY=<至少 32 字节的随机值>
POKE_DRAW_SECURE_COOKIES=1
```

启动命令：

```text
gunicorn --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120 --access-logfile - --error-logfile - wsgi:app
```

SQLite 必须只运行一个 Gunicorn worker，可使用多个线程。平台健康检查填写 `/healthz`。

## Docker

```bash
docker build -t pokemon-card-packs .
docker volume create poke-draw-data
docker run -d \
  --name pokemon-card-packs \
  --restart unless-stopped \
  -p 127.0.0.1:8000:8000 \
  -v poke-draw-data:/var/data \
  -e POKE_DRAW_SECRET_KEY="$(openssl rand -hex 32)" \
  -e POKE_DRAW_DB=/var/data/poke-draw.sqlite3 \
  -e POKE_DRAW_SECURE_COOKIES=1 \
  pokemon-card-packs
```

使用 Nginx 或 Caddy 将域名反向代理到 `http://127.0.0.1:8000`，并传递 `Host`、`X-Forwarded-For` 和 `X-Forwarded-Proto` 请求头。

Caddy 示例：

```text
cards.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

## 备份

玩家数据保存在 SQLite 中：

```text
/var/data/poke-draw.sqlite3
```

WAL 模式还可能产生 `-wal` 和 `-shm` 文件。建议在低流量时使用 SQLite 在线备份命令，不要只复制正在写入的主文件。

## 上线检查

- `POKE_DRAW_SECRET_KEY` 已设置并长期稳定。
- 网站使用 HTTPS，且 `POKE_DRAW_SECURE_COOKIES=1`。
- 数据库目录已挂载持久卷。
- 只运行一个 Gunicorn worker。
- `/healthz` 返回 `{"status":"ok"}`。
- 两个浏览器访问时，存档互相隔离。
- 重新部署后，原有玩家数据仍能读取。
