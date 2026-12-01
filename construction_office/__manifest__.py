# -*- coding: utf-8 -*-
{
    'name': '工程監造系統 - 行政（公文、行事曆）',
    'version': '18.0.1.9.0',  # 1.9.0（2026-12-01，淞源 m1126-06 文書帳號走查 P5）：手機公文詳情頁，已辦的公文多一顆「改回待辦」（POST …/official-doc/<id>/reopen；把關同「標為已辦」：要讀得到這份公文、閱覽角色不能按；只收已辦的，存查的不在手機改）。和後台表單的「改為待辦」同一個動作。沒有資料庫欄位異動。 1.8.0（2026-11-30，淞源 11-26 清單 m1126-03、使用者 11-28 定案「抽電子公文 PDF 的文字；掃描檔照舊手填」）：公文上傳電子公文 PDF 後自動帶出主旨、公文日期（民國轉西元）、發文字號、機關。後台表單多一個「從電子公文 PDF 帶入」上傳區（onchange 只填空的欄位，存檔時 PDF 一併存成附件）；手機新增頁選了 PDF 就帶入（POST /construction/<工程>/official-doc/autofill，權限同新增公文，只回建議值不存任何東西）。只讀第一頁、檔案上限 10 MB、壞檔與掃描檔不報錯（掃描檔提示手填）；用現成 pdfminer，不新增套件。新增非儲存欄位 import_pdf／import_pdf_name／import_pdf_hint；沒有資料庫欄位異動。另（2026-12-01，m1126-06 文書帳號走查 P1）：公文沒指定所屬公司時，工程所屬公司在登入者這次可用的公司裡就歸它——營造廠客戶庫的文書帳號（代操作員，預設公司＝主公司）在手機建的公文原本歸主公司，營造廠自己的人看不到、收文號另起一組；後台新增公文選了工程也帶工程所屬公司；已存在的公文不改；監造方共用庫結果不變；只適用後台內部帳號（前台帳號照原本的預設公司，免得監造方前台寫的公文被歸給營造廠）。審查後補強（12-01）：PDF 抽字改在子行程、自設記憶體 512 MB／CPU 10 秒／逾時 20 秒上限（解壓炸彈只會讓子行程被殺）；上傳 PDF 的三個欄位明寫 store=False（原本預設會建資料庫欄位）。 1.7.0（2026-11-30，淞源 11-26 清單 m1126-04「行事曆加醒目提醒」電腦版；使用者 11-28 定案：「月曆事項依燈號上色；右側欄最上面放待辦表」）：後台月曆的事項改依燈號上色（紅＝逾期還沒完成、黃＝今天、綠＝之後，已完成或取消灰色；新增非儲存欄位 lamp_color，色碼與公司儀表板同一組）；月曆右側欄最上面加「期限待辦」表與燈號圖例（js_class office_calendar，資料 get_deadline_panel 讀 project.project._cy_deadline_data，以看的人的權限、最多 10 筆＋還有 N 件，點一列開那筆單據的表單）。另：公司表單發文代字的說明例子換成不含客戶名的中性例子。沒有資料庫欄位異動。 1.6.0（2026-11-27，公司儀表板「待辦與重要訊息」）：_office_upcoming 多一個參數 extra_domain（只看某個工程、不含送件期限）；公文新增 _office_recent_incoming（最近 7 天收到的公文，以看的人的權限讀）。畫面不變。 1.5.0（2026-11-27，淞源 11-26 書面需求「收文號、發文號分開編」；使用者選照政府的做法）：公文新增「收發文號」（register_no）——建立時自動編，民國年度 3 碼＋流水號 4 碼（例 1150001），每家公司的收文、發文各一條序號、每年從 1 起；收文的年度看收文日期。公司表單「工程監造」頁可設「發文代字」，有設的話發文沒填文號時自動帶「○○字第1150001號」；來文上對方的字號照舊手填。換了收發文或所屬公司會從另一條序號重新取號。序號用到才建（不在 data 檔）。migration 替既有公文照日期先後補號，人填的文號不動。 1.4.0（2026-11-27，淞源 11-26「今天的事項要有提醒、逾期的要醒目，用紅燈綠燈」）：行事曆燈號——紅＝逾期還沒完成、黃＝今天、綠＝之後。判斷在 construction.calendar.event._office_lamp_level，手機行事曆頁的日期分組與公司儀表板的行事曆列共用；_office_upcoming 的每一項多帶 level。後台清單今天的待辦整列標黃（新增非儲存欄位 is_today；逾期的照舊標紅）。後台月曆照舊依權責人上色。沒有資料庫欄位異動。 1.3.2（2026-11-25，W5 F-x1）：行事曆事項的前台老闆規則由 (1=1) 改成「所屬公司在 user._office_portal_doc_company_ids 內」（和公文同一個方法）——監造方前台老闆的允許公司裡有營造廠時，看不到那家營造廠的事項。規則在 -u 時隨 office_rules.xml 更新，不需要 migration。 1.3.1（2026-11-25，寫說明書時查到）：參觀帳號的選單改掛「系統設定」底下——原本掛的「系統設定 > 基礎設定」被選單設定檔整支關掉，後台找不到入口、只能打網址。 1.3.0（2026-11-12，淞源 1110 會議 C11）：參觀帳號——限期（預設 7 天、最長 30 天）、只看被指定工程的照片與被指定的公文；新群組只隱含 base.group_portal（沒有業務模型的 ACL），看得到什麼只由授權表 construction.visit.grant 決定，專用頁面在 /construction/visit，其餘網址一律擋（ir.http 白名單）、XML-RPC 不收密碼；過期當下進不來、每日排程停用。後台「系統設定 > 基礎設定 > 參觀帳號」開帳號（密碼只顯示一次）。另：行事曆事項的「來源公文」欄位改成只給後台帳號讀（權限審查的重現案例）。 1.2.0（2026-11-12，淞源 C5／C7）：行事曆的「時間說法」與「幾天內」條件搬到模型（_office_local_when、_office_upcoming_domain、_office_upcoming），手機行事曆頁與公司儀表板的行事曆區塊共用；畫面與資料不變。 1.1.0（2026-11-12，淞源 1110 會議 C7）：主管行事曆——事項、類型、起訖時間、權責人、地點、所屬工程；後台月曆（可拖曳改時間）；手機行事曆（新增與改時間限老闆／主管）；公文可按「建立行事曆事項」。不用 Odoo 原生 calendar.event（不寄邀請信）。 1.0.0（2026-11-12，淞源 1110 會議 C10）：公文登錄與搜尋——後台總表（依工程分組、可搜主旨／文號／機關、依公文日期篩期間）、手機列表＋搜尋＋詳情＋附件下載＋新增。公文屬於「所屬公司」，同一工程上的另一方看不到。
    'category': 'Construction',
    'summary': '公文登錄與搜尋：依工程分開＋總表；日期、機關、文號、主旨關鍵字；手機可查',
    'description': """
行政：公文
==========

淞源 2026-11-10 會議的需求（記錄 C10）：能用時間或關鍵字找到公文，在外面用手機也找得到。

* 登錄收文／發文：公文日期、機關、文號、主旨、說明、附件，可掛工程。
* 後台「檔案管理 > 公文」：總表預設依工程分組；搜尋列一次比對主旨、文號、機關，可依公文日期篩期間。
* 手機：工程底下的「公文」與跨工程的「公文總表」，可搜尋、看詳情、下載附件、新增。
* 選填辦理期限與狀態（待辦／已辦／存查），給期限提醒用。

不做：簽辦流程、電子公文交換、電子簽章（會議決定暫緩或不做）。

誰看得到：公文屬於「所屬公司」。同一個工程上的監造與營造廠彼此看不到對方的公文；
前台成員只看自己參與工程的；沒掛工程的只有老闆與後台人員看得到。
受限帳號（營造方、後台角色帳號）的範圍由 construction_company_dashboard 的 rule_scope 決定。
    """,
    'author': 'ChienYi',
    'license': 'LGPL-3',
    'depends': [
        'construction_supervision_base',
        'construction_portal',
        'mail',
    ],
    'data': [
        'security/visit_security.xml',
        'security/ir.model.access.csv',
        'security/office_rules.xml',
        'views/official_doc_views.xml',
        'views/res_company_views.xml',
        'views/menu.xml',
        'views/portal_official_doc_templates.xml',
        'views/calendar_event_views.xml',
        'views/portal_calendar_templates.xml',
        'views/visit_views.xml',
        'views/portal_visit_templates.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
    'assets': {
        'web.assets_backend': [
            'construction_office/static/src/calendar/office_calendar_view.js',
            'construction_office/static/src/calendar/office_calendar_view.xml',
            'construction_office/static/src/calendar/office_calendar.scss',
        ],
    },
}
