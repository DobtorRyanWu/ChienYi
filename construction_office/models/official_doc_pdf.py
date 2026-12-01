# -*- coding: utf-8 -*-
"""電子公文 PDF 抽字帶欄位（淞源 11-26 清單；使用者 11-28 定案：抽電子公文 PDF 的文字，掃描檔照舊手填）。

這支檔案不依賴 Odoo（純函式），方便單獨測試。輸入是使用者上傳的 PDF——不可信：
* 檔案大小與頁數都設上限（公文的主旨、字號都在第一頁，只讀第一頁）。
* 任何抽字失敗一律吞掉、回「讀不出來」，只記 log（只記例外的類別，不記內容），不把例外細節交給呼叫端。
* 帶出的全是純文字（不含 HTML），呼叫端也只能當純文字用。
* 用容器現成的 pdfminer（不新增套件）。掃描檔（圖片 PDF）抽不出字，回「掃描檔」，什麼都不帶。
"""
import logging
import re
import subprocess
import sys
import unicodedata
from datetime import date

_logger = logging.getLogger(__name__)

STATUS_OK = 'ok'                    # 抽到文字（不代表四個欄位都抽得到）
STATUS_SCANNED = 'scanned'          # 抽不出字：多半是掃描檔
STATUS_NOT_PDF = 'not_pdf'          # 不是 PDF（或沒內容）
STATUS_TOO_LARGE = 'too_large'      # 超過大小上限
STATUS_UNREADABLE = 'unreadable'    # 壞檔、加密檔、解析失敗

MAX_PDF_BYTES = 10 * 1024 * 1024    # 檔案大小上限
MAX_PAGES = 1                       # 只讀第一頁
MAX_TEXT_CHARS = 20000              # 第一頁文字最多取這麼多（公文一頁遠低於此）
CHILD_MEMORY_BYTES = 512 * 1024 * 1024   # 抽字子行程的位址空間上限（含 Python 與 pdfminer 本身）
CHILD_CPU_SECONDS = 10              # 抽字子行程的 CPU 秒數上限
CHILD_TIMEOUT_SECONDS = 20          # 抽字子行程的牆鐘逾時（含啟動）
PDF_MAGIC = b'%PDF-'
PDF_MAGIC_WINDOW = 1024             # PDF 規格允許檔頭前面有少量雜訊
MAX_SUBJECT_CHARS = 300             # 同手機新增頁主旨欄的上限
MAX_ORGANIZATION_CHARS = 200
MAX_DOC_NUMBER_CHARS = 100
ROC_YEAR_OFFSET = 1911
MAX_ROC_YEAR = 200                  # 民國 200 年以內才當日期（擋掉亂抓到的數字）
# 抽出文字裡若連一個字都沒有，就是掃描檔
MEANINGFUL_CHAR = re.compile(r'[0-9A-Za-z㐀-鿿]')

# 騎縫的裝訂線：一排「.」與「裝」「訂」「線」，還有頁碼
BINDING_WORD = '裝訂線'
BINDING_CHARS = frozenset('.．。裝訂線')
PAGE_NUMBER = re.compile(r'第\s*\d+\s*頁\s*[，,]?\s*共\s*\d+\s*頁')
# 康熙部首、部首補充（有些公文 PDF 的字型把「工」存成「⼯」）：逐字用相容正規化換回一般漢字
RADICAL_BLOCKS = ((0x2E80, 0x2EFF), (0x2F00, 0x2FDF))
RADICAL_FIXES = {'\u2ea0': '民'}     # 「⺠」（部首補充）沒有相容對應，手動換；公文裡的「中華民國」就是這個字
FULLWIDTH_DIGITS = str.maketrans('０１２３４５６７８９', '0123456789')

DATE_AFTER_LABEL = re.compile(
    r'發文日期\s*[:：]?\s*(?:中華民國)?\s*(\d{1,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日')
DATE_WITH_ERA = re.compile(r'中華民國\s*(\d{1,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日')
DOC_NUMBER = re.compile(r'發文字號\s*[:：]?\s*(\S{2,60}?號)')
SUBJECT = re.compile(
    r'主旨\s*[:：]\s*(.*?)(?=\s*(?:說明|辦法|擬辦|正本|副本)\s*[:：]|\Z)', re.S)
RECIPIENT = re.compile(r'受文者\s*[:：]\s*(\S+)')
RECIPIENT_PLACEHOLDERS = ('如正副本', '如行文單位', '如說明')
# 發文機關：文件開頭「○○○○ 函」（也有「書函」「開會通知單」「公告」，稿件會寫「函（稿）」）
HEADER_END = re.compile(r'受文者|發文日期|發文字號')
HEADER_LIMIT = 400
ORGANIZATION = re.compile(
    r'(?:(?<=\s)|^)(\S{2,60}?)\s*(?:書函|函|開會通知單|公告)\s*(?:[（(]稿[）)])?(?=\s|$)', re.M)
ASCII_WORD_GAP = re.compile(r'(?<=[0-9A-Za-z])\s+(?=[0-9A-Za-z])')
GAP_MARK = '\x00'


def _normalize_char(char):
    code = ord(char)
    if char in RADICAL_FIXES:
        return RADICAL_FIXES[char]
    if any(low <= code <= high for low, high in RADICAL_BLOCKS):
        return unicodedata.normalize('NFKC', char)
    return char


