# Binance 资金费率套利系统

一套在币安上运行的**资金费率套利**自动化系统。通过买入现货 + 做空永续合约构建 Delta 中性仓位，收取正向资金费率（每8小时一次）。

---

## 核心策略

| 项目 | 说明 |
|------|------|
| 策略类型 | 资金费率套利（期现对冲） |
| 收益来源 | 永续合约资金费用（多空双方支付） |
| 方向暴露 | 近乎零（现货多 + 合约空相互对冲） |
| 默认监控 | BTCUSDT、ETHUSDT |

**入场条件**：资金费率 > 0.05%/8h，基差 < 0.3%，距结算 > 5分钟
**退出条件**：资金费率 < 0.01%/8h，或基差异常，或日亏损熔断

---

## 资金管理规则

| 规则 | 参数（可在 .env 修改） |
|------|----------------------|
| 单策略最大仓位 | 总资金 8% |
| 单日最大亏损 | 总资金 2%（触发后停机） |
| 连续亏损熔断 | 连续 3 次亏损（需手动恢复） |
| 仓位计算 | Half-Kelly 公式 |
| 最大名义杠杆 | 2x |

---

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，填入你的 API Key 和资金配置：

```bash
BINANCE_API_KEY=你的API_KEY
BINANCE_API_SECRET=你的API_SECRET
BINANCE_TESTNET=True       # 先用测试网！
TOTAL_CAPITAL_USDT=1000.0
```

> **重要安全提醒**
> - API Key 只开启"现货交易"+"合约交易"权限，**不要开提现权限**
> - 建议绑定 IP 白名单
> - `.env` 文件已加入 `.gitignore`，不会被提交到 Git

### 3. 测试网运行（推荐先测试）

```bash
BINANCE_TESTNET=True python main.py --dry-run
```

### 4. 单次运行（快速冒烟测试）

```bash
python main.py --once
```

### 5. 正式运行

确认测试网验证通过后，将 `.env` 中的 `BINANCE_TESTNET=False`，然后：

```bash
python main.py
```

---

## 项目结构

```
binance_arbitrage/
├── main.py                 # 入口文件
├── config/                 # 配置（策略参数、枚举、监控币种）
├── exchange/               # 币安 REST API 封装
├── data/                   # 数据类 + 行情缓存
├── strategies/             # 策略逻辑
│   ├── funding_arb.py      # 资金费率套利（核心策略）
│   └── basis_monitor.py    # 期现基差监控
├── risk/                   # 风控模块
│   ├── circuit_breaker.py  # 日亏损 + 连续亏损熔断
│   ├── position_sizer.py   # Half-Kelly 仓位计算
│   └── risk_manager.py     # 统一风控门禁
├── execution/              # 执行模块
│   └── leg_coordinator.py  # 双腿原子开平仓
├── monitoring/             # 监控模块
│   ├── trade_journal.py    # SQLite 交易记录
│   └── alerts.py           # 告警（日志 + 可选 Telegram）
└── utils/                  # 工具函数
```

---

## 日志查看

日志输出到 `logs/` 目录（自动创建）：
- `logs/app_YYYY-MM-DD.log` — 全量日志
- `logs/errors.log` — 仅错误日志

---

## 风险提示

1. **先用测试网**：主网运行前请在 Binance Testnet 充分验证
2. **从小资金开始**：首次运行建议用小资金（如100U）观察至少2周
3. **资金费率不保证**：费率会改变，策略的盈利能力随市场条件波动
4. **单腿风险**：网络故障可能导致单腿成交，系统已内置检测和应急平仓
5. **自负盈亏**：本系统仅为技术实现，不构成投资建议

---

## Telegram 告警（可选）

1. 在 [@BotFather](https://t.me/BotFather) 创建一个 Bot，获取 Token
2. 给 Bot 发消息后，访问 `https://api.telegram.org/bot<TOKEN>/getUpdates` 获取 Chat ID
3. 填入 `.env`：
   ```
   TELEGRAM_BOT_TOKEN=你的Bot_Token
   TELEGRAM_CHAT_ID=你的Chat_ID
   ```

---

## 常见问题

**Q: 资金费率套利的年化收益大概是多少？**
A: 取决于市场条件。BTC 牛市中资金费率可达 0.05%-0.3%/8h（年化约55%-330%），熊市接近零甚至为负。年化成本约 0.3%（手续费+滑点）。

**Q: 为什么先开合约再买现货？**
A: 合约执行更快、流动性更好，先锁定空头可减少价格偏离风险。若现货买入失败，系统会自动应急平掉合约腿。

**Q: 熔断后怎么恢复？**
A: 日亏损熔断在 UTC 零点自动重置；连续亏损熔断需手动确认原因后调用 `circuit_breaker.manual_reset()`。
