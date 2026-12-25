# -*- coding: utf-8 -*-
"""公司設定：期限提醒的兩個天數（淞源 2026-11-10 會議 C8）。

老闆在會中說「七天前通知現場、剩三天還沒安排就亮紅燈」是舉例，所以各公司可以自己調。
這兩個數字同時決定：每日提醒什麼時候發（models/deadline_reminder.py）、
公司儀表板與手機首頁「期限待辦」的燈號（models/project_deadline.py）。
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .project_deadline import DEFAULT_MANAGER_DAYS, DEFAULT_SITE_DAYS

MAX_REMIND_DAYS = 60        # 提醒天數的上限（再早提醒就沒有意義，也避免打錯多一個零）
DEFAULT_SCHEDULE_DAYS = 1   # 排定的事（施工排程、會議、會勘）提前幾天提醒（schedule_reminder.py）
SCHEDULE_DAYS_PARAM = 'construction_portal.schedule_remind_days_%s'     # %s＝公司 id；沒設過就用預設


class ResCompany(models.Model):
    _inherit = 'res.company'

    deadline_site_days = fields.Integer(
        string='到期前幾天提醒現場', default=DEFAULT_SITE_DAYS, required=True,
        help='有期限的事項（送審、應交文件、缺失改善、公文、送件期限）還剩這麼多天時，通知權責人；'
             '沒有權責人就通知該工程的現場人員。這幾天內的事項在「期限待辦」亮黃燈。')
    deadline_manager_days = fields.Integer(
        string='剩幾天還沒辦完就提醒主管', default=DEFAULT_MANAGER_DAYS, required=True,
        help='還剩這麼多天仍未辦完時，通知該工程的老闆與主管；這幾天內的事項在「期限待辦」亮紅燈。')
    # 1223 會議 m1223-11：排定的事（那一天要做、要到場），跟上面兩個「那一天以前要交」的分開設。
    # 值存在系統參數、不在公司表加欄位：每個請求都會讀公司表，加了欄位的話，正式站換上新程式到升級完之間五個站都會打不開
    schedule_remind_days = fields.Integer(
        string='排定的事提前幾天提醒', compute='_compute_schedule_remind_days', inverse='_inverse_schedule_remind_days',
        help='施工排程開始、會議、會勘的前這麼多天提醒一次；0 是當天早上才提醒。'
             '會議、會勘通知權責人；施工排程通知該工程的現場人員，有要自主檢查的項目時再加自主檢查負責人。')

    def _compute_schedule_remind_days(self):
        get_param = self.env['ir.config_parameter'].sudo().get_param
        for company in self:
            value = get_param(SCHEDULE_DAYS_PARAM % company._origin.id) if company._origin.id else False
            # 有人直接改系統參數、改成不是數字的：當作沒設過，不要讓公司表單和每日提醒都打不開；超過上限的當作上限
            company.schedule_remind_days = (
                min(int(value), MAX_REMIND_DAYS) if value and value.isdecimal() else DEFAULT_SCHEDULE_DAYS)

    def _inverse_schedule_remind_days(self):
        set_param = self.env['ir.config_parameter'].sudo().set_param
        for company in self:
            set_param(SCHEDULE_DAYS_PARAM % company.id, str(company.schedule_remind_days))

    @api.constrains('schedule_remind_days')
    def _check_schedule_remind_days(self):
        for company in self:
            if not 0 <= company.schedule_remind_days <= MAX_REMIND_DAYS:
                raise ValidationError('「排定的事提前幾天提醒」要在 0 到 %s 天之間。' % MAX_REMIND_DAYS)

    @api.constrains('deadline_site_days', 'deadline_manager_days')
    def _check_deadline_days(self):
        for company in self:
            site, manager = company.deadline_site_days, company.deadline_manager_days
            if not 0 <= manager <= site <= MAX_REMIND_DAYS:
                raise ValidationError(
                    '期限提醒天數不正確：「提醒主管」的天數不能比「提醒現場」多，兩個都要在 0 到 %s 天之間。'
                    % MAX_REMIND_DAYS)

    def _cy_deadline_days(self):
        """(提醒現場的天數, 提醒主管的天數)；沒有公司（空的 recordset）用預設值。"""
        if not self:
            return DEFAULT_SITE_DAYS, DEFAULT_MANAGER_DAYS
        self.ensure_one()
        company = self.sudo()
        return company.deadline_site_days, company.deadline_manager_days
