# -*- coding: utf-8 -*-
from . import test_official_doc          # 公文：預設值、搜尋條件、逾期、所屬公司、讀取範圍、附件不能被塞 id
from . import test_official_doc_register_no  # 收發文號：收發各一條、每年重編、發文字號、補號
from . import test_portal_official_doc   # 手機公文頁：列表與搜尋、新增（含附件）、下載把關、標為已辦
from . import test_official_doc_pdf_import  # 電子公文 PDF 自動帶欄位：解析、不覆蓋、掃描檔、壞檔、後台表單、手機端點權限
from . import test_calendar_event        # 行事曆事項：預設結束時間、過期、所屬公司、誰看得到、公文帶出事項
from . import test_portal_calendar       # 手機行事曆頁：時區換算、新增與改時間的權限、完成
from . import test_calendar_upcoming     # 近期清單：台灣時間、N 天內的邊界、過期未完成要列、件數不受上限影響
from . import test_recent_incoming       # 最近收文：只算收文、7 天的邊界、看收到的日期、另一方的不列
from . import test_visit_account         # 參觀帳號：授權內看得到、授權外一律拿不到、過期、精靈、不影響既有角色
from . import test_calendar_panel        # 後台月曆：事項依燈號上色（與手機、儀表板同一套）、側欄期限待辦表（上限、還有 N 件、權限）
from . import test_official_doc_company_default  # 沒指定所屬公司時歸工程所屬公司（文書帳號走查 P1）：手機、後台新增、範圍外照舊、共用庫不變
from . import test_official_doc_acting_company  # 帳號的代操作公司：手機（真 HTTP）與後台新增歸那家公司、沒設不變、欄位把關
