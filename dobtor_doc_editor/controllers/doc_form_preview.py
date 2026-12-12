# -*- coding: utf-8 -*-
"""後台文件畫面 B 的整頁預覽（2026-12-12）。

預覽＝按「匯出 PDF」會拿到的同一份檔案：呼叫同一個 _generate_pdf、帶同一個綁定單據，
所以畫面上看到的就是印出來的樣子（使用者：「印出或匯出文件有固定格式，不能更動!」）。
和「匯出 PDF」不同的只有：不建附件、不記成一次匯出、以 inline 回給瀏覽器顯示。

權限：只給後台帳號（前台協作者有自己的 /my/documents），而且要讀得到這份文件；
讀不到一律回 404，不透露文件存不存在。
"""
import html
import logging

from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import content_disposition, request

_logger = logging.getLogger(__name__)

PREVIEW_FAILED_TEXT = '預覽產生失敗。可以先按「匯出 PDF」試試；還是不行請通知千溢。'


class DocFormPreview(http.Controller):

    @http.route('/dobtor_doc/page_preview/<int:doc_id>', type='http', auth='user',
                methods=['GET'])
    def page_preview(self, doc_id, **kw):
        env = request.env
        if env.user.share:
            return request.not_found()
        doc = env['doc.document'].browse(doc_id).exists()
        if not doc or not doc.has_access('read'):
            return request.not_found()
        try:
            pdf_bytes = doc._generate_pdf(record=doc._resolve_bound_record())
        except (AccessError, UserError) as exc:
            return self._message_page(str(exc))
        except Exception:  # noqa: BLE001 — 預覽失敗不能讓表單整個壞掉
            _logger.exception('文件 %s 整頁預覽產生失敗', doc.id)
            return self._message_page(PREVIEW_FAILED_TEXT)
        return request.make_response(pdf_bytes, headers=[
            ('Content-Type', 'application/pdf'),
            ('Content-Length', str(len(pdf_bytes))),
            ('Content-Disposition', content_disposition(
                f'{doc.name or "文件"}.pdf', disposition_type='inline')),
            ('Cache-Control', 'no-store'),
            ('X-Content-Type-Options', 'nosniff'),
        ])

    def _message_page(self, text):
        body = (
            '<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">'
            '<title>預覽</title></head>'
            '<body style="font-family:sans-serif;padding:24px;color:#444">'
            f'<p>{html.escape(text)}</p></body></html>'
        )
        return request.make_response(body, headers=[
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Cache-Control', 'no-store'),
        ])
