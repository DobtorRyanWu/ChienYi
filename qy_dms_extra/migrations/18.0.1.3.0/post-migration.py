# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""大頭貼之類的欄位內容，以前也會被當成附件放進「文件」（一張照片五種尺寸就是五個檔），從清單收掉。

只改成封存：檔案內容就是那個欄位本身的圖，刪檔案會連照片一起刪掉。
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        UPDATE dms_file SET active = false
         WHERE active AND attachment_id IN (SELECT id FROM ir_attachment WHERE res_field IS NOT NULL)
    """)
    _logger.info('文件：收掉 %d 個其實是欄位圖片的檔案', cr.rowcount)
