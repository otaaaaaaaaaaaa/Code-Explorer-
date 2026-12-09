
import os
import re
import logging
import unicodedata

from contextlib import asynccontextmanager

from fastapi import (
    FastAPI,
    Request,
    HTTPException
)

from linebot.v3 import WebhookHandler

from linebot.v3.exceptions import (
    InvalidSignatureError
)

from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    ReplyMessageRequest,
    TextMessage
)

from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent
)

import database as db


# =====================================
# 基本設定
# =====================================

logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s [%(levelname)s] "
        "%(name)s: %(message)s"
    )
)

logger = logging.getLogger(__name__)

CHANNEL_ACCESS_TOKEN = os.getenv(
    "LINE_CHANNEL_ACCESS_TOKEN"
)

CHANNEL_SECRET = os.getenv(
    "LINE_CHANNEL_SECRET"
)

if not CHANNEL_ACCESS_TOKEN or not CHANNEL_SECRET:

    raise RuntimeError(
        "LINE環境変数が設定されていません"
    )


configuration = Configuration(
    access_token=CHANNEL_ACCESS_TOKEN
)

handler = WebhookHandler(
    CHANNEL_SECRET
)

PAGE_SIZE = 10

MAX_MESSAGE_LENGTH = 4500

MAX_REPLY_MESSAGES = 5


# =====================================
# FastAPI
# =====================================

@asynccontextmanager
async def lifespan(app: FastAPI):

    logger.info(
        "大学コードBOT起動"
    )

    yield

    logger.info(
        "大学コードBOT終了"
    )


app = FastAPI(
    title="大学コード検索BOT",
    lifespan=lifespan
)


# =====================================
# 入力文字列の正規化
# =====================================

def normalize_query(text: str) -> str:

    text = unicodedata.normalize(
        "NFKC",
        text
    )

    text = text.strip()

    text = re.sub(
        r"\s+",
        " ",
        text
    )

    # 東京科学大学 → 東京科学大
    text = text.replace(
        "東京科学大学",
        "東京科学大"
    )

    # 東京科学大学 工学院
    # 東京科学大 工学院
    # 東京科学大工学院
    # をExcel表記に合わせる

    text = text.replace(
        "東京科学大工学院",
        "東京科学大 工"
    )

    text = text.replace(
        "東京科学大 工学院",
        "東京科学大 工"
    )

    return text.strip()


# =====================================
# LINE送信先ID
# =====================================

def get_target_id(source):

    source_type = getattr(
        source,
        "type",
        ""
    )

    if source_type == "user":

        return getattr(
            source,
            "user_id",
            None
        )

    if source_type == "group":

        return getattr(
            source,
            "group_id",
            None
        )

    if source_type == "room":

        return getattr(
            source,
            "room_id",
            None
        )

    return None


# =====================================
# 検索結果整形
# =====================================

def format_result(item, number):

    university = item.get(
        "university_name",
        ""
    )

    faculty = item.get(
        "faculty_name",
        ""
    )

    department = item.get(
        "department_name",
        ""
    )

    schedule = item.get(
        "schedule",
        ""
    )

    method = item.get(
        "entrance_method",
        ""
    )

    classification = item.get(
        "classification_name",
        ""
    )

    recruitment = item.get(
        "recruitment_unit",
        ""
    )

    code = item.get(
        "code",
        ""
    )

    lines = [
        f"【{number}】",
        f"大学名：{university}",
        f"学部名：{faculty or '指定なし'}",
        f"学科名：{department or '指定なし'}",
        f"日程：{schedule or '記載なし'}",
        f"入試方式：{method or '記載なし'}"
    ]

    if classification:

        lines.append(
            f"小分類名：{classification}"
        )

    if recruitment:

        lines.append(
            f"募集単位：{recruitment}"
        )

    lines.append(
        f"code：{code}"
    )

    return "\n".join(lines)


# =====================================
# LINEメッセージ分割
# =====================================

def split_messages(text):

    messages = []

    current = ""

    blocks = text.split("\n\n")

    for block in blocks:

        candidate = (
            current + "\n\n" + block
            if current
            else block
        )

        if len(candidate) <= MAX_MESSAGE_LENGTH:

            current = candidate

            continue

        if current:

            messages.append(current)

            current = ""

        # 長いブロックも分割する

        while len(block) > MAX_MESSAGE_LENGTH:

            messages.append(
                block[:MAX_MESSAGE_LENGTH]
            )

            block = block[MAX_MESSAGE_LENGTH:]

        current = block

    if current:

        messages.append(current)

    if len(messages) > MAX_REPLY_MESSAGES:

        raise ValueError(
            "返信メッセージ数が上限を超えました"
        )

    return messages


# =====================================
# LINE返信
# =====================================

def reply_text(reply_token, text):

    messages = split_messages(text)

    with ApiClient(configuration) as api_client:

        api = MessagingApi(api_client)

        api.reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=[
                    TextMessage(text=message)
                    for message in messages
                ]
            )
        )


# =====================================
# ヘルプ
# =====================================

HELP_TEXT = """大学コード検索BOTです。

大学名・学部名・学科名などを
自由に入力して送信してください。

【入力例】

東京科学大学 工学院
東京大学 理学部
早稲田大学 政治経済学部

【検索について】

・該当するcodeを検索します。
・該当する検索結果を表示します。
・複数の日程や入試方式にも対応します。
・検索結果は10件ずつ表示します。

【操作方法】

次へ
→ 続きの検索結果を表示します。

ヘルプ
→ この説明を再表示します。
"""


