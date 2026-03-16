"""财经新闻收集器 - 支持多个数据源

数据源:
1. akshare (财联社、东方财富) - 免费、实时
2. Tushare Pro - 需要 token，有限流
3. 数据库缓存 - 降级方案
"""
import os
from datetime import datetime, timedelta
from typing import List, Dict
from pathlib import Path

from db import init_db, NewsCacheStore


class NewsCollector:
    """资讯收集器"""

    def __init__(self):
        init_db()
        self.news_store = NewsCacheStore()

    def collect_from_akshare(self, source: str = "cls",
                             keywords: List[str] = None,
                             limit: int = 30) -> List[Dict]:
        """
        从 akshare 获取财经新闻

        Args:
            source: 数据源 "cls"(财联社) 或 "em"(东方财富)
            keywords: 关键词列表
            limit: 返回条数限制

        Returns:
            新闻列表
        """
        try:
            import akshare as ak
            import pandas as pd

            if source == "cls":
                # 财联社电报快讯
                df = ak.stock_info_global_cls(symbol='全部')
            else:
                # 东方财富快讯
                df = ak.stock_info_global_em()

            if df.empty:
                return []

            news_list = []
            for _, row in df.iterrows():
                title = row.get('标题', '')
                content = row.get('内容', row.get('标题', ''))

                # 关键词过滤
                if keywords:
                    if not any(kw in title or kw in content for kw in keywords):
                        continue

                news_list.append({
                    'datetime': f"{row.get('发布日期', '')} {row.get('发布时间', '')}".strip(),
                    'title': title,
                    'content': content,
                    'source': source
                })

                if len(news_list) >= limit:
                    break

            return news_list

        except Exception as e:
            print(f"akshare 获取失败：{e}")
            return []

    def collect_from_tushare(self, start_date: str = None,
                              end_date: str = None,
                              keywords: List[str] = None,
                              limit: int = 30) -> List[Dict]:
        """从 Tushare 获取财经新闻"""
        token = os.getenv("TUSHARE_TOKEN")
        if not token:
            return []

        try:
            import tushare as ts
            ts.set_token(token)
            pro = ts.pro_api()

            df = pro.news(
                start_date=start_date or (datetime.now() - timedelta(days=3)).strftime("%Y%m%d"),
                end_date=end_date or datetime.now().strftime("%Y%m%d")
            )

            if df.empty:
                return []

            news_list = []
            for _, row in df.iterrows():
                news = {
                    'datetime': row.get('datetime', ''),
                    'title': row.get('title', ''),
                    'content': row.get('content', ''),
                    'source': 'tushare'
                }
                if keywords:
                    if not any(kw in news.get("title", "") or kw in news.get("content", "") for kw in keywords):
                        continue
                news_list.append(news)
                if len(news_list) >= limit:
                    break

            return news_list

        except Exception:
            return []

    def collect_from_cache(self, keywords: List[str] = None,
                           limit: int = 30) -> List[Dict]:
        """从数据库缓存读取新闻"""
        return self.news_store.get_news(keywords=keywords, limit=limit)

    def collect_news(self, source: str = "auto",
                     keywords: List[str] = None,
                     limit: int = 30,
                     save_cache: bool = True) -> List[Dict]:
        """
        获取财经新闻（自动选择最佳数据源）

        Args:
            source: 数据源 "akshare"|"cls"|"em"|"tushare"|"cache"|"auto"
            keywords: 关键词列表
            limit: 返回条数限制
            save_cache: 是否保存到本地缓存

        Returns:
            新闻列表
        """
        if source == "auto":
            # 优先级：akshare(财联社) > akshare(东方财富) > tushare > cache
            news = self.collect_from_akshare(source="cls", keywords=keywords, limit=limit)
            if news:
                if save_cache:
                    self.save_to_cache(news)
                return news

            news = self.collect_from_akshare(source="em", keywords=keywords, limit=limit)
            if news:
                if save_cache:
                    self.save_to_cache(news)
                return news

            news = self.collect_from_tushare(keywords=keywords, limit=limit)
            if news:
                if save_cache:
                    self.save_to_cache(news)
                return news

            return self.collect_from_cache(keywords, limit)

        elif source == "akshare" or source == "cls":
            news = self.collect_from_akshare(source="cls", keywords=keywords, limit=limit)
            if save_cache and news:
                self.save_to_cache(news)
            return news

        elif source == "em":
            news = self.collect_from_akshare(source="em", keywords=keywords, limit=limit)
            if save_cache and news:
                self.save_to_cache(news)
            return news

        elif source == "tushare":
            news = self.collect_from_tushare(keywords=keywords, limit=limit)
            if save_cache and news:
                self.save_to_cache(news)
            return news

        elif source == "cache":
            return self.collect_from_cache(keywords, limit)

        else:
            news = self.collect_from_akshare(source="cls", keywords=keywords, limit=limit)
            if save_cache and news:
                self.save_to_cache(news)
            return news

    def save_to_cache(self, news_list: List[Dict]) -> None:
        """保存新闻到数据库缓存"""
        try:
            self.news_store.save_news(news_list)
        except Exception as e:
            pass  # 静默失败，不影响主流程

    def collect_industry_news(self, industries: List[str] = None,
                               limit: int = 20) -> List[Dict]:
        """
        获取特定行业相关新闻

        Args:
            industries: 行业名称列表，如 ['半导体', '新能源', 'AI']
            limit: 返回条数限制

        Returns:
            新闻列表
        """
        keywords = industries or ['行业', '板块', '概念']
        return self.collect_news(keywords=keywords, limit=limit)

    def format_news(self, news_list: List[Dict]) -> str:
        """格式化新闻为文本"""
        if not news_list:
            return ""

        lines = []
        for i, news in enumerate(news_list[:20], 1):
            title = news.get("title", "")
            content = news.get("content", "")[:100]
            pub_date = news.get("datetime", "")[:19] if news.get("datetime") else ""
            source = news.get("source", "")

            if title:
                source_tag = f"[{source.upper()}]" if source else ""
                if pub_date:
                    lines.append(f"{i}. {source_tag} {title} ({pub_date})")
                else:
                    lines.append(f"{i}. {source_tag} {title}")
                if content and content != title:
                    lines.append(f"   {content}...")

        return "\n".join(lines)


def collect_ths_news(source: str = "auto", days: int = 3,
                      keywords: List[str] = None) -> str:
    """
    收集财经新闻并格式化

    Args:
        source: 数据源 "akshare"|"cls"|"em"|"tushare"|"auto"
        days: 最近 N 天（仅用于 tushare）
        keywords: 关键词列表

    Returns:
        格式化后的新闻文本
    """
    collector = NewsCollector()
    news_list = collector.collect_news(source=source, keywords=keywords, limit=30)
    return collector.format_news(news_list)


if __name__ == "__main__":
    print("=" * 50)
    print("测试新闻收集器")
    print("=" * 50)

    # 测试 akshare 财联社
    print("\n1. 测试 akshare(财联社)...")
    collector = NewsCollector()
    news_list = collector.collect_from_akshare(source="cls", limit=5)
    for news in news_list:
        print(f"  - {news['title'][:50]}...")

    # 测试 akshare 东方财富
    print("\n2. 测试 akshare(东方财富)...")
    news_list = collector.collect_from_akshare(source="em", limit=5)
    for news in news_list:
        print(f"  - {news['title'][:50]}...")

    # 测试自动模式
    print("\n3. 测试自动模式...")
    news_text = collect_ths_news(source="auto")
    if news_text:
        print(news_text[:500])
    else:
        print("未获取到新闻")
