# Neon 免费 PostgreSQL

Render 免费 PostgreSQL 只有 30 天有效期，不能作为长期存档方案。
当前应用支持 PostgreSQL，可用 Neon 免费数据库配合 Render 免费 Web Service：

```text
玩家浏览器 -> Render Flask 应用 -> Neon PostgreSQL
```

Render 重启只会清空临时 Web 容器，不会影响 Neon 中的数据。

## 使用本仓库的 Neon CLI 配置

在项目根目录执行：

```powershell
npm i -g neon@latest
neon login
neon init -y --org-id <ORG_ID> --project-id <PROJECT_ID> --branch production --services postgres
neon deploy
```

`neon deploy` 会把数据库连接地址写入 `.env.local`。本地执行 `npm start` 时，
应用会自动加载该文件；部署到 Render 等平台时，仍需把 `DATABASE_URL` 添加到
平台环境变量，不能上传 `.env.local`。如果同时提供 `DATABASE_URL_UNPOOLED`，
应用会把普通请求继续交给 pooled 地址，只在初始化数据表时使用 direct 地址。

## 1. 创建数据库

1. 打开 [Neon](https://neon.tech/) 并登录。
2. 创建 Project，区域建议选择新加坡或离 Render 服务较近的区域。
3. 创建完成后进入 **Connect** 或 **Connection Details**。
4. 开启 **Pooled connection**。
5. 复制完整连接地址，格式类似：

```text
postgresql://用户名:密码@主机-pooler.region.aws.neon.tech/neondb?sslmode=require
```

连接地址包含数据库密码，不要公开发送或截图。

## 2. 配置 Render

1. 打开 [Render Dashboard](https://dashboard.render.com/)。
2. 进入 `pokemon-card-packs` Web Service。
3. 打开 **Environment**。
4. 添加变量：

```text
POKE_DRAW_DATABASE_URL=完整的 Neon 连接地址
```

5. 保存后执行 **Manual Deploy -> Deploy latest commit**。

应用启动时会自动创建数据表，无需手动执行 SQL。

## 3. 验证

访问：

```text
https://pokemon-card-packs.onrender.com/healthz
```

正确结果：

```json
{"persistent":true,"status":"ok","storage":"postgresql"}
```

如果仍显示 `"storage":"sqlite"`，说明 Render 环境变量未保存、名称拼写错误，
或部署尚未完成。

## 免费限制

Neon 免费计划有存储和计算额度限制。计算资源闲置时会自动挂起以节省额度，
再次访问时会自动恢复；数据库中的数据不会因为 Render 重启而消失。

免费方案仍建议定期导出备份，并将数据库连接地址保存在安全位置。

此前保存在 Render `/tmp` 中的旧数据已经随临时磁盘销毁，无法恢复。
