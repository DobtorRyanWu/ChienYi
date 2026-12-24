# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..constants import PARAM_TRASH_AUTO_PURGE_OFF, PARAM_TRASH_DAYS, TRASH_DEFAULT_DAYS, TRASH_MAX_DAYS, TRASH_MIN_DAYS


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    qy_dms_trash_days = fields.Integer(
        '垃圾桶保留天數', config_parameter=PARAM_TRASH_DAYS, default=TRASH_DEFAULT_DAYS,
        help='檔案與資料夾在垃圾桶超過這麼多天，會由排程永久刪除。')

    qy_dms_trash_auto_purge_off = fields.Boolean(
        '暫停垃圾桶自動清除', config_parameter=PARAM_TRASH_AUTO_PURGE_OFF,
        help='勾選後排程不會永久刪除任何垃圾桶項目（超過保留天數也不會）；項目仍可手動還原或刪除。')

    @api.constrains('qy_dms_trash_days')
    def _check_qy_dms_trash_days(self):
        for record in self:
            if not TRASH_MIN_DAYS <= record.qy_dms_trash_days <= TRASH_MAX_DAYS:
                raise ValidationError(_('垃圾桶保留天數要在 %(min)s 到 %(max)s 天之間。') % {
                    'min': TRASH_MIN_DAYS, 'max': TRASH_MAX_DAYS})
