#!/usr/bin/env python
"""
数据更新工具

从 Tushare 更新最新的市场数据到数据库。使用 ths_daily 接口获取同花顺板块数据。

用法:
    python src/update_data.py              # 更新最近数据
    python src/update_data.py --days 10    # 指定天数
    python src/update_data.py --all        # 重新采集全部历史数据
"""
import sys
import os
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import argparse
from datetime import datetime, timedelta
from config import ensure_directories
from db import init_db, ConceptDataStore, ConceptNameStore


def get_latest_trade_date() -> str:
    """获取数据库中最新的交易日期"""
    from db import get_db
    db = get_db()
    result = db.fetchone("SELECT MAX(trade_date) as max_date FROM concept_data")
    if result and result[0]:
        return result[0]
    return None


def collect_concept_names():
    """采集板块名称数据 - 使用 ths_index 接口"""
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        print("警告：TUSHARE_TOKEN 未配置")
        return False

    try:
        import tushare as ts
        ts.set_token(token)
        pro = ts.pro_api()

        # 获取同花顺指数列表
        df = pro.ths_index()
        if df is None or df.empty:
            print("无法获取板块列表")
            return False

        # 筛选主要板块类型（排除北交所 87xxxx）
        target = df[df['ts_code'].str.startswith(('881', '882', '885'), na=False)]

        name_store = ConceptNameStore()
        count = 0
        for _, row in target.iterrows():
            ts_code = row.get('ts_code', '')
            name = row.get('name', '')
            if ts_code and name:
                name_store.save_name(ts_code, name)
                count += 1

        print(f"采集板块名称：{count} 条")
        return True
    except Exception as e:
        print(f"采集板块名称失败：{e}")
        return False


def collect_concept_data(ts_code: str, start_date: str, end_date: str) -> bool:
    """采集单个板块的历史数据 - 使用 ths_daily 接口"""
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        return False

    try:
        import tushare as ts
        import pandas as pd
        ts.set_token(token)
        pro = ts.pro_api()

        # 使用 ths_daily 接口（同花顺板块专用）
        df = pro.ths_daily(ts_code=ts_code, start_date=start_date, end_date=end_date)

        if df is None or df.empty:
            return False

        data_store = ConceptDataStore()
        data_store.save_concept_data(df)
        return True
    except Exception as e:
        print(f"采集 {ts_code} 失败：{e}")
        return False


def update_data(days: int = 5):
    """更新最近 N 天的数据"""
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        print("错误：TUSHARE_TOKEN 未配置")
        print("提示：export TUSHARE_TOKEN=your_token")
        return False

    # 获取最新交易日期
    latest_date = get_latest_trade_date()
    if not latest_date:
        print("数据库为空，请先采集历史数据")
        return False

    print(f"数据库最新交易日：{latest_date}")

    # 计算采集日期范围
    latest_dt = datetime.strptime(latest_date, "%Y%m%d")
    start_dt = latest_dt + timedelta(days=1)
    end_dt = datetime.now()

    # 获取板块列表
    from db import get_db
    db = get_db()
    codes = db.fetchall("SELECT DISTINCT ts_code FROM concept_data")

    if not codes:
        print("无板块数据")
        return False

    start_date = start_dt.strftime("%Y%m%d")
    end_date = end_dt.strftime("%Y%m%d")

    print(f"采集区间：{start_date} - {end_date}")
    print(f"板块数量：{len(codes)}")

    success_count = 0
    for i, (ts_code,) in enumerate(codes, 1):
        if collect_concept_data(ts_code, start_date, end_date):
            success_count += 1
            print(f"  [{i}/{len(codes)}] ✓ {ts_code}")
        else:
            print(f"  [{i}/{len(codes)}] ✗ {ts_code} (无数据)")

        # 限流控制
        if i % 10 == 0:
            time.sleep(0.5)

    print(f"\n采集完成：{success_count}/{len(codes)} 板块成功")
    return True


def collect_all_history():
    """重新采集全部历史数据"""
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        print("错误：TUSHARE_TOKEN 未配置")
        return False

    print("开始采集全部历史数据...")

    # 先采集板块名称
    if not collect_concept_names():
        print("板块名称采集失败")
        return False

    # 获取所有板块代码
    from db import get_db
    db = get_db()
    codes = db.fetchall("SELECT DISTINCT ts_code FROM concept_names")

    if not codes:
        print("无板块代码")
        return False

    # 采集历史数据（从 2020 年至今）
    start_date = "20200101"
    end_date = datetime.now().strftime("%Y%m%d")

    print(f"采集区间：{start_date} - {end_date}")
    print(f"板块数量：{len(codes)}")

    success_count = 0
    for i, (ts_code,) in enumerate(codes, 1):
        if collect_concept_data(ts_code, start_date, end_date):
            success_count += 1
            print(f"  [{i}/{len(codes)}] ✓ {ts_code}")

        # 限流控制
        if i % 10 == 0:
            time.sleep(0.5)

    print(f"\n采集完成：{success_count}/{len(codes)} 板块成功")
    return True


def main():
    parser = argparse.ArgumentParser(description='A 股热点轮动 - 数据更新工具')
    parser.add_argument('--days', '-d', type=int, default=5, help='更新最近 N 天数据，默认 5 天')
    parser.add_argument('--all', '-a', action='store_true', help='重新采集全部历史数据')

    args = parser.parse_args()

    ensure_directories()
    init_db()

    print("=" * 60)
    print("A 股热点轮动 - 数据更新工具")
    print("=" * 60)
    print(f"运行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    if args.all:
        print("\n模式：全量采集")
        success = collect_all_history()
    else:
        print(f"\n模式：增量更新（最近 {args.days} 天）")
        success = update_data(days=args.days)

    print("\n" + "=" * 60)
    if success:
        print("数据更新完成!")
    else:
        print("数据更新失败!")
    print("=" * 60)


if __name__ == "__main__":
    main()