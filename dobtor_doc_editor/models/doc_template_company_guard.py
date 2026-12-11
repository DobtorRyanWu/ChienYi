# -*- coding: utf-8 -*-
"""文件範本每家公司各一份：改完再查一次（2026-12-11 審查第 1 輪 F1、F2）。

核心的 write 只在「改之前」查記錄規則，改之後不查。文件編輯者（公司員工、代操作員）對範本的改只限「所屬公司是自己的那一份」
（security/doc_template_company_rules.xml），但改之前查過了，就能把自己那份的所屬公司改成別家、清成全站共用，
或把自己那份的欄位、簽約人、選項的所屬範本改成全站共用那份——規則等於沒用。所以改完再以本人身分查一次「改」，
不符合就整筆退回。sudo 的內部動作不查。
"""
from odoo import models


def _recheck_write(records):
    if not records.env.su:
        records.check_access('write')


class DocTemplate(models.Model):
    _inherit = 'doc.template'

    def write(self, vals):
        res = super().write(vals)
        _recheck_write(self)
        return res


class DocTemplateSigner(models.Model):
    _inherit = 'doc.template.signer'

    def write(self, vals):
        res = super().write(vals)
        _recheck_write(self)
        return res


class DocTemplateField(models.Model):
    _inherit = 'doc.template.field'

    def write(self, vals):
        res = super().write(vals)
        _recheck_write(self)
        return res


class DocTemplateFieldOption(models.Model):
    _inherit = 'doc.template.field.option'

    def write(self, vals):
        res = super().write(vals)
        _recheck_write(self)
        return res
