# -*- coding: utf-8 -*-
"""文件範本每家公司各一份：ChienYi 的「操作的人自己的公司」（2026-12-11 使用者選「操作的人自己公司那份」）。

dobtor_doc_editor 的 doc.template._doc_owner_company 回目前公司。共用站上別家營造廠的人（營造方帳號），
目前公司是站主的公司，自己的公司記在範圍公司（res.users.dash_scope_company_id，construction_supervision_base）——
產生文件找的、複製成本公司版本填的，都要是範圍公司，否則會拿到或改到站主那份。
"""
from odoo import api, models


class DocTemplate(models.Model):
    _inherit = 'doc.template'

    @api.model
    def _doc_owner_company(self):
        user = self.env.user
        scope = user.sudo().dash_scope_company_id
        if scope and user._dash_is_contractor_side():
            return scope
        return super()._doc_owner_company()