def clean_pdf_text(text):
    """抽出的文字去掉騎縫的裝訂線與雜字、頁碼；全形數字換半形、部首字換回一般漢字。"""
    text = ''.join(_normalize_char(char) for char in (text or '')).translate(FULLWIDTH_DIGITS)
    text = text.replace(BINDING_WORD, '\n')
    text = PAGE_NUMBER.sub('', text)
    lines = []
    for line in text.splitlines():
        stripped = line.strip().strip('　')
        if stripped and not all(char in BINDING_CHARS or char.isspace() for char in stripped):
            lines.append(line.strip())
    return '\n'.join(lines)


def _roc_date(year, month, day):
    """民國年月日 → date；不合法回 None。"""
    year = int(year)
    if not 1 <= year <= MAX_ROC_YEAR:
        return None
    try:
        return date(year + ROC_YEAR_OFFSET, int(month), int(day))
    except ValueError:
        return None


def _join_wrapped(text):
    """跨行的句子接回去：中文字之間的換行與空白拿掉，英數字之間留一個空白。"""
    text = ASCII_WORD_GAP.sub(GAP_MARK, text)
    return re.sub(r'\s+', '', text).replace(GAP_MARK, ' ').strip()


def parse_official_doc_text(text):
    """從（已清理的）公文文字找欄位。找不到的欄位不放進結果。

    回傳 dict，可能含：subject（主旨）、doc_date（date）、doc_number（發文字號）、
    organization（發文機關）、recipient（受文者）。
    """
    text = text or ''
    fields = {}
    match = DATE_AFTER_LABEL.search(text)
    if match is None:
        match = DATE_WITH_ERA.search(text)
    if match:
        parsed = _roc_date(*match.groups())
        if parsed:
            fields['doc_date'] = parsed
    match = DOC_NUMBER.search(text)
    if match and ('字' in match.group(1) or '第' in match.group(1)):
        fields['doc_number'] = match.group(1)[:MAX_DOC_NUMBER_CHARS]
    match = SUBJECT.search(text)
    if match:
        subject = _join_wrapped(match.group(1))
        if subject:
            fields['subject'] = subject[:MAX_SUBJECT_CHARS]
    head_end = HEADER_END.search(text)
    header = text[:head_end.start()] if head_end else text[:HEADER_LIMIT]
    match = ORGANIZATION.search(header[:HEADER_LIMIT])
    if match:
        fields['organization'] = match.group(1)[:MAX_ORGANIZATION_CHARS]
    match = RECIPIENT.search(text)
    if match and match.group(1) not in RECIPIENT_PLACEHOLDERS:
        fields['recipient'] = match.group(1)[:MAX_ORGANIZATION_CHARS]
    return fields


class PdfChildError(Exception):
    """抽字子行程沒有正常結束（被記憶體／CPU 上限殺掉、或 pdfminer 丟例外）。"""


# 抽字放在子行程、自己設記憶體與 CPU 上限：惡意 PDF（例：3 MB 的壓縮內容流解開是 3 GB）
# 只會讓子行程被殺，不會撐爆 Odoo 行程（2026-12-01 審查 #1：同行程解析會被 OOM kill）。
# 子行程用 -I（不讀環境變數與使用者目錄），先設上限再匯入 pdfminer。
_CHILD_CODE = '''
import resource, sys
memory, cpu, pages, chars = (int(value) for value in sys.argv[1:5])
resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
from io import BytesIO
from pdfminer.high_level import extract_text
text = extract_text(BytesIO(sys.stdin.buffer.read()), maxpages=pages)
sys.stdout.buffer.write(text[:chars].encode('utf-8'))
'''


def extract_first_page_text(raw):
    """PDF 的第一頁文字（在有上限的子行程裡抽）；失敗丟例外（呼叫端統一吞掉）。"""
    result = subprocess.run(
        [sys.executable, '-I', '-c', _CHILD_CODE, str(CHILD_MEMORY_BYTES), str(CHILD_CPU_SECONDS),
         str(MAX_PAGES), str(MAX_TEXT_CHARS)],
        input=bytes(raw), capture_output=True, timeout=CHILD_TIMEOUT_SECONDS, check=False)
    if result.returncode != 0:
        raise PdfChildError(f'抽字子行程退出碼 {result.returncode}')
    return result.stdout.decode('utf-8', errors='replace')


def read_official_doc_pdf(raw):
    """讀一份上傳的 PDF，回傳 {'status': STATUS_*, 'fields': {...}}；永遠不丟例外。"""
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        return {'status': STATUS_NOT_PDF, 'fields': {}}
    if len(raw) > MAX_PDF_BYTES:
        return {'status': STATUS_TOO_LARGE, 'fields': {}}
    if PDF_MAGIC not in bytes(raw[:PDF_MAGIC_WINDOW]):
        return {'status': STATUS_NOT_PDF, 'fields': {}}
    try:
        text = clean_pdf_text(extract_first_page_text(bytes(raw)))
        fields = parse_official_doc_text(text) if MEANINGFUL_CHAR.search(text) else {}
    except Exception as exc:  # noqa: BLE001 - 不可信輸入：任何失敗都當讀不出來，細節只進 log
        _logger.warning('公文 PDF 抽字失敗（%s）', type(exc).__name__)
        return {'status': STATUS_UNREADABLE, 'fields': {}}
    if not MEANINGFUL_CHAR.search(text):
        return {'status': STATUS_SCANNED, 'fields': {}}
    return {'status': STATUS_OK, 'fields': fields}
