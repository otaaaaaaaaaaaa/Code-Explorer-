
import os
import logging

from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

logger = logging.getLogger(__name__)

# =====================================
# Supabase設定
# =====================================

SUPABASE_URL = os.getenv("SUPABASE_URL")

SUPABASE_KEY = os.getenv(
    "SUPABASE_SERVICE_ROLE_KEY"
)

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError(
        "Supabase環境変数が設定されていません"
    )

supabase = create_client(
    SUPABASE_URL,
    SUPABASE_KEY
)


# =====================================
# 大学コード検索
# =====================================

def search_university_codes(
    query: str,
    limit: int = 10,
    offset: int = 0
):
    try:
        response = supabase.rpc(
            "search_university_codes",
            {
                "search_query": query,
                "result_limit": limit,
                "result_offset": offset
            }
        ).execute()

        return response.data or []

    except Exception:
        logger.exception(
            "大学コード検索エラー"
        )
        raise


# =====================================
# 検索状態の保存
# =====================================

def save_search_session(
    target_id: str,
    query: str,
    next_offset: int,
    total_count: int
):
    try:
        supabase.table(
            "university_search_sessions"
        ).upsert(
            {
                "target_id": target_id,
                "search_query": query,
                "next_offset": next_offset,
                "total_count": total_count
            },
            on_conflict="target_id"
        ).execute()

    except Exception:
        logger.exception(
            "検索状態保存エラー"
        )
        raise


# =====================================
# 検索状態の取得
# =====================================

def get_search_session(target_id: str):

    try:
        response = supabase.table(
            "university_search_sessions"
        ).select(
            "*"
        ).eq(
            "target_id",
            target_id
        ).limit(1).execute()

        data = response.data or []

        if not data:
            return None

        return data[0]

    except Exception:
        logger.exception(
            "検索状態取得エラー"
        )
        raise


# =====================================
# 検索状態の削除
# =====================================

def clear_search_session(target_id: str):

    try:
        supabase.table(
            "university_search_sessions"
        ).delete().eq(
            "target_id",
            target_id
        ).execute()

    except Exception:
        logger.exception(
            "検索状態削除エラー"
        )
        raise
