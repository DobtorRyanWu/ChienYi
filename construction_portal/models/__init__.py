# -*- coding: utf-8 -*-

from . import res_users  # 前台通知中心：上次查看時間浮水印
from . import supervision_project
from . import general_self_inspection
from . import supervision_photo
from . import daily_log_sheet
from . import notification_slip
from . import mail_thread  # 前台留言改看讀取權（前台角色 ORM 寫入權已收回）
from . import project_deadline  # 期限待辦彙整：各模型「有期限、還沒辦完」的事項排成一張清單（淞源 C5／C8）
from . import res_company  # 期限提醒的兩個天數（公司設定；淞源 C8）
from . import deadline_reminder  # 期限提醒：每日排程、提醒紀錄（淞源 C8）
from . import schedule_reminder  # 排定事項提醒：施工排程、會議、會勘前一天（1223 會議 m1223-11）
from . import project_timeline  # 單一工程的時程彙整：工期、進度表、通報單、缺失、送審、檢試驗、驗收保固、行事曆（甘特圖第二段）
from . import ir_http  # 手機路由的統一入口：照權限開關表放行或拒絕（權限開關表段 2）
from . import portal_skin  # 手機前台的皮膚：每個帳號自己選（2026-12-23）
from . import ir_qweb  # 前台樣板變數 cy_skin：有選皮膚才多包圖示那層 span（2026-12-24）
