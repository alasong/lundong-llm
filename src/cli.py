"""A 股热点轮动预测系统 - CLI 入口"""
import sys
import os
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import ensure_directories


def main():
    """LLM 预测入口"""
    parser = argparse.ArgumentParser(description="A 股热点轮动预测系统")
    parser.add_argument('--days', '-d', type=int, default=3, help='预测未来 N 天，默认 3 天')
    parser.add_argument('--date', type=str, default=None, help='指定分析日期 YYYYMMDD，默认最新')
    parser.add_argument('--collect', '-c', action='store_true', help='先采集最新数据再预测')
    parser.add_argument('--news', '-n', type=str, default=None, help='结合最新消息/新闻')
    parser.add_argument('--news-file', type=str, default=None, help='从文件读取消息/新闻')
    parser.add_argument('--ths-news', '-t', action='store_true', help='从 Tushare/akshare 获取资讯（自动选择）')
    parser.add_argument('--news-source', '-s', type=str, choices=['akshare', 'cls', 'em', 'tushare', 'auto'],
                        default='auto', help='新闻数据源：akshare/cls(财联社)/em(东方财富)/tushare/auto,默认 auto')
    parser.add_argument('--strategy', type=str, choices=['momentum', 'reversal', 'balanced'],
                        default='balanced', help='策略模式：momentum(动量追涨)/reversal(反转抄底)/balanced(平衡),默认 balanced')
    args = parser.parse_args()

    ensure_directories()

    # 检查 API Key
    if not os.getenv("SILICON_API_KEY"):
        print("警告：SILICON_API_KEY 未配置，将无法调用 LLM")
        print("提示：export SILICON_API_KEY=your_api_key")
        return

    # 采集最新数据（可选）
    if args.collect:
        print("正在采集最新数据...")
        from models.llm_predictor import collect_latest_data
        collect_latest_data()

    # 读取新闻（从文件、命令行或 Tushare）
    news = args.news
    if args.news_file:
        try:
            with open(args.news_file, 'r', encoding='utf-8') as f:
                news = f.read()
            print(f"已读取新闻文件：{args.news_file}")
        except Exception as e:
            print(f"读取新闻文件失败：{e}")

    # 从 Tushare/akshare 获取资讯
    if args.ths_news:
        print("正在获取财经资讯...")
        from data.news_collector import collect_ths_news
        from simple_analyzer import SimpleAnalyzer

        # 获取强势板块代码用于新闻收集
        try:
            analyzer = SimpleAnalyzer()
            df = analyzer.load_data()
            date = args.date if args.date else df['trade_date'].max()
            rotation = analyzer.analyze_rotation(df, date)
            strong_codes = list(rotation.get('strong_concepts', {}).keys())[:10]

            # 获取板块名称作为关键词（使用更简短的关键词）
            strong_names = [analyzer.get_concept_name(code) for code in strong_codes]
            # 提取关键词（取名称中的核心词）
            keywords = [name[:2] for name in strong_names if name]  # 取前 2 个字作为关键词

            # 先获取一般新闻，再获取行业相关新闻
            ths_news_text = collect_ths_news(source=args.news_source)
            if not ths_news_text:
                # 降级：获取行业相关新闻
                ths_news_text = collect_ths_news(source=args.news_source, keywords=keywords[:10])

            if ths_news_text:
                news = (news + "\n\n" + ths_news_text) if news else ths_news_text
                print("已获取财经资讯")
            else:
                print("未获取到财经资讯")
        except Exception as e:
            print(f"获取资讯失败：{e}")

    from models.llm_predictor import run_llm_prediction
    result = run_llm_prediction(date=args.date, days=args.days, news=news, strategy=args.strategy)

    if result.get("llm_analysis", {}).get("success"):
        print("\nLLM 预测成功!")
    else:
        error = result.get("llm_analysis", {}).get("error", "未知错误")
        print(f"LLM 预测失败：{error}")


if __name__ == "__main__":
    main()
