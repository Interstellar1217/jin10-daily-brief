# 金十每日要闻简报

面向期货、券商业务人员的交易日市场简报：采集金十数据公开快讯接口，按交易日通过企业微信机器人推送早间与晚间要闻。

- **早间**：默认 09:00，推送《每日期货市场要闻速递》与《今日重点关注的财经数据与事件》
- **晚间**：默认 20:00，推送《每日全球大宗商品市场要闻速递》与《每日全球外汇市场要闻速递》
- 只依赖公开接口，无需浏览器、Selenium 或登录态
- 不包含任何密钥；Webhook、推送时间、状态文件均通过环境变量配置

> 数据来源：金十数据。内容仅供内部参考，不构成投资建议。接口为金十网页端公开接口，非开放平台正式授权 API，可能随站点调整而变化；请保持低频调用，不要高频抓取。

## 快速开始

要求 Python 3.11+。

```bash
python -m venv .venv
. .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env          # 填写 WECOM_WEBHOOK_URL
set -a; . ./.env; set +a
```

先预览（不发送、不写状态，也不需要 Webhook）：

```bash
python -m brief morning --dry-run
python -m brief evening --date 2026-12-25 --dry-run
```

确认内容后发送一次：

```bash
python -m brief morning
```

`--date` 用于补发或预览指定日期；`--force` 忽略已发送记录强制重发；`--wait N` 覆盖等待秒数（0 表示不等待）。

## 配置

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WECOM_WEBHOOK_URL` | 无（发送时必填） | 企业微信群机器人 Webhook，`--dry-run` 不需要 |
| `BRIEF_MORNING_TIME` | `09:00` | `schedule` 模式的早间推送时间（`HH:MM`） |
| `BRIEF_EVENING_TIME` | `20:00` | `schedule` 模式的晚间推送时间（`HH:MM`） |
| `BRIEF_WAIT_SECONDS` | `300` | 当日内容尚未发布时的最长等待秒数，期间按增量轮询 |
| `BRIEF_POLL_INTERVAL` | `20` | 等待时的轮询间隔秒数 |
| `BRIEF_STATE_FILE` | `state/sent.json` | 发送状态文件，用于避免重复推送 |
| `BRIEF_TIMEZONE` | `Asia/Shanghai` | 时区 |
| `BRIEF_HTTP_TIMEOUT` | `20` | 单次 HTTP 请求超时（秒） |

`.env` 不会自动读取，需用 `set -a; . ./.env; set +a` 导出，或交给 systemd `EnvironmentFile` 加载。

## 定时运行

方式一：常驻调度进程，直接使用上面的 `BRIEF_MORNING_TIME` / `BRIEF_EVENING_TIME`：

```bash
python -m brief schedule
```

`schedule` 每 30 秒检查一次；到点后 5 分钟内启动会补跑，超过 5 分钟不补发，避免在错误时间推送。非交易日自动跳过，发送状态保证同一时段不会重复推送。

systemd 示例（`/etc/systemd/system/jin10-daily-brief.service`）：

```ini
[Unit]
Description=Jin10 Daily Brief
After=network-online.target

[Service]
WorkingDirectory=/opt/jin10-daily-brief
EnvironmentFile=/etc/jin10-daily-brief.env
ExecStart=/opt/jin10-daily-brief/.venv/bin/python -m brief schedule
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

方式二：交给 cron，推送时间写在各行里：

```cron
0 9 * * 1-5  cd /opt/jin10-daily-brief && set -a && . ./.env && set +a && .venv/bin/python -m brief morning >> logs/brief.log 2>&1
0 20 * * 1-5 cd /opt/jin10-daily-brief && set -a && . ./.env && set +a && .venv/bin/python -m brief evening >> logs/brief.log 2>&1
```

两种方式都按休市日历跳过非交易日，无需自己过滤节假日。

## 消息与行为

- **交易日判断**：周一至周五且不在法定节假日列表内（调休上班的周末仍休市）。日历按年存放在 `brief/market_holidays.json`，每年底需补充下一年度；缺失年份会报错退出（不推），避免静默停推。
- **采集**：调用 `get_flash_list` 按 `max_time` 翻页，按条目 `id` 去重；跳过 `lock` / PLUS / VIP 无正文条目；找到目标栏目后立即停止翻页。
- **等待发布**：早间速递发布时间不固定（实测 07:51–08:22），且并非每个交易日都发布。非预览模式下若当日内容未出现，会在 `BRIEF_WAIT_SECONDS` 内增量轮询；超时仍未发布则推送一条 `今日暂未发布` 提示（早间仍附「今日关注」）。
- **格式**：HTML 片段转为纯文本，保留条目编号与板块小标题；按 UTF-8 字节分段（每条不超过企业微信 4096 字节上限，不丢条目），文末固定「来源：金十数据｜仅供参考，不构成投资建议」。
- **投递**：校验企业微信 `errcode`；仅对网络错误与 5xx 重试，企业微信业务错误不重试；日志不打印完整 Webhook。
- **幂等**：每段消息发送成功后以哈希写入 `state/sent.json`（原子替换），重跑不会重复推送；失败时只补发未成功的分段。

预览示例：

```text
## 12月25日 周五 期货要闻

**金十数据整理：每日期货市场要闻速递（2026-12-25）**
1. 据SMM，近期宁夏环保督察启动……
2. Mysteel消息，受淡季需求疲软及钢厂亏损影响……

**今日关注**
① 07:30 日本11月失业率

> 来源：金十数据｜仅供参考，不构成投资建议
```

## 结构

```text
brief/
  cli.py               命令行入口与子命令
  app.py               时段执行、等待发布、schedule 调度
  api.py               金十快讯接口客户端、翻页去重、栏目匹配
  render.py            HTML 转文本、Markdown 排版、字节分段、发送状态
  wecom.py             企业微信机器人发送与错误校验
  calendar.py          交易日判断
  market_holidays.json 2026–2027 年休市日历
  config.py            环境变量配置
tests/                 单元测试与真实接口录制的 fixture
```

```text
cron / schedule
   └─ 交易日判断 ─→ 快讯接口翻页(按 id 去重、跳过锁定)
                        └─ 抽取当日栏目 + 今日关注
                              └─ Markdown 排版与字节分段
                                    └─ 状态去重 ─→ 企业微信 Webhook
```

## 开发与测试

```bash
pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
```

测试使用录制的 fixture，不访问网络、不发送消息；GitHub Actions 在 Python 3.11 / 3.13 上执行同样的检查。

## 说明

本项目由原 `Interstellar1217/Selenium` 仓库重构并更名为 `jin10-daily-brief`：采集方式由 Selenium 改为官方网页端公开接口，旧版页面、脚本、IDE 配置及旧版 Webhook 均已移除。GitHub 旧地址会自动跳转到新仓库。

## License

[MIT](LICENSE)
