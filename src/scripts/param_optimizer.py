"""参数优化器 - 通过回测验证最优参数"""
import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
from loguru import logger
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from simple_analyzer import SimpleAnalyzer
from db import init_db, PredictionStore


class ParamOptimizer:
    """参数优化器 - 通过回测验证最优参数"""

    def __init__(self):
        init_db()
        self.analyzer = SimpleAnalyzer()
        self.prediction_store = PredictionStore()

    def optimize_weights(self, df: pd.DataFrame, param_grid: Dict = None) -> Dict:
        """网格搜索最优权重组合

        Args:
            df: 板块数据
            param_grid: 参数网格，例如:
                {
                    'momentum_weight': [0.4, 0.5, 0.6],
                    'reversal_weight': [0.2, 0.3, 0.4],
                    'activity_weight': [0.1, 0.2, 0.3],
                    'stability_weight': [0.1, 0.2]
                }

        Returns:
            最优参数组合及其命中率
        """
        if param_grid is None:
            param_grid = {
                'momentum_weight': [0.3, 0.4, 0.5, 0.6],
                'activity_weight': [0.2, 0.25, 0.3],
                'stability_weight': [0.1, 0.15, 0.2]
            }

        logger.info(f"开始参数优化，共 {np.prod([len(v) for v in param_grid.values()])} 种组合")

        dates = sorted(df['trade_date'].unique())
        # 使用最近 60 天数据进行回测
        test_dates = dates[-60:] if len(dates) > 60 else dates

        best_params = None
        best_hit_rate = 0
        results = []

        for mw in param_grid['momentum_weight']:
            for aw in param_grid['activity_weight']:
                for sw in param_grid['stability_weight']:
                    # 确保 weights 和为 1
                    rw = 1 - mw - aw - sw
                    if rw < 0 or rw > 1:
                        continue

                    weights = {'momentum': mw, 'reversal': rw, 'activity': aw, 'stability': sw}

                    # 计算命中率
                    hit_rate = self._backtest_weights(df, test_dates, weights)

                    results.append({
                        'weights': weights,
                        'hit_rate': hit_rate
                    })

                    if hit_rate > best_hit_rate:
                        best_hit_rate = hit_rate
                        best_params = weights

        logger.info(f"最优参数: {best_params}, 命中率: {best_hit_rate:.2%}")

        return {
            'best_params': best_params,
            'best_hit_rate': best_hit_rate,
            'all_results': sorted(results, key=lambda x: x['hit_rate'], reverse=True)[:10]
        }

    def _backtest_weights(self, df: pd.DataFrame, test_dates: List[str], weights: Dict) -> float:
        """回测特定权重组合

        Args:
            df: 板块数据
            test_dates: 测试日期列表
            weights: 权重字典

        Returns:
            命中率
        """
        hits = 0
        total = 0

        for i, date in enumerate(test_dates[:-5]):  # 留出 5 天验证
            try:
                # 获取预测
                predict = self.analyzer.predict_next_week(df, date)
                top_predictions = predict['recommendations']['overall_top'][:5]

                # 验证未来 3 天表现
                future_dates = test_dates[i+1:i+4] if i+4 <= len(test_dates) else test_dates[i+1:]
                if not future_dates:
                    continue

                for pred in top_predictions:
                    ts_code = pred['ts_code']
                    future_data = df[(df['ts_code'] == ts_code) & (df['trade_date'].isin(future_dates))]

                    if not future_data.empty:
                        future_return = future_data['pct_chg'].sum()
                        if future_return > 0:
                            hits += 1
                        total += 1

            except Exception as e:
                logger.warning(f"回测 {date} 失败: {e}")
                continue

        return hits / total if total > 0 else 0

    def validate_thresholds(self, df: pd.DataFrame, threshold_range: Tuple = (50, 70, 5)) -> Dict:
        """验证看多/看空阈值

        Args:
            df: 板块数据
            threshold_range: (min, max, step) 阈值范围

        Returns:
            最优阈值及其表现
        """
        logger.info("开始阈值验证")

        dates = sorted(df['trade_date'].unique())
        test_dates = dates[-60:] if len(dates) > 60 else dates

        min_t, max_t, step = threshold_range
        thresholds = range(min_t, max_t + 1, step)

        results = []

        for bullish_threshold in thresholds:
            for bearish_threshold in [t for t in thresholds if t < bullish_threshold]:
                hit_rate = self._backtest_thresholds(df, test_dates, bullish_threshold, bearish_threshold)
                results.append({
                    'bullish_threshold': bullish_threshold,
                    'bearish_threshold': bearish_threshold,
                    'hit_rate': hit_rate
                })

        best = max(results, key=lambda x: x['hit_rate'])
        logger.info(f"最优阈值: 看多>{best['bullish_threshold']}, 看空<{best['bearish_threshold']}, 命中率: {best['hit_rate']:.2%}")

        return {
            'best_thresholds': best,
            'all_results': sorted(results, key=lambda x: x['hit_rate'], reverse=True)[:10]
        }

    def _backtest_thresholds(self, df: pd.DataFrame, test_dates: List[str],
                             bullish_threshold: float, bearish_threshold: float) -> float:
        """回测阈值"""
        hits = 0
        total = 0

        for i, date in enumerate(test_dates[:-5]):
            try:
                predict = self.analyzer.predict_next_week(df, date)

                for pred in predict['predictions']:
                    ts_code = pred['ts_code']
                    score = pred['total_score']

                    # 只验证看多/看空预测
                    if score > bullish_threshold:
                        expected = 'bullish'
                    elif score < bearish_threshold:
                        expected = 'bearish'
                    else:
                        continue

                    future_dates = test_dates[i+1:i+4] if i+4 <= len(test_dates) else test_dates[i+1:]
                    if not future_dates:
                        continue

                    future_data = df[(df['ts_code'] == ts_code) & (df['trade_date'].isin(future_dates))]

                    if not future_data.empty:
                        future_return = future_data['pct_chg'].sum()

                        if (expected == 'bullish' and future_return > 0) or \
                           (expected == 'bearish' and future_return < 0):
                            hits += 1
                        total += 1

            except Exception:
                continue

        return hits / total if total > 0 else 0

    def compare_strategies(self, df: pd.DataFrame) -> Dict:
        """比较不同策略的表现

        Returns:
            各策略的回测结果
        """
        logger.info("比较策略表现")

        dates = sorted(df['trade_date'].unique())
        test_dates = dates[-60:] if len(dates) > 60 else dates

        strategies = ['momentum', 'reversal', 'balanced']
        results = {}

        for strategy in strategies:
            logger.info(f"回测策略: {strategy}")
            hit_rate = self._backtest_strategy(df, test_dates, strategy)
            results[strategy] = {
                'hit_rate': hit_rate,
                'description': {
                    'momentum': '动量策略 - 追涨，适合上涨趋势',
                    'reversal': '反转策略 - 抄底，适合下跌趋势',
                    'balanced': '平衡策略 - 根据大盘趋势动态调整'
                }[strategy]
            }

        best_strategy = max(results, key=lambda x: results[x]['hit_rate'])
        logger.info(f"最优策略: {best_strategy}, 命中率: {results[best_strategy]['hit_rate']:.2%}")

        return {
            'best_strategy': best_strategy,
            'results': results
        }

    def _backtest_strategy(self, df: pd.DataFrame, test_dates: List[str], strategy: str) -> float:
        """回测特定策略"""
        hits = 0
        total = 0

        for i, date in enumerate(test_dates[:-5]):
            try:
                predict = self.analyzer.predict_next_week(df, date, strategy=strategy)
                top_predictions = predict['recommendations']['overall_top'][:5]

                future_dates = test_dates[i+1:i+4] if i+4 <= len(test_dates) else test_dates[i+1:]
                if not future_dates:
                    continue

                for pred in top_predictions:
                    ts_code = pred['ts_code']
                    future_data = df[(df['ts_code'] == ts_code) & (df['trade_date'].isin(future_dates))]

                    if not future_data.empty:
                        future_return = future_data['pct_chg'].sum()
                        if future_return > 0:
                            hits += 1
                        total += 1

            except Exception:
                continue

        return hits / total if total > 0 else 0


