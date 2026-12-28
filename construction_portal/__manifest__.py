# -*- coding: utf-8 -*-
{
    'name': '工程監造系統 - Portal 入口',
    # 2.9.0: 前台施工日誌的「追加照片」表單從頁面最上方（天氣/工期之前）移到「施工照片」區塊正下方
    # 2.24.5: 前台三個角色（老闆／主管／現場）在 17 個模組、97 個模型的 ORM 寫入權全部收回（270 列 ACL 改 1,0,0,0），
    #         營造廠帳號不能再繞過前台直接打 RPC 改照片、樣板、通報單、估驗單。前台頁面本來就走 sudo＋守衛寫入；
    #         原本靠本人寫入權的三處補上：審核動作（_run_review_action）改以本人身分 sudo 執行（順便修正
    #         缺失／自主檢查的審核人原本記成「系統」）；工期展延送出改查讀取權（原本查工程寫入權）；
    #         前台留言改看讀取權，留言者照舊自動關注（models/mail_thread.py，閱覽者照舊不能留言）。自主檢查樣板頁的新增／修改／刪除／停用
    #         改成只限內部帳號，前台帳號只能看和下載（使用者 11-04 裁示）。照片與自主檢查的 create_from_portal 標
    #         @api.private（裡面 sudo 建立、值由呼叫端給，公開時 RPC 可在任意工程建資料）。回歸：tests/test_portal_orm_readonly.py
    # 2.24.6: 施工日誌、通報單補前台成員讀取規則（老闆另加公司範圍）：原本庫內前台帳號讀得到每個工程的日誌與通報單、也能留言
    # 2.24.7: 日誌（工項、天氣、材料、特定項目）與通報單（細項、停工紀錄）的子表補前台成員讀取規則：表頭有規則、子表沒有時照樣經 RPC 讀全庫
    # 2.24.8: 前台成員讀取規則補到掛在工程底下的業務資料（老闆另加公司範圍）：原本前台讀得到、沒有任何前台規則，非成員經 RPC 讀得到別案：施工排程、進度報告、即時損益、損益紀錄、自主檢查量測列與預約式檢查項目；停用 Odoo 核心 project 的兩條前台規則
    #         （同公司聯絡人關注就放行，營造廠同事當負責人時非成員也讀得到工程與工項、過得了工程閘門），工項改用成員規則
    # 2.25.0: 公司儀表板前台路由（合約 docs/architecture/dashboard/實作合約_v2.md §3.6、§0b-10～12）——營造方（營造組織前台帳號、後台營造廠主管）
    #         的工程清單 AND 承攬廠商含範圍公司；sudo 列出／取出／寫入營造廠層級紀錄的路由以本人身分再過一次 ir.rule（日誌、照片、缺失、檢查、文件、地圖）；
    #         審核類動作（缺失驗證結案與通知改善、工程主檔與編號、工期展延、通報單確認結案、自主檢查結案）營造方拒；寫入守衛的內部帳號分支改成監造方；
    #         營造方匯入日誌／自主檢查不自動補建契約工項與檢查類型（缺的列出報錯，請監造方補建）；水位頁營造方拒。監造方行為不變。沒有 schema 變更
    # 2.26.0（2026-11-10，S1 後台角色帳號）：角色帳號在前台一律唯讀、以本人身分再過一次範圍規則；工程清單照後台工程條件；
    #        樣板管理／樣板 docx 上傳／工程師下拉只認監造方後台人員（_is_backend_staff），審核類守衛改用 _dash_is_contractor_or_console。
    #        fix1（同日）：_dash_is_contractor 改名 _dash_is_restricted（大集合）；工程編輯頁 GET 加 _require_manage；
    #        工地主任等下拉還原 S1 之前；角色帳號的前台工程＝以本人身分經後台規則查到的工程。
    #        fix2（同日）：工程資訊頁「編輯」按鈕與編輯頁 GET 同一把尺（_can_edit_project_info）。
    # 2.41.0（2026-11-30，水位頁）：設備溫度橫條與「水位控制」卡的版位與資料（內容由 water_level_core 3.3.0 的共用 JS 畫）；
    #        沒設定的站兩塊都不出現。2.39.x 給自主檢查列印那條線、2.40.x 給 11-28 批次 Phase 3（三個對話講定）。
    # 2.45.0（2026-12-01，甘特圖第二段）：新增單一工程的時程彙整 project.project._cy_timeline_data（models/project_timeline.py）：
    #        工期、進度表、通報單、缺失改善、送審、檢試驗、驗收與保固、行事曆各一條泳道，回傳畫面用的列與橫條。
    #        以看的人的權限讀（不 sudo）；選裝模組沒裝的泳道不出現、讀不到標無權限、出錯不影響其他泳道；
    #        驗收與保固受限帳號不出現。公司儀表板的單一工程頁先用，手機前台的時程頁之後也讀這一份。沒有資料庫欄位異動。
    # 2.46.0（2026-12-01，甘特圖第四段）：新增手機工程時程頁 /construction/<工程>/timeline（唯讀）——一個工程的時程橫條，
    #        分泳道（資料就是 2.45.0 的 _cy_timeline_data，以本人身分讀），可切週／月／季（網址參數 zoom）、左右滑動、
    #        點橫條看日期；抽屜選單「檔案管理」下面多一個「工程時程」入口。橫條位置在伺服器端算成百分比
    #        （utils/timeline_layout.py，公司儀表板的多工程時程頁也用它）。排法照後台的時程圖：左邊名稱欄、右邊時間軸；
    #        樣式 portal_timeline.css 只用 portal_mobile.css 既有的 wb- 顏色變數（不新增顏色）。沒有資料庫欄位異動。
    # 2.49.0（2026-12-10，權限開關表，要搭配 construction_supervision_base 6.17.0）：手機每條路由登記到開關表的一格
    #        （controllers/access_map.py；有測試列舉全部路由，沒登記的就失敗），進路由前統一查表（models/ir_http.py）；
    #        路由守衛與畫面上的按鈕、抽屜與底部導航的入口改成查表（res.users._phone_can）。起始值照現在的規則，
    #        另外照使用者 12-10 的決定：水位大家都可以查、意見回饋大家都可以增加（營造方原本看不到）。
    #        手機不受表管的帳號（管理員、舊的營造廠主管、沒有角色的帳號…）照舊規則。畫面長相不動。沒有資料庫欄位異動。
    # 2.50.0: 手機前台可以換皮膚（使用者 2026-12-23：「全部上線然後可以用切換的方式選皮膚」「我只是改膚不是內容」）——
    #        主選單「系統」多一項「外觀」：原版、卡片藍、鈦銀藍、玻璃、小工具、今天清單，每個帳號自己選，記在
    #        construction.portal.skin（新表，一個帳號一筆）；沒選過就是原版，畫面跟之前一樣。頁面只有一份，伺服器把代號寫在
    #        <html data-skin>，樣式都在 static/src/css/skins/。模板與樣式檔裡寫死的顏色收成 --wb- 變數（值不變），
    #        當圖示用的表情符號加上 data-ic 代號（原版照舊顯示表情符號）。要收掉某一款：models/portal_skin.py 的 SKINS。
    #        夾在句子裡的表情符號，有選皮膚才多包一層 <span data-ic>（樣板變數 cy_skin，models/ir_qweb.py），原版的結構一個字都不變。
    #        同一版順手修掉原版手機畫面的老問題（使用者 2026-12-24：「用盡全力把所有問題都修整」）：
    #        ①切換工程的清單被裁掉、點了工程名稱什麼都不出現 ②長的工程名稱壓在深淺色鈕上、按不到（天數四位數時還會撞到天數）
    #        ③照片地圖篩選的「清除」「套用」被底部導覽蓋住 ④地圖看大圖的說明被底部導覽蓋住
    #        ⑤缺失／日誌看大圖的「‹ 上一張」躲在照片後面、點了變成關閉 ⑥寬度不到 360 的手機首頁「本週進度」會左右滑
    #        ⑦表單裡的提示框只顯示一行、後半句看不到（新增自主檢查、編輯日誌） ⑧寬度不到 360 的手機，公司儀表板的金額從數字中間折成兩行
    #        ⑨「新增自主檢查」頁的頂列只有「DAY」兩個字、沒有開工天數（controller 漏交 day_count）。
    #        ⑩深色模式每次換頁會先閃一格亮色（深色偏好等 portal_v10.js 啟動才套）→ 改在 <head> 就套上；六款都一樣。
    #        皮膚只套在手機前台（/construction…）與它連得到的工程列表、帳號、連線及保安（skin_applies_to）；別的前台網頁維持原版。
    #        換皮膚後按「上一頁」回到瀏覽器暫存的舊畫面，會自己重新抓成新的那一款（<html data-skin-scope>＋portal_v10.js keepSkinInStep；
    #        別的分頁換的也認得；表單送出後直接畫出來的頁不重新抓）。點完皮膚馬上換頁也存得到（keepalive）。
    #        有皮膚時，工程列表、定位、帳號、連線及保安這幾頁（Odoo 原生版面）也跟著深色偏好；原版這幾頁維持沒有深色。
    #        Odoo 自己跳出來的視窗（.o_dialog）每一款都維持核心的白底深字。
    #        太舊的瀏覽器（不認得 :has()，iOS 15.3／Chrome 104 以前）套皮膚只會套到一半：一律退回原版、「外觀」不給選只說明原因
    #        （<head> 那段程式＋portal_v10.js skinsSupported）；帳號裡存的那一款不動。
    # 2.51.0（2026-12-24，1223 會議 m1223-11）：施工排程、會議、會勘前一天先發站內提醒（每天 07:30，
    #        獨立排程 cron_schedule_reminder）；公司設定多「排定的事提前幾天提醒」（預設 1）。會議、會勘通知權責人，
    #        施工排程通知該工程的現場人員與自主檢查負責人。天數存在系統參數，公司表不加欄位；不需要 migration。
    # 2.51.1（2026-12-25，第二次驗收後修正前一天提醒）：點施工排程的通知看得到即將開始的那一週；會議、會勘的天數照事項自己的公司；
    #   後台手動執行不會漏掉別家公司的人；天數超過上限當作上限；一筆出錯不影響其他筆。
    # 2.51.2（2026-12-25，第三次驗收後修正）：施工排程有要自主檢查的項目才通知自主檢查負責人、沒填負責人不會通知到執行排程的人；未開始、結案、終止的工程不提醒施工排程。
    # 2.51.3（2026-12-25，皮膚上線前的審查；2.51.2 是同一天排定事項提醒的修正）：換了皮膚再按上一頁，那一頁有還沒送出的內容（打到一半的字、選好的檔、
    #   待上傳的照片、在表單裡按過的按鈕）就不重新抓——重新抓會把內容清掉；那一頁先停在切換前那一款，下一次載入跟上。只改 portal_v10.js。
    # 2.51.4（2026-12-25）：工程首頁「每日任務」只留「填寫今日施工日誌」，拿掉「例行任務」小標題、「登入系統」與兩項照片張數。沒有資料庫欄位異動。
    # 2.51.5（2026-12-28，淞源）：手機上傳照片抓不到位置——現場拍的照片沒有 EXIF GPS 時（手機常把位置拿掉）改用手機當下的位置；
    #        相簿選的沒有位置就在上傳前提醒。順便修：一批照片原本全套第一張的 EXIF 座標，現在各讀各的。只改 JS 與一個屬性，沒有資料庫欄位異動。
    'version': '18.0.2.51.5',  # 2.48.1（2026-12-09，淞源）：手機上傳頁的「拍攝日期」填了會真的存進去——原本 create_from_portal 寫的是 shot_date（從 shot_at 算出來、沒有 inverse），建好就被蓋回上傳當天；改成換算 shot_at 再寫，空值或格式不對照舊用上傳當下。要搭配 construction_photo 3.13.0（_shot_at_from_local_date）。只改 Python，畫面不動。 2.48.0（2026-12-07 併回主線；2026-11-30 做在分支 wip/songyuan-3items 時原訂 2.39.0，淞源 1126「自主檢查表加照片由現場完成直接印」）：①手機自主檢查詳情頁（一般式、預約式）多一顆「列印（PDF）」，路由 /construction/inspection/<id>/export/pdf、/construction/reservation-inspection/<id>/export/pdf，權限同 Word 匯出，回 inline PDF；這個站不能轉（沒有 LibreOffice 或標楷體、或沒裝 construction_template）時按鈕不顯示。②自主檢查的照片可逐張改說明：POST /construction/photo/<id>/describe，守衛同刪照片（看得到那張檢查→現場人員以上→上傳者本人或管理層級），只開自主檢查的照片；照片詳情頁多輸入欄、檢查詳情頁縮圖下顯示說明（共用照片區塊對日誌頁不變）。只改 Python 與 QWeb，不需要 migration。 2.47.0（2026-12-02，契約金額規則 R4，要搭配 construction_supervision_base 6.15.0）：工程編輯頁有已套用的契約變更單時，契約金額那一格唯讀並說明；有人自己送了不同的金額 → 整筆不存、退回編輯頁並說明（error=contract_amount_locked）。沒有變更單時照舊可以手改（PJ-10）。沒有資料庫欄位異動。 2.44.0（2026-12-01，淞源 m1126-06 文書帳號走查 P4）：新增手機送審頁 /construction/<工程>/reviews（唯讀）——一個工程的材料送審與送審管制，列預定／實際送審日、審查結果、監造審查與機關核定日期、處理狀態與逾期天數；以本人身分讀，讀不到的那一段不列，兩個模型都沒裝就 404。首頁「期限待辦」的材料送審、送審管制原本沒有手機頁、點了沒反應，現在點下去跳到這頁的那一筆；抽屜選單「檔案管理」下面多一個「送審」入口（讀得到才出現）。新增、修改、審查與附件照舊在電腦版。沒有資料庫欄位異動。 2.43.0（2026-11-30，淞源 m1126-14）：日誌詳情頁「本日自主檢查」也列出抽樣日期是當天的檢試驗紀錄（點進去是檢試驗詳情頁，標題隨之改成「本日自主檢查與檢試驗」）；編輯頁提示筆數含檢試驗。要搭配 construction_quality 6.21.0。沒有資料庫欄位異動。 2.42.0（2026-11-30，水位總覽重做）：水位頁改成「狀況列（兼篩選）→ 站台總覽表 → 左明細右地圖 → 逐筆資料（預設收合）」，地圖可切換顯示（狀態／水位／溫度／抽水機）、點標記出小卡、回看某個時刻；新路由 /construction/<pid>/water-level/timeline（守衛與 /data 相同）；站台摘要改用 water_level_core 的 _overview_row（舊鍵名全留，多 direction、margin、pumps）。要搭配 water_level_core 3.4.0。不需要 migration。 2.38.3（2026-11-28，低風險 B2）：自主檢查表單 checklist_item_id_N 非數字當成沒有那一題（原本 ValueError 500）。只改 Python。 2.38.2（2026-11-27）：_cy_deadline_data 多一個參數 exclude_sources（公司儀表板的「待辦與重要訊息」不列缺失改善）；不帶時與原本相同，手機首頁、每日提醒不變。 2.38.1（2026-11-27）：期限待辦的「材料送審」改看實際送審日期（review_date）有沒有填，原本看的 final_review_date 是審查日期。要搭配 construction_review 1.10.1。不需要 migration。 2.38.0（2026-11-27，淞源 11-26）：期限待辦多一個來源「材料送審」（supervision.review.application：期限＝送審預定日期；還沒填送審實際日期、狀態編輯中才算待辦）。公司儀表板、手機首頁的期限清單與每日提醒都讀同一份；每日提醒照舊只提醒還沒到期的，已經逾期的不會補發。要搭配 construction_review 1.10.0。 2.37.3（2026-11-25，W5 甲組）：前台老闆對自主檢查樣板與四張明細表的規則由 (1=1) 改成「樣板沒綁工程、或工程的公司在允許公司內」；預約式自主檢查建立時 POST 的結果改依 checklist_item_id（樣板項目 id）對應、不再依位置（前端依段落分群編號，順序可能不同）；前台 JS 段落名稱要跳脫。規則在 -u 時隨 security.xml 更新（非 noupdate），不需要 migration。 2.37.1（2026-11-24）：前台日誌清單頁的「本週目標」與本週日曆改用台灣日期（原本用容器的 UTC 日期，台灣週一 0～8 點會顯示上一週的；工程首頁本來就是台灣日期）。不需要 migration。 2.37.0（2026-11-22；origin 上原編 2.32.0，與本機另一批異動的版號相撞，合併時重編）：預約式「所屬通報單」或「全工區」二擇一 —— 預約式工程按「自主檢查」改走預約式清單與新增（以前走一般式的清單、新增開一般式表單，看不到通報單）；預約式清單多「+ 新增檢查」與「全工區」篩選；新增表單用一個下拉選所屬通報單或全工區（從通報單頁進來預選那一張）；預約式缺失新增表單同一個下拉（以前沒送通報單、預約式建不起來）、缺失清單多「全工區」篩選、卡片寫所屬通報單或全工區；檢查詳情頁全工區顯示「全工區」；預約式缺失詳情頁多「所屬通報單」一行（全工區或連到那一張）；底部「自主檢查」數字在預約式工程改數預約式的草稿檢查（以前一律數一般式、永遠 0）；缺失的兩種匯入（彙總表、缺失單 zip）在預約式工程先預設全工區（來源沒有第幾通；以前不帶通報單、每一列都建失敗）。
    #        2.36.0（2026-11-22，使用者逐條決定，對照鈺鈞的意見表）：前台跟著後台加回三處檢查——工程資訊存檔前「契約完工日不得早於開工日」（PJ-12）、工期展延天數不可為負數（PG-12）、缺失匯入時期限早於發現日改成發現日（DF-11）；工程資訊編輯頁補上後台的「管理公司」「營造廠商」兩個文字欄，原本的兩個選單改名為「監造公司帳號歸屬」「承包廠商帳號」（PJ-17、PJ-18），新增工程頁的「承包廠商」文字欄改名「營造廠商」。
    #        2.35.0（2026-11-20 回復原版 補 3，清單 PJ-10）：前台工程資訊編輯的契約金額不再因為有工項或已開工而停用，數字有變才寫（沒改的金額原樣送回來不會被記成手動輸入）。需 construction_supervision_base 18.0.6.13.0。 2.34.0（2026-11-20 回復原版 補 2，使用者決定拿掉）：已驗證／結案的缺失，前台也能改寫改善內容、刪照片（原本導回 improve_locked／photo_locked，詳情頁也不顯示刪除鈕）。 2.33.0（2026-11-20 回復原版 補：前台跟著後台）：工程資訊開工後也能編輯（工程類型、契約金額、契約開工／完工日、展延工期、管理公司維持鎖住）；存檔不再預檢契約完工日早於開工日；工期展延天數可為負數；日誌工項清單與日誌檔匯入收整包項（比例項照舊不收）、今日數量輸入框拿掉 min=0；缺失「通知改善」的期限欄不是必填；缺失匯入不再把早於發現日的期限改成發現日。 2.32.0（2026-11-20 回復原版 4/6）：前台提交缺失改善不必填矯正措施。 2.31.0（2026-11-20）：拿掉「現場人員只能改自己建的」四處（改日誌、日誌匯入取代、完成自主檢查、完成檢查按鈕改看 _portal_can_write），_require_owner_or_manager 與 not_owner 提示刪掉；前台新增日誌、匯入日誌擋「未開始」的工程（新增頁先顯示提示）；前台編輯日誌拿掉日期欄、路由不寫日期；重疊判斷不分填表人；前台日誌工項清單排除比例項與整包項，前台匯入對到這類工項的列略過並列在結果；前台檢查類型項目的管理標準必填。 2.30.1（2026-11-16）：附近照片路由補 import math（原本座標有效就 NameError）。 2.30.0（2026-11-12，淞源 1110 會議 C8）：期限提醒——每日排程到期前先通知權責人（沒有權責人就通知該工程的現場人員），快到期還沒辦完再通知該工程的老闆與主管；只發站內通知、不寄 email；同一筆同一階段同一個期限只提醒一次（新表 construction.deadline.reminder）。兩個天數是公司設定（公司表單「工程監造」頁，預設 7／3）。手機工程首頁與工程列表新增「期限待辦」區塊；通知中心的期限提醒可點進單據。 2.29.0（2026-11-12，淞源 1110 會議 C5）：新增期限待辦彙整 project.project._cy_deadline_data()——送審管制的限定提送日、應交文件的應上傳日期、缺失的改善期限、公文的辦理期限、行事曆的送件期限排成一張清單，附逾期／3 天內／7 天內的件數；以呼叫者的權限讀、今天＝台灣日期。公司儀表板先用，手機首頁與每日提醒之後接同一份。 2.28.0（2026-11-12，淞源 1110 會議 C1）：手機施工日誌詳情頁新增「本日自主檢查」——同工程、同一天已完成（非草稿）的自主檢查逐筆列出、可點進檢查紀錄；編輯頁取樣試驗欄下提示筆數。清單由 construction_quality 18.0.6.8.0 的 self.inspection.daily.summary 產生，不存進日誌。 2.27.1（2026-11-12，使用者 11-12）：前台頁尾「版權所有 ©」一律寫千溢科技有限公司（views/login_templates.xml footer_copyright_qytech；核心寫目前公司，th 站顯示成廷暉）。 2.27.0（2026-11-11，S2；fix1 同日未換版號：「現場人員只能改自己建的」改呼叫 res.users._portal_owns_or_may_edit、缺失「通知改善」一律先過 _require_review）：守衛與 7 處按鈕條件改呼叫 res.users._portal_*（畫面與路由同一個判斷；後台角色帳號的手機能力接回）；工程資訊存檔與新增工程驗證公司／承攬廠商／使用者 id 在可選值與允許公司內（F）；工程編號重複只說已被使用（G）；角色帳號登入與 /my 先到手機；留言判斷改看 _portal_role_level。 2.24.9（2026-11-06）: 前台建立自主檢查一次勾好幾個檢查時機時每一個都存進去——Odoo 的 get_http_params() 以 {**form} 合併參數，同名欄位只留第一個，原本只存第一個時機；改從原始表單 getlist 讀。 2.24.4: 日誌匯入同一天已有日誌不再整份跳過——依匯入頁選項另建一張（預設；工項與數量相同就跳過）或取代那天的日誌（限自己的、未鎖定的；保留重要材料列、留訊息紀錄）；編輯日誌日期沒改就不寫日期。2.24.3: 說明書修正第 3 批——缺失新增壞日期不再 500；日誌存檔只有真的重疊才說已有日誌；錯誤訊息改代碼對照表，不印網址帶來的文字；首頁卡片改「待完成的自主檢查」；刪照片限上傳者、管理角色與內部人員；編輯日誌改日期撞到同日也導回提示（原本 500）。2.24.2: 說明書修正第 2 批——權限：工期展延 GET／POST 與新增專案 GET 限老闆／主管（首頁入口同步隱藏）、定期閱覽者不可上傳檔案／檢試驗與通報單照片／ajax 照片、刪照片、批次匯入（日誌／缺失／缺失 docx／自主檢查，GET 頁與 POST）；新增專案的「業主機關」「承包廠商」存進 authority_name／contractor_company_name，並修掉合併後 project_id 無效欄位的 ValueError；缺失改善「預防措施」寫入 prevention_action；create_from_portal 不再蓋掉呼叫端的 source_model；缺失詳情頁「通知改善」旁補填改善期限（先過管理守衛、日期壞掉回提示）；缺失通知連結預約式帶 ?model=reservation，_browse_defect 依此選模型（沒帶維持舊行為）；檢查詳情頁合格／缺失／N/A 計數由模板依 check_result 算；逾期警示卡改用 is_overdue；照片篩選連結與上傳成功導向 /photos/grid；展延輸入框 0 以 str() 顯示。 2.24.1: 說明書修正——日誌詳情頁照片、檢試驗頁工項名稱、本週目標改 sudo 只讀（前台帳號沒有 ir.attachment／project.task 讀權，原本 403 或靜默變空）；同一天已有日誌再新增改導回新增頁帶提示（?error=duplicate_log）；批次匯入字樣改中性。 2.24.0: 前台施工日誌改填「本日實際進度(%)」（daily_actual_progress，每日增量，與後台、說明書相同；存檔後 construction_progress 自動同步到進度表），不再寫 actual_progress（那欄只給舊系統 xlsm 匯入存累計值，jt 3,391 張日誌靠它）；自主檢查依檢查類型的「結果欄位」畫按鈕——是／否／不適用（只紀錄）、是／不足／否，預設不選，送出勾選值、檢查結果由 construction_quality 換算；詳情頁顯示實際勾選。需 construction_quality 18.0.6.6.0。 2.23.0: 前台施工日誌可填「累計實際進度(%)」（daily.log.sheet.actual_progress，原本只有 xlsm 匯入會寫、後台隱藏、前台沒欄位）：新增／編輯表單的工作摘要下方一欄、詳情頁工期區顯示。空白＝這天沒更新（存 0，列印日誌與進度報告表時沿用前一次有填的值，見 construction_template 3.6.0 utils/progress.py）；不是 0～100 的數字（含 nan／inf、檔案欄位）整筆不寫、導回 ?error=invalid_progress。 2.22.0: 前台施工日誌「工地材料（約定重要材料）」——新增／編輯表單列出案件契約材料清單中標為重要材料的項目（名稱、單位、契約數量、累計唯讀），現場只填「本日數量」（新增 key_material_qty_<清單項id>、編輯 material_qty_<材料列id>）；update 路由只接受這張日誌自己、已連結契約材料的列 id（Odoo 18 的 (1,id,vals) 不檢查父記錄，偽造 id 會在 sudo 下寫到別張日誌），材料指令併進同一次 log.write() 讓 14 天鎖定生效，數量為負／非數字導回 ?error=invalid_qty。同時補上既有漏洞：update 路由原本沒擋閱覽者（_is_field_only 對閱覽者回 False），現在先過 _require_write。需 construction_daily_log 18.0.2.10.0。 2.21.1: 前台帳號不可上傳自主檢查樣板 docx（樣板庫存檔路由擋、表單隱藏上傳欄）——套印引擎 docxtpl 用的是沒有沙箱的 Jinja2，能上傳樣板＝能讓伺服器執行樣板裡的運算式；所有庫跑在同一台主機，不能交給營造廠帳號。內部帳號照常上傳。 2.21.0: 水位拆模組——社區水情頁（/community/<id>/water、controller、模板）搬到 community_water_level，水位圖表的 JS／CSS 搬到 water_level_core（工程水位頁照用、路由與畫面不變）。 2.20.0: 通報單「停工」「退單」狀態（construction_notification_slip 18.0.3.0.0）——首頁卡片與計數排除退單；通報單清單預設不列退單、頁頂可切換「顯示已退單（N 張）」；詳情頁加停工／退單／併入本單橫幅、工期區顯示停工天數與調整後預定完工；停工也可結案；退單的通報單隱藏新增檢查／上傳照片／設定座標，且這三條路由與預約式自主檢查 create 都先擋（模型也擋，但不攔會是 500）；自主檢查的通報單篩選 chips 只列「未退單或底下仍有檢查」的通報單。前台只顯示，停工／復工／退單動作在後台。 2.19.1: 依裁示移除水位監測頁的「示範資料」橫幅（示範標示仍留在站名文字、後台緞帶與匯出檔警語）。 2.19.0: 水位監測頁增量——自訂區間查詢（日期+小時，上限 30 天）、區間摘要（最高/最低/平均/筆數）、逐筆資料表（最新在上、可捲動、超過警戒標色）、CSV 匯出（/water-level/export.csv，原始逐筆、含示範資料警語）與歷程圖 PNG 匯出；空圖改顯示最後一筆時間並提供改看更長區間的按鈕。 2.18.0: 前台兩式自主檢查詳情頁新增「匯出檢查表（Word）」——套進該檢查類型上傳的樣板（沒上傳則用系統預設的動態表格樣板）。套印失敗（樣板與檢查項目對不上）時不能變成 500 白頁：改成捕捉 UserError、帶訊息轉回詳情頁，並用 pre-wrap 完整顯示（訊息會逐段指出差在哪一項，很長）。 2.17.0: 依使用者裁示把自主檢查的「協力廠商」加回前台（2.12.0 當初隨模組一起移除）——兩式詳情頁顯示、預約式新增表單輸入框、controller 寫入。純文字、無 compute，所以留空就是留空、直接寫入（與承攬廠商的「有值才放進 vals」不同）。 2.16.1: 兩式自主檢查詳情頁的「量測記錄」段落整段被寫在 <t t-if="inspection.note"> 裡面 → 備註沒填時，即使該筆已填量測列也完全不顯示（資料在庫裡，只是渲染不出來）。改成獨立判斷 measure_line_ids，與備註無關。新增表單那兩處沒有這個問題。 2.16.0: 自主檢查前台支援「檢查時機（複選）」與「量測區塊」的填寫（設定端刻意只在後台）。檢查時機依所選檢查類型渲染勾選框；量測區塊依句型切段、在段與段之間插輸入框。⚠️ 版面兩個實測缺陷：(a) 量測區塊誤插進「檢查日期／檢查時機」那個 flex 列，變成第三欄 → 430px 手機三欄各剩約 130px、檢查時機的字被擠成一字一行；改成獨立一列並讓該列 flex-wrap。(b) 勾選框太小 → 整個 label 變可點區域（字 0.95rem、方框 20×20、min-height 42px）。位置依裁示放在「檢查項目」與「備註」之間（紙本上它就在檢查項目表格下方），兩個新增表單與兩個詳情頁共四處一致。 2.15.0: 通報單詳情頁的彙總（小計）列只顯示金額，不顯示數量單價。 2.14.0: 施工日誌詳情頁新增「營造業特定項目」區塊（唯讀顯示，對應後台同名頁籤）。2.13.0: 前台檔案管理改串「檔案總覽」——列表與上傳都直接讀寫 ir.attachment（不再建 supervision.document），篩選由 44 個文件分類 pills 改成資料夾下拉，上傳可指定既有資料夾（前台不提供建立資料夾）、分類由資料夾自動繼承；/construction/doc 的允許清單改判 supervision_project_id。2.12.0: 自主檢查移除協力廠商欄（無效欄位，DB 0 筆填值）——前台新增表單的輸入框、詳情頁顯示、controller 寫入全部清掉。2.11.0: 預約式自主檢查前台建立時，承攬廠商留白會送出空字串，而 Odoo 判斷 computed 欄位有沒有被明給是看 key 在不在、不看值真假 → 空字串一樣算明給，把「自動帶入工程營造廠商」整個擋掉；改成有值才放進 vals。2.10.0: 檢試驗詳情頁「進場日期」改為「實際進場日期」，並新增「預定進場日期」(配合工程會新版管制表)。2.8.0:/improve 的「請先填寫矯正措施」提前到動任何資料之前擋（原本排在最後一關，擋下來時照片已存、狀態已推進，補填重送會多一張重複照片）。2.7.0: 照片三個描述欄位統一 —— 新增 _post_photo_meta() 兩套欄位名都收(比照 _post_geo)，修掉「缺失/檢試驗/通報單三處表單有欄位但 controller 沒收、送出後靜默丟掉」；檢試驗表單移除重複的同名 description input；自主檢查新增表單改用共用片段。2.6.0: 前台照片座標欄位 —— 新增共用片段 cy_photo_geo_fields(定位鈕+手填)並套進日誌鎖定後追加/檢試驗/缺失三處表單；_defect_save_photos 支援 meta 座標；通報單新增「設定地點座標」表單與 /set-geo 路由；_post_geo() 統一吃 photo_latitude 與 latitude 兩套欄位名。2.5.0: 缺失防竄改 —— 已驗證/結案缺失前台不可刪照片、不可改寫改善內容(含模板同步隱藏刪除鈕)；缺失改善明細補充(enrich)補上 _require_write(原本零角色檢查，閱覽角色可 sudo 改資料)。2.4.0: 修前台刪除照片 MissingError(整個 transaction rollback → 報錯且沒刪掉) + 新增前台缺失照片刪除路由與縮圖刪除鈕。2.3.0: 前台缺失照片補同步到照片管理(_defect_save_photos 原本只建照片行、mixin 不觸發) + 既有資料一次性回填。2.2.1: M0.6 文件庫附件收 public=False + 帶權限下載端點 /construction/doc。2.2.0: 照片附件收 public=False + /construction/img。2.1.1: 老闆看全庫所有專案(不分狀態)
    'category': 'Construction/Portal',
    'summary': '讓承包廠商聯絡人透過 Portal 查看工程、填寫日誌、檢查與缺失改善',
    'description': """
工程監造系統 - Portal v10
============================

此模組提供 Portal 用戶（承包廠商聯絡人）的前台操作功能。

v2.0.0 (Portal v10)
--------------------
* 全新 HUD 首頁設計（DAY 計數、事件通知、排程）
* --wb-* CSS 色彩系統
* 5-tab 底部導航
* vanilla JS 互動（portal_v10.js）
* 支援施工日誌、通報單模組整合

主要功能
--------
* 工程首頁（HUD + 事件通知 + 本週排程 + 每日任務）
* 施工日誌填寫與查詢
* 自主檢查表填寫
* 缺失改善提交
* 照片上傳管理
* 通報單查詢（預約式工程）
    """,
    'author': 'Engineering Supervision System',
    'website': '',
    'license': 'LGPL-3',
    'depends': [
        'portal',
        'construction_supervision_base',
        'construction_quality',
        'construction_general',  # 前台缺失頁實際使用 general.defect.improvement（補上隱性依賴）
        'construction_photo',
        'construction_daily_log',
        'construction_notification_slip',
        'construction_water_level',
        'web_leaflet_lib',
    ],
    # 外部 Python 套件（import 名稱，非 pip 名稱）：
    #   openpyxl        ← pip openpyxl         （xlsm/xlsx 解析，utils 載入時即 import）
    #   docx            ← pip python-docx      （defect_docx_parser 解析缺失單 .docx）
    #   python_calamine ← pip python-calamine  （xlsm/xlsx 快速讀取，缺則該功能報錯）
    'external_dependencies': {
        'python': ['openpyxl', 'docx', 'python_calamine'],
    },
    'data': [
        # Security
        'security/security.xml',
        'security/ir.model.access.csv',
        # Views
        # 皮膚（外觀）：<html data-skin> 與主選單裡的選單；portal_templates.xml 的抽屜會 t-call 它，要排前面
        'views/portal_skin_templates.xml',
        'views/portal_templates.xml',
        'views/portal_inspection_templates.xml',
        'views/portal_inspection_type_templates.xml',
        'views/portal_defect_templates.xml',
        'views/portal_photo_templates.xml',
        'views/portal_photo_map_templates.xml',
        'views/portal_daily_log_templates.xml',
        'views/portal_slip_templates.xml',
        'views/portal_test_templates.xml',
        'views/portal_document_templates.xml',
        'views/portal_review_templates.xml',
        'views/portal_timeline_templates.xml',
        'views/portal_settings_templates.xml',
        'views/portal_schedule_templates.xml',
        'views/portal_notification_templates.xml',
        'views/portal_water_level_templates.xml',
        # 期限提醒（淞源 C8）：公司設定的兩個天數、每日排程
        'views/res_company_views.xml',
        'data/deadline_reminder_cron.xml',
        # 登入頁品牌化（EAGLE 風格）
        'views/login_templates.xml',
        # 停用 Odoo Website 預設 /contactus 頁面（客服走另一系統）
        # 註：本部署未安裝 website 模組，/contactus 不存在，故停用此資料檔。若日後安裝 website 再取消註解。
        # 'data/disable_contactus.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'construction_portal/static/src/css/portal_login.css',
            'construction_portal/static/src/css/portal_mobile.css',
            'construction_portal/static/src/css/portal_timeline.css',
            'construction_portal/static/src/js/portal_v10.js',
            'construction_portal/static/src/js/portal_timeline.js',
            'construction_portal/static/src/js/portal_locator.js',
            # Leaflet（從 web_leaflet_lib 引入到 frontend）
            '/web_leaflet_lib/static/lib/leaflet/leaflet.css',
            '/web_leaflet_lib/static/lib/leaflet/leaflet.js',
            '/web_leaflet_lib/static/lib/leaflet_markercluster/MarkerCluster.css',
            '/web_leaflet_lib/static/lib/leaflet_markercluster/MarkerCluster.Default.css',
            '/web_leaflet_lib/static/lib/leaflet_markercluster/leaflet.markercluster.js',
            # Portal 照片地圖
            'construction_portal/static/src/css/portal_photos_map.css',
            'construction_portal/static/src/js/portal_photos_map.js',
            # 皮膚（2026-12-23）：全部掛在 html[data-skin] 底下，沒選的人（原版）完全不受影響。
            # 順序固定：外觀選單 → 圖示 → 共用 → 各款；要排在上面所有前台樣式之後
            'construction_portal/static/src/css/skins/skin_picker.css',
            'construction_portal/static/src/css/skins/skin_icons.css',
            'construction_portal/static/src/css/skins/skin_base.css',
            'construction_portal/static/src/css/skins/skin_card.css',
            'construction_portal/static/src/css/skins/skin_glass.css',
            'construction_portal/static/src/css/skins/skin_widget.css',
            'construction_portal/static/src/css/skins/skin_today.css',
            # Portal 水位監測的 JS／CSS 已搬到 water_level_core（工程頁與社區頁共用，
            # 由 construction_water_level → water_level_core 的依賴帶進 frontend bundle）
        ],
    },
    'demo': [],
    'installable': True,
    'application': False,
    'auto_install': False,
    'sequence': 100,
}
