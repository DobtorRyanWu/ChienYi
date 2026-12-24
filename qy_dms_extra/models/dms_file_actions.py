# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""文件（檔案）的動作：星號、捷徑、複製、改名、網址、版本、搬移、拆 PDF、資訊面板資料。

權限原則：這裡所有動作一律用「當下使用者」的身分做（改名、搬移、複製、鎖定、上載版本都靠核心
dms 的存取群組與記錄規則擋），不用 sudo。唯一例外是「加星號」：星號是每個人自己的標記，
不該要求檔案寫入權，所以先確認讀得到這個檔案，才用 sudo 只寫星號欄位（見 _inverse_qy_starred）。
"""
import base64
import io
import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.addons.dms.tools.file import unique_name
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.pdf import PdfReader, PdfWriter

from ..constants import (
    ACTIVITY_MAX_DAYS, LOG_PREFIX, PANEL_FIELDS, PDF_MAX_PAGES, PDF_MIMETYPE, SHORTCUT_NAME_PREFIX,
    URL_ALLOWED_PREFIXES, URL_MAX_LENGTH,
)

_logger = logging.getLogger(__name__)


def qy_check_url(env, url):
    """只收 http:// 或 https:// 開頭的網址；回傳去掉頭尾空白的網址。"""
    url = (url or '').strip()
    if not url:
        raise ValidationError(env._('請填網址。'))
    if len(url) > URL_MAX_LENGTH:
        raise ValidationError(env._('網址太長（上限 %s 個字元）。') % URL_MAX_LENGTH)
    if not url.lower().startswith(URL_ALLOWED_PREFIXES):
        raise ValidationError(env._('網址只能用 http:// 或 https:// 開頭。'))
    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise ValidationError(env._('網址不能含空白或控制字元。'))
    return url


