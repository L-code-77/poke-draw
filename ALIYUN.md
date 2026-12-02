# 阿里云 ECS 部署

推荐架构：

```text
浏览器 -> Caddy(80/443) -> Flask 容器 -> SQLite 持久数据卷
```

该方案适合当前规模的同人抽卡网站。数据保存在 ECS 的 Docker 数据卷中，
重新构建或更新网站不会清空存档。需要多台服务器、自动扩容或更高数据库可靠性时，
再改用阿里云 RDS PostgreSQL。

## 1. 创建 ECS

建议配置：

- 地域：中国香港或新加坡，绑定域名通常不需要 ICP 备案。
- 镜像：Ubuntu 24.04 LTS。
- 规格：至少 2 vCPU、2 GiB 内存，1 GiB 构建镜像时可能内存不足。
- 系统盘：ESSD 40 GiB 或更高。
- 公网：分配固定公网 IP 或绑定弹性公网 IP。

安全组入方向规则：

| 端口 | 来源 | 用途 |
| --- | --- | --- |
| 22 | 你的公网 IP | SSH 管理 |
| 80 | 0.0.0.0/0 | HTTP 和证书申请 |
| 443 | 0.0.0.0/0 | HTTPS |

不需要向公网开放 `8000`，Caddy 会通过 Docker 内网访问 Flask。

如果选择中国大陆地域，域名通常必须先完成 ICP 备案；没有备案时可先用公网 IP
做测试，或选择中国香港地域。

## 2. 安装 Docker

登录服务器：

```bash
ssh root@服务器公网IP
```

安装 Docker、Compose 和 Git：

```bash
sudo apt update
sudo apt install -y git docker.io docker-compose-v2 openssl
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

执行 `usermod` 后退出 SSH 并重新登录，使 Docker 权限生效。

## 3. 下载项目

```bash
git clone https://github.com/L-code-77/poke-draw.git
cd poke-draw
```

## 4. 配置域名和密钥

创建配置文件：

```bash
cp .env.aliyun.example .env.aliyun
openssl rand -hex 32
```

将生成的随机值填入 `.env.aliyun` 的 `POKE_DRAW_SECRET_KEY`。

使用域名时：

```text
SITE_ADDRESS=cards.example.com
POKE_DRAW_SECURE_COOKIES=1
POKE_DRAW_PERSISTENT_STORAGE=1
```

在域名 DNS 中添加 `A` 记录，指向 ECS 公网 IP。Caddy 会自动申请 HTTPS 证书。

只用公网 IP 测试时：

```text
SITE_ADDRESS=:80
POKE_DRAW_SECURE_COOKIES=0
POKE_DRAW_PERSISTENT_STORAGE=1
```

此时访问 `http://服务器公网IP`。不要把 `POKE_DRAW_SECURE_COOKIES` 设置为 `1`，
否则浏览器不会在纯 HTTP 环境保存玩家 Cookie。

## 5. 启动网站

```bash
docker compose --env-file .env.aliyun -f docker-compose.aliyun.yml up -d --build
```

检查状态：

```bash
docker compose --env-file .env.aliyun -f docker-compose.aliyun.yml ps
curl http://127.0.0.1/healthz
```

使用持久数据卷时健康检查应包含：

```json
{"persistent":true,"status":"ok","storage":"sqlite"}
```

## 6. 更新网站

```bash
cd ~/poke-draw
git pull origin main
docker compose --env-file .env.aliyun -f docker-compose.aliyun.yml up -d --build
```

`poke-draw-data` 数据卷不会因重建容器被删除。

## 7. 备份

创建备份目录并在线备份 SQLite：

```bash
mkdir -p backups
docker compose --env-file .env.aliyun -f docker-compose.aliyun.yml \
  exec -T web python -c \
  "import sqlite3; src=sqlite3.connect('/var/data/poke-draw.sqlite3'); dst=sqlite3.connect('/var/data/poke-draw.backup.sqlite3'); src.backup(dst); dst.close(); src.close()"
docker compose --env-file .env.aliyun -f docker-compose.aliyun.yml \
  cp web:/var/data/poke-draw.backup.sqlite3 \
  "backups/poke-draw-$(date +%Y%m%d-%H%M%S).sqlite3"
```

建议使用阿里云快照或定时任务每天备份。

## 8. 改用 RDS PostgreSQL

单机规模扩大后，可创建阿里云 RDS PostgreSQL，并在 ECS 的 `.env.aliyun`
中配置：

```text
POKE_DRAW_DATABASE_URL=postgresql://账号:密码@RDS内网地址:5432/数据库名?sslmode=require
```

RDS 白名单必须允许 ECS 的 VPC 私网 IP。应用启动时会自动建表；配置完成后重新部署：

```bash
docker compose --env-file .env.aliyun -f docker-compose.aliyun.yml up -d --build
```

此时 `/healthz` 的 `storage` 会显示 `postgresql`，`persistent` 会显示 `true`。
