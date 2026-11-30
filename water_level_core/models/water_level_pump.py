# -*- coding: utf-8 -*-
"""抽水機（水位控制的受控端）。

一站可以有好幾台（抽水機組）。狀態由設備隨上報帶回來（update_health 的 pumps），
這裡只是留一份給畫面看——**Odoo 不對抽水機下指令**。
"""

from odoo import fields, models


class WaterLevelPump(models.Model):
    _name = 'water.level.pump'
    _description = '抽水機'
    _order = 'device_id, sequence, pump_no, id'

    device_id = fields.Many2one(
        'water.level.device', string='監測站', required=True,
        ondelete='cascade', index=True)
    pump_no = fields.Integer(
        string='機號', required=True, default=1,
        help='設備回報狀態時用這個號碼對應是哪一台，同一站不可重複。')
    name = fields.Char(string='名稱', required=True)
    sequence = fields.Integer(string='排序', default=10)
    active = fields.Boolean(string='啟用', default=True)
    state = fields.Selection(
        [('running', '運轉中'),
         ('standby', '待機'),
         ('fault', '故障'),
         ('unknown', '未回報')],
        string='狀態', default='unknown', required=True, readonly=True)
    state_since = fields.Datetime(string='狀態起始時間', readonly=True)

    _sql_constraints = [
        ('device_pump_no_uniq', 'unique(device_id, pump_no)', '同一站的機號不可重複。'),
        ('pump_no_positive', 'CHECK(pump_no > 0)', '機號必須是正整數。'),
    ]
