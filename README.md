# 宝可梦卡包抽卡

一个以 52poke 百科数据为基础的宝可梦卡包抽取与收藏应用。项目包含服务端抽卡结算、玩家存档、地区/属性/主题卡包、动态稀有度、异色与闪光卡面、活动赠送记录，以及 96 个超级进化与 33 个超极巨化形态。

> 非官方同人项目，与 Nintendo、Creatures、GAME FREAK 或 52poke 无隶属关系。宝可梦名称、图片及相关素材的权利归各自权利人所有。

## 公网试玩

当前免费公网地址：

**[https://pokemon-card-packs.onrender.com/](https://pokemon-card-packs.onrender.com/)**

该地址由 Render 免费 Docker Web Service 提供，GitHub `main` 分支更新后会自动重新部署。免费实例在长时间无访问时可能进入冷启动状态。

## 功能

- 40 个卡包定义：基础包、每日补给、9 个地区包、18 个属性包、3 个进阶包和 8 个主题/活动包。
- 新玩家只有基础包；升级和每五分钟轮换的免费补给站会发放其他卡包。
- 卡片按进化阶段和长尾概率生成等级，再随机生成六项个体值、努力值、性格、特性、异色和闪光卡面。
- 除固定活动赠送的独立 `EVENT` 分类外，所有卡牌的稀有度都在抽取时由最终潜力分直接决定；Mega 加 10 分、请假王家族减 5 分，潜力分之后不再强制改档。
- 传说与幻兽不保存固定最终稀有度；卡池只保存等级/EV 模板，每次抽取重新生成 4V-6V 样本并计算公式评级。
- 传说、幻兽、活动赠送、异色图和丰富卡牌详情均使用已抓取数据。
- 96 个 Mega 形态拥有独立属性、特性、种族值和官方绘图，并自动进入对应卡池。
- 33 个超极巨化形态拥有 52poke 官方立绘、真实异色图、超极巨招式和专属 SSR+ 卡包。
- 每只宝可梦按 52poke“形象”图库生成可用的世代/游戏版本立绘卡；没有图片的世代不会生成卡片，HOME 图统一标记为跨世代。
- 支持逐张翻牌、高稀有度演出与 SSR 以上专属音效、XR/PR 延迟抖动揭晓、个体值与最终能力值双六维图、卡内收藏按钮、异色/闪光筛选和音效。
- 玩家库存、经验、收藏、保底和抽卡记录保存在服务端数据库中；线上推荐 PostgreSQL，本地可使用 SQLite。

## 数据概览

| 数据 | 数量 |
| --- | ---: |
| 物种与形态记录 | 1211 |
| 基础物种 | 1025 |
| Mega 形态 | 96 |
| 超极巨化形态 | 33 |
| 52poke 世代立绘变体 | 8766 |
| 可抽取卡池主体 | 11760 |
| 活动赠送/活动遭遇 | 1416 |
| 固定活动赠送卡 | 1119 |
| 普通绘图 | 1211 |
| 真实异色绘图 | 1211 |

小智的皮卡丘按初始帽、丰缘帽、神奥帽、合众帽、卡洛斯帽、阿罗拉帽、电影帽和世界帽拆成 8 张独立活动卡，并使用 52poke 对应官方原画。超级花叶蒂使用 52poke 的真实 `Spr_9l_0670M_s.png` 异色素材；超极巨化使用同一来源的 HOME G-Max 普通与异色立绘。

所有数据与绘图来源：

- [52poke 全国图鉴](https://wiki.52poke.com/wiki/宝可梦列表（按全国图鉴编号）)
- [52poke 超级进化](https://wiki.52poke.com/wiki/超级进化)
- [52poke 超极巨化](https://wiki.52poke.com/wiki/超极巨化)
- 52poke 宝可梦详情页、活动赠送页面与 `media.52poke.com` / `s1.52poke.com` 媒体文件

## 本地运行

要求 Python 3.11 或 3.12。

```powershell
cd C:\Users\86187\Desktop\poke-draw
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
npm install
npm run build
npm start
```

打开 [http://127.0.0.1:8000/](http://127.0.0.1:8000/)。同一局域网的其他设备可使用 `http://本机局域网IP:8000/` 访问。
如果项目根目录存在 `.env.local` 或 `.env`，服务会自动加载其中的环境变量；系统环境变量优先级最高。

仓库已包含运行所需生成数据，正常启动不需要重新抓取。需要重建数据时执行：

```powershell
py scripts\build_mega_evolutions.py --data data
py scripts\build_gigantamax_forms.py --data data --refresh
py scripts\build_app_assets.py
py scripts\scrape_artwork_galleries.py --data data --output data\artwork-galleries.json
py scripts\build_pokemon_images.py --data data --output data\pokemon-images.json
py scripts\build_card_pool.py --data data
py scripts\simulate_rarity.py --data data --samples 100000
py scripts\simulate_pack_probabilities.py --data data
```

## 玩家存档

- 每个浏览器通过 Flask 签名 Cookie 获得独立玩家 ID。
- 默认数据库为 `data/poke-draw.sqlite3`。
- 可用 `POKE_DRAW_DB` 指定数据库路径。
- 公网部署必须设置 `POKE_DRAW_DATABASE_URL`（或 `DATABASE_URL`）连接 PostgreSQL；否则 Render 重启后会清空存档。
- 公网部署必须设置长期稳定的 `POKE_DRAW_SECRET_KEY`。
- `data/.session-secret`、数据库文件和 `.env` 不会进入发布压缩包。

## 免费公网访问

### 临时分享

本机服务启动后，在另一个 PowerShell 窗口运行：

```powershell
ssh -R 80:127.0.0.1:8000 serveo.net
```

终端会输出一个 `https://...serveousercontent.com` 地址。关闭本机、服务器或 SSH 隧道后地址失效。

### Render 免费实例

仓库根目录已经提供适用于 Render Blueprint 的 [render.yaml](./render.yaml)：

1. 将项目上传到 GitHub 仓库。
2. 登录 Render，选择 **New > Blueprint** 并连接仓库。
3. Render 会创建免费 Docker Web Service，健康检查为 `/healthz`。
4. 构建完成后会得到 `https://...onrender.com` 公网地址。

Render 免费实例没有持久磁盘，休眠、重启或重新部署后本地 SQLite 存档会重置。永久保存玩家数据需要在 Render 环境变量中配置 `POKE_DRAW_DATABASE_URL`，连接 Neon 或 Supabase 等外部免费 PostgreSQL。Render 自带免费 PostgreSQL 会在 30 天后到期，不适合长期使用。部署后 `/healthz` 应返回 `"persistent": true`。

更完整的 Railway、Docker、自有服务器和备份说明见 [DEPLOY.md](./DEPLOY.md)。
阿里云 ECS 的完整步骤见 [ALIYUN.md](./ALIYUN.md)。
Neon 免费数据库配置步骤见 [NEON.md](./NEON.md)。

## 验证

```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
py -m pytest -q -p no:cacheprovider
py scripts\validate_data.py --data data
py -m py_compile server.py wsgi.py scripts\scrape_artwork_galleries.py scripts\build_pokemon_images.py scripts\build_card_pool.py
node --check app.js
node --check store.js
node --check icons.js
```

预期结果：

- 全部测试通过
- 数据校验 `valid: true`、`errors: 0`
- 世代立绘变体 `8766/8766`
- 普通图 `1211/1211`
- 异色图 `1211/1211`

## 项目结构

```text
poke-draw/
├─ index.html               页面骨架
├─ app.js                   路由、开包、结果、图鉴与交互
├─ store.js                 服务端 API 客户端
├─ styles.css               基础样式
├─ theme-100b.css           100bcards 风格主题与移动端适配
├─ server.py                Flask API、抽卡引擎与 SQLite/PostgreSQL
├─ wsgi.py                  Gunicorn 入口
├─ Dockerfile               容器运行环境
├─ render.yaml              Render 免费实例配置
├─ data/                    卡池、图鉴、活动、Mega、超极巨化与详情数据
├─ scripts/                 抓取、生成和校验脚本
└─ tests/                   数据管线与服务端测试
```

## 发布包

发布包位于：

```text
dist/poke-draw-web.zip
```

压缩包不包含本地数据库、签名密钥、图片缓存、抓取原始缓存、测试缓存和浏览器验收截图。
