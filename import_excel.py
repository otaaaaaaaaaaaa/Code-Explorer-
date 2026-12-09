
import os
import re
import logging
import unicodedata

from pathlib import Path
from dotenv import load_dotenv
from openpyxl import load_workbook
from supabase import create_client


# =====================================
# 基本設定
# =====================================

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s [%(levelname)s] "
        "%(message)s"
    )
)

logger = logging.getLogger(__name__)

SUPABASE_URL = os.getenv("SUPABASE_URL")

SUPABASE_KEY = os.getenv(
    "SUPABASE_SERVICE_ROLE_KEY"
)

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError(
        "Supabase環境変数がありません"
    )

supabase = create_client(
    SUPABASE_URL,
    SUPABASE_KEY
)

BASE_DIR = Path(__file__).resolve().parent

FILE_CANDIDATES = [
    "１１月code.xlsx",
    "１１月code(1).xlsx"
]

SHEET_NAME = "大学名称2637"

TABLE_NAME = "university_codes"

BATCH_SIZE = 500

EXPECTED_DATA_ROWS = 28379


# =====================================
# Excelファイル検索
# =====================================

def find_excel_file():

    for filename in FILE_CANDIDATES:

        path = BASE_DIR / filename

        if path.exists():
            return path

    raise FileNotFoundError(
        "Excelファイルが見つかりません。\n"
        + "\n".join(FILE_CANDIDATES)
    )


# =====================================
# データ整形
# =====================================

def clean(value):

    if value is None:
        return ""

    value = str(value).strip()

    if value.startswith("'"):
        value = value[1:]

    return value.strip()


def normalize(value):

    value = clean(value)

    value = unicodedata.normalize(
        "NFKC",
        value
    )

    value = re.sub(
        r"\s+",
        "",
        value
    )

    return value


# =====================================
# 列名
# =====================================

EXPECTED_HEADERS = [
    "大学ｺｰﾄﾞ",
    "学部ｺｰﾄﾞ",
    "学科ｺｰﾄﾞ",
    "日程ｺｰﾄﾞ",
    "方式ｺｰﾄﾞ",
    "code",
    "小分類CD",
    "大学名",
    "学部名",
    "学科名",
    "日程",
    "入試方式",
    "小分類名",
    "募集単位",
    "県CD"
]


COLUMN_NAMES = [
    "university_code",
    "faculty_code",
    "department_code",
    "schedule_code",
    "method_code",
    "code",
    "classification_code",
    "university_name",
    "faculty_name",
    "department_name",
    "schedule",
    "entrance_method",
    "classification_name",
    "recruitment_unit",
    "prefecture_code"
]


SEARCH_COLUMNS = [
    "university_name",
    "faculty_name",
    "department_name",
    "schedule",
    "entrance_method",
    "classification_name",
    "recruitment_unit"
]


# =====================================
# レコード作成
# =====================================

def create_record(row):

    values = [
        clean(value)
        for value in row[:15]
    ]

    if len(values) != 15:
        return None

    record = dict(
        zip(COLUMN_NAMES, values)
    )

    if not record["code"]:
        return None

    normalized_names = [
        normalize(record[column])
        for column in SEARCH_COLUMNS
        if normalize(record[column])
    ]

    record["search_text"] = " ".join(
        normalized_names
    )

    record["search_text_compact"] = "".join(
        normalized_names
    )

    return record


# =====================================
# Supabase登録
# =====================================

def upload_batch(batch):

    if not batch:
        return

    supabase.table(
        TABLE_NAME
    ).upsert(
        batch,
        on_conflict="code"
    ).execute()


# =====================================
# メイン処理
# =====================================

def main():

    file_path = find_excel_file()

    logger.info(
        "Excel読み込み開始: %s",
        file_path.name
    )

    workbook = load_workbook(
        file_path,
        read_only=True,
        data_only=True
    )

    try:

        if SHEET_NAME not in workbook.sheetnames:
            raise ValueError(
                "指定されたシートがありません"
            )

        sheet = workbook[SHEET_NAME]

        header_row = next(
            sheet.iter_rows(
                min_row=1,
                max_row=1,
                values_only=True
            )
        )

        headers = [
            clean(value)
            for value in header_row
        ]

        if headers != EXPECTED_HEADERS:
            raise ValueError(
                "Excelの列構成が想定と異なります。\n"
                f"実際: {headers}"
            )

        batch = []

        seen_codes = set()

        total = 0

        logger.info(
            "データ登録開始"
        )

        for row in sheet.iter_rows(
            min_row=2,
            values_only=True
        ):

            record = create_record(row)

            if record is None:
                continue

            code = record["code"]

            if code in seen_codes:
                raise ValueError(
                    f"codeが重複しています: {code}"
                )

            seen_codes.add(code)

            batch.append(record)

            total += 1

            if len(batch) >= BATCH_SIZE:

                upload_batch(batch)

                logger.info(
                    "%s件登録完了",
                    total
                )

                batch = []

        if batch:
            upload_batch(batch)

        if total != EXPECTED_DATA_ROWS:
            raise ValueError(
                f"登録対象件数が異なります。"
                f"期待値={EXPECTED_DATA_ROWS}, "
                f"実際={total}"
            )

        logger.info(
            "登録完了: %s件",
            total
        )

    finally:

        workbook.close()


if __name__ == "__main__":

    main()
