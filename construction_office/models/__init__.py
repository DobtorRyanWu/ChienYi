# -*- coding: utf-8 -*-
from . import official_doc   # 公文登錄與搜尋（淞源 C10）
from . import res_company    # 公司的發文代字（收發文號照政府的做法編）
from . import res_users      # 帳號的代操作公司：這個帳號建的公文歸哪家公司
from . import calendar_event  # 主管行事曆：事項、權責人、改時間；公文可帶出事項（淞源 C7）
from . import visit_grant     # 參觀帳號：授權表、有效期、不能混其他角色（淞源 C11）
from . import ir_http         # 參觀帳號的網址白名單（單一攔截點、預設拒絕）
