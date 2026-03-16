# A 股热点轮动预测系统

仅 LLM 预测功能，使用 SQLite 数据库存储数据。

## 使用

```bash
export SILICON_API_KEY=your_api_key

# 预测未来 3 天（默认，平衡策略）
python src/cli.py

# 预测未来 N 天
python src/cli.py -d N

# 指定分析日期
python src/cli.py --date 20260309

# 选择策略模式
python src/cli.py --strategy momentum    # 动量策略（追涨）
python src/cli.py --strategy reversal    # 反转策略（抄底）
python src/cli.py --strategy balanced    # 平衡策略（默认，根据大盘动态调整）

# 先采集数据再预测
python src/cli.py -c

# 结合新闻预测
python src/cli.py -n "新闻内容"
python src/cli.py --news-file news.txt
python src/cli.py -t  # 从 akshare/Tushare 获取资讯

# 参数优化
python src/scripts/param_optimizer.py
```

## 结构

- `src/cli.py` - 入口（argparse）
- `src/config.py` - 配置
- `src/simple_analyzer.py` - 数据分析（策略模式、大盘趋势、风险控制）
- `src/db/` - 数据库模块
  - `database.py` - SQLite 数据库管理
  - `data_store.py` - 数据存取（板块数据、预测结果、新闻缓存）
- `src/models/llm_predictor.py` - LLM 预测
- `src/data/news_collector.py` - 新闻收集器
- `src/scripts/` - 脚本
  - `backtest.py` - 回测
  - `param_optimizer.py` - 参数优化

## 数据库

数据存储于 `db/lundong.db` (SQLite)：

- `concept_data` - 板块行情数据
- `concept_names` - 板块名称映射
- `predictions` - LLM 预测结果
- `backtest_results` - 回测结果
- `news_cache` - 新闻缓存

所有数据均存储在数据库中，不再使用 CSV/JSON 文件。

## 参数

| 参数 | 说明 | 默认 |
|------|------|------|
| `--days`, `-d` | 预测 N 天 | 3 |
| `--date` | 分析日期 | 最新 |
| `--collect`, `-c` | 采集数据 | 否 |
| `--news`, `-n` | 新闻内容 | 无 |
| `--news-file` | 新闻文件 | 无 |
| `--ths-news`, `-t` | 获取财经资讯 | 否 |
| `--news-source`, `-s` | 新闻数据源 | auto |
| `--strategy` | 策略模式（momentum/reversal/balanced） | balanced |

## 策略说明

- **momentum（动量策略）**：追涨策略，适合上涨趋势市场，重点关注短期涨幅
- **reversal（反转策略）**：抄底策略，适合下跌趋势市场，重点关注超跌反弹
- **balanced（平衡策略）**：根据大盘趋势动态调整，上涨用动量，下跌用反转

## 输出内容

预测结果包含：
1. 大盘趋势判断（上涨/下跌/震荡）
2. 热点板块评分排名
3. 板块轮动信号
4. 量化预测 TOP10
5. 风险提示（高位风险、流动性风险、大盘风险）
6. LLM 分析建议
