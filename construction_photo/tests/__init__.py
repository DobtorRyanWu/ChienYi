# -*- coding: utf-8 -*-

from . import test_photo_image_access
from . import test_download_wizard_operator
from . import test_form_no_create_aggregator
from . import test_photo_relational_guard  # onchange／create／write 不能拿讀不到的附件帶出內容（線 H，11-06 抗辯 F1）
from . import test_eagle_parity_20261120  # 回復原版：拍攝日期不再擋未來（1118 會議，2026-11-20）
from . import test_photo_gps_after_resize  # 手機大圖縮圖後 GPS 還在（淞源 2026-12-28）
from . import test_upload_wizard_shot_date  # 批次上傳可填拍攝日期（淞源 2026-12-09）
