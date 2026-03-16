"""LLM 预测器 - 使用硅基流动 API 调用微调的 Qwen2.5-7B-Instruct 模型"""
import os
import json
from typing import Dict, Any
from datetime import datetime, timedelta
import requests

from simple_analyzer import SimpleAnalyzer
from config import settings
from db import init_db, PredictionStore


def collect_latest_data():
    """采集最新数据（从 Tushare）"""
    try:
        import pandas as pd
        from datetime import datetime

        # 检查是否有 Tushare 客户端
        token = os.getenv("TUSHARE_TOKEN")
        if not token:
            print("警告：TUSHARE_TOKEN 未配置，无法采集数据")
            return

        # 初始化数据库存储
        init_db()
        from db import ConceptDataStore, ConceptNameStore

        # 这里可以添加实际的采集逻辑
        print("数据采集功能需要配置 TUSHARE_TOKEN")
        print("建议手动更新数据文件或使用现有数据")
    except Exception as e:
        print(f"数据采集失败：{e}")


def run_llm_prediction(date: str = None, days: int = 3, news: str = None, strategy: str = 'balanced') -> Dict:
    """运行 LLM 预测流程

    Args:
        date: 分析日期
        days: 预测天数
        news: 新闻内容
        strategy: 策略类型 (momentum/reversal/balanced)
    """
    print("=" * 50)
    print(f"LLM 热点轮动预测 - 未来{days}天")
    print("=" * 50)

    # 初始化数据库
    init_db()
    prediction_store = PredictionStore()

    # 1. 基础分析
    analyzer = SimpleAnalyzer()
    df = analyzer.load_data()

    if date is None:
        date = df['trade_date'].max()

    # 计算预测截止日期
    pred_start = datetime.strptime(date, "%Y%m%d")
    pred_end = pred_start + timedelta(days=days)

    print(f"分析日期：{date}")
    print(f"预测周期：{date} - {pred_end.strftime('%Y%m%d')} ({days}天)")
    print(f"策略模式：{strategy}\n")

    # 2. 执行分析（传入策略参数）
    hotspot = analyzer.analyze_hotspots(df, date)
    rotation = analyzer.analyze_rotation(df, date)
    predict = analyzer.predict_next_week(df, date, strategy=strategy)

    # 3. LLM 预测
    llm = LLMPredictor()
    result = llm.predict(hotspot, rotation, predict, days, news)

    # 4. 保存结果到数据库
    quant_data = {"hotspot": hotspot, "rotation": rotation, "prediction": predict}
    prediction_store.save_prediction(date, days, result, quant_data, news)

    print(f"结果已保存到数据库\n")

    # 5. 打印结果
    if result.get("success"):
        print(result.get("llm_analysis", "无分析结果"))
    else:
        print(f"预测失败：{result.get('error', '未知错误')}")

    print("=" * 50)

    # 返回结果
    return {
        "date": date,
        "prediction_days": days,
        "news": news,
        "generated_at": datetime.now().isoformat(),
        "quant_analysis": quant_data,
        "llm_analysis": result
    }


