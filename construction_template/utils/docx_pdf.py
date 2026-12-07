# -*- coding: utf-8 -*-
"""docx → PDF（LibreOffice headless）。

給「手機上直接列印」用：手機沒有標楷體，Word 檔打開會被換字；伺服器轉成 PDF 就跟電腦印的一樣。
2026-11-30 實測（淞源 1126，自主檢查表 3 張照片）：與 Windows Word 匯出的 PDF 頁數相同、
逐頁文字相同（紀錄在 .claude/scratch/20261130-songyuan-3items/a1/）。

兩個前提，缺一個就不轉（不出「字型被換掉」的 PDF）：
  1. 有 soffice（Dockerfile ① 的 libreoffice-writer）；
  2. 有字型以「標楷體」這個名稱登記（Dockerfile 的 fonts-cjk-tc.conf 把教育部標準楷書掛上這個名字）。
     表單樣板指定的是標楷體；沒有的話 LibreOffice 會靜默換成黑體，印出來不像原表。

每次轉檔用自己的 LibreOffice 設定檔（-env:UserInstallation 指到暫存夾），同時轉多份不會互鎖。
**不改 HOME**（2026-12-07）：原本照 dobtor_doc_editor 的 fill_template 把 HOME 指到暫存夾，但 fontconfig
也是從 HOME 找「帳號自己裝的字型」（~/.local/share/fonts、~/.config/fontconfig）；字型裝在那裡的站
（正式站：映像沒有標楷體，字型放在資料目錄）會變成「檢查說有標楷體、轉檔那一刻卻找不到」，
印出被換字的 PDF 而且沒有任何錯誤。檢查（fc-list）與轉檔（soffice）必須在同一個環境下跑。
實測紀錄：.claude/scratch/20261207-songyuan-5items/m11_merge/fontkit/（沒有楷體的舊映像＋家目錄字型）。

訊息直接寫中文、不包 _()：這裡是模組層級的函式，呼叫堆疊上沒有 self／env，Odoo 18 的 _() 找不到語言
會每次印一筆帶整段堆疊的 WARNING（2026-11-30 測試 log 實際出現）；本專案也沒有這些字串的翻譯檔。
"""
import functools
import logging
import os
import shutil
import subprocess
import tempfile

from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

SOFFICE_BIN = 'soffice'
FC_LIST_BIN = 'fc-list'
# 一張含照片的檢查表實測約數秒；給到這麼久是留給機器忙的時候
SOFFICE_TIMEOUT_SECONDS = 120
FC_LIST_TIMEOUT_SECONDS = 10
# 表單樣板指定、轉檔環境一定要有的字型名稱
REQUIRED_FONT_FAMILIES = ('標楷體',)
PDF_MAGIC = b'%PDF'
# 每次轉檔自己的 LibreOffice 設定檔放在暫存夾底下的這個子資料夾（用完整個暫存夾一起刪）
SOFFICE_PROFILE_DIRNAME = 'lo_profile'
SOFFICE_PROFILE_ARG = '-env:UserInstallation=file://%s'
DOCX_SUFFIX = '.docx'
PDF_SUFFIX = '.pdf'
# 錯誤訊息最多帶這麼多字的 soffice 輸出（寫進 log，不給使用者看）
STDERR_LOG_CHARS = 500


def _font_installed(family):
    """系統裡有沒有字型以這個 family 名稱登記（fc-list 只列名稱完全相符的，不做替代）。"""
    fc_list = shutil.which(FC_LIST_BIN)
    if not fc_list:
        return False
    try:
        proc = subprocess.run(
            [fc_list, family, 'family'], capture_output=True,
            timeout=FC_LIST_TIMEOUT_SECONDS, check=True)
    except (subprocess.SubprocessError, OSError):
        return False
    return bool(proc.stdout.strip())


@functools.lru_cache(maxsize=1)
def unavailable_reason():
    """這個環境不能轉 PDF 的原因；可以轉回空字串。

    結果記到行程結束：裝了元件要重啟服務才會生效（每次開頁都跑 fc-list 太浪費）。
    """
    if not shutil.which(SOFFICE_BIN):
        return '這個站沒有安裝 LibreOffice'
    missing = [family for family in REQUIRED_FONT_FAMILIES if not _font_installed(family)]
    if missing:
        return '這個站缺少字型「%s」' % '、'.join(missing)
    return ''


def pdf_available():
    """這個環境能不能把套印出來的 docx 轉成 PDF。"""
    return not unavailable_reason()


def pdf_filename(docx_name):
    """檔名的 .docx 換成 .pdf（不是 .docx 結尾就直接加上 .pdf）。"""
    name = docx_name or ''
    if name.lower().endswith(DOCX_SUFFIX):
        name = name[:-len(DOCX_SUFFIX)]
    return name + PDF_SUFFIX


def docx_to_pdf(content):
    """把 docx 的 bytes 轉成 PDF 的 bytes。轉不了一律 UserError（說明原因與替代做法）。"""
    reason = unavailable_reason()
    if reason:
        raise UserError('無法產生 PDF：%s。\n請先用「匯出檢查表（Word）」，或請管理員安裝後再試。' % reason)

    with tempfile.TemporaryDirectory(prefix='cy_docx_pdf_') as tmpdir:
        src = os.path.join(tmpdir, 'form' + DOCX_SUFFIX)
        dst = os.path.join(tmpdir, 'form' + PDF_SUFFIX)
        with open(src, 'wb') as handle:
            handle.write(content)
        try:
            # 設定檔用參數指到暫存夾（同時轉多份不會互鎖）；環境變數原樣沿用，不動 HOME（見檔頭）
            proc = subprocess.run(
                [SOFFICE_BIN, SOFFICE_PROFILE_ARG % os.path.join(tmpdir, SOFFICE_PROFILE_DIRNAME),
                 '--headless', '--norestore', '--convert-to', 'pdf', '--outdir', tmpdir, src],
                capture_output=True, timeout=SOFFICE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            _logger.error('docx 轉 PDF 逾時（%s 秒）', SOFFICE_TIMEOUT_SECONDS)
            raise UserError('產生 PDF 逾時，請稍後再試；急用可以先用「匯出檢查表（Word）」。')
        except OSError as exc:
            _logger.error('docx 轉 PDF 無法啟動 soffice：%s', exc)
            raise UserError('產生 PDF 失敗（轉檔程式無法啟動），請先用「匯出檢查表（Word）」。')

        if proc.returncode != 0 or not os.path.exists(dst):
            _logger.error(
                'docx 轉 PDF 失敗 rc=%s：%s', proc.returncode,
                (proc.stderr or proc.stdout or b'').decode('utf-8', 'replace')[:STDERR_LOG_CHARS])
            raise UserError('產生 PDF 失敗，請先用「匯出檢查表（Word）」，並把這張檢查表的編號告訴管理員。')
        with open(dst, 'rb') as handle:
            pdf = handle.read()

    if not pdf.startswith(PDF_MAGIC):
        _logger.error('docx 轉 PDF 產出的檔案不是 PDF（開頭 %r）', pdf[:8])
        raise UserError('產生 PDF 失敗（產出的檔案不正確），請先用「匯出檢查表（Word）」。')
    return pdf
