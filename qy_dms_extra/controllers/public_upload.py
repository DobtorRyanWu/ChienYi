# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""對外部聯絡人請求文件的公開上傳頁（不用登入）。

這是對外的入口，守則：

* 代碼字元集與長度先驗，再查資料庫；錯的、過期的、撤銷的、已完成的、資料夾進垃圾桶的一律同一個 404。
* 上傳者不能指定資料夾；檔名由模型清理；公開頁只顯示請求的標題、說明、期限與大小上限。
* 這個入口不靠登入身分（網址裡的權杖就是憑證，猜不到也不能被別的網站替使用者送出），所以關掉 CSRF；
  這樣錯誤的權杖不論有沒有 CSRF 欄位都一律先得到 404。
* 路由要寫入，所以宣告 readonly=False（核心對 auth='public' 預設是唯讀交易）。
* 請求大小在讀進記憶體之前用 content_length 擋；路由本身另有硬上限。
* 被拒絕的上傳照常回應（不丟例外），失敗次數才存得進資料庫。
* 基本限流：同一個來源位址一段時間內用錯誤代碼打太多次就回 429（單一程序內計數）。
"""
import collections
import threading
import time

from markupsafe import Markup
from werkzeug.exceptions import TooManyRequests

from odoo import http
from odoo.http import request

from ..constants import (
    BYTES_PER_MB, EXTERNAL_URL_PATH, PUBLIC_UPLOAD_OVERHEAD_BYTES, PUBLIC_UPLOAD_ROUTE_MAX_BYTES, THROTTLE_MAX_KEYS,
    THROTTLE_MAX_MISSES, THROTTLE_WINDOW_SECONDS,
)

STATUS_BAD_REQUEST = 400
STATUS_TOO_LARGE = 413
NO_STORE = 'no-store'


class MissThrottle:
    """依來源位址計「找不到」的次數；視窗內超過上限就擋。多個程序各算各的，只是基本防護。"""

    def __init__(self, window=THROTTLE_WINDOW_SECONDS, limit=THROTTLE_MAX_MISSES, max_keys=THROTTLE_MAX_KEYS):
        self.window = window
        self.limit = limit
        self.max_keys = max_keys
        self._hits = {}
        self._lock = threading.Lock()

    def _recent(self, key, now):
        hits = self._hits.get(key)
        if hits is None:
            return None
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        return hits

    def blocked(self, key, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._recent(key, now)
            return bool(hits) and len(hits) >= self.limit

    def record_miss(self, key, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) >= self.max_keys and key not in self._hits:
                # 表太大：把視窗外已經空掉的清掉；還是太大就整個清空（寧可放過也不吃光記憶體）
                for stale in [k for k in self._hits if not self._recent(k, now)]:
                    del self._hits[stale]
                if len(self._hits) >= self.max_keys:
                    self._hits.clear()
            hits = self._hits.setdefault(key, collections.deque())
            self._recent(key, now)
            hits.append(now)


THROTTLE = MissThrottle()


class QyDmsExternalUpload(http.Controller):

    def _client_key(self):
        return request.httprequest.remote_addr or ''

    def _find_or_404(self, token):
        """找到有效的請求，否則 404（限流超過回 429）。所有失效原因都是同一個 404，分不出是哪一種。"""
        key = self._client_key()
        if THROTTLE.blocked(key):
            raise TooManyRequests()
        record = request.env['qy.dms.file.request'].qy_find_by_token(token)
        if not record:
            THROTTLE.record_miss(key)
            raise request.not_found()
        return record

    def _render(self, record, token, message=None, done=False, status=200):
        max_bytes, _forbidden = record.qy_upload_limits()
        response = request.render('qy_dms_extra.external_upload_page', {
            'doctype': Markup('<!DOCTYPE html>'),
            'post_url': '%s%s/upload' % (EXTERNAL_URL_PATH, token),   # token 已通過字元集與長度驗證
            # sudo：只取請求自己的標題、說明、期限這三個欄位給公開頁（代碼已驗過）
            'title': record.sudo().name,
            'note': record.sudo().note,
            'due_date': record.sudo().due_date,
            'max_mb': round(min(max_bytes, PUBLIC_UPLOAD_ROUTE_MAX_BYTES) / BYTES_PER_MB, 1),
            'message': message,
            'done': done,
        }, status=status)
        response.headers['Cache-Control'] = NO_STORE
        response.headers['X-Robots-Tag'] = 'noindex'
        return response

    @http.route('/qy/dms/request/<string:token>', type='http', auth='public', methods=['GET'], sitemap=False)
    def upload_page(self, token, **kwargs):
        return self._render(self._find_or_404(token), token)

    @http.route('/qy/dms/request/<string:token>/upload', type='http', auth='public', methods=['POST'],
                sitemap=False, readonly=False, csrf=False, max_content_length=PUBLIC_UPLOAD_ROUTE_MAX_BYTES)
    def upload_submit(self, token, **kwargs):
        record = self._find_or_404(token)
        max_bytes, _forbidden = record.qy_upload_limits()
        length = request.httprequest.content_length
        # 先看宣告的大小：太大就不去讀檔案內容
        if length is None or length > max_bytes + PUBLIC_UPLOAD_OVERHEAD_BYTES:
            record._qy_register_failed_upload()
            message = request.env._('檔案太大，上限是 %s MB。') % round(max_bytes / BYTES_PER_MB, 1)
            return self._render(record, token, message=message, status=STATUS_TOO_LARGE)
        upload = kwargs.get('file')
        if upload is None or not hasattr(upload, 'stream'):
            return self._render(
                record, token, message=request.env._('請選擇要上傳的檔案。'), status=STATUS_BAD_REQUEST)
        # 最多讀「上限＋1」個位元組：超過就知道太大，不會把整個檔案讀進記憶體
        content = upload.stream.read(max_bytes + 1)
        ok, message = record.qy_submit_external(upload.filename, content)
        if ok:
            return self._render(record, token, done=True)
        return self._render(record, token, message=message, status=STATUS_BAD_REQUEST)
