# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
import base64
import re
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.addons.dms.tools.file import unique_name
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import consteq
from odoo.tools.mimetypes import guess_mimetype

from ..constants import (
    ACTIVITY_TYPE_XMLID, BYTES_PER_MB, DMS_MAX_MB_DEFAULT, EXTERNAL_LINK_DAYS, EXTERNAL_MAIL_TEMPLATE,
    EXTERNAL_MAX_FAILED_UPLOADS, EXTERNAL_TOKEN_BYTES, EXTERNAL_TOKEN_REGEX, EXTERNAL_URL_PATH,
    OFFICE_XML_MIME_PREFIX, PARAM_DMS_FORBIDDEN_EXT, PARAM_DMS_MAX_MB, PUBLIC_UPLOAD_BLOCKED_EXTENSIONS,
    REQUEST_PROTECTED_FIELDS, REQUEST_STATE_CANCEL, REQUEST_STATE_DONE, REQUEST_STATE_PENDING, REQUEST_STATES,
    UPLOAD_NAME_BAD_CHARS, UPLOAD_NAME_DEFAULT, UPLOAD_NAME_MAX_LENGTH, XML_LIKE_MIME_HINTS,
)

TOKEN_PATTERN = re.compile(EXTERNAL_TOKEN_REGEX)
BAD_NAME_PATTERN = re.compile(UPLOAD_NAME_BAD_CHARS)


def sanitize_upload_name(raw_name):
    """清理上傳者給的檔名：只留最後一段、去掉控制字元（含 NUL）與路徑／系統保留字元、限制長度。"""
    name = (raw_name or '').replace('\\', '/').split('/')[-1]
    name = ''.join(char for char in name if char.isprintable())
    name = BAD_NAME_PATTERN.sub('_', name).strip(' .')
    if len(name) > UPLOAD_NAME_MAX_LENGTH:
        stem, dot, ext = name.rpartition('.')
        if dot and len(ext) < UPLOAD_NAME_MAX_LENGTH // 2:
            name = stem[:UPLOAD_NAME_MAX_LENGTH - len(ext) - 1] + '.' + ext
        else:
            name = name[:UPLOAD_NAME_MAX_LENGTH]
    return name or UPLOAD_NAME_DEFAULT


