# -*- coding: utf-8 -*-
"""後台角色帳號（老闆、主管的電腦帳號，全部唯讀）看線上文件：只看已經建好的，不建、不改（使用者 2026-11-28 定）。

原本的 action_open_linked_doc：文件還沒建時會以 sudo 建一份、寫回單據的 linked_doc_id、把按的人加成協作者——
不適合唯讀帳號；角色帳號也讀不到 doc.document（rule_scope 的 INVITED_COLLAB 對角色帳號回拒）。改成：
1. 角色帳號按「線上文件」：先以本人身分確認單據讀得到；文件還沒建 → 提示，什麼都不寫；有文件 → 開唯讀預覽頁。
2. 預覽頁（controllers/linked_doc_role_readonly.py）呼叫 _role_linked_doc_html：文件內容以 sudo 取
   （角色帳號讀不到 doc.document，但它就是這張讀得到的單據的線上文件），套資料時用本人身分的單據
   （dobtor 的 _render_template 以傳入單據自己的身分讀欄位，讀不到就整份回原文；輸出再經 doc.sanitizer 消毒）。
其他帳號照舊走原本的流程。方法閘門的放行在 construction_company_dashboard 的 method_gate.ROLE_LINKED_DOC_METHODS。
"""
from odoo import _, models
from odoo.exceptions import UserError

NO_DOC_MESSAGE = '這筆還沒有線上文件。線上文件要由監造單位先建立，建好之後這裡就打得開（唯讀）。'
PREVIEW_URL = '/construction/linked-doc/%s/%d'


class DocLinkedMixin(models.AbstractModel):
    _inherit = 'doc.linked.mixin'

    def action_open_linked_doc(self):
        if self.env.su or not self.env.user._is_role_account():
            return super().action_open_linked_doc()
        self.ensure_one()
        self.check_access('read')
        if not self.linked_doc_id:
            raise UserError(_(NO_DOC_MESSAGE))
        return {'type': 'ir.actions.act_url', 'url': PREVIEW_URL % (self._name, self.id), 'target': 'new'}

    def _role_linked_doc_html(self):
        """(文件名稱, 消毒過的內容 HTML)。單據要以本人身分讀得到；沒有文件丟 UserError。"""
        self.ensure_one()
        self.check_access('read')
        doc = self.sudo().linked_doc_id
        if not doc:
            raise UserError(_(NO_DOC_MESSAGE))
        # 大文件的內容在附件上：只讀「這份文件自己的」內容附件。dobtor 的 get_content_html 對別的附件改以呼叫者權限讀，
        # 但這裡 doc 是 sudo，那道檢查會被跳過——內部編輯者把 content_attachment_id 指到角色帳號讀不到的附件，
        # 預覽頁就會印出它（2026-11-28 審查 F1，回歸：test_role_backend_menus 的 test_linked_doc_foreign_attachment_not_shown）
        if doc.is_large_document and doc.content_attachment_id and not doc._own_content_attachment():
            raise UserError(_(NO_DOC_MESSAGE))
        body = doc._render_template(doc.get_content_html(), self, with_chip=False)
        return doc.name or '', body
