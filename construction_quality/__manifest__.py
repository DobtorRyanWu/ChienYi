# -*- coding: utf-8 -*-
{
    'name': '工程監造系統 - 品質管理模組',
    # 3.0.1: 預約式檢查項目清單補回 check_item 欄（required 且無 default，
    #        不在清單中會導致後台「加入資料行」因 not-null 而無法儲存）
    # 3.0.0: 查驗階段改為每類型可設定的段落主檔 self.inspection.type.stage；
    #        三個 item 的 stage(Selection) 改名為 stage_id(Many2one)，舊欄位暫留待下版清除
    # 2.2.2: 逾期排程上收 mixin（一般式/預約式行為一致），補上預約式缺失的 ir.cron
    # 2.2.1: post-migration 清 NCR 的 DB 殘留（DROP 4 張表 + ir_model_data 孤兒）
    # 2.2.0: daily_defect_mixin 新增 source_description（來源登錄編號）；移除 NCR(supervision.defect)
    # 3.1.0: 預約式缺失照片刪不掉修正（與 construction_general 同構的 5 處）
    # 3.2.0: 預約式缺失 unlink() 補「只有草稿可刪」狀態保護（一般式早有，預約式缺 →
    #        可整張刪掉已結案缺失，繞過前台「已驗證/結案不可刪單張照片」的限制）
    # 4.0.0: 照片收斂 —— 移除 reservation.defect.improvement.photo 照片行模型、
    #        兩個 legacy M2M 與兩個自主檢查的照片 M2M；全部改指 supervision.photo
    # 4.1.0: 自主檢查與預約式缺失的後台照片頁籤加上批次上傳精靈按鈕
    # 4.2.0: 預約式自主檢查／預約式缺失的照片，座標兜底改借所屬通報單的
    #        施工地點（比工程案件中心點精確）
    # 4.3.0: 照片頁籤改用共用看板；預約式缺失三階段改垂直排列（原本 group 預設兩欄造成「一左一右」）
    # 4.4.0: 照片頁籤關掉無效的「加入」按鈕（只能建空白記錄、傳不了檔）
    # 4.5.0: 自主檢查類型未儲存時選不到查驗段落 —— 段落加 item_ids 反向關聯，
    #        改從段落底下直接編輯檢查項目（純巢狀 o2m，不經伺服器 name_search）；
    #        item.create() 自動由 stage_id 補 type_id
    # 4.6.0: 兩式自主檢查移除 contractor_company_id（Many2one res.company）——
    #        一庫一公司下那個下拉永遠只有一個選項，反而誘導填表的人把協力廠商填進去。
    #        contractor_name 改為 compute + store + readonly=False，預設帶入工程案件的
    #        contractor_company_name、允許逐筆覆寫（depends 只掛 project_id，工程改名
    #        不回頭蓋掉已填值）。同時預約式缺失 source_type 補回 supervision（監造抽查），
    #        補齊後兩式只差預約式獨有的 slip
    # 6.4.0: 修改「已經在使用中」的自主檢查類型時，存檔前跳 onchange 警告，
    #        提醒去確認既有紀錄是否需要一併調整（使用者要求）。
    #        🔴 這不是資料完整性的守門——既有紀錄本身不會被改壞（項目名稱、
    #        檢查標準、量測句型都是建立當下的快照，實測改到面目全非、四種狀態
    #        的紀錄匯出內容一字不變）。它擋的是**業務落差**：範本加了一項檢查、
    #        改了檢查標準之後，那些用舊範本做的檢查要不要補做、要不要重新判定，
    #        是監造人員要決定的事，系統負責讓他知道有這件事。
    #        ⚠️ 曾主張「只對會漂移的 4 個名稱欄位提示」，被使用者正確駁回——
    #        那是拿「資料會不會被竄改」去回答「業務上要不要處理」，答非所問。
    #        ⚠️ onchange 只在畫面操作時觸發；匯入與程式寫入不會跳。
    # 6.3.0: 刪整個自主檢查類型時，原本是 PostgreSQL 的 RESTRICT 先炸，使用者看到
    #        "update or delete on table self_inspection_type violates RESTRICT"
    #        這種原始 SQL 訊息（2026-09-14 實測）。補 @api.ondelete 守門，
    #        講清楚被幾筆檢查紀錄使用、並建議改用「停用」。
    #        段落／時機／量測區塊三個子表本來就有這種守門，只有類型本身漏了。
    # 6.2.0: 兩式自主檢查的檢查項目清單移除「從樣板選取」(type_item_id) 欄 ——
    #        使用者確認它是無效欄位：前台選了檢查類型就自動帶入全部預設項目、
    #        後台有「載入預設檢查項目」按鈕，沒有逐項挑的必要；而且業務上
    #        「只要發生自主檢查，每一項都必須填，沒檢查的也要填劃線記號(na)」，
    #        本來就不存在「只載入部分項目」。
    #        🔴 只動 list 顯示：模型欄位、_onchange_type_item_id、
    #        action_load_default_items 的寫入全部保留 —— 它是血緣
    #        (這一項來自哪個預設項目)，且 check_item 是快照不能改成 related
    #        (改檢查類型的項目名不可以回頭改掉歷史紀錄)。
    # 6.1.0: 依使用者裁示把 subcontractor_name（協力廠商）加回來，放在承攬廠商之下。
    #        4.7.0 以「兩式各 0 筆填值」為由移除是看錯了證據——紙本表頭本來就有
    #        這一格（79 份 docx 樣板每一份都有 inspection.subContractor），
    #        0 筆是因為系統沒地方填，不是因為不需要。純 Char、無 compute、
    #        無預設值；列印報表的承攬廠商由 colspan=3 改回兩欄，右半放協力廠商。
    # 4.7.0: 移除兩式自主檢查的 subcontractor_name（協力廠商）—— 無效欄位，
    #        兩式 DB 各 0 筆填值。不需資料 migration（沒有值要保留），欄位由
    #        Odoo 的 _process_end 自行 drop。列印報表的承攬廠商改為 colspan="3"
    # 4.8.0: 預約式自主檢查補上 overall_result（整體結果，與一般式同構）——
    #        原本只有一般式有，導致預約式專案的「自主檢查總表」試驗結果
    #        合格/不合格整欄空白（mappings/self_inspection.py 讀不到該欄）。
    #        list / form / search 一併對稱
    # 4.9.0: 兩式自主檢查的 inspection_timing 補上 random（隨機抽查）——
    #        紙本表單的「檢查時機」是「□檢驗停留點 □隨機抽查」一組，
    #        舊值域只有停留點、沒有隨機，導致廠商自主檢查表搬進來時
    #        勾「隨機抽查」的那幾張會被 ValueError 擋下（P11001 實例 6/27 張）。
    #        兩式同步新增，不需 migration（只是值域變大）。
    # 5.0.0: 🔴 兩式自主檢查的「檢查時機」由單選 Selection 改為複選，
    #        且選項不再寫死、改掛在檢查類型底下（self.inspection.type.timing）。
    #        起因：紙本表頭那一列實際上會同時勾多個（111年度西區水利 逸峰營造
    #        裂縫修補表：施工中＋施工完成），舊模型只能存一個，第二個靜靜掉。
    #        改成逐類型一組而非全域主檔，是因為各家表格的選項組與「用字」都不同：
    #        逸峰印「施工完成檢查」、川易（淡五號疏散門）印「施工後檢查」、
    #        監造抽查類則整組換成「查驗停留點／隨機抽查」。全域主檔要裝下這些，
    #        清單裡會同時躺著兩個近乎同義的選項，而且每張表單都看得到全部。
    #        檢查類型本身已有 project_id，故「不同工程選項不同」自然成立。
    #        新類型預設帶原本那 5 個（DEFAULT_TIMINGS），可自行增刪改字。
    #        跨工程穩定鍵是 code（hold_point/random/before/during/after），
    #        匯入與 migration 都認它，name 允許各類型自行改字。
    #        附 migrations/18.0.5.0.0（pre 抄舊欄、post 補預設並回填 M2M）。
    #        ⚠️ 舊欄位 default='during' 一併移除：沒填就是沒填，
    #        不要讓「沒填」被靜靜翻譯成「施工中檢查」。
    # 5.1.0: 🔴 檢查時機的匯入鍵改回「名稱」，`code` 降級為 `legacy_code`。
    #        5.0.0 把 code 做成「匯入用的穩定鍵」還顯示在畫面上，等於要求使用者
    #        替每個自訂時機想一個代碼並記住它，否則那個選項永遠匯不進來
    #        （留空的 code 沒有任何 _timing_codes 指得到）——做出一個
    #        「看得到、匯不進」的選項。
    #        同一支檔案裡的查驗段落 self.inspection.type.stage 根本不是這樣做的：
    #        legacy_code 明寫「資料遷移用，手動新增請留空」，匯入一律用段落名稱
    #        解析（3_匯入_引擎.py 的 stage_map()）。檢查時機沒有理由不同。
    #        改：欄位 code → legacy_code（string 舊代碼、copy=False、清單
    #        column_invisible，全部比照 stage）；匯入改以名稱解析、舊代碼作為
    #        相容備援；範本欄位 _timing_codes → _timing_names。
    #        附 migrations/18.0.5.1.0/pre-migrate.py（純欄位＋約束改名，不動資料）。
    # 6.0.0: 自主檢查新增「量測區塊」—— 紙本檢查項目表格**外面、下方**那一段
    #        （鋼筋組立抽查情形：1.丈量___位置，長___cm…□合格□不合格，預印 4 列）。
    #        掃 797 份自主檢查原生檔：27 種檢查表裡只有鋼筋有，但同一種鋼筋表
    #        三個案子三種寫法（檢附/請附/檢查照片、4 列 vs 3 列、逗號有無），
    #        所以標題／句型／列數三個都是資料，不寫死。
    #        三個新模型：self.inspection.type.measure（區塊定義，掛檢查類型、可多個）
    #        ＋ general/reservation.self.inspection.measure.line（量測列，
    #        共用 self.inspection.measure.line.mixin）。
    #        🔴 每一列存**句型快照**：日後改句型不會讓舊資料的欄位位移
    #        （values 是位置對應的，位移不會報錯）。
    #        🔴 result 必填、無預設值（不重演 check_result 預設 pass 的假性合格）。
    #        🔴 值的個數必須等於句型空格數，不符即擋（少一個就整句位移）。
    #        量測列的「不合格」計入 has_defect / defect_count / overall_result；
    #        缺失單精靈只能從檢查項目建，故補上「有缺失但無可選項目」的說明。
    #        空列＝沒有記錄：紙本預印 4 列實填 2 列就只存 2 列，列印也只印 2 列。
    # 6.0.2: 移除 slot_hint（①②③ 提示欄）—— 「填寫內容」空白時本來就顯示成
    #        「丈量＿＿位置，長＿＿cm」，有幾個 ＿＿ 就是要填幾格、位置也看得出來，
    #        那一欄是多餘的（使用者實測指出）。連同 SLOT_MARKS / slot_mark /
    #        numbered_template / slot_placeholder 四個 helper 一併清掉
    #        （最後一個從頭到尾沒被用過）。
    # 6.0.1: 使用者實測量測區塊打出三個缺陷：
    #        ① 量測區塊頁籤移到「預設檢查項目」之後。
    #        ② 🔴 後台清單新增一列直接撞「未設置必填欄位 template」——
    #           清單上只會選 block_id，沒有人填句型快照。照 1.7.0 的教訓做兩層：
    #           onchange 給畫面即時反應、create()／write() 才是權威。
    #           ⚠️ 修這個又打出第四個：write() 只換句型、沒同步對齊 values 的格數
    #           → 2 格的值配 3 格的新句型直接撞 _check_values_length。
    #           已改成換句型時值一併對齊（依位置保留、不足補空、超過截掉）。
    #        ③ 🔴 填寫時看不出要填什麼、幾格 → values_text 的反寫改成
    #           **不足補空、超過擋下**（只打 123 給 2 格的句型原本會報驗證錯誤）。
    #           ⚠️ 匯入那條路直接寫 values，不經過這個容錯，維持嚴格比對。
    # 6.5.0: 預約式自主檢查／缺失改善的「所屬通報單」下拉排除退單的通報單
    #        （construction_notification_slip 18.0.3.0.0 新增退單狀態；已掛上的不受影響）
    # 6.6.0（2026-10-28）：檢查類型加「結果欄位」（合格／缺失／無此項目｜是／否／不適用只紀錄｜是／不足／否）與
    #        「有缺失也可結案」；檢查項目加「勾選」，非標準樣式時由它換算檢查結果（models/self_inspection_mark.py）
    # 6.6.1（2026-11-02）：預約式缺失顯示名稱改缺失編號（_rec_name）；編號前綴設定改 _compute_display_name；
    #        缺失通知 chatter 改 Markup 並跳脫使用者輸入（原本畫面顯示原始 <b>）
    # 6.6.3: 前台三個角色（老闆／主管／現場）的 ORM 寫入權收回（ir.model.access.csv 改 1,0,0,0）。前台頁面一律走 sudo＋controller 守衛寫入，不受影響；營造廠帳號不能再繞過前台直接打 RPC 改資料
    # 6.6.4（2026-11-06）：缺失「驗證不通過」時清掉手填過的「複查結果：通過」（以驗證結果為準）；
    #        「重新開啟」一併清複查日期／結果／說明（預約式本來就清，一般式沒清，改放 mixin）——
    #        殘留的「通過」會讓退回／重開的缺失在矯正與預防處理紀錄印成「符合要求」（construction_template _outcome）
    # 6.7.0（2026-11-06）：缺失加「成果確認」outcome_result（值同 EAGLE result）：有填列印照它（construction_template 3.12.0），
    #        沒填照舊自動判斷；狀態一變自動清空；「符合要求」只配已驗證／結案、已驗證／結案不配未矯正／逾時；複製不帶。
    # 6.7.1（2026-11-06）：缺失逾期判斷改台灣日期（local_today）；加公司儀表板條件 _dash_open_domain／_dash_overdue_domain
    # 6.7.2（2026-11-10，S1 後台角色帳號）：預約式缺失定義欄位鎖改看 _is_backend_staff()（原本看 share）
    # 6.7.3（2026-11-11，S2）：預約式缺失類型改看 res.users._construction_org_side()（角色帳號看方別群組）
    'version': '18.0.6.23.0',  # 6.23.0（2026-12-10，淞源吳宗駿：委員要手寫，自主檢查改成手寫、掃描上傳，系統負責撈資料與統計）：一般式自主檢查多「紙本檢查結果」（合格／不合格）與「手寫檢查表掃描檔」（可多個，和相關附件歸同一個資料夾）；紙本結果有填就以它為準決定整體結果，選不合格也算有缺失；表單多「紙本檢查表」區塊、清單多一欄（預設隱藏）、搜尋多「紙本檢查表」篩選。新增資料庫欄位一個＋關聯表一張（升級自動建，不用 migration）；統計表在 construction_general 18.0.3.13.0。 6.22.0（2026-12-06，使用者決定比照舊系統）：缺失編號前綴不限唯一 → 拿掉「缺失編號全庫唯一」（defect_no_unique；兩個工程用同一個前綴、同一天各建第 1 號編號會一樣，舊系統也是），同日序號照舊不能重複（unique_sequence_per_day）；前綴拿掉格式限制（10 字上限、只能中英數），前綴設定畫面的注意事項拿掉這兩條；預約式缺失單「編號資訊」說明框多一條：前綴改了，舊的單怎麼換成新前綴（一般式在 construction_general 18.0.3.12.2）。migrations/18.0.6.22.0/pre-migrate.py 刪掉兩張缺失表的 defect_no_unique（Odoo 升級不會自己刪）。 6.21.0（2026-11-30，淞源 m1126-14）：self.inspection.daily.summary 的清單多收抽樣日期是當天的檢(試)驗管制記錄（沒裝 construction_test 略過；以呼叫者權限讀，不 sudo 搜尋）。沒有資料庫欄位異動。 6.20.3（2026-11-28，低風險 B1）：勾選樣式下單獨寫 check_result 與勾選換算結果不同 → ValidationError。只改 Python，不需要 migration。 6.20.2（2026-11-25，低風險 E2-7）：已經有自主檢查用到的檢查類型不能改「結果欄位」（檢查單讀的是類型現在的設定，改了之後舊單的勾選與檢查結果不會重算、列印整列空白）；值沒變不擋，要不同的結果欄位請複製一個新類型。不需要 migration。 6.20.1（2026-11-25，低風險）：勾選換算改用「寫入後」的題目——改題目或同時改勾選與題目（反向題）時要重算，原本用寫入前的值；預約式檢查項目多一個唯讀的 result_layout（相關欄位，不落資料庫，供 construction_reservation 的獨立表單判斷勾選樣式）。不需要 migration。 6.20.0（2026-11-24，鈺鈞的意見、使用者決定，差異清單 RS-05）：缺失的「改善進度 (%)」（improvement_progress）整個拿掉——用不到。欄位定義在缺失的共用 mixin，升級時 Odoo 會把一般式、預約式兩張缺失表的這一欄從資料庫刪掉（退不回來；換版前先確認各庫這一欄沒有人填過）。畫面與重新開啟的程式在 construction_reservation 18.0.1.6.0。 6.19.0（2026-11-22；origin 上原編 6.14.0，與本機另一批異動的版號相撞，合併時重編）：預約式自主檢查多「全工區」，跟「所屬通報單」二擇一（勾全工區就不掛通報單、不勾就一定要選一張；兩個都有或都沒有都擋）；通報單欄位本身不再必填（資料庫拿掉 NOT NULL，既有資料都有通報單、不用搬）；全工區取號與負責人照本筆的工程；列印報表通報單那一格印「全工區」；預約式缺失改善同一套（全工區欄位、二擇一、通報單欄位不再必填）；兩式後台搜尋多「全工區」「掛通報單」篩選、清單多「全工區」欄；預約式缺失三個選單的預設分組改成先工程、再通報單（以前兩個都寫順位 1，照搜尋畫面的排列變成先通報單）。
    #        6.18.0（2026-11-22，使用者逐條決定，對照鈺鈞的意見表）：加回預約式缺失「限定完成改善日期不得早於通知改善日期」（清單 DF-11）；自主檢查每列的檢查成果不再預設「檢查合格」、表單上也不必填（清單 QI-15，舊系統不必填、預設空白）。
    #        6.17.0（2026-11-20 回復原版 補 2，使用者決定拿掉）：預約式缺失離開草稿後，缺失說明、類別、嚴重度、發現日期、檢查類型不再鎖（原本擋監造方後台人員以外的帳號）。 6.16.0（2026-11-20 回復原版 5/6）：預約式缺失的改善期限不再跟通知日比先後。 6.15.0（2026-11-20 回復原版 4/6）：沒有檢查項目也能完成檢查；通知改善不必先設期限；標記改善完成不必先填矯正措施。 6.14.0（2026-11-20 回復原版 3/6）：預約式缺失不是草稿也能刪。 6.13.0（2026-11-20；origin 上原編 6.11.0，與本機另一批異動的版號相撞，合併時重編）：兩式檢查單已有檢查項目時不能換檢查類型（write 擋、表單類型欄有項目時唯讀）；已被檢查單用到的段落、檢查時機不能改名；類型項目、檢查單項目的管理標準在後台表單上必填（只在畫面，存檔不擋、匯入照原檔）；預約式自主檢查、缺失改善的「所屬工程」從 related 通報單改成可選的一般欄位（必填、只列預約式工程；通報單下拉只列這個工程、沒退單的；換工程清通報單；通報單不屬於工程就擋；只給通報單時自動用通報單的工程補上），資料庫同一欄、不用搬資料；刪整張預約式缺失單時照片照刪（照片管理動作的 context 不算）。 6.12.0（2026-11-19）：新裝時帶入自主檢查樣板庫 77 份（hooks.py post_init_hook，data/self_inspection_library.json；只在新裝跑、同名全域類型已存在就跳過，-u 升級不動既有站台）。 6.11.0（2026-11-18，S5）：自主檢查樣板（＋時機、段落、項目、量測）與缺失編號前綴設定補全域公司規則（security/company_rules.xml；全域樣板照舊所有公司可用）。 6.10.3（2026-11-16）：migration 把「/」的一般式／預約式自主檢查依工程公司、依檢查日期補號。 6.10.2（2026-11-16）：單號依工程所屬公司取號（ir.sequence._next_by_code_for_project），欄位預設值改「/」。 6.10.1（2026-11-13）：缺失（一般式／預約式共用 mixin）直接 write 改工程、發現日期、檢查類型或記錄類型時，在新分組重新取當日序號（原本只有表單 onchange 會取，程式／匯入／RPC 會撞唯一鍵）；呼叫端明給序號就照給的。
    # 6.10.0（2026-11-12，S4）：一般式自主檢查（＋項目、量測）、預約式缺失、預約式自主檢查（＋項目、量測）補全域公司規則（security/company_rules.xml；走紀錄所屬工程的公司，子表沿父單；說明在 construction_supervision_base/security/company_rules.xml）。 6.9.0（2026-11-12，淞源 1110 會議 C9）：一般式／預約式自主檢查清單加「樞紐」（檢查類型 × 月份的抽查總表）與「圖表」檢視。 6.8.0（2026-11-12，淞源 1110 會議 C1）：新增 self.inspection.daily.summary——某工程某天已完成（非草稿）的自主檢查清單（一般式＋預約式），給施工日誌的手機頁、後台表單與第一聯匯出共用。
    'category': 'Construction/Quality',
    'summary': '工程監造品質管理、缺失追蹤與自主檢查',
    'description': """
工程監造系統 - 品質管理模組
============================

此模組提供工程品質管理功能：

主要功能
--------
* 缺失改善 - general/reservation.defect.improvement（共用 construction.daily.defect.mixin）
* 自主檢查類型管理 - self.inspection.type
* 一般式自主檢查 - general.self.inspection
* 預約式自主檢查 - reservation.self.inspection
* 預約式缺失改善 - reservation.defect.improvement

技術特點
--------
* 缺失完整狀態流程 (draft -> notified -> improving -> improved -> verified -> closed)
* 支援照片附件上傳
* 逾期追蹤與警示
* 多公司資料隔離
    """,
    'author': 'Engineering Supervision System',
    'website': '',
    'license': 'LGPL-3',
    'depends': [
        'construction_supervision_base',
        'construction_photo',
        'construction_notification_slip',  # reservation_defect/inspection 用 Many2one('reservation.notification.slip')
        'mail',
    ],
    'data': [
        # Security
        # 注意：ir.model.access.csv 必須先載入，才能刪除舊群組
        'security/ir.model.access.csv',
        'security/security.xml',
        'security/company_rules.xml',  # 全域公司隔離（S4）
        # Data
        'data/ir_sequence_data.xml',
        'data/ir_cron_data.xml',  # 預約式缺失逾期狀態更新與通知
        # Views
        'views/defect_improvement_prefix_config_views.xml',
        'views/self_inspection_type_views.xml',
        'views/self_inspection_type_copy_wizard_views.xml',
        'views/general_self_inspection_views.xml',
        'views/reservation_self_inspection_views.xml',
        'views/reservation_defect_improvement_views.xml',
        'views/menu.xml',
        'report/self_inspection_report.xml',
        'report/reservation_defect_report.xml',
    ],
    'demo': [],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
    'auto_install': False,
    'sequence': 10,
}