class QyDmsFileRequest(models.Model):
    """請求文件：請某位內部使用者把某份文件上傳到指定資料夾。這筆紀錄就是「佔位」，上傳後連到真正的檔案。"""
    _name = 'qy.dms.file.request'
    _description = '請求文件'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True
    _order = 'due_date asc, id desc'

    name = fields.Char('請求的文件', required=True, tracking=True, help='例如：廠商營業登記證')
    directory_id = fields.Many2one(
        'dms.directory', '放進資料夾', required=True, check_company=True, ondelete='cascade',
        tracking=True, index=True, domain=[('storage_id.save_type', '!=', 'attachment')])
    requester_id = fields.Many2one(
        'res.users', '請求的人', required=True, readonly=True, copy=False, index=True,
        default=lambda self: self.env.user)
    assignee_id = fields.Many2one(
        'res.users', '請上傳的人', tracking=True, index=True, domain=[('share', '=', False)],
        help='內部同事。向外部聯絡人要文件時留空，改填「外部聯絡人」（兩者擇一）。')
    external_partner_id = fields.Many2one(
        'res.partner', '外部聯絡人', tracking=True, index=True, check_company=True, ondelete='restrict',
        help='向公司外的人要文件：系統產生一個上傳網址，對方不用登入就能上傳。')
    external_email = fields.Char('聯絡人 Email', related='external_partner_id.email')
    access_token = fields.Char('上傳連結代碼', readonly=True, copy=False, index=True, groups='dms.group_dms_user')
    token_expiry = fields.Datetime('連結有效到', readonly=True, copy=False)
    upload_attempts = fields.Integer('被拒絕的上傳次數', readonly=True, copy=False, groups='dms.group_dms_user')
    access_url = fields.Char('上傳網址', compute='_compute_access_url', groups='dms.group_dms_user')
    link_state = fields.Selection(
        [('none', '沒有連結'), ('active', '有效'), ('expired', '已過期')], '連結狀態', compute='_compute_access_url')
    due_date = fields.Date('到期日', tracking=True)
    note = fields.Text('說明')
    state = fields.Selection(REQUEST_STATES, '狀態', default=REQUEST_STATE_PENDING, required=True, readonly=True,
                             copy=False, tracking=True, index=True)
    file_id = fields.Many2one('dms.file', '上傳後的檔案', readonly=True, copy=False, ondelete='set null',
                              groups='dms.group_dms_user')
    file_name = fields.Char('上傳後的檔名', readonly=True, copy=False)
    done_date = fields.Datetime('上傳時間', readonly=True, copy=False)
    company_id = fields.Many2one('res.company', '公司', required=True, default=lambda self: self.env.company,
                                 index=True)
    is_overdue = fields.Boolean('已逾期', compute='_compute_is_overdue', search='_search_is_overdue')

    # ------------------------------------------------------------------
    # 計算與限制
    # ------------------------------------------------------------------
    @api.depends('due_date', 'state')
    def _compute_is_overdue(self):
        today = fields.Date.context_today(self)
        for record in self:
            record.is_overdue = bool(
                record.state == REQUEST_STATE_PENDING and record.due_date and record.due_date < today)

    def _search_is_overdue(self, operator, value):
        today = fields.Date.context_today(self)
        positive = (operator == '=') == bool(value)
        domain = [('state', '=', REQUEST_STATE_PENDING), ('due_date', '<', today)]
        return domain if positive else ['!'] + domain

    @api.depends('access_token', 'token_expiry', 'state')
    def _compute_access_url(self):
        # sudo：token 只有文件使用者讀得到；這裡只組出網址與狀態，欄位本身的 groups 已擋掉其他人
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '')
        now = fields.Datetime.now()
        for record in self:
            token = record.sudo().access_token
            expiry = record.sudo().token_expiry
            record.access_url = '%s%s%s' % (base_url, EXTERNAL_URL_PATH, token) if token else False
            if not token:
                record.link_state = 'none'
            else:
                record.link_state = 'active' if expiry and expiry > now else 'expired'

    @api.constrains('assignee_id', 'external_partner_id')
    def _check_target(self):
        for record in self:
            if bool(record.assignee_id) == bool(record.external_partner_id):
                raise ValidationError(_('「請上傳的人」與「外部聯絡人」請擇一填寫。'))

    @api.constrains('assignee_id', 'company_id')
    def _check_assignee_company(self):
        for record in self:
            if not record.assignee_id:
                continue
            if record.assignee_id.share:
                raise ValidationError(_('「請上傳的人」必須是內部使用者（外部的人請填「外部聯絡人」）。'))
            # sudo：使用者可能讀不到對方的公司設定，這裡只比對是否屬於該公司
            if record.company_id not in record.assignee_id.sudo().company_ids:
                raise ValidationError(_('「請上傳的人」不屬於這家公司。'))

    @api.constrains('directory_id')
    def _check_directory_usable(self):
        for record in self:
            # sudo：只讀資料夾是否在用，不回傳內容
            if not record.directory_id.sudo().active:
                raise ValidationError(_('資料夾已在垃圾桶或已封存。'))

    def _check_requester_can_upload(self):
        """發出請求的人要有權限把檔案放進這個資料夾（上傳時會用系統身分代為建檔，所以這裡把關）。"""
        for record in self:
            if not record.directory_id._qy_user_can_create_file(record.requester_id):
                raise AccessError(_('請求的人沒有在這個資料夾上傳檔案的權限，或這個資料夾不支援請求文件。'))

    # ------------------------------------------------------------------
    # 覆寫：建立、修改（流程欄位擋 RPC）
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                if any(key in vals for key in REQUEST_PROTECTED_FIELDS):
                    raise AccessError(_('狀態、上傳結果與請求人只能由流程寫入。'))
        records = super().create(vals_list)
        # 限制只在帶了相關欄位時才會自動檢查；兩個都沒填的情況要在這裡明確擋
        records._check_target()
        if not self.env.su:
            records._check_requester_can_upload()
        for record in records:
            if record.external_partner_id:
                record._qy_issue_link()
            else:
                record._schedule_upload_activity()
        return records

    def write(self, vals):
        if not self.env.su and any(key in vals for key in REQUEST_PROTECTED_FIELDS):
            raise AccessError(_('狀態、上傳結果與請求人只能由流程寫入。'))
        old_assignees = {record.id: record.assignee_id for record in self}
        old_partners = {record.id: record.external_partner_id for record in self}
        res = super().write(vals)
        if not self.env.su and ('directory_id' in vals or 'company_id' in vals):
            self.check_access('write')           # 換到別的資料夾／公司之後，再確認仍然有權限
            self._check_requester_can_upload()
        if any(key in vals for key in ('assignee_id', 'due_date', 'name')):
            for record in self.filtered(lambda r: r.state == REQUEST_STATE_PENDING):
                record._reschedule_upload_activity(old_assignees.get(record.id))
        if 'external_partner_id' in vals:
            # 換了聯絡人：舊連結作廢，給新的人一條新連結（沒有聯絡人就不留連結）
            for record in self.filtered(lambda r: r.state == REQUEST_STATE_PENDING):
                if record.external_partner_id == old_partners.get(record.id):
                    continue
                record._qy_issue_link() if record.external_partner_id else record._qy_clear_link()
        return res

    # ------------------------------------------------------------------
    # 活動
    # ------------------------------------------------------------------
    def _schedule_upload_activity(self):
        self.ensure_one()
        self.activity_schedule(
            ACTIVITY_TYPE_XMLID,
            date_deadline=self.due_date or fields.Date.context_today(self),
            summary=_('請上傳：%s') % self.name,
            note=self.note or '',
            user_id=self.assignee_id.id,
        )

    def _reschedule_upload_activity(self, old_assignee):
        self.ensure_one()
        self.activity_unlink([ACTIVITY_TYPE_XMLID])
        if self.assignee_id:
            self._schedule_upload_activity()

    # ------------------------------------------------------------------
    # 動作
    # ------------------------------------------------------------------
    def action_cancel(self):
        self.check_access('write')
        if any(record.state != REQUEST_STATE_PENDING for record in self):
            raise UserError(_('只有「等待上傳」的請求可以取消。'))
        # sudo：state 與連結代碼是流程欄位，一般使用者不能直接寫；對象就是剛驗過寫入權的 self；取消同時讓連結失效
        self.sudo().write({'state': REQUEST_STATE_CANCEL, 'access_token': False, 'token_expiry': False})
        self.activity_unlink([ACTIVITY_TYPE_XMLID])
        return True

    def action_open_upload_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('上傳文件'),
            'res_model': 'qy.dms.file.request.upload',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_request_id': self.id},
        }

    def action_fulfil(self, file_name, content):
        """被請求的人上傳：用系統身分在「請求指定的那個資料夾」建檔，並把佔位變成真檔案。

        只有被指派的人可以做、只對「等待上傳」的請求有效；資料夾由請求決定，不是上傳者指定的。
        """
        self.ensure_one()
        if self.state != REQUEST_STATE_PENDING:
            raise UserError(_('這個請求已經不是「等待上傳」。'))
        if not self.env.su and self.env.uid != self.assignee_id.id:
            raise AccessError(_('只有被指派上傳的人可以上傳。'))
        if not file_name or not content:
            raise UserError(_('請選擇要上傳的檔案。'))
        # sudo：被請求的人通常沒有資料夾的建檔權限；資料夾固定為請求指定的，且請求人的權限在此再確認一次
        directory = self.directory_id.sudo()
        if not directory.active:
            raise UserError(_('資料夾已在垃圾桶或已封存，請聯絡發出請求的人。'))
        if not directory._qy_user_can_create_file(self.requester_id):
            raise AccessError(_('發出請求的人已經沒有這個資料夾的上傳權限，請聯絡他。'))
        new_file = self._qy_store_upload(directory, file_name, content)
        # sudo：state／file_id 是流程欄位
        self.sudo().write({
            'state': REQUEST_STATE_DONE,
            'file_id': new_file.id,
            'file_name': new_file.name,
            'done_date': fields.Datetime.now(),
        })
        # sudo：結束活動；只動這筆請求自己的待辦活動
        self.sudo().activity_feedback([ACTIVITY_TYPE_XMLID], feedback=_('已上傳：%s') % new_file.name)
        return new_file.id

    def _qy_store_upload(self, directory, file_name, content):
        """在資料夾（已是系統身分的紀錄集）建立上傳的檔案；同名自動加尾碼。content 是 base64。"""
        names = self.env['dms.file'].sudo().search([('directory_id', '=', directory.id)]).mapped('name')
        final_name = unique_name(file_name, names, escape_suffix=True)
        # sudo：同上，建檔對象與資料夾都來自請求本身
        return self.env['dms.file'].sudo().create({
            'name': final_name,
            'directory_id': directory.id,
            'content': content,
        })

    # ------------------------------------------------------------------
    # 對外部聯絡人請求：連結
    # ------------------------------------------------------------------
    @api.model
    def _qy_new_token(self):
        return secrets.token_urlsafe(EXTERNAL_TOKEN_BYTES)

    def _qy_issue_link(self):
        """產生（或換一條新的）上傳連結：舊的代碼立刻失效，被拒絕次數歸零。"""
        now = fields.Datetime.now()
        for record in self:
            # sudo：連結欄位是流程欄位（write 擋 RPC）；呼叫端已確認使用者有權限改這筆請求
            record.sudo().write({
                'access_token': self._qy_new_token(),
                'token_expiry': now + timedelta(days=EXTERNAL_LINK_DAYS),
                'upload_attempts': 0,
            })

    def _qy_clear_link(self):
        # sudo：同上
        self.sudo().write({'access_token': False, 'token_expiry': False})

    def action_generate_link(self):
        """產生新連結（舊連結作廢）。"""
        self.check_access('write')
        for record in self:
            if record.state != REQUEST_STATE_PENDING or not record.external_partner_id:
                raise UserError(_('只有「等待上傳」、且指定了外部聯絡人的請求可以產生上傳連結。'))
        self._qy_issue_link()
        return True

    def action_revoke_link(self):
        """撤銷連結：連結立刻失效；請求仍在，之後可以再產生新連結。"""
        self.check_access('write')
        self._qy_clear_link()
        return True

    def action_send_link(self):
        """開啟寄信視窗，讓人確認內容後才寄；不會自動寄出。"""
        self.ensure_one()
        self.check_access('write')
        if self.state != REQUEST_STATE_PENDING or not self.external_partner_id:
            raise UserError(_('只有「等待上傳」、且指定了外部聯絡人的請求可以寄出上傳連結。'))
        if not self.external_partner_id.email:
            raise UserError(_('這位聯絡人沒有 Email，請先補上，或直接複製連結自己傳給對方。'))
        if self.link_state != 'active':
            raise UserError(_('上傳連結已過期或已撤銷，請先按「重新產生連結」。'))
        template = self.env.ref(EXTERNAL_MAIL_TEMPLATE)
        return {
            'type': 'ir.actions.act_window',
            'name': _('寄出上傳連結'),
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'default_model': self._name,
                'default_res_ids': self.ids,
                'default_template_id': template.id,
                'default_composition_mode': 'comment',
                'force_email': True,
            },
        }

    # ------------------------------------------------------------------
    # 對外部聯絡人請求：公開上傳（由 controllers 呼叫，一律當成不可信的輸入）
    # ------------------------------------------------------------------
    def _qy_link_is_active(self):
        """連結現在能不能用：等待上傳、有代碼、沒過期、沒被拒絕太多次、資料夾還在、發出請求的人仍有上傳權限。"""
        self.ensure_one()
        # sudo：公開路由沒有登入使用者；這裡只回答是／否，不回傳任何內容
        record = self.sudo()
        if record.state != REQUEST_STATE_PENDING or not record.access_token or not record.external_partner_id:
            return False
        if not record.token_expiry or record.token_expiry <= fields.Datetime.now():
            return False
        if record.upload_attempts >= EXTERNAL_MAX_FAILED_UPLOADS:
            return False
        directory = record.directory_id.with_context(active_test=False)
        return bool(directory.active and not directory.qy_trashed_date
                    and directory._qy_user_can_create_file(record.requester_id))

    @api.model
    def qy_find_by_token(self, token):
        """用上傳連結的代碼找請求；格式不對、找不到、連結失效一律回空紀錄集（呼叫端統一回 404）。"""
        # 先驗字元集與長度：怪字元、NUL、超長字串不進資料庫
        if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token):
            return self.browse()
        # sudo：公開路由沒有使用者；只以「完整代碼相符」查一筆
        record = self.sudo().search([('access_token', '=', token)], limit=1)
        if not record or not consteq(record.access_token, token) or not record._qy_link_is_active():
            return self.browse()
        return record

    @api.model
    def qy_upload_limits(self):
        """公開上傳的限制，沿用文件模組的設定：回 (最大位元組數, 禁止的副檔名集合)。"""
        # sudo：系統參數一般人讀不到；只取這兩個設定值
        params = self.env['ir.config_parameter'].sudo()
        try:
            max_mb = int(params.get_param(PARAM_DMS_MAX_MB, DMS_MAX_MB_DEFAULT))    # dms 也是用整數 MB
        except (TypeError, ValueError):
            max_mb = DMS_MAX_MB_DEFAULT
        if max_mb <= 0:
            max_mb = DMS_MAX_MB_DEFAULT
        configured = (params.get_param(PARAM_DMS_FORBIDDEN_EXT) or '').split(',')
        forbidden = {ext.strip().lower().lstrip('.') for ext in configured}
        forbidden.discard('')
        return max_mb * BYTES_PER_MB, forbidden | PUBLIC_UPLOAD_BLOCKED_EXTENSIONS

    def _qy_upload_problem(self, file_name, content):
        """檢查上傳的檔案：有問題回一句給對方看的固定訊息，沒問題回 None。content 是 bytes。"""
        max_bytes, forbidden = self.qy_upload_limits()
        if not content:
            return _('檔案是空的，請重新選擇。')
        if len(content) > max_bytes:
            return _('檔案太大，上限是 %s MB。') % round(max_bytes / BYTES_PER_MB, 1)
        extension = file_name.rpartition('.')[2].lower() if '.' in file_name else ''
        if extension in forbidden:
            return _('這種檔案類型不能上傳。')
        mimetype = guess_mimetype(content[:2048]) or ''
        if any(hint in mimetype for hint in XML_LIKE_MIME_HINTS) and not mimetype.startswith(OFFICE_XML_MIME_PREFIX):
            return _('這種檔案類型不能上傳。')
        return None

    def _qy_register_failed_upload(self):
        """被拒絕的上傳計數；次數到上限就撤銷連結（請對方聯絡發出請求的人）。"""
        self.ensure_one()
        # sudo：連結欄位是流程欄位；對象就是這筆請求自己
        record = self.sudo()
        attempts = record.upload_attempts + 1
        vals = {'upload_attempts': attempts}
        if attempts >= EXTERNAL_MAX_FAILED_UPLOADS:
            vals.update({'access_token': False, 'token_expiry': False})
        record.write(vals)

    def qy_submit_external(self, raw_name, content):
        """外部聯絡人上傳：回 (成功與否, 要給對方看的訊息)。預期內的拒絕不丟例外（讓失敗次數的紀錄能一起存檔）。

        資料夾由請求決定，上傳者不能指定；檔名經過清理；只對「連結有效」的請求有效，成功後連結立刻失效。
        """
        self.ensure_one()
        # sudo：公開路由沒有登入使用者；請求本身已用代碼確認
        record = self.sudo()
        # 鎖住這一筆請求，同時兩個上傳只有一個會成功（另一個等鎖後重讀就看到已完成）
        self.env.cr.execute('SELECT id FROM qy_dms_file_request WHERE id = %s FOR UPDATE', (record.id,))
        record.invalidate_recordset()
        if not record._qy_link_is_active():
            return False, _('這個上傳連結已失效。')
        file_name = sanitize_upload_name(raw_name)
        problem = record._qy_upload_problem(file_name, content)
        if problem:
            record._qy_register_failed_upload()
            return False, problem
        directory = record.directory_id.with_context(active_test=False)
        try:
            with self.env.cr.savepoint():
                new_file = record._qy_store_upload(directory, file_name, base64.b64encode(content))
        except ValidationError:
            # 文件模組自己的檢查（副檔名、大小等）沒過：內容不給對方看，只回固定訊息
            record._qy_register_failed_upload()
            return False, _('檔案沒有通過檢查，請換一個檔案再試。')
        record.write({
            'state': REQUEST_STATE_DONE,
            'file_id': new_file.id,
            'file_name': new_file.name,
            'done_date': fields.Datetime.now(),
            'access_token': False,
            'token_expiry': False,
        })
        # 通知發請求的人：訊息會出現在他的收件匣
        record.message_post(
            body=_('%(who)s 已上傳「%(name)s」。', who=record.external_partner_id.display_name, name=new_file.name),
            partner_ids=record.requester_id.partner_id.ids,
            author_id=self.env.ref('base.partner_root').id,
            message_type='notification', subtype_xmlid='mail.mt_note')
        # 同時在發請求的人名下留一個待辦（他的活動清單看得到，不依賴郵件通知有沒有送到）
        record.activity_schedule(
            ACTIVITY_TYPE_XMLID, date_deadline=fields.Date.context_today(record),
            summary=_('收到外部上傳的文件：%s') % new_file.name, user_id=record.requester_id.id)
        return True, None