# =====================================
# 検索処理
# =====================================

def search_codes(query, offset=0):

    normalized = normalize_query(query)

    if not normalized:

        return []

    logger.info(
        "検索要求: %s / offset=%s",
        normalized,
        offset
    )

    return db.search_university_codes(
        normalized,
        limit=PAGE_SIZE,
        offset=offset
    )


# =====================================
# 検索結果返信
# =====================================

def send_search_results(
    reply_token,
    query,
    results,
    offset,
    total_count
):

    if not results:

        reply_text(
            reply_token,
            "検索結果が見つかりませんでした。"
        )

        return

    output = [
        "【大学コード検索結果】",
        f"検索内容：{query}",
        f"該当件数：{total_count}件",
        (
            f"表示範囲：{offset + 1}～"
            f"{offset + len(results)}件"
        ),
        ""
    ]

    for index, item in enumerate(
        results,
        start=offset + 1
    ):

        output.append(
            format_result(item, index)
        )

        output.append("")

    next_offset = offset + len(results)

    if next_offset < total_count:

        output.append(
            "続きの結果があります。"
        )

        output.append(
            "「次へ」と送信してください。"
        )

    else:

        output.append(
            "【検索結果は以上です】"
        )

    output.append(
        "出典：登録された大学コード一覧"
    )

    reply_text(
        reply_token,
        "\n".join(output)
    )


# =====================================
# 次のページ
# =====================================

def handle_next_page(
    reply_token,
    target_id
):

    if not target_id:

        reply_text(
            reply_token,
            "送信先を確認できませんでした。"
        )

        return

    session = db.get_search_session(
        target_id
    )

    if not session:

        reply_text(
            reply_token,
            "続きの検索結果はありません。\n"
            "大学名などを入力して検索してください。"
        )

        return

    query = session["search_query"]

    offset = int(
        session["next_offset"]
    )

    total_count = int(
        session["total_count"]
    )

    results = search_codes(
        query,
        offset
    )

    if not results:

        db.clear_search_session(
            target_id
        )

        reply_text(
            reply_token,
            "これ以上の検索結果はありません。"
        )

        return

    next_offset = offset + len(results)

    if next_offset < total_count:

        db.save_search_session(
            target_id,
            query,
            next_offset,
            total_count
        )

    else:

        db.clear_search_session(
            target_id
        )

    send_search_results(
        reply_token,
        query,
        results,
        offset,
        total_count
    )


# =====================================
# 新しい検索
# =====================================

def handle_new_search(
    reply_token,
    target_id,
    query
):

    normalized = normalize_query(query)

    if not normalized:

        reply_text(
            reply_token,
            "大学名・学部名・学科名を入力してください。"
        )

        return

    results = search_codes(
        normalized,
        0
    )

    if not results:

        if target_id:

            db.clear_search_session(
                target_id
            )

        reply_text(
            reply_token,
            "該当するデータが見つかりませんでした。\n\n"
            "大学名・学部名・学科名を確認して、"
            "もう一度送信してください。\n\n"
            "例：東京科学大学 工学院"
        )

        return

    total_count = int(
        results[0].get(
            "total_count",
            len(results)
        )
    )

    next_offset = len(results)

    if target_id and next_offset < total_count:

        db.save_search_session(
            target_id,
            normalized,
            next_offset,
            total_count
        )

    elif target_id:

        db.clear_search_session(
            target_id
        )

    send_search_results(
        reply_token,
        normalized,
        results,
        0,
        total_count
    )

    logger.info(
        "検索成功: %s件",
        total_count
    )


# =====================================
# LINEメッセージイベント
# =====================================

@handler.add(
    MessageEvent,
    message=TextMessageContent
)
def handle_message(event):

    text = event.message.text.strip()

    if not text:

        return

    reply_token = event.reply_token

    target_id = get_target_id(
        event.source
    )

    try:

        # ヘルプ

        command = normalize_query(text).lower()

        if command in [
            "ヘルプ",
            "help"
        ]:

            reply_text(
                reply_token,
                HELP_TEXT
            )

            return

        # 次のページ

        if command in [
            "次へ",
            "つぎへ"
        ]:

            handle_next_page(
                reply_token,
                target_id
            )

            return

        # 新しい検索

        handle_new_search(
            reply_token,
            target_id,
            text
        )

    except Exception:

        logger.exception(
            "メッセージ処理エラー"
        )

        try:

            reply_text(
                reply_token,
                "検索中にエラーが発生しました。\n"
                "時間をおいて再度お試しください。"
            )

        except Exception:

            logger.exception(
                "エラー返信にも失敗しました"
            )


# =====================================
# Webhook
# =====================================

@app.post("/callback")
async def callback(request: Request):

    signature = request.headers.get(
        "X-Line-Signature"
    )

    if not signature:

        raise HTTPException(
            status_code=400,
            detail="署名がありません"
        )

    body = await request.body()

    try:

        handler.handle(
            body.decode("utf-8"),
            signature
        )

    except InvalidSignatureError:

        logger.warning(
            "LINE署名検証エラー"
        )

        raise HTTPException(
            status_code=400,
            detail="Invalid signature"
        )

    except Exception:

        logger.exception(
            "Webhook処理エラー"
        )

        raise HTTPException(
            status_code=500,
            detail="Internal Server Error"
        )

    return {
        "status": "ok"
    }


# =====================================
# 動作確認
# =====================================

@app.get("/")
async def root():

    return {
        "status": "ok",
        "service": "university-code-bot"
    }


@app.get("/health")
async def health():

    return {
        "status": "healthy"
    }
