# -*- coding: utf-8 -*-
"""手機原尺寸照片存檔時會被縮到 1920，縮完 GPS 還要在（淞源 2026-12-28）。

修前：大圖的 GPS 在縮圖時不見，照片座標是空的；小圖不會縮，所以看起來正常。
"""

import base64
from io import BytesIO

from PIL import Image

from odoo.tests.common import TransactionCase, tagged

GPS_IFD = 0x8825
ORIENTATION = 0x0112
GPS = {1: 'N', 2: (25.0, 8.0, 24.0), 3: 'E', 4: (121.0, 24.0, 36.0)}   # 25.14, 121.41
BIG = (4032, 3024)


def _jpeg(size=BIG, gps=True, orientation=None):
    exif = Image.Exif()
    if gps:
        exif[GPS_IFD] = GPS
    if orientation:
        exif[ORIENTATION] = orientation
    buf = BytesIO()
    Image.new('RGB', size, 'green').save(buf, 'JPEG', exif=exif)
    return buf.getvalue()


@tagged('post_install', '-at_install', 'construction_photo')
class TestPhotoGpsAfterResize(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({
            'name': '縮圖保留位置工程', 'code': 'GPS-RESIZE',
            'latitude': 0.0, 'longitude': 0.0})

    def _attach(self, res_model='supervision.photo', **vals):
        return self.env['ir.attachment'].create({'name': 'IMG.jpeg', 'res_model': res_model, **vals})

    def _photo(self, att):
        return self.env['supervision.photo'].create({
            'project_id': self.project.id, 'attachment_id': att.id, 'description': 'x'})

    def _open(self, att):
        return Image.open(BytesIO(att.raw))

    def test_big_photo_keeps_gps(self):
        """raw 與 datas 兩種寫法都要保留（前台、後台各用一種）。"""
        for vals in ({'raw': _jpeg()}, {'datas': base64.b64encode(_jpeg())}):
            att = self._attach(**vals)
            self.assertEqual(self._open(att).size, (1920, 1440), '照舊要縮圖')
            photo = self._photo(att)
            self.assertAlmostEqual(photo.latitude, 25.14, places=5)
            self.assertAlmostEqual(photo.longitude, 121.41, places=5)
            self.assertEqual(photo.gps_source, 'exif')

    def test_wizard_attachment_keeps_gps(self):
        att = self._attach('supervision.photo.upload.wizard', raw=_jpeg())
        self.assertTrue(self._open(att).getexif().get_ifd(GPS_IFD))

    def test_rotated_photo_not_rotated_twice(self):
        """直拍（方向 6）縮圖時已轉正，不可以把方向標記也放回去。"""
        img = self._open(self._attach(raw=_jpeg(orientation=6)))
        self.assertEqual(img.size, (1440, 1920))
        self.assertFalse(img.getexif().get(ORIENTATION))
        self.assertTrue(img.getexif().get_ifd(GPS_IFD))

    def test_small_and_no_gps_untouched(self):
        small = _jpeg((800, 600))
        self.assertEqual(self._attach(raw=small).raw, small)
        self.assertFalse(self._photo(self._attach(raw=_jpeg(gps=False))).gps_source)

    def test_other_attachments_do_not_keep_gps(self):
        att = self._attach('res.partner', raw=_jpeg())
        self.assertFalse(self._open(att).getexif().get_ifd(GPS_IFD))
