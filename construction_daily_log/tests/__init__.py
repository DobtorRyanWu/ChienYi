# -*- coding: utf-8 -*-
from . import test_lock_and_cumulative
from . import test_lump_sum_over_contract  # A10 式工項累計不得超過契約量
from . import test_contract_material  # 案件契約材料清單：自動帶入與累計
from . import test_manual_fixes_20261102  # B3 排程 NewId、P19 排程提醒（2026-11-02）
from . import test_title_language  # 日誌標題不隨使用者語言（2026-11-03）
from . import test_can_unlock_groups  # can_unlock 拿掉人資管理群組（儀表板合約 §13-8）
from . import test_low_fixes_20261116  # 11-16 六件 low：鎖定日誌不可標已填
from . import test_weather_date_constraint  # 天氣列日期檢查讀不存在欄位（2026-11-16）
from . import test_line_lock_guard  # 明細 14 天鎖定守衛、鎖定日誌不可退回編輯（2026-11-16）
from . import test_photo_attach_by_date  # 照片依拍攝日期掛到日誌（m1223-04，2026-12-24）
from . import test_eagle_parity_20261120  # 回復原版：日誌不再因超過 14 天鎖定（1118 會議，2026-11-20）
