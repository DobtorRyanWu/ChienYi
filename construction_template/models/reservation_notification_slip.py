# -*- coding: utf-8 -*-
"""預約式通報單 → 施工回報單樣板匯出。"""

from odoo import models

TEMPLATE_TYPE = 'notification_slip'


class ReservationNotificationSlip(models.Model):
    _name = 'reservation.notification.slip'
    _inherit = ['reservation.notification.slip', 'document.template.export.mixin']

    def action_export_slip_template(self):
        """把本張通報單的資料填進「預約式工程施工回報單」樣板並下載。"""
        self.ensure_one()
        template_type = self.env.context.get('template_type', TEMPLATE_TYPE)
        # 唯讀帳號（A2，2026-11-27）：只准表單上這一顆的樣板類型、只能匯出讀得到的通報單
        self._restricted_export_guard(template_type, (TEMPLATE_TYPE,), '通報單')
        return self._export_document_template(template_type)
