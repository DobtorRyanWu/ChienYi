# -*- coding: utf-8 -*-
"""驗收紀錄與檢試驗記錄的樣板匯出。"""

from odoo import models

TEST_TEMPLATE_TYPE = 'material_test'
# 檢試驗表單上的兩顆匯出按鈕（views/acceptance_test_export_views.xml）：送審函、抽(查)驗紀錄表。
# 唯讀帳號只准這兩種（A2，2026-11-27）
TEST_EXPORT_TEMPLATE_TYPES = (TEST_TEMPLATE_TYPE, 'material_inspection_record')


class AcceptanceFinal(models.Model):
    _name = 'acceptance.final'
    _inherit = ['acceptance.final', 'document.template.export.mixin']

    def action_export_acceptance_template(self):
        """匯出「驗收紀錄」樣板"""
        self.ensure_one()
        return self._export_document_template(
            self.env.context.get('template_type', 'acceptance_report'))


class SupervisionTestRecord(models.Model):
    _name = 'supervision.test.record'
    _inherit = ['supervision.test.record', 'document.template.export.mixin']

    def action_export_test_template(self):
        """匯出「材料試驗報告」送審函樣板"""
        self.ensure_one()
        template_type = self.env.context.get('template_type', TEST_TEMPLATE_TYPE)
        self._restricted_export_guard(template_type, TEST_EXPORT_TEMPLATE_TYPES, '檢試驗紀錄')
        return self._export_document_template(template_type)
