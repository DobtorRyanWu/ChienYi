# -*- coding: utf-8 -*-
"""照片依拍攝日期掛到施工日誌（千溢 1223 會議 m1223-04，做法使用者 2026-12-24 同意）。

規則：
1. 只掛沒有單據的一般照片；自主檢查、缺失、檢試驗等照片留在原本的單據。
2. 同一個工程，拍攝日期等於日誌日期。
3. 同一天有好幾張日誌（舊資料分批匯入各建了一張）：掛到唯一有寫「工作摘要」的那一張。
4. 分不出來的不掛，列在畫面上，不自動猜；要掛的話由人選「掛到誰填的那張」
   （磺港溪 C 段延壽橋至三合橋：使用者 12-24 決定掛「舊系統資料遷移」那張）。
5. 先看張數再按；可以重複按（只補還沒掛的），也可以整批取消（只取消這裡掛上的，
   在日誌上直接上傳的照片不動）。
"""
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError


class DailyLogPhotoAttachWizard(models.TransientModel):
    _name = 'daily.log.photo.attach.wizard'
    _description = '照片依日期掛到施工日誌'

    project_id = fields.Many2one('project.project', string='工程案件', required=True, readonly=True)
    filler_ids = fields.One2many(
        'daily.log.photo.attach.filler', 'wizard_id', string='分不出來的日誌的填表人')
    fallback_filler_id = fields.Many2one(
        'daily.log.photo.attach.filler', string='分不出來時，掛到誰填的那張',
        domain="[('wizard_id', '=', id)]",
        help='同一天有好幾張日誌、又看不出該掛哪張時，掛到這個人填的那一張。留空就不掛，只列出來。')
    attach_photo_count = fields.Integer(string='可以掛上的照片', compute='_compute_preview')
    attach_log_count = fields.Integer(string='掛到幾張日誌', compute='_compute_preview')
    skipped_photo_count = fields.Integer(string='掛不上的照片', compute='_compute_preview')
    attached_photo_count = fields.Integer(string='之前依日期掛上的照片', compute='_compute_preview')
    skipped_html = fields.Html(string='掛不上的日期', compute='_compute_preview', sanitize=False)

    @api.model_create_multi
    def create(self, vals_list):
        """開視窗時就把填表人列成選項。

        不能直接用員工欄位：匯入的舊日誌，填表人可能掛在別家公司，代操帳號讀不到員工資料，
        整個視窗會跳「存取錯誤」。這裡只留姓名。
        """
        wizards = super().create(vals_list)
        for wizard in wizards:
            _targets, skipped = wizard._plan()
            fillers = {log.employee_id.id: log.employee_id.name
                       for _day, _photos, logs in skipped for log in logs if log.employee_id}
            self.env['daily.log.photo.attach.filler'].create([
                {'wizard_id': wizard.id, 'name': name or '沒有填', 'employee_ref': employee_id}
                for employee_id, name in sorted(fillers.items(), key=lambda f: f[1] or '')])
        return wizards

    # ------------------------------------------------------------------ 找照片、找日誌
    def _free_photo_domain(self):
        """這個工程還沒掛日誌、也沒有單據的一般照片。

        來源是「施工日誌」、但沒掛日誌的也算：日誌刪掉後留下的，或手機上傳時選了施工日誌的
        （daily_log_id 是空的那個條件一起守著，已經掛著的不會重掛）。
        單據欄位向照片模型要（各模組自己登記），以後多一種單據不用改這裡。
        """
        self.ensure_one()
        source_fields = self.env['supervision.photo']._photo_source_field_map().values()
        return ([('project_id', '=', self.project_id.id), ('source_model', 'in', [False, 'other', 'daily_log'])]
                + [(name, '=', False) for name in sorted(set(source_fields) | {'daily_log_id'})])

    def _attached_photos(self):
        """這個工程用這個精靈掛上的照片（含已封存）。"""
        self.ensure_one()
        return self.env['supervision.photo'].with_context(active_test=False).search([
            ('project_id', '=', self.project_id.id),
            ('daily_log_id', '!=', False), ('daily_log_by_date', '=', True)])

    @api.model
    def _pick_log(self, logs, employee_id=None):
        """同一天的日誌挑一張；挑不出唯一一張就回空的（不猜）。

        employee_id：人選的填表人，只在看不出來的時候用。
        """
        if len(logs) <= 1:
            return logs
        picked = logs.filtered(lambda s: (s.work_summary or '').strip())
        if len(picked) != 1 and employee_id:
            picked = logs.filtered(lambda s: s.employee_id.id == employee_id)
        return picked if len(picked) == 1 else logs.browse()

    def _plan(self, employee_id=None):
        """回傳（要掛的, 掛不上的）：[(日誌, 照片)]、[(日期, 照片, 當天的日誌)]。"""
        self.ensure_one()
        if not self.project_id:
            return [], []
        self.project_id.check_access('read')
        photos_by_day = self.env['supervision.photo'].search(self._free_photo_domain()).grouped('shot_date')
        # sudo 只用來數當天有幾張：看不到別人名下的日誌時，不能因此當成「當天只有一張」
        logs_by_day = self.env['daily.log.sheet'].sudo().search([
            ('supervision_project_id', '=', self.project_id.id),
            ('log_date', 'in', [day for day in photos_by_day if day])]).grouped('log_date')
        targets, skipped = [], []
        for day, photos in photos_by_day.items():
            logs = logs_by_day.get(day, self.env['daily.log.sheet'])
            log = self._pick_log(logs, employee_id)
            if log:
                targets.append((log, photos))
            else:
                skipped.append((day, photos, logs))
        # 分不出來的排前面（要人處理），再來是當天沒有日誌的；各自照日期
        skipped.sort(key=lambda s: (not s[2], str(s[0] or '')))
        return targets, skipped

    @api.depends('project_id', 'fallback_filler_id')
    def _compute_preview(self):
        for wizard in self:
            targets, skipped = wizard._plan(wizard.fallback_filler_id.employee_ref)
            wizard.attach_photo_count = sum(len(photos) for _log, photos in targets)
            wizard.attach_log_count = len(targets)
            wizard.skipped_photo_count = sum(len(photos) for _day, photos, _logs in skipped)
            wizard.attached_photo_count = len(wizard._attached_photos()) if wizard.project_id else 0
            wizard.skipped_html = wizard._skipped_table(skipped)

    @api.model
    def _skipped_table(self, skipped):
        if not skipped:
            return False
        rows = []
        for day, photos, logs in skipped:
            if not day:
                reason = '照片沒有拍攝日期'
            elif not logs:
                reason = '當天沒有日誌'
            else:
                reason = '當天有 %d 張日誌，分不出來（填表人：%s）' % (
                    len(logs), '、'.join(log.employee_id.name or '沒有填' for log in logs))
            rows.append(Markup('<tr><td>%s</td><td class="text-end">%s</td><td>%s</td></tr>')
                        % (day or '', len(photos), reason))
        return Markup(
            '<table class="table table-sm mb-0"><thead><tr><th>拍攝日期</th><th class="text-end">照片</th>'
            '<th>原因</th></tr></thead><tbody>%s</tbody></table>') % Markup('').join(rows)

    # ------------------------------------------------------------------ 按鈕
    def action_attach(self):
        self.ensure_one()
        targets, _skipped = self._plan(self.fallback_filler_id.employee_ref)
        if not targets:
            raise UserError('沒有可以掛上的照片。')
        for log, photos in targets:
            photos.write({'daily_log_id': log.id, 'daily_log_by_date': True})
        return self._done('已把 %d 張照片掛到 %d 張施工日誌。' % (
            sum(len(photos) for _log, photos in targets), len(targets)))

    def action_detach(self):
        self.ensure_one()
        photos = self._attached_photos()
        if not photos:
            raise UserError('沒有依日期掛上的照片可以取消。')
        photos.write({'daily_log_id': False, 'daily_log_by_date': False})
        return self._done('已取消 %d 張照片，照片都還在。' % len(photos))

    @api.model
    def _done(self, message):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': 'success', 'message': message,
                       'next': {'type': 'ir.actions.act_window_close'}},
        }


class DailyLogPhotoAttachFiller(models.TransientModel):
    _name = 'daily.log.photo.attach.filler'
    _description = '照片掛日誌：可以選的填表人'
    _order = 'name, id'

    wizard_id = fields.Many2one('daily.log.photo.attach.wizard', required=True, ondelete='cascade')
    name = fields.Char(string='填表人', required=True)
    employee_ref = fields.Integer(string='員工編號', help='只拿來比對日誌的填表人，不拿來讀員工資料')


class ProjectProject(models.Model):
    _inherit = 'project.project'

    def action_open_photo_attach_wizard(self):
        """工程表單「掛到施工日誌」：先建好精靈（含填表人選項）再打開。"""
        self.ensure_one()
        wizard = self.env['daily.log.photo.attach.wizard'].create({'project_id': self.id})
        return {
            'type': 'ir.actions.act_window', 'name': '照片掛到施工日誌',
            'res_model': wizard._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new',
        }
