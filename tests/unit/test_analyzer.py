"""单元测试"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../src'))

from simple_analyzer import SimpleAnalyzer


def test_analyzer_init():
    """测试分析器初始化"""
    analyzer = SimpleAnalyzer()
    assert analyzer is not None


def test_load_data():
    """测试数据加载"""
    analyzer = SimpleAnalyzer()
    df = analyzer.load_data()
    assert df is not None
    assert len(df) > 0
    assert 'trade_date' in df.columns
    assert 'ts_code' in df.columns