# -*- coding: utf-8 -*-
"""後台角色帳號的線上文件唯讀預覽頁（見 models/linked_doc_role_readonly.py）。

只給角色帳號；其他帳號、單據讀不到、模型不對、沒有文件，一律 404（不透露存不存在）。
"""
import html

from odoo import http
from odoo.exceptions import AccessError, MissingError, UserError
from odoo.http import request

PAGE = """<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<style>
body { font-family: 'Microsoft JhengHei', 'Noto Sans TC', Arial, sans-serif; padding: 24px; max-width: 900px;
       margin: auto; background: #f8fafc; }
.head { background: #fff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 10px 14px; margin-bottom: 16px;
        font-size: 14px; color: #475569; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
.body { background: #fff; padding: 24px; border: 1px solid #e2e8f0; border-radius: 6px; }
@media print { body { padding: 0; max-width: none; background: #fff; } .head { display: none; }
               .body { border: 0; padding: 0; } }
</style></head><body>
<div class="head"><span><strong>%(title)s</strong>（唯讀）</span><span>%(record)s</span></div>
<div class="body">%(body)s</div>
</body></html>"""


class RoleLinkedDocController(http.Controller):

    @http.route('/construction/linked-doc/<string:model>/<int:res_id>', type='http', auth='user', methods=['GET'])
    def role_linked_doc(self, model, res_id, **kw):
        env = request.env
        if not env.user._is_role_account() or model not in env or 'linked_doc_id' not in env[model]._fields \
                or not hasattr(env[model], '_role_linked_doc_html'):
            return request.not_found()
        record = env[model].browse(res_id)
        try:
            title, body = record._role_linked_doc_html()
            record_label = record.display_name or ''
        except (AccessError, MissingError, UserError):
            return request.not_found()
        page = PAGE % {'title': html.escape(title or '線上文件'), 'record': html.escape(record_label), 'body': body}
        return request.make_response(page, headers=[('Content-Type', 'text/html; charset=utf-8')])
