# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""新增「擁有人」欄位：既有檔案的擁有人補成建立者。"""


def migrate(cr, version):
    cr.execute("""
        UPDATE dms_file SET qy_owner_id = create_uid
        WHERE qy_owner_id IS NULL AND create_uid IS NOT NULL
          AND EXISTS (SELECT 1 FROM res_users u WHERE u.id = dms_file.create_uid)
    """)
