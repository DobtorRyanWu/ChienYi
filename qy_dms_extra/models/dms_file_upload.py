# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).

"""上傳相關的補強：大小上限、不因為縮圖做不出來就拒收、同名自動加編號。"""
import base64
import io
import logging
import os

from PIL import Image, ImageOps

from odoo import api, models

from ..constants import (
    INTERNAL_MAX_MB_CEILING, INTERNAL_MAX_MB_DEFAULT, LOG_PREFIX, PARSE_MAX_BYTES, PARAM_DMS_MAX_MB, THUMBNAIL_MAX_PIXELS, THUMBNAIL_SIZE,
)

_logger = logging.getLogger(__name__)


def make_thumbnail(content):
    """把圖片縮成縮圖（bytes）；太大而不能安全解碼的回傳 False。"""
    image = Image.open(io.BytesIO(content))
    if image.format == 'JPEG':
        image.draft('RGB', THUMBNAIL_SIZE)          # 解碼時就先縮，兩億像素的手機照片也不會吃光記憶體
    if image.width * image.height > THUMBNAIL_MAX_PIXELS:
        return False
    image = ImageOps.exif_transpose(image)          # 手機直拍的照片要轉正
    image.thumbnail(THUMBNAIL_SIZE)
    has_alpha = 'A' in image.getbands() or 'transparency' in image.info
    image = image.convert('RGBA' if has_alpha else 'RGB')
    buffer = io.BytesIO()
    image.save(buffer, 'PNG' if has_alpha else 'JPEG')
    return buffer.getvalue()


class DmsFile(models.Model):
    _inherit = 'dms.file'

    @api.model
    def _get_binary_max_size(self):
        """單檔上限（MB）；設定頁沒填就用內部預設值。"""
        # sudo：系統參數一般使用者讀不到，這裡只取上限這一個數字
        raw = self.env['ir.config_parameter'].sudo().get_param(PARAM_DMS_MAX_MB)
        try:
            limit = int(raw)
        except (TypeError, ValueError):
            limit = 0
        return min(limit, INTERNAL_MAX_MB_CEILING) if limit > 0 else INTERNAL_MAX_MB_DEFAULT

    @api.depends('mimetype', 'content')
    def _compute_image_1920(self):
        """縮圖只是方便辨認：壞圖、超大圖、特殊格式做不出縮圖就留空，檔案照收。"""
        for record in self:
            thumbnail = False
            mimetype = (record.mimetype or '') if record.size <= PARSE_MAX_BYTES else ''
            if mimetype.startswith('image/') and not mimetype.startswith('image/svg'):
                try:
                    thumbnail = make_thumbnail(base64.b64decode(record.with_context(bin_size=False).content or b''))
                except Exception:  # noqa: BLE001 - 不可信的檔案，解析失敗的種類列不完
                    _logger.info('%s: 檔案 %s 做不出縮圖', LOG_PREFIX, record.id, exc_info=True)
            elif mimetype.startswith('image/svg'):
                thumbnail = base64.b64decode(record.with_context(bin_size=False).content or b'')
            record.image_1920 = base64.b64encode(thumbnail) if thumbnail else False

    @api.model
    def _qy_free_name(self, name, directory):
        """同一個資料夾已經有同名檔案就加編號（iPhone 傳上來的照片常常都叫 image.jpg）。"""
        # sudo：只取同層檔名避免重名；看不到的檔案也會撞名
        names = set(directory.sudo().file_ids.mapped('name'))
        base, extension = os.path.splitext(name)
        candidate, number = name, 1
        while candidate in names:
            candidate = f'{base}({number}){extension}'
            number += 1
        return candidate
