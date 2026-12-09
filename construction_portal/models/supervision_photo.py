# -*- coding: utf-8 -*-

from odoo import models, fields, api


class SupervisionPhotoPortal(models.Model):
    """
    工程照片 Portal 擴展

    設計說明：
    - 繼承 portal.mixin 提供 Portal 存取功能
    - Portal 用戶可上傳照片
    """
    _inherit = ['supervision.photo', 'portal.mixin']
    _name = 'supervision.photo'

    def _compute_access_url(self):
        super()._compute_access_url()
        for photo in self:
            photo.access_url = f'/construction/photo/{photo.id}'

    # === Portal 專用欄位 ===
    portal_uploader_id = fields.Many2one(
        'res.partner',
        string='Portal 上傳者',
        help='由 Portal 用戶上傳時記錄的聯絡人')

    is_portal_uploaded = fields.Boolean(
        string='Portal 上傳',
        default=False,
        help='是否由 Portal 用戶上傳')

    @api.model
    def _get_portal_photos_domain(self, partner, project_ids=None):
        """
        取得 Portal 用戶可存取的照片 domain
        """
        domain = []
        if project_ids:
            domain.append(('project_id', 'in', project_ids))
        return domain

    # @api.private：RPC 不能呼叫（裡面 sudo 寫入、值由呼叫端給；公開的話營造廠帳號
    # 打 /web/dataset/call_kw 就能繞過前台守衛，見 construction_portal/tests/test_portal_orm_readonly.py）
    @api.private
    @api.model
    def create_from_portal(self, vals, partner, attachment_data):
        """
        從 Portal 上傳照片

        Args:
            vals: 照片資料
            partner: Portal 用戶的 partner
            attachment_data: 附件資料 (base64 encoded)

        Returns:
            新建立的照片記錄
        """
        # M0.6：附件不再 public（避免 /web/content 枚舉）；前台顯圖改走
        # 帶權限檢查的 /construction/img/<att_id>（依 supervision.photo→專案成員判定）。
        attachment = self.env['ir.attachment'].sudo().create({
            'name': vals.get('filename', 'photo.jpg'),
            'datas': attachment_data,
            'res_model': 'supervision.photo',
            'type': 'binary',
            'public': False,
        })

        # 移除 filename，使用 name 作為照片說明
        photo_name = vals.pop('filename', 'Portal 上傳')
        if vals.get('description'):
            photo_name = vals.pop('description')

        # 上傳頁的「拍攝日期」：換成 shot_at 才寫得進去（shot_date 是從 shot_at 算出來的，
        # 原本寫 shot_date 會被蓋回上傳當下的日期，填了等於沒填）。空值或格式不對 → 上傳當下。
        shot_at = self._shot_at_from_local_date(vals.pop('photo_date', None))

        vals.update({
            'name': photo_name,
            'attachment_id': attachment.id,
            'portal_uploader_id': partner.id,
            'is_portal_uploaded': True,
        })
        # P9：呼叫端有指定來源分類就尊重（原本無條件蓋成 other）
        vals.setdefault('source_model', 'other')

        if shot_at:
            vals['shot_at'] = shot_at

        photo = self.sudo().create(vals)

        # 更新附件關聯
        attachment.sudo().write({
            'res_id': photo.id,
        })

        return photo
