# -*- coding: utf-8 -*-
"""照片資料表收斂：把「施工日誌」這個來源掛到 supervision.photo 上。

由本模組（而非 construction_photo）宣告這個欄位，是為了維持模組分層——
上游不必知道下游有哪些模型。construction_photo 只提供掛載規則，
每個有照片的模組各自加自己的一欄。
"""

from odoo import models, fields, api


class SupervisionPhoto(models.Model):
    _inherit = 'supervision.photo'

    @api.model
    def _photo_source_field_map(self):
        res = super()._photo_source_field_map()
        res['daily.log.sheet'] = 'daily_log_id'
        return res

    daily_log_id = fields.Many2one(
        'daily.log.sheet',
        string='施工日誌',
        # 2026-12-24（m1223-04）：原本 cascade，刪日誌會連照片一起刪；改成只解除連結、照片留著
        ondelete='set null',
        index=True,
        help='這張照片所屬的施工日誌')

    # 記下是「依拍攝日期掛上」的（daily.log.photo.attach.wizard），整批取消時才分得出
    # 哪些是在日誌上直接上傳的
    daily_log_by_date = fields.Boolean(
        string='依日期掛到日誌', readonly=True, copy=False,
        help='由「掛到施工日誌」依拍攝日期掛上的照片')

    def write(self, vals):
        # 人自己改了所屬日誌，就不再算「依日期掛上」
        if 'daily_log_id' in vals and 'daily_log_by_date' not in vals:
            vals = dict(vals, daily_log_by_date=False)
        return super().write(vals)

    def _photo_source_project(self):
        """施工日誌照片歸屬到該日誌的工程案件。"""
        res = super()._photo_source_project()
        if res:
            return res
        return self.daily_log_id.supervision_project_id

    def _photo_source_model_code(self):
        res = super()._photo_source_model_code()
        if res:
            return res
        return 'daily_log' if self.daily_log_id else False
