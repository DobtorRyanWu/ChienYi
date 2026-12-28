# -*- coding: utf-8 -*-
"""照片縮圖後把 GPS 放回檔案（淞源 2026-12-28）。

Odoo 存附件時會把大於 1920x1920 的圖縮小重新編碼（ir.attachment._postprocess_contents），
EXIF 在那一步整個不見。手機照片幾乎都超過這個大小，所以 supervision.photo 建立後再去讀
附件的 EXIF GPS（_exif_coordinates）永遠讀不到。

這裡在縮圖前先取出 GPS、縮完再寫回同一個檔。只放回 GPS：方向已經由縮圖轉正，
放回原本的方向標記會讓照片又轉一次。照片的所有上傳入口都經過這裡，不必逐一改。
"""

import base64
import logging
from io import BytesIO

from odoo import models

try:
    from PIL import Image
except ImportError:
    Image = None

_logger = logging.getLogger(__name__)

EXIF_GPS_IFD_TAG = 0x8825
JPEG_SOI = b'\xff\xd8'
JPEG_APP1 = b'\xff\xe1'
JPEG_SEGMENT_MAX = 0xFFFF
# 只處理工程照片：照片本身，與後台批次上傳精靈（檔案先掛在精靈上）。
# 其他附件照 Odoo 原本的行為，不多留位置資料。
PHOTO_ATTACHMENT_MODELS = ('supervision.photo', 'supervision.photo.upload.wizard')


def _gps_segment(data):
    """從 JPEG 取出 GPS，回傳只含 GPS 的 APP1 區段；沒有就回 None。"""
    with Image.open(BytesIO(data)) as img:
        gps = dict(img.getexif().get_ifd(EXIF_GPS_IFD_TAG))
    if not gps:
        return None
    exif = Image.Exif()
    exif[EXIF_GPS_IFD_TAG] = gps
    body = exif.tobytes()
    size = len(body) + 2
    if size > JPEG_SEGMENT_MAX:
        return None
    return JPEG_APP1 + size.to_bytes(2, 'big') + body


class IrAttachment(models.Model):
    _inherit = 'ir.attachment'

    def _postprocess_contents(self, values):
        res_model = values.get('res_model') or self[:1].res_model
        if Image is None or res_model not in PHOTO_ATTACHMENT_MODELS:
            return super()._postprocess_contents(values)
        before = self._photo_content(values)
        values = super()._postprocess_contents(values)
        try:
            after = self._photo_content(values)
            # 沒縮圖（內容沒變）就原封不動；PNG 等沒有 GPS 的格式不處理
            if before and after != before and before[:2] == after[:2] == JPEG_SOI:
                segment = _gps_segment(before)
                if segment:
                    data = JPEG_SOI + segment + after[2:]
                    if values.get('raw'):
                        values['raw'] = data
                    else:
                        values['datas'] = base64.b64encode(data)
        except Exception as e:  # noqa: BLE001 —— 位置是加值資料，壞掉的 EXIF 不能擋上傳
            _logger.warning('照片縮圖後放回 GPS 失敗（略過，不影響上傳）：%s', e)
        return values

    def _photo_content(self, values):
        """values 裡的檔案內容（bytes）；沒有就回空 bytes。順序同 Odoo：raw 優先。"""
        raw = values.get('raw')
        if raw:
            return raw.encode() if isinstance(raw, str) else raw
        return base64.b64decode(values.get('datas') or b'')
