"""A 股热点轮动预测系统 - 简化分析器"""
import pandas as pd
from datetime import datetime
from pathlib import Path
import json
from loguru import logger
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import settings, ensure_directories
from db import init_db, ConceptDataStore, ConceptNameStore

logger.remove()
logger.add(sys.stderr, level="INFO", format="{time:HH:mm:ss} | {level: <8} | {message}")


class SimpleAnalyzer:
    """简化分析器 - 为 LLM 预测提供数据支持"""

    def __init__(self):
        ensure_directories()
        init_db()
        self.data_store = ConceptDataStore()
        self.name_store = ConceptNameStore()
        self._market_trend = 0  # 缓存大盘趋势

    def load_data(self) -> pd.DataFrame:
        """加载所有历史数据（从数据库）"""
        logger.info("从数据库加载数据")
        df = self.data_store.get_all_data()

        if df.empty:
            raise FileNotFoundError("数据库中无数据，请先采集数据")

        logger.info(f"加载完成：{len(df)} 条记录，{df['ts_code'].nunique()} 个板块")
        return df

    def get_concept_name(self, ts_code: str) -> str:
        """获取概念名称"""
        name = self.name_store.get_name(ts_code)
        return name if name else ts_code

    def load_all_data(self) -> pd.DataFrame:
        """加载所有历史数据"""
        return self.data_store.get_all_data()

    def analyze_hotspots(self, df: pd.DataFrame, date: str = None, top_n: int = 15) -> dict:
        """分析热点板块"""
        if date is None:
            date = df['trade_date'].max()

        logger.info(f"分析热点：{date}")
        day_data = df[df['trade_date'] == date].copy()

        if day_data.empty:
            return {"error": f"无 {date} 的数据"}

        # 兼容 vol 和 volume 列名
        vol_col = 'volume' if 'volume' in df.columns else 'vol'

        results = []
        for _, row in day_data.iterrows():
            score = self._compute_hotspot_score(row, day_data, df)
            results.append({
                'ts_code': row['ts_code'],
                'concept_name': self.get_concept_name(row['ts_code']),
                'date': date,
                'close': row['close'],
                'pct_chg': row['pct_chg'],
                'volume': row.get(vol_col, 0),
                'turnover_rate': row.get('turnover_rate', 0),
                'hotspot_score': score
            })

        results_df = pd.DataFrame(results).sort_values('hotspot_score', ascending=False)
        return {
            'date': date,
            'total_concepts': len(day_data),
            'top_hotspots': results_df.head(top_n).to_dict('records')
        }

    def _compute_hotspot_score(self, row: pd.Series, day_data: pd.DataFrame, full_data: pd.DataFrame) -> float:
        """计算热点综合评分 (0-100)

        改进：添加多日持续性评分，考虑涨幅质量
        """
        # 1. 当日涨幅排名 (40%)
        pct_chg = row['pct_chg']
        price_strength = (day_data['pct_chg'] <= pct_chg).mean() * 100

        # 2. 成交额排名 (25%)
        vol_col = 'volume' if 'volume' in day_data.columns else 'vol'
        vol = row.get(vol_col) or 0
        avg_price = row.get('avg_price') or row.get('close', 1)
        amount = abs(vol * avg_price)
        day_amounts = day_data[vol_col].fillna(0) * day_data['close'].fillna(1)
        amount_strength = (day_amounts <= amount).mean() * 100

        # 3. 换手率排名 (15%)
        turnover = row.get('turnover_rate', 0) or 0
        turnover_strength = (day_data['turnover_rate'].fillna(0) <= turnover).mean() * 100 if turnover > 0 else 50

        # 4. 多日持续性 (20%) - 改进版
        concept_data = full_data[full_data['ts_code'] == row['ts_code']].sort_values('trade_date').tail(5)
        if len(concept_data) >= 3:
            # 连续上涨天数 + 涨幅加权
            up_days = (concept_data['pct_chg'] > 0).sum()
            # 考虑涨幅质量：大阳线权重更高
            up_pct = concept_data[concept_data['pct_chg'] > 0]['pct_chg']
            avg_up_pct = up_pct.mean() if len(up_pct) > 0 else 0
            # 持续性得分：基础分 + 连涨天数加成 + 涨幅质量加成
            persistence = min(100, 20 + up_days * 15 + avg_up_pct * 2)
        else:
            persistence = 50

        return round(price_strength * 0.40 + amount_strength * 0.25 +
                     turnover_strength * 0.15 + persistence * 0.20, 2)

    def analyze_rotation(self, df: pd.DataFrame, date: str = None, lookback: int = 20) -> dict:
        """分析板块轮动"""
        if date is None:
            date = df['trade_date'].max()

        logger.info(f"分析轮动：{date}, 回看 {lookback} 天")
        dates = sorted(df['trade_date'].unique())
        if date not in dates:
            return {"error": f"无 {date} 的数据"}

        date_idx = dates.index(date)
        recent_dates = dates[max(0, date_idx - lookback + 1):date_idx + 1]
        recent_data = df[df['trade_date'].isin(recent_dates)]

        pivot = recent_data.pivot_table(index='trade_date', columns='ts_code', values='pct_chg', aggfunc='first').fillna(0)
        corr_matrix = pivot.corr()
        cumulative_returns = pivot.sum()

        strong = cumulative_returns.nlargest(10)
        weak = cumulative_returns.nsmallest(10)

        signals = []
        for strong_code in strong.index[:5]:
            for weak_code in weak.index[:5]:
                if strong_code != weak_code:
                    corr = corr_matrix.loc[strong_code, weak_code]
                    if corr > 0.6:
                        signals.append({'from_concept': strong_code, 'to_concept': weak_code, 'correlation': round(corr, 3)})

        return {
            'date': date,
            'lookback_days': lookback,
            'strong_concepts': strong.to_dict(),
            'weak_concepts': weak.to_dict(),
            'rotation_signals': signals
        }

    def _get_market_trend(self, df: pd.DataFrame, date: str, lookback: int = 20) -> float:
        """判断大盘趋势 (-1 到 1)

        使用所有板块的平均表现作为大盘指标
        返回值：正数表示上涨趋势，负数表示下跌趋势，绝对值越大趋势越强
        """
        dates = sorted(df['trade_date'].unique())
        if date not in dates:
            return 0

        date_idx = dates.index(date)
        recent_dates = dates[max(0, date_idx - lookback + 1):date_idx + 1]

        if len(recent_dates) < 5:
            return 0

        recent_data = df[df['trade_date'].isin(recent_dates)]
        daily_avg = recent_data.groupby('trade_date')['pct_chg'].mean()

        if len(daily_avg) < 5:
            return 0

        # 计算趋势：近期涨幅斜率（简单线性回归）
        x = range(len(daily_avg))
        y = daily_avg.values
        slope = (y[-1] - y[0]) / len(y) if len(y) > 1 else 0

        # 归一化到 -1 到 1
        trend = max(-1, min(1, slope * 10))
        return round(trend, 3)

    def _generate_risk_warning(self, predictions: list, market_trend: float) -> dict:
        """生成风险提示

        Args:
            predictions: 预测结果列表
            market_trend: 大盘趋势 (-1 到 1)

        Returns:
            风险提示字典
        """
        # 高位风险：短期涨幅过大，可能回调
        high_risk = [
            {'ts_code': p['ts_code'], 'concept_name': self.get_concept_name(p['ts_code']),
             'momentum_5d': p['momentum_5d'], 'reason': '短期涨幅过大，注意回调风险'}
            for p in predictions if p['momentum_5d'] > 10 and p['total_score'] > 70
        ][:5]

        # 低流动性风险：换手率过低
        low_liquidity = [
            {'ts_code': p['ts_code'], 'concept_name': self.get_concept_name(p['ts_code']),
             'avg_turnover': p.get('avg_turnover', 0), 'reason': '换手率过低，流动性风险'}
            for p in predictions if p.get('avg_turnover', 0) < 1
        ][:5]

        # 大盘风险提示
        if abs(market_trend) < 0.3:
            market_risk = '大盘趋势不明朗，建议控制仓位'
        elif market_trend < -0.5:
            market_risk = '大盘处于下跌趋势，建议谨慎操作'
        elif market_trend > 0.5:
            market_risk = '大盘处于上涨趋势，可适当积极参与'
        else:
            market_risk = None

        return {
            'high_position_risk': high_risk,
            'liquidity_risk': low_liquidity,
            'market_risk': market_risk
        }

    def predict_next_week(self, df: pd.DataFrame, date: str = None, strategy: str = 'balanced') -> dict:
        """预测下周热点（量化模型）

        Args:
            df: 板块数据
            date: 分析日期
            strategy: 策略类型
                - momentum: 动量策略（追涨）
                - reversal: 反转策略（抄底）
                - balanced: 平衡策略（默认，根据大盘环境动态调整）

        Returns:
            预测结果字典，包含 predictions, recommendations, market_trend, risk_warnings
        """
        if date is None:
            date = df['trade_date'].max()

        logger.info(f"预测下周热点：{date}, 策略：{strategy}")
        dates = sorted(df['trade_date'].unique())
        date_idx = dates.index(date)

        recent_5d = df[df['trade_date'].isin(dates[max(0, date_idx - 4):date_idx + 1])]
        recent_20d = df[df['trade_date'].isin(dates[max(0, date_idx - 19):date_idx + 1])]

        # 计算大盘趋势
        self._market_trend = self._get_market_trend(df, date)

        predictions = []
        for ts_code in df['ts_code'].unique():
            code_5d = recent_5d[recent_5d['ts_code'] == ts_code]
            code_20d = recent_20d[recent_20d['ts_code'] == ts_code]

            if len(code_5d) < 3 or len(code_20d) < 10:
                continue

            momentum_5d = code_5d['pct_chg'].sum()
            return_20d = code_20d['pct_chg'].sum()
            volatility = code_20d['pct_chg'].std()
            avg_turnover = code_5d['turnover_rate'].mean()

            momentum_score = min(100, max(0, 50 + momentum_5d * 5))
            reversal_score = min(100, max(0, 50 - return_20d * 2))
            activity_score = min(100, avg_turnover * 10)
            stability_score = max(0, 100 - volatility * 10)

            # 根据策略计算总分
            if strategy == 'momentum':
                # 动量策略：追涨，重点关注短期涨幅
                total_score = momentum_score * 0.60 + activity_score * 0.25 + stability_score * 0.15
            elif strategy == 'reversal':
                # 反转策略：抄底，重点关注超跌反弹
                total_score = reversal_score * 0.60 + activity_score * 0.25 + stability_score * 0.15
            else:  # balanced
                # 平衡策略：根据大盘趋势动态调整
                if self._market_trend > 0:
                    # 上涨趋势用动量
                    total_score = momentum_score * 0.50 + activity_score * 0.30 + stability_score * 0.20
                else:
                    # 下跌趋势用反转
                    total_score = reversal_score * 0.50 + activity_score * 0.30 + stability_score * 0.20

            predictions.append({
                'ts_code': ts_code,
                'momentum_5d': round(momentum_5d, 2),
                'return_20d': round(return_20d, 2),
                'momentum_score': round(momentum_score, 2),
                'reversal_score': round(reversal_score, 2),
                'activity_score': round(activity_score, 2),
                'stability_score': round(stability_score, 2),
                'avg_turnover': round(avg_turnover, 2),
                'total_score': round(total_score, 2),
                'prediction': '看多' if total_score > 60 else ('看空' if total_score < 40 else '中性')
            })

        predictions_df = pd.DataFrame(predictions).sort_values('total_score', ascending=False)
        top_momentum = predictions_df.nlargest(5, 'momentum_score')
        top_reversal = predictions_df.nlargest(5, 'reversal_score')
        top_overall = predictions_df.head(15)

        # 生成风险提示
        risk_warnings = self._generate_risk_warning(predictions_df.to_dict('records'), self._market_trend)

        return {
            'date': date,
            'strategy': strategy,
            'market_trend': self._market_trend,
            'predictions': predictions_df.to_dict('records'),
            'recommendations': {
                'momentum_play': top_momentum[['ts_code', 'momentum_5d', 'momentum_score']].to_dict('records'),
                'reversal_play': top_reversal[['ts_code', 'return_20d', 'reversal_score']].to_dict('records'),
                'overall_top': top_overall[['ts_code', 'total_score', 'prediction']].to_dict('records')
            },
            'risk_warnings': risk_warnings
        }
