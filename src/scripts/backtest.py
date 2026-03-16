"""
热点轮动预测模型回测脚本 - 详细版

通过对比历史预测结果与实际市场表现，评估模型预测准确率。
"""
import json
import pandas as pd
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Tuple
import re
import sys
import os

# 添加 src 目录到路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from config import settings, ensure_directories
from simple_analyzer import SimpleAnalyzer
from db import init_db, PredictionStore, BacktestResultStore


class Backtester:
    """回测器"""

    def __init__(self):
        ensure_directories()
        init_db()
        self.analyzer = SimpleAnalyzer()
        self.df = self.analyzer.load_data()
        self.prediction_store = PredictionStore()
        self.backtest_store = BacktestResultStore()

    def parse_predicted_concepts(self, llm_output: str) -> List[str]:
        """从 LLM 输出中解析预测的板块"""
        if not llm_output:
            return []

        concepts = []
        in_prediction_section = False
        seen = set()

        lines = llm_output.split('\n')
        for line in lines:
            line_stripped = line.strip()

            # 检测预测部分开始
            if '排序' in line_stripped or ('板块' in line_stripped and '最可能' in line_stripped):
                in_prediction_section = True
                continue

            # 检测其他部分开始（结束预测部分）
            if any(kw in line_stripped for kw in ['理由', '风险提示', '投资建议']):
                in_prediction_section = False
                continue

            if not in_prediction_section:
                continue

            # 匹配板块名称
            patterns = [
                r'^\d+\.\s*(.+?)(?:\n|：|:|$)',  # 1. xxx
                r'^\s*-\s*(.+?)(?:\n|：|:|$)',    # - xxx
            ]

            for pattern in patterns:
                match = re.match(pattern, line_stripped)
                if match:
                    concept = match.group(1).strip()
                    # 清理板块名称
                    concept = re.sub(r'\s*\([^)]*\)', '', concept)
                    concept = re.sub(r'\s*：.*', '', concept)
                    concept = re.sub(r'\s*:.*', '', concept)
                    if concept and len(concept) > 1 and len(concept) < 20:
                        if concept not in seen:
                            concepts.append(concept)
                            seen.add(concept)
                    break

        return concepts[:10]

    def get_actual_performance(self, predict_date: str, days: int = 3) -> Dict:
        """
        获取预测日期之后的实际市场表现

        Args:
            predict_date: 预测基准日期 YYYYMMDD
            days: 预测天数

        Returns:
            实际表现数据
        """
        dates = sorted(self.df['trade_date'].unique())
        date_idx = dates.index(predict_date) if predict_date in dates else -1

        if date_idx < 0:
            return {"error": f"日期 {predict_date} 不在数据中"}

        # 获取未来 N 天的数据
        future_dates = dates[date_idx + 1: date_idx + 1 + days]
        if not future_dates:
            return {"error": "没有未来数据"}

        future_data = self.df[self.df['trade_date'].isin(future_dates)]

        # 计算每个板块的平均涨跌幅
        performance = {}
        for ts_code in future_data['ts_code'].unique():
            code_data = future_data[future_data['ts_code'] == ts_code]
            avg_pct = code_data['pct_chg'].mean()
            max_pct = code_data['pct_chg'].max()
            total_pct = code_data['pct_chg'].sum()
            name = self.analyzer.get_concept_name(ts_code)
            performance[ts_code] = {
                'name': name,
                'avg_pct': round(avg_pct, 2),
                'max_pct': round(max_pct, 2),
                'total_pct': round(total_pct, 2),
                'up_days': (code_data['pct_chg'] > 0).sum(),
                'total_days': len(code_data)
            }

        sorted_perf = sorted(performance.items(), key=lambda x: x[1]['total_pct'], reverse=True)

        return {
            'predict_date': predict_date,
            'future_dates': future_dates,
            'top_performers': sorted_perf[:10],
            'all_performance': performance
        }

    def match_concepts(self, predicted: str, actual: str) -> Tuple[bool, str]:
        """
        匹配预测板块和实际板块名称

        Returns:
            (是否匹配，匹配类型)
        """
        # 完全匹配
        if predicted == actual:
            return True, "完全匹配"

        # 包含匹配
        if actual in predicted:
            return True, "包含匹配"
        if predicted in actual:
            return True, "被包含匹配"

        # 简称匹配（前 2-3 个字）
        if len(predicted) >= 2 and len(actual) >= 2:
            if predicted[:2] == actual[:2]:
                return True, "简称匹配"
            if predicted[:3] == actual[:3]:
                return True, "简称匹配"

        # 共同字符匹配
        common = set(predicted) & set(actual)
        if len(common) >= 3:
            ratio = len(common) / min(len(predicted), len(actual))
            if ratio >= 0.5:
                return True, "字符相似"

        return False, ""

    def evaluate_prediction(self, prediction_data: Dict, top_n: int = 10) -> Dict:
        """评估单个预测结果"""
        predict_date = prediction_data.get('date')
        days = prediction_data.get('prediction_days', 3)
        llm_output = prediction_data.get('llm_analysis', {}).get('llm_analysis', '')

        if isinstance(llm_output, dict):
            llm_output = llm_output.get('llm_analysis', '')

        # 解析预测的板块
        predicted_concepts = self.parse_predicted_concepts(llm_output)

        # 获取实际表现
        actual_perf = self.get_actual_performance(predict_date, days)

        if 'error' in actual_perf:
            return {
                'date': predict_date,
                'days': days,
                'predicted_concepts': predicted_concepts,
                'error': actual_perf['error']
            }

        # 评估 Top N 预测
        actual_top_dict = {ts_code: perf['name'] for ts_code, perf in actual_perf['top_performers'][:top_n]}
        actual_top_names = set(actual_top_dict.values())

        hits = []
        match_details = []

        for pred in predicted_concepts:
            matched = False
            for ts_code, actual_name in actual_top_dict.items():
                is_match, match_type = self.match_concepts(pred, actual_name)
                match_details.append({
                    'predicted': pred,
                    'actual': actual_name,
                    'match': is_match,
                    'type': match_type
                })
                if is_match:
                    perf = actual_perf['all_performance'][ts_code]
                    hits.append({
                        'predicted': pred,
                        'actual': actual_name,
                        'ts_code': ts_code,
                        'performance': perf,
                        'match_type': match_type
                    })
                    matched = True
                    break

        # 命中率计算
        hit_rate = len(hits) / len(predicted_concepts) if predicted_concepts else 0

        # 覆盖度计算（命中占实际 Top 的比例）
        coverage = len(hits) / top_n if top_n > 0 else 0

        # 计算平均收益
        if hits:
            avg_hit_performance = sum(h['performance']['total_pct'] for h in hits) / len(hits)
        else:
            avg_hit_performance = 0

        return {
            'date': predict_date,
            'days': days,
            'predicted_concepts': predicted_concepts,
            'actual_top_performers': [(ts, perf['name'], perf['total_pct'])
                                       for ts, perf in actual_perf['top_performers'][:top_n]],
            'hits': hits,
            'hit_rate': round(hit_rate, 3),
            'coverage': round(coverage, 3),
            'avg_hit_performance': round(avg_hit_performance, 2),
            'prediction_count': len(predicted_concepts),
            'hit_count': len(hits),
            'match_details': match_details
        }

    def run_backtest(self, top_n: int = 10) -> Dict:
        """运行完整回测"""
        # 从数据库获取所有预测结果
        predictions = self.prediction_store.get_all_predictions()

        if not predictions:
            return {"error": "未找到预测结果"}

        results = []
        for pred in predictions:
            print(f"评估：{pred['date']} (预测{pred['prediction_days']}天)")
            result = self.evaluate_prediction(pred, top_n=top_n)
            results.append(result)

            # 保存到数据库
            self.backtest_store.save_backtest(result)

        # 汇总统计
        valid_results = [r for r in results if 'error' not in r or not r.get('error')]

        if not valid_results:
            return {"error": "没有有效的回测结果"}

        # 计算总体指标
        total_hit_rate = sum(r['hit_rate'] for r in valid_results) / len(valid_results)
        total_coverage = sum(r['coverage'] for r in valid_results) / len(valid_results)
        avg_hit_perf = 0
        if any(r['hits'] for r in valid_results):
            avg_hit_perf = sum(r['avg_hit_performance'] for r in valid_results if r['hits']) / len([r for r in valid_results if r['hits']])

        # 按日期汇总
        summary = []
        for r in valid_results:
            summary.append({
                'date': r['date'],
                'days': r['days'],
                'predicted': r['prediction_count'],
                'hits': r['hit_count'],
                'hit_rate': r['hit_rate'],
                'coverage': r['coverage'],
                'avg_performance': r['avg_hit_performance']
            })

        return {
            'total_predictions': len(valid_results),
            'avg_hit_rate': round(total_hit_rate, 3),
            'avg_coverage': round(total_coverage, 3),
            'avg_hit_performance': round(avg_hit_perf, 2),
            'summary': summary,
            'details': valid_results
        }


def run_backtest():
    """运行回测"""
    print("=" * 60)
    print("热点轮动预测模型回测")
    print("=" * 60)

    backtester = Backtester()
    results = backtester.run_backtest(top_n=10)

    if 'error' in results:
        print(f"回测失败：{results['error']}")
        return

    print()
    print("=" * 60)
    print("回测结果汇总")
    print("=" * 60)
    print(f"总预测次数：{results['total_predictions']}")
    print(f"平均命中率：{results['avg_hit_rate']:.1%}")
    print(f"平均覆盖度：{results['avg_coverage']:.1%}")
    print(f"命中板块平均收益：{results['avg_hit_performance']:.2f}%")

    print()
    print("=== 详细结果 ===")
    df_summary = pd.DataFrame(results['summary'])
    print(df_summary.to_string(index=False))

    print(f"\n结果已保存到数据库")

    return results


if __name__ == "__main__":
    run_backtest()