class LLMPredictor:
    """LLM 热点轮动预测器"""

    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.getenv("SILICON_API_KEY")
        self.api_url = "https://api.siliconflow.cn/v1/chat/completions"
        self.model_id = "ft:LoRA/Qwen/Qwen2.5-7B-Instruct:4zjhdtdm1y:lundong:mjkeuttomtewfctafjrx"

    def prepare_context(self, hotspot: Dict, rotation: Dict, predict: Dict, days: int = 3, news: str = None) -> str:
        """准备 LLM 上下文

        改进：添加大盘趋势、风险提示
        """
        # 大盘趋势
        market_trend = predict.get('market_trend', 0)
        if market_trend > 0.3:
            trend_text = "上涨趋势"
        elif market_trend < -0.3:
            trend_text = "下跌趋势"
        else:
            trend_text = "震荡整理"
        market_text = f"【大盘趋势】{trend_text} (强度: {market_trend:.2f})\n"

        # 今日热点
        hotspot_text = "【今日热点 TOP10】\n"
        for i, hs in enumerate(hotspot.get('top_hotspots', [])[:10], 1):
            name = hs.get('concept_name', hs.get('ts_code', ''))
            pct = hs.get('pct_chg', 0)
            pct_str = f"+{pct:.2f}%" if pct > 0 else f"{pct:.2f}%"
            hotspot_text += f"{i}. {name} - 涨幅{pct_str}, 评分{hs.get('hotspot_score', 0):.1f}\n"

        # 轮动信号
        rotation_text = "【板块轮动】\n"
        strong = rotation.get('strong_concepts', {})
        weak = rotation.get('weak_concepts', {})
        if strong:
            rotation_text += "强势：" + ", ".join(list(strong.keys())[:5]) + "\n"
        if weak:
            rotation_text += "弱势：" + ", ".join(list(weak.keys())[:5]) + "\n"

        # 量化预测
        quant_text = "【量化预测 TOP10】\n"
        from simple_analyzer import SimpleAnalyzer
        for i, rec in enumerate(predict.get('recommendations', {}).get('overall_top', [])[:10], 1):
            name = SimpleAnalyzer().get_concept_name(rec.get('ts_code', ''))
            quant_text += f"{i}. {name} - 评分{rec.get('total_score', 0):.1f}, {rec.get('prediction', '')}\n"

        # 风险提示
        risk_warnings = predict.get('risk_warnings', {})
        risk_text = "【风险提示】\n"

        # 高位风险
        high_risk = risk_warnings.get('high_position_risk', [])
        if high_risk:
            risk_text += "⚠ 高位风险板块：\n"
            for r in high_risk[:3]:
                risk_text += f"  - {r.get('concept_name', r.get('ts_code'))}: {r.get('reason')} (5日涨幅{r.get('momentum_5d', 0):.1f}%)\n"

        # 流动性风险
        liquidity_risk = risk_warnings.get('liquidity_risk', [])
        if liquidity_risk:
            risk_text += "⚠ 低流动性板块：\n"
            for r in liquidity_risk[:3]:
                risk_text += f"  - {r.get('concept_name', r.get('ts_code'))}: {r.get('reason')}\n"

        # 大盘风险
        market_risk = risk_warnings.get('market_risk')
        if market_risk:
            risk_text += f"⚠ 大盘风险：{market_risk}\n"

        if not high_risk and not liquidity_risk and not market_risk:
            risk_text += "暂无明显风险信号\n"

        # 最新消息
        news_text = ""
        if news:
            news_text = f"【最新消息】\n{news}\n\n"

        return f"""你是 A 股分析师，基于以下数据预测未来 {days} 天热点板块：

{news_text}{market_text}{hotspot_text}
{rotation_text}
{quant_text}
{risk_text}

请输出：
1. 未来 {days} 天最可能成为热点的 5-8 个板块（按可能性排序）
2. 每个板块的看涨理由（结合消息面、资金面、技术面）
3. 风险提示（可能回调的板块）
4. 投资建议（激进/稳健策略，含仓位建议）

简洁专业，避免套话。"""

    def predict(self, hotspot: Dict, rotation: Dict, predict: Dict, days: int = 3, news: str = None) -> Dict[str, Any]:
        """调用 LLM 进行预测"""
        if not self.api_key:
            return {"success": False, "error": "SILICON_API_KEY 未配置"}

        prompt = self.prepare_context(hotspot, rotation, predict, days, news)

        try:
            payload = {
                "model": self.model_id,
                "messages": [
                    {"role": "system", "content": "你是专业的 A 股市场分析师，擅长行业板块轮动分析。"},
                    {"role": "user", "content": prompt}
                ],
                "temperature": 0.7,
                "max_tokens": 1024,
                "stream": False
            }

            headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
            response = requests.post(self.api_url, headers=headers, json=payload, timeout=60)

            if response.status_code == 200:
                result = response.json()
                llm_output = result.get("choices", [{}])[0].get("message", {}).get("content", "")
                return {"success": True, "llm_analysis": llm_output, "model_id": self.model_id}
            else:
                return {"success": False, "error": f"API 失败：{response.status_code}"}

        except Exception as e:
            return {"success": False, "error": str(e)}


if __name__ == "__main__":
    run_llm_prediction()
