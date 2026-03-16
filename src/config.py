"""配置模块"""
import os
from pathlib import Path


class Settings:
    """系统配置"""

    # 硅基流动 (LLM API)
    silicon_api_key: str = os.getenv("SILICON_API_KEY", "")

    # Tushare API
    tushare_token: str = os.getenv("TUSHARE_TOKEN", "")

    # 数据库配置
    db_dir: str = "db"
    db_path: str = "db/lundong.db"

    # 日志配置
    log_level: str = "INFO"


# 全局配置实例
settings = Settings()


def get_db_path() -> Path:
    """获取数据库文件路径"""
    return Path(settings.db_path)


def ensure_directories():
    """确保数据库目录存在"""
    db_dir = Path(settings.db_dir)
    db_dir.mkdir(parents=True, exist_ok=True)