class DmsFileActions(models.Model):
    _inherit = 'dms.file'

    qy_owner_id = fields.Many2one('res.users', '擁有人', default=lambda self: self.env.uid, copy=False,
                                  index=True, ondelete='set null')
    qy_partner_id = fields.Many2one('res.partner', '聯絡人', index=True, ondelete='set null')
    qy_user_star_ids = fields.Many2many(
        'res.users', 'qy_dms_file_star_rel', 'file_id', 'user_id', '加星號的人', copy=False)
    qy_starred = fields.Boolean(
        '加入星號', compute='_compute_qy_starred', inverse='_inverse_qy_starred', search='_search_qy_starred')
    qy_url = fields.Char('網址', copy=True, help='「網址文件」指向的外部網址；只接受 http:// 或 https://。')
    qy_is_url = fields.Boolean('是網址文件', compute='_compute_qy_is_url')
    qy_is_pdf = fields.Boolean('是 PDF', compute='_compute_qy_is_pdf')
    qy_shortcut_id = fields.Many2one('dms.file', '捷徑指向', copy=False, index=True, ondelete='cascade')
    qy_version_ids = fields.One2many('qy.dms.file.version', 'file_id', '舊版本')
    qy_version_count = fields.Integer('舊版本數', compute='_compute_qy_version_count')

    # ------------------------------------------------------------------
    # 計算欄位
    # ------------------------------------------------------------------
    @api.depends('qy_user_star_ids')
    @api.depends_context('uid')
    def _compute_qy_starred(self):
        for record in self:
            record.qy_starred = self.env.user in record.qy_user_star_ids

    def _inverse_qy_starred(self):
        for record in self:
            record._qy_set_star(record.qy_starred)

    def _qy_set_star(self, flag):
        """加／拿掉自己的星號：星號是每個人自己的標記，不該要求檔案寫入權。

        先用使用者身分確認讀得到這個檔案（讀不到就被核心擋下），才用 sudo 只寫星號關聯。
        """
        self.check_access('read')
        for record in self:
            starred = self.env.user in record.qy_user_star_ids
            if flag and not starred:
                record.sudo().write({'qy_user_star_ids': [(4, self.env.uid)]})
            elif not flag and starred:
                record.sudo().write({'qy_user_star_ids': [(3, self.env.uid)]})

    @api.model
    def _search_qy_starred(self, operator, operand):
        positive = (operator == '=') == bool(operand)
        return [('qy_user_star_ids', 'in' if positive else 'not in', [self.env.uid])]

    @api.depends('qy_url')
    def _compute_qy_is_url(self):
        for record in self:
            record.qy_is_url = bool(record.qy_url)

    @api.depends('mimetype')
    def _compute_qy_is_pdf(self):
        for record in self:
            record.qy_is_pdf = record.mimetype == PDF_MIMETYPE

    @api.depends('qy_version_ids')
    def _compute_qy_version_count(self):
        data = self.env['qy.dms.file.version']._read_group([('file_id', 'in', self.ids)], ['file_id'], ['__count'])
        counts = {file.id: count for file, count in data}
        for record in self:
            record.qy_version_count = counts.get(record.id, 0)

    @api.constrains('qy_url')
    def _check_qy_url(self):
        for record in self:
            if record.qy_url:
                qy_check_url(self.env, record.qy_url)

    # ------------------------------------------------------------------
    # 小工具
    # ------------------------------------------------------------------
    def _qy_notify(self, message, notify_type='success'):
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'message': message, 'type': notify_type, 'sticky': False,
                       'next': {'type': 'ir.actions.act_window_close'}},
        }

    def _qy_check_not_locked_by_other(self):
        """被別人鎖定的檔案，其他人不能改名、換版本、搬移。"""
        for record in self:
            if record.is_locked and not record.is_lock_editor:
                raise UserError(_('「%s」已被別人鎖定，不能這樣處理。') % record.name)

    # ------------------------------------------------------------------
    # 星號
    # ------------------------------------------------------------------
    def action_qy_toggle_star(self):
        for record in self:
            record._qy_set_star(not record.qy_starred)
        return self._qy_notify(_('已更新星號。'))

    # ------------------------------------------------------------------
    # 改名、搬移、複製、捷徑、連結
    # ------------------------------------------------------------------
    def action_qy_open_rename(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('重新命名'), 'res_model': 'qy.dms.file.rename',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_file_id': self.id, 'default_name': self.name},
        }

    def qy_rename(self, new_name):
        """改名；沒有寫入權限（核心存取群組）、或被別人鎖定都會被擋。"""
        self.ensure_one()
        new_name = (new_name or '').strip()
        if not new_name:
            raise UserError(_('名稱不能空白。'))
        self._qy_check_not_locked_by_other()
        self.write({'name': new_name})
        return True

    def qy_move_to_directory(self, directory_id):
        """搬到另一個資料夾（拖放用）：要同時有原檔寫入權與目標資料夾的建立權，核心會驗。"""
        target = self.env['dms.directory'].browse(int(directory_id)).exists()
        if not target:
            raise UserError(_('找不到目標資料夾。'))
        target._qy_check_can_create_into()
        self._qy_check_not_locked_by_other()
        for record in self:
            if record.directory_id == target:
                continue
            record.write({'directory_id': target.id})
        return True

    def action_qy_duplicate(self):
        new_files = self.copy()
        return self._qy_notify(_('已複製 %s 個檔案。') % len(new_files))

    def action_qy_create_shortcut(self):
        """在同一個資料夾放一個指向原檔的捷徑；新增檔案要有那個資料夾的建立權限（核心驗）。"""
        for record in self:
            names = record.sudo().directory_id.file_ids.mapped('name')  # sudo：只為了取得同層檔名來避免重名
            name = unique_name(SHORTCUT_NAME_PREFIX + record.name, names, record.extension)
            self.create({
                'name': name, 'directory_id': record.directory_id.id, 'content': base64.b64encode(b''),
                'qy_shortcut_id': (record.qy_shortcut_id or record).id, 'tag_ids': [(6, 0, record.tag_ids.ids)],
            })
        return self._qy_notify(_('已建立 %s 個捷徑。') % len(self))

    def action_qy_open_target(self):
        """從捷徑開到原檔（讀不到原檔會被核心擋下，不洩漏原檔資訊）。"""
        self.ensure_one()
        if not self.qy_shortcut_id:
            raise UserError(_('這個檔案不是捷徑。'))
        return {'type': 'ir.actions.act_window', 'res_model': 'dms.file', 'res_id': self.qy_shortcut_id.id,
                'view_mode': 'form', 'target': 'current'}

    def qy_get_link(self):
        """內部連結（要登入才打得開，沒有開放給未登入者）。"""
        self.ensure_one()
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '')  # sudo：只取網站網址
        return '%s/odoo/dms.file/%s' % (base_url.rstrip('/'), self.id)

    def action_qy_copy_link(self):
        self.ensure_one()
        notice = self._qy_notify(_('連結：%s（登入後才能開啟）') % self.qy_get_link())
        notice['params']['sticky'] = True
        return notice

    # ------------------------------------------------------------------
    # 網址文件
    # ------------------------------------------------------------------
    def action_qy_open_url(self):
        self.ensure_one()
        if not self.qy_url:
            raise UserError(_('這個檔案不是網址文件。'))
        return {'type': 'ir.actions.act_url', 'url': qy_check_url(self.env, self.qy_url), 'target': 'new'}

    # ------------------------------------------------------------------
    # 版本
    # ------------------------------------------------------------------
    def qy_upload_version(self, filename, content_b64):
        """把目前內容存成舊版本，再換成新內容。要有檔案寫入權；被別人鎖定不行。"""
        self.ensure_one()
        self._qy_check_not_locked_by_other()
        if not content_b64:
            raise UserError(_('請選擇要上載的檔案。'))
        self.check_access('write')
        old_content = self.content
        self.env['qy.dms.file.version'].create({
            'file_id': self.id, 'name': self.name, 'content': old_content or base64.b64encode(b''),
            'mimetype': self.mimetype, 'size': self.size,
        })
        vals = {'content': content_b64}
        if filename and filename != self.name:
            vals['name'] = filename
        self.write(vals)
        return True

    def action_qy_open_upload_version(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('上載新版本'), 'res_model': 'qy.dms.file.version.upload',
                'view_mode': 'form', 'target': 'new', 'context': {'default_file_id': self.id}}

    def action_qy_open_versions(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('管理版本：%s') % self.name,
                'res_model': 'qy.dms.file.version', 'view_mode': 'list,form', 'target': 'current',
                'domain': [('file_id', '=', self.id)], 'context': {'default_file_id': self.id}}

    # ------------------------------------------------------------------
    # 拆 PDF
    # ------------------------------------------------------------------
    def qy_read_pdf(self):
        """讀這個檔案的 PDF；壞檔、加密、0 頁、頁數過多都回明確的錯誤訊息。"""
        self.ensure_one()
        if self.mimetype != PDF_MIMETYPE:
            raise UserError(_('只有 PDF 檔案可以分拆。'))
        try:
            reader = PdfReader(io.BytesIO(base64.b64decode(self.content or b'')))
            if reader.is_encrypted:
                raise UserError(_('這份 PDF 有加密，無法分拆。請先解除密碼再上傳。'))
            page_count = len(reader.pages)
        except UserError:
            raise
        except Exception:  # noqa: BLE001 - 不可信檔案：任何解析錯誤都轉成固定訊息，不外洩內部細節
            _logger.info('%s: 讀 PDF 失敗（檔案 %s）', LOG_PREFIX, self.id, exc_info=True)
            raise UserError(_('這份 PDF 已損毀或格式不正確，無法分拆。')) from None
        if page_count < 1:
            raise UserError(_('這份 PDF 沒有任何頁面。'))
        if page_count > PDF_MAX_PAGES:
            raise UserError(_('這份 PDF 有 %(n)s 頁，超過一次可分拆的上限 %(max)s 頁。') % {
                'n': page_count, 'max': PDF_MAX_PAGES})
        return reader, page_count

    def qy_split_pdf(self, groups):
        """依頁碼群組拆成多個新 PDF。groups＝[[1, 2], [4]]（頁碼從 1 起）；沒被列到的頁不輸出。

        原檔照原版行為「封存」進垃圾桶（不是刪除，可還原）。
        """
        self.ensure_one()
        self._qy_check_not_locked_by_other()
        self.check_access('write')                      # 封存原檔要有寫入權
        reader, page_count = self.qy_read_pdf()
        clean = []
        for pages in groups or []:
            pages = [int(p) for p in pages]
            if not pages:
                continue
            if any(p < 1 or p > page_count for p in pages):
                raise UserError(_('頁碼超出範圍：這份 PDF 只有 %s 頁。') % page_count)
            clean.append(pages)
        if not clean:
            raise UserError(_('請至少選一頁來輸出。'))
        base_name = self.name[:-4] if self.name.lower().endswith('.pdf') else self.name
        names = self.sudo().directory_id.file_ids.mapped('name')    # sudo：只取同層檔名避免重名
        created = self.browse()
        for pages in clean:
            writer = PdfWriter()
            for number in pages:
                writer.add_page(reader.pages[number - 1])
            buffer = io.BytesIO()
            writer.write(buffer)
            label = 'p%s' % pages[0] if len(pages) == 1 else 'p%s-%s' % (pages[0], pages[-1])
            name = unique_name('%s-%s.pdf' % (base_name, label), names, 'pdf')
            names.append(name)
            created |= self.create({
                'name': name, 'directory_id': self.directory_id.id,
                'content': base64.b64encode(buffer.getvalue()), 'tag_ids': [(6, 0, self.tag_ids.ids)],
            })
        # 原檔進垃圾桶（沿用本模組的垃圾桶流程，會驗刪除權限）
        self.action_qy_trash()
        return created

    def action_qy_open_split_pdf(self):
        self.ensure_one()
        _reader, page_count = self.qy_read_pdf()
        wizard = self.env['qy.dms.pdf.split'].create({
            'file_id': self.id,
            'line_ids': [(0, 0, {'page_no': n, 'selected': True, 'cut_after': n < page_count})
                         for n in range(1, page_count + 1)],
        })
        return {'type': 'ir.actions.act_window', 'name': _('分拆 PDF'), 'res_model': 'qy.dms.pdf.split',
                'res_id': wizard.id, 'view_mode': 'form', 'target': 'new'}

    # ------------------------------------------------------------------
    # 資訊面板
    # ------------------------------------------------------------------
    def qy_get_panel_data(self):
        """右側資訊面板要顯示的欄位（用使用者身分讀；讀不到的檔案核心會擋）。"""
        self.ensure_one()
        data = self.read(PANEL_FIELDS)[0]
        data['tags'] = self.tag_ids.read(['name', 'color'])
        data['link'] = self.qy_get_link()
        return data

    def action_qy_open_info(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('資訊及標籤'), 'res_model': 'dms.file',
                'res_id': self.id, 'view_mode': 'form', 'target': 'new',
                'views': [(self.env.ref('qy_dms_extra.qy_dms_file_info_form').id, 'form')]}

    # ------------------------------------------------------------------
    # 新檔自動排活動（由資料夾設定）
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        files = super().create(vals_list)
        files._qy_schedule_directory_activity()
        return files

    def _qy_schedule_directory_activity(self):
        for record in self:
            directory = record.directory_id
            if not directory.qy_activity_type_id:
                continue
            days = min(max(directory.qy_activity_days or 0, 0), ACTIVITY_MAX_DAYS)
            try:
                with self.env.cr.savepoint():
                    record.activity_schedule(
                        activity_type_id=directory.qy_activity_type_id.id,
                        summary=directory.qy_activity_summary or False,
                        date_deadline=fields.Date.context_today(record) + timedelta(days=days),
                        user_id=(directory.qy_activity_user_id or self.env.user).id)
            except Exception:  # noqa: BLE001 - 排不出活動不能害使用者上傳失敗
                _logger.warning('%s: 檔案 %s 自動排活動失敗', LOG_PREFIX, record.id, exc_info=True)