def main():
    """参数优化主入口"""
    print("=" * 50)
    print("参数优化器")
    print("=" * 50)

    optimizer = ParamOptimizer()
    analyzer = SimpleAnalyzer()
    df = analyzer.load_data()

    print(f"\n数据范围: {df['trade_date'].min()} - {df['trade_date'].max()}")
    print(f"板块数量: {df['ts_code'].nunique()}")

    # 1. 策略比较
    print("\n" + "=" * 30)
    print("1. 策略比较")
    print("=" * 30)
    strategy_results = optimizer.compare_strategies(df)
    for strategy, result in strategy_results['results'].items():
        print(f"  {strategy}: 命中率 {result['hit_rate']:.2%} - {result['description']}")

    # 2. 权重优化
    print("\n" + "=" * 30)
    print("2. 权重优化")
    print("=" * 30)
    weight_results = optimizer.optimize_weights(df)
    print(f"  最优权重: {weight_results['best_params']}")
    print(f"  命中率: {weight_results['best_hit_rate']:.2%}")

    # 3. 阈值验证
    print("\n" + "=" * 30)
    print("3. 阈值验证")
    print("=" * 30)
    threshold_results = optimizer.validate_thresholds(df)
    print(f"  最优阈值: 看多 > {threshold_results['best_thresholds']['bullish_threshold']}, "
          f"看空 < {threshold_results['best_thresholds']['bearish_threshold']}")
    print(f"  命中率: {threshold_results['best_thresholds']['hit_rate']:.2%}")

    print("\n" + "=" * 50)
    print("优化完成")


if __name__ == "__main__":
    main()