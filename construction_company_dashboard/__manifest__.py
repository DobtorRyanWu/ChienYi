{
    "name": "工程監造系統 - 公司儀表板",
    # 2.1.0（2026-11-10，S1）：後台角色帳號（營造老闆／營造主管／監造老闆／監造主管，後台唯讀）——群組三個＋營造廠主管改名「營造方（後台唯讀）」、
    #        讀取 ACL、rule_scope 的角色帳號範圍（kind 只看群組、絕不為 None）、選單白名單、即時損益放行讀取方法；
    #        內部備註不再通知受限帳號、受限內部帳號不可改 email 通知（營造廠主管一起修）。沒有新的 stored 欄位，不需 migration。
    #        fix1（同日，審查修正）：受限內部帳號不能在業務紀錄上留言／傳附件／通知（對話照常）、內部備註的附件讀不到、
    #        主管排除未開始／終止工程套到所有子資料、「受限帳號」判斷只留 base 一份、閘門與 TOTP 提示文字。
    #        fix2（同日）：受限內部帳號的訊息不寄 email／簡訊、不通知也不加入對話成員以外的人；不能改、刪業務紀錄上的訊息與加表情回應；
    #        內部備註不通知改用 NOT_INTERNAL_NOTE（含 is_internal）；營造方角色帳號的自主檢查樣板也套工程條件；拿掉多餘的通知建立守衛。
    #        fix2-X（同日）：方法閘門加 ROLE_ONLY_METHODS——後台角色帳號可以按估驗表單的四顆匯出按鈕（守衛在 construction_template）。
    #        2.2.0（2026-11-11，S2）：角色帳號手機能力接回（能力判斷在 construction_supervision_base res.users._portal_*）、
    #        前台老闆／主管 ↔ 角色帳號的轉換與改回（伺服器動作，同一個 user id）、沒開 TOTP 的手機提示與 OdooBot 初始化、
    #        登入先到手機、手機「電腦版後台」與後台「手機版」入口、手機動作的通知照核心收件人（restricted_mail 檔頭七）、
    #        範圍不合格的受限內部帳號讀不到也收不到業務訊息、監造方角色帳號看得到範圍內工程的水位（唯讀）。
    #        新欄位 res.users.dash_role_origin（Json，可空）由 -u 建立，不需 migration。
    #        S2 fix1（同日，未換版號）：轉換記下群組、兩個組織旗標、範圍公司、主要／允許公司，改回逐欄寫回（只記了公司的舊紀錄照層級／方別推）；
    #        _dash_sender_is_restricted 改名 _dash_narrow_recipients（restricted_mail 檔頭三補「例外見七」）。
    #        S2 fix2（同日，未換版號；使用者 11-11 追加）：U 唯讀帳號在私訊／群組對話 @ 讀得到的內部同事（站內通知、不寄信；暫定）；
    #        W 意見回饋開給範圍合格的監造方角色帳號（data/feedback_acl.xml 讀取權）；Z 先不強制兩步驟驗證
    #        （res_users_guard.DASH_REQUIRE_TOTP＝False，使用者 11-11 暫定；改回 True 即恢復）。
    #        2.3.0（2026-11-11，S3）：受限帳號唯一清單 res.users.dash_restricted_account_logins()（多訊號聯集，系統管理者限定；
    #        qd.py 與 runbook 共用）、uninstall_hook 有受限帳號（含前台營造帳號、已封存）就拒絕解除安裝、
    #        runbook README_ROLE_ACCOUNTS.md。A 的 18 條全域公司規則在各模型所屬模組（測試在本模組 tests/test_company_isolation.py）。
    #        2.3.1（2026-11-11，S3 fix1）：受限帳號清單簡化成只看 _dash_is_restricted()（拿掉群組 SQL 與 origin／scope 兩個訊號），
    #        5 個受限群組 xmlid 任一個找不到就 UserError（fail-closed）；hook 訊息與 runbook 更正（解除安裝失敗只失敗一次）；寫入面測試。
    #        2.3.2（2026-11-11，S2 fix3）：@ 對話外內部同事沒有 email 也收站內通知（同事那一列自己組）、可 @ 的同事只留
    #        _dash_colleagues 一份（前端只顯示後端回的）、編輯訊息也收窄 partner_ids、受限內部帳號（營造廠主管、後台角色帳號、
    #        控台讀取）的 XML-RPC／JSON-RPC 只收 API key（_rpc_api_keys_only；瀏覽器登入照常只要密碼）、改回前台帳號拿掉
    #        舊格式紀錄的相容路徑、意見回饋 ACL 模型名從 rule_scope 匯入、過時的 TOTP 註解。沒有新欄位。
    #        2.3.3（2026-11-12，S3 fix2）：寫入面測試補齊（寫後檢查的欄位表鎖在資料庫規則上、每個規則欄位一格行為測試、
    #        related 欄位不能直接寫）；runbook／hook 訊息更正（回滾範圍、qd.py 已改呼叫清單函式、營造廠主管的處置、
    #        XML-RPC／JSON-RPC 只收 API key 不等於密碼不能跑程式）。沒有新欄位。
    #        2.6.1（2026-11-12，S4）：公司隔離測試加入 S4 的 29 個模型（tests/test_company_isolation.py）、runbook §3b 上 S4 前的檢查 SQL；程式不變。
    #        2.8.0（2026-11-13，淞源 C6）：標案地圖可以定位——地圖上點位置、用工程地點文字自動定位（外部地理編碼服務，
    #        只送地點文字；系統參數 construction_company_dashboard.geocode_url 可換服務或設 off 停用）、
    #        外部標案（新模型 construction.external.tender，清單匯入、地圖多一個圖層、可看某工程附近幾公里內的標案）。
    #        project.project 新欄位 dash_geo_source。
    #        2.8.2（2026-11-13）：S4 收尾測試（工項清空工程、寫後檢查備援格、連結線上文件、1b 表外資料也算單據兩支）、README 數字收斂；程式不變。
    #        2.8.1（2026-11-13）：1b 放寬的測試（只有空資料夾／成員名單的工程可改公司；資料夾有檔、有送審照擋）與 README §3b 說明；程式不變。
    #        2.9.0（2026-11-18，S5）：公司隔離測試加入 S5 的 20 個模型（tests/test_company_isolation.py：工程空白的三種語意、
    #        規則欄位的三格特殊情況）、runbook §3c 與上 S5 前的檢查 SQL（runbook/s5_precheck.sql）；程式不變。
    #        2.9.1（2026-11-19，S5 審查）：測試補「複製別家公司的系統預設樣板」（F1）與「樣板的公司必須在寫入者允許公司內、
    #        勾了系統預設也一樣」（F2）；修正都在 construction_template，本模組程式不變。README §4 補兩條已知限制。
    #        2.9.2（2026-11-24）：只改測試，跟上 73c5514a 的共用進度算法——營造方角色帳號印的累計實際進度是全工程一個數字
    #        （使用者決定）、儀表板進度的期望值照新算法重算、鎖定日誌的夾具不再撞日；程式不變。
    #        2.9.3（2026-11-25，寫說明書時查到）：①總覽點公司合計的數字會跳「不認得的儀表板指標：None」——
    #        get_dash_company_kpis 每一項補上自己的 key（前端下鑽用 entry.key）。②公文、送審管制這類選裝模組
    #        比本模組晚裝的庫，營造廠主管與後台角色帳號沒有那幾張表的讀取 ACL（公文、行事曆整個無權限）——
    #        改成任何模組安裝／升級收尾都補一次（optional_access.py 覆寫 ir.model.data._process_end）。
    #        ③總覽頁自己設麵包屑名稱（別頁返回或重新整理後，點數字開的清單上一層顯示「未命名的」）。
    #        2.9.4（2026-11-26，11-25 會議「圖上的字太小」）：統計圖表畫面字級放大（標題 20、類別與數字 15）；
    #        「下載圖片」不再拿畫面那張，另外在固定 1600×900 的畫布上用 1.6 倍字級重畫（貼進簡報用）；
    #        柱狀與雷達的類別名稱超過 10 個字折行。只改 static/src/dashboard_page/charts.js，沒有資料或權限變動。
    #        2.10.0（2026-11-26，老闆 11-25「總覽沒有重點、字小」）：總覽重排——打開只有三個大數字（今日日誌未填／
    #        逾期缺失／進度落後工程）和字放大的「各工程現況」；其餘合計收成一行小字（數字照舊可點下鑽）；期限待辦、
    #        行事曆、每月估驗、今日現場照片移到抬頭上的分頁，第一次點開才讀資料，從單據返回會回到原分頁。
    #        公司合計新增一項 behind_project「進度落後工程」（施工中、有啟用過的進度表、今天實際落後預定；與
    #        「各工程現況」的落後同一份數字），手機版公司合計也多這一格。沒有新欄位、權限不變。
    #        2.11.0（2026-11-26，使用者決定：老闆、主管的電腦帳號後台開到和代操作員同一套選單，全部唯讀；分段做）
    #        A1＝現場資料：施工日誌／施工排程／契約材料清單、自主檢查、缺失改善、檢試驗管制與統計與預警、通報單、工程照片、
    #        檔案總覽／資料夾管理、工程案件、送審管制表、計畫書管制表、人機管理、外部標案、已套用變更單（28 個選單）；
    #        進度明細原本在允許清單卻被選單群組擋住，一併修好。新開的模型放「角色帳號專屬」的範圍分類
    #        （rule_scope：ROLE_PROJECT_LEVEL 加 5 個、ROLE_CONTRACTOR_LEVEL_LINES、ROLE_BOSS_COMPANY_LEVEL、
    #        ROLE_REFERENCE_READ、ROLE_REFERENCE_BY_ALLOWED_COMPANY），前台營造帳號與只用電腦的營造廠主管範圍不變；
    #        多營造廠共用的工程，人機項目主檔不給營造方看（合計含到別家殘留或未歸屬日誌的也不給看，
    #        ROLE_OWN_SOURCES_ONLY）、檢試驗數據跟著父單的營造廠歸屬；外部標案只有老闆讀得到
    #        自己公司的；照片分類／標籤與人員機具設定（名稱清單）當參考資料開給角色帳號。
    #        表單上「跳到相關清單」的 21 顆按鈕放行給範圍合格的角色帳號（method_gate.ROLE_NAV_METHODS；會寫入的
    #        流程按鈕與匯出按鈕照擋）。四個只會寫入的入口（上傳檔案、批次上傳照片、從價格庫匯入工項、開參觀帳號）不開。
    #        要搭配 construction_supervision_base 6.14.3（工程表單的初始設定數量欄位，沒有讀取權時算 0）。
    #        沒有新欄位，不需 migration。
    #        2.12.0（2026-11-27，淞源 11-26「一眼看到工期已進行幾天、剩幾天」）：單一工程頁抬頭的工作天從一行小字改成
    #        三格大字——已進行／剩餘（超過工期時改成紅色的「超過」）／工期；已完工的工程只留施工天數與工期。
    #        新增非儲存欄位 dash_workday_remaining（總工作天－已過；超過、已完工、缺日期都是 0），算法與起算日不變。
    #        2.13.0（2026-11-27，淞源 11-26「今天的事項要有提醒、逾期的要醒目，用紅燈綠燈」）：總覽「期限與行事曆」分頁的
    #        行事曆列加燈號——紅＝逾期還沒完成、黃＝今天、綠＝之後，標題旁有圖例；級別由 construction_office 1.4.0 的
    #        _office_lamp_level 給（手機行事曆頁同一個判斷）。日期欄加寬到放得下「已過期」不折行。只改畫面。
    #        2.14.0（2026-11-27，老闆 11-18「超估不擋，有這個狀況就亮紅燈」）：總覽「各工程現況」的最近一期估驗，
    #        有工項超過可估驗數量或契約數量時亮紅燈並寫「超量 N 項」。新增非儲存欄位 dash_latest_estimate_over_count，
    #        數字讀估驗單自己的 over_qty_line_count（construction_payment 1.13.0，和估驗單上方那行紅字同一個）；
    #        看的人讀不到施工日誌而算不出來時是 0（不亮燈），估驗的期數與金額照常顯示。
    #        2.15.0（2026-11-27，老闆 11-25「這個東西你在手機上怎麼看」）：總覽的「各工程現況」在手機寬度（640px 以下）
    #        改成一個工程一張卡——名稱、進度各佔一列，今日日誌／今日照片／待改缺失／檢驗待補兩兩並排、格子上方帶欄位名稱，
    #        最近一期估驗佔一列；小 S 曲線在手機不放。原本是最小寬度 1260px 的橫表，手機只能左右滑。只改樣式與欄位名稱屬性。
    #        2.16.0（2026-11-27，淞源 11-26 書面需求 3「施工自主檢查統計表」）：統計圖表頁選自主檢查的資料集時多一顆
    #        「下載統計表（Excel）」——列＝檢查類型，欄＝檢查次數／合格／條件合格／不合格／未判定／合格率，最後一列合計；
    #        範圍與畫面選的工程、期間相同（一般式＋預約式合併、不含草稿）。由 get_dash_inspection_stats_xlsx 產生，
    #        回 base64、不留附件。目前只給後台人員：方法自己擋受限帳號、不列進方法閘門，畫面靠 get_dash_chart_data
    #        回的 table_export 決定要不要出現按鈕（唯讀角色帳號的下載入口開不開另外決定）。這版不含備註欄。
    #        2.17.0（2026-11-27，使用者依淞源 11-26 會議記錄 2.11 決定）：①單一工程頁拿掉「交辦進度：缺失改善」
    #        「待補檢驗紀錄」兩塊（那是現場的人要看的，公司負責人不需要在這裡看），原位置改放「這個案子的待辦」
    #        「重要訊息」。②總覽第一頁在三個大數字下面加「待辦與重要訊息」。兩處共用 get_dash_todo_news
    #        （dashboard_deadlines.py；前端 todo_news.js）：待辦＝期限待辦扣掉缺失改善；重要訊息＝近期行事曆
    #        （不含送件期限）＋最近 7 天收到的公文；以看的人的權限讀，帶工程 id 時先 check_access。
    #        ③單一工程頁抬頭整列放大、分成兩行（工程名稱 26px、預定／實際百分比 26px、長條加粗、工期三格 36px）。
    #        要搭配 construction_portal（_cy_deadline_data 的 exclude_sources）與 construction_office
    #        （_office_upcoming 的 extra_domain、_office_recent_incoming）。沒有新欄位，不需 migration。
    #        2.18.0（2026-11-27，使用者 11-27 決定「A2 開」）：後台角色帳號（老闆／主管，唯讀）開下載入口——報表下載中心、
    #        日誌批次下載、估驗批次下載、竣工打包、文件批次下載、照片批次下載六個選單，加上日誌、通報單、自主檢查、檢試驗
    #        表單上的匯出按鈕。只放範圍合格的角色帳號（rule_scope.ROLE_DOWNLOAD_TRANSIENT：六支下載精靈可建可寫、不可刪；
    #        method_gate.ROLE_DOWNLOAD_METHODS）；下載內容不超出本人讀得到的範圍。四支只會寫入的精靈（上傳、匯入、開帳號）
    #        照舊擋住。文件分類開讀取（竣工打包的資料夾名）。營造廠主管、前台帳號、控台讀取帳號不變。
    #        要搭配 construction_template 3.20.0、construction_batch 2.12.0、construction_photo 3.12.0。
    #        2.19.0（2026-11-27，使用者 11-27 決定「做 A3」）：後台角色帳號開設定類清單，全部唯讀——人員機具設定、
    #        檢試驗項目設定、公式範本庫、編號前綴、自主檢查類型與項目樣板庫、文件分類、照片分類與標籤、價格庫三張、
    #        已開的參觀帳號、樣板設定六張（選單 19 個；role_menu_groups.xml 把角色群組加到「系統設定」「檢試驗 > 設定」
    #        「照片分類」上，只加不拿掉）。範圍（rule_scope.py）：價格庫只給老闆、只看自己公司的；參觀帳號清單只給監造方、
    #        照工程範圍；文件樣板＝系統預設＋範圍內工程的專屬樣板，老闆另看自己公司的公司層級樣板；公式範本＝全域可用的
    #        ＋自己公司的；編號前綴、檢試驗公式變數照工程範圍。「開參觀帳號」「從價格庫匯入工項」與樣板表單上的
    #        「複製」「在編輯器開啟」「下載預設樣板」不開。沒有新欄位，不需 migration。
    #        2.20.0（2026-11-28，使用者定 A1／A3 保守預設放寬、儀表板標題拿掉 icon）：
    #        ①外部標案、價格庫、公司層級樣板：角色帳號的主管也看得到自己公司的（原本只給老闆；rule_scope
    #        ROLE_BOSS_COMPANY_LEVEL 改名 ROLE_OWN_COMPANY_LEVEL）；標案地圖的外部標案圖層開給角色帳號（同一批）。
    #        ②人機項目主檔照舊系統全開：拿掉「多營造廠共用的工程不給營造方看」與「合計含別家／未歸屬日誌就不給看」
    #        （ROLE_OWN_SOURCES_ONLY 整段刪）。③參觀帳號授權改成照工程範圍，營造方也看得到。
    #        ④材料設備送審搬到 PROJECT_LEVEL：只用電腦的營造廠主管（加讀取 ACL）與前台營造帳號也看得到自己承攬工程的。
    #        ⑤角色帳號看不到按了會被擋的按鈕（models/role_button_hide.py：get_view 後處理，判斷用 method_gate.gate_verdict；
    #        封存類核心按鈕一併拿掉）。⑥線上文件「只看已建好的」：閘門放行 ROLE_LINKED_DOC_METHODS
    #        （實作在 dobtor_doc_editor_chienyi 1.6.0）。⑦總覽、統計圖表、標案地圖三頁標題拿掉藍色小 icon。
    #        沒有新欄位，不需 migration。
    #        2.21.0（2026-11-30，淞源 1126 清單 m1126-01「公司儀表板精簡」，使用者 11-28 定案）：
    #        ①各工程表格、地圖彈窗、手機版的「今日日誌」欄改成「今日出工」：今天（台灣日期）施工日誌人機明細裡人員列的
    #        數量加總顯示「N 人」，沒填日誌顯示原本的日誌狀態（未填等）；以看的人的權限讀，讀不到人機明細顯示「無權限查看」。
    #        新增非儲存欄位 project.project.dash_today_headcount、指標群組 headcount。
    #        ②最近一期估驗加準時燈號（非儲存欄位 dash_estimate_punctual：準時／逾期送／逾期未送／未到期；非施工中、已完工、
    #        沒有任何估驗單的工程不給燈號）。依公司新設定「每月估驗送件日」（新儲存欄位 res.company.dash_estimate_due_day，
    #        預設 5、限 1～28，放公司表單「工程監造」頁）。③拿掉各工程表格、地圖彈窗、手機版的「今日照片」「檢驗待補」兩欄
    #        （後端欄位、公司合計、控台總覽輸出鍵、「照片」分頁都不變）。資料庫新增 res_company.dash_estimate_due_day（由 -u 建立）。
    #        2.22.0（2026-12-01，使用者：把甘特圖加進工程管理系統；第一段）：公司儀表板總覽抬頭加「工程時程」——每個工程一列，
    #        契約工期（展延段另色）與實際（未完工畫到今天）兩條橫條、旁邊寫累計預定／實際進度；依狀態篩選、搜尋、一頁 24 件、
    #        點工程名稱進單一工程頁。資料用核心 web_search_read 讀工程欄位與 dash_progress_*（以看的人的權限算），沒有新的後端方法、
    #        方法閘門不用加；橫條元件在 construction_progress 1.17.0。沒有資料庫欄位異動。
    #        2.23.0（2026-12-01，甘特圖第二段）：單一工程頁多一張「時程」卡片（工期、進度表、通報單、缺失改善、送審、檢試驗、
    #        驗收與保固、行事曆排在同一條時間軸；第一次按展開才讀）：新方法 get_dash_project_timeline（先 check_access 工程，
    #        資料彙整在 construction_portal 2.45.0 的 _cy_timeline_data，以看的人的權限讀）。進度曲線卡片加「曲線｜橫條」開關
    #        （construction_progress 1.18.0）。方法閘門加 get_dash_project_timeline、get_progress_bar_data。沒有資料庫欄位異動。
    #        2.24.0（2026-12-01，甘特圖第三段）：construction_progress 1.19.0 的「工項施工時程」開給後台角色帳號（唯讀）——
    #        選單列進 ROLE_MENU_XMLIDS、讀資料的 get_task_schedule_data 列進方法閘門；填預定日期的方法不放行，
    #        受限帳號直接改工項照舊被範圍規則拒絕。營造廠主管的選單白名單不變（沒有這個選單）。沒有資料庫欄位異動。
    #        2.25.0（2026-12-01，甘特圖第四段）：前台公司儀表板多一頁「工程時程」/construction/dashboard/timeline（唯讀）——
    #        工程範圍、狀態篩選與卡片頁相同，每個工程一列橫條（契約工期、展延、實際進度細線、實際開工～完工），
    #        可切週／月／季、一頁 24 件、點工程名稱進那個工程的手機時程頁；卡片頁與這一頁上方多一列分頁（總覽｜工程時程）。
    #        橫條的畫法與樣式在 construction_portal 2.46.0（共用模板 portal_timeline_chart）。沒有資料庫欄位異動。
    #        2.26.0（2026-12-02，使用者：很多頁標題重複、浪費空間）：標案地圖、工程時程、統計圖表、單一工程四頁不再顯示
    #        控制列那一列麵包屑（抬頭卡已經寫了頁名；總覽頁本來就不顯示），各省一整列高度。回上一頁改靠抬頭卡左邊的
    #        返回按鈕：標案地圖、工程時程、統計圖表新增（上一頁是總覽寫「返回總覽」，從別處進來寫「返回上一頁」；
    #        dash_common.js 的 backLabel／goBack），單一工程頁原本就有。往下開的清單麵包屑照舊。只動前端，沒有資料庫欄位異動。
    #        2.27.0（2026-12-04，淞源 1126 清單 m1126-30「估驗看累計還是本月」，使用者定：兩個都看、用切換的）：總覽頁合計那一行
    #        原本「本月估驗」「累計估驗」各一項同時顯示，併成一項「估驗」＋「本月｜累計」切換；同一顆切換也管各工程現況
    #        「最近一期估驗」那一格的第二個數字（原本固定寫累計）。預設累計，選的記在瀏覽器（localStorage）。
    #        單一工程頁照舊兩個都列；前台手機版不動；數字的算法不動。只動前端，沒有資料庫欄位異動。
    # 2.28.0（2026-12-09 分級重整，要搭配 construction_supervision_base 6.16.0）：伺服器動作「設為公司員工」——把前台帳號、
    #        後台角色帳號、營造廠主管、借代操作員設定的客戶帳號改成公司員工（後台業務資料全部能改、手機能審核；公司是營造廠也適用）。
    #        自家公司是營造廠的公司員工：允許公司＝站上所有公司扣掉本庫主公司、新增公司自動補上、後台預設把允許公司全開。
    #        換版不會自動轉任何帳號；仍受限的帳號（營造廠主管、角色帳號、控台讀取）行為不變。沒有資料庫欄位異動。
    # 2.28.1（2026-12-10，要搭配 construction_supervision_base 6.16.1）：「設為公司員工」不再勾組織旗標——公司員工兩種缺失單
    #        （監造／營造）都建得出來，後台從哪個選單進去就建哪一種（原本照公司類型強制成一種；使用者：「好修正」）。
    # 2.29.0（2026-12-10，淞源吳宗駿的編排）：「品質安全」最上面加「檢驗紀錄」選單，底下四項：施工檢驗（一般式自主檢查）、
    #        材料檢驗（檢(試)驗管制記錄）、不合格追蹤（一般式缺失改善全部）、統計圖（施工自主檢查統計表）。原有選單一個不動。
    #        放在本模組是因為只有它同時依賴 construction_general 與 construction_test。後台角色帳號的白名單（ROLE_MENU_XMLIDS）沒加。
    # 2.30.0（2026-12-10，權限開關表，要搭配 construction_supervision_base 6.17.0）：請求入口（web、XML-RPC、JSON-RPC）
    #        接上開關表——「查」關掉的功能進不去、審核動作照「審」那一格；手機抽屜的儀表板入口跟著「查」出現或消失。
    #        使用者 12-10「意見回饋大家都要可以增加」：營造方的受限帳號讀得到自己提的客服單與建單要選的類別（原本全擋）。
    #        老闆、主管的後台欄（共用站上別家公司的人）還沒接上，照舊全部只能看。沒有資料庫欄位異動。
    # 2.31.0（2026-12-10，權限開關表段 3，要搭配 construction_supervision_base 6.18.0、spreadsheet_workspace 1.0.4）：
    #        老闆、主管的後台欄（共用站上別家公司的人）接上。使用者 12-10「五項全做」：待辦與行事曆、試算表、文件編輯器、
    #        心智圖、請款與工程驗收單照表開放，範圍只限自己的（rule_scope SWITCH_READ／SWITCH_WRITE_SPEC、partner_guard
    #        檢查寫進去的對象、method_gate 照表放行畫面要用的方法、選單由表推出）。已知限制見 HANDOFF 段 3
    #        （不寄行程邀請信、被邀請的人不能回覆、心智圖同步到工程、試算表匯入／圖片／儀表板等）。沒有資料庫欄位異動。
    # 2.32.0（2026-12-11，權限開關表段 3 收尾；使用者對已知限制的回覆）：
    #        ① 新相依「行事曆」（calendar）：別家公司的人能回覆自己的邀請（models/calendar_reply.py；行程的「改」不放寬）。
    #           沒裝行事曆的站升級時會一起裝上（使用者 12-11 同意）。
    #        ② 別家公司的人能建附件：只能掛在自己改得動的單據上、或不掛單據（rule_scope PARTNER_ATTACHMENT_WRITE）
    #           → 試算表匯入 xlsx、插圖片，文件表單上的匯出 PDF／DOCX 能用。沒有資料庫欄位異動。
    # 2.33.0（2026-12-11，使用者答「2開，本來就要可以新增工項」「3處理」；要搭配 construction_supervision_base 6.20.0）：
    #        ① 表上「工項」的增改有開時，別家公司的人寫工項的條件＝全域規則 AND 開關表範圍（rule_scope
    #           SWITCH_REPLACES_GROUP_RULES；核心只給一般內部帳號改私人任務）→ 心智圖「同步到工程」能用。
    #        ② 舊的營造廠主管讀得到自己提的意見回饋（_dash_sync_feedback_acl 多給營造方標記群組）。
    #        ③ 文件範本每家公司各一份（使用者「1改」；搭配 dobtor_doc_editor 2.5.0）：別家公司的人照表能複製、改自己公司那份
    #           （rule_scope SWITCH_READ_ALL_WRITE_OWN／SWITCH_WRITE_SPEC、partner_guard、method_gate）。沒有資料庫欄位異動。
    # 2.33.1（2026-12-20）：營造廠範圍規則加工程停工紀錄（rule_scope.PROJECT_LEVEL），搭配 construction_supervision_base 6.21.0
    # 2.34.0（2026-12-21，1209 會議老闆交辦兩項；沒有資料庫欄位異動、沒有新的後端方法）：
    #        ①「統計圖表」圓餅圖每一塊旁邊直接寫「名稱 占比」（引導線拉到圓外，小塊的字上下錯開不重疊）——老闆：
    #          「圓餅…他沒有秀字」「因為它如果要輸出到簡報上」。畫面與「下載圖片」的那張都有字；右邊圖例照舊。
    #        ②「工程時程」每個工程改成上下兩條——老闆：「進度它有兩種，一種是時間的進度，一種是金額的進度」「一個工程就換兩條線」。
    #          上面工期：整條契約工期（展延另一色），綠色從開工日填到今天或完工日，旁邊寫「第幾／共幾工作天，剩幾工作天」
    #          （數字用現成的 dash_workday_*，與總覽頁同一份）；下面進度：橘＝累計預定、綠色細線＝累計實際，旁邊寫預定／實際／落後。
    #          原本另外一條「實際開工～完工」併進工期那條的綠色。前台的工程時程頁沒動。
    # 2.36.0（2026-12-24，1223 會議老闆交辦三項；沒有資料庫欄位異動、沒有新的後端方法）：
    #        ①「工程時程」改名「施工進度表」（「表頭應該叫做施工進度表…因為它是送審資料」）：總覽按鈕、頁名、麵包屑、
    #          手機公司儀表板的分頁。單一工程的手機「工程時程」（泳道圖）是另一頁，沒改。
    #        ② 施工進度表多一種看法「百分比」（預設；「用無因次化百分之百把它拉齊」）：每個工程同一把 0～100% 的尺——
    #          工期＝已過工作天÷總工作天、進度＝累計預定／實際、已估驗占契約金額；左端開工日、右端契約完工日。
    #          原本照日期畫的那一張留著，可以切換，選的記在瀏覽器。
    #        ③ 統計圖表的圓餅圖：引導線標字改成圖右邊一張對齊、沒有框線的表（色塊｜名稱｜數量｜占比，字放大），
    #          每一塊旁邊只留占比（「有些字太長遠，人家會看不明白」「類似用表格，但是可以沒有框線」）。下載的圖也一樣。
    #        2.36.1（2026-12-24，反重力驗收後修正）：施工進度表百分比看法，展延跟已過工期改用同一個起算日（實際開工日優先）；
    #        圓餅圖旁邊的表放不下時把圖加高（原本「合計」會被切掉）、視窗縮放後重排；瀏覽器不給用儲存空間時頁面照開。
    #        手機的施工進度表（/construction/dashboard/timeline）也有百分比看法，而且是預設（使用者 12-24：「好做成百分比」）；
    #        每個工程兩條 0～100% 的尺，不用左右滑，可以切回日期。
    #        2.36.2（2026-12-25）：手機施工進度表百分比看法，說明與日期對齊尺的左緣（原本偏左 5～8px）；已過工期的綠條縮窄，不再蓋住展延。
    #        2.36.3（2026-12-25，第三次驗收後修正）：圓餅圖相鄰的小塊，占比文字不再疊在一起。
    "version": "18.0.2.36.3",
    "category": "Construction/Supervision",
    "summary": "公司儀表板：營造廠主管（唯讀）／監造主管／千溢內部各看各的；營造廠歸屬、工作天、指標",
    "description": """
公司儀表板
==========

規格以 odoo18-docker/docs/architecture/dashboard/實作合約_v2.md 為準。

* 營造廠主管唯讀群組與範圍規則（§2、§3）
* 子資料營造廠歸屬（§3.5）
* 工作天與政府辦公日曆（§4）
* 指標（§5）、後台三頁：總覽／單一工程／標案地圖（§6、§0b-33）、前台頁（§7）
    """,
    "author": "Engineering Supervision System",
    "license": "LGPL-3",
    # 依賴：general→quality／photo／payment，payment→daily_log／progress；test、portal 另列（合約 §0a-c）
    "depends": [
        "construction_general",
        "construction_test",
        "construction_portal",
        "construction_progress",
        "auth_totp",
        # 「儀表板」App 的選單入口與試算表儀表板（11-06）
        "spreadsheet_dashboard",
        # 標案地圖（合約 §0b-33）：OCA 的 Leaflet 函式庫（web.assets_backend 直接載入 window.L）
        "web_leaflet_lib",
        # 2.32.0：別家公司的人回覆行程邀請（繼承 calendar.attendee）
        "calendar",
    ],
    # 資料檔由主迴圈依各工作線回報加入（合約 §10）
    "data": [
        # 線 A1：群組要排在 ACL 之前
        "security/groups.xml",
        "security/ir.model.access.csv",
        # 線 A3：選裝模組模型的營造廠主管讀取 ACL（要在群組之後；合約 §0b-10）
        "security/optional_access.xml",
        # A1（2026-11-26）：限定「工程後台使用者」的選單加上角色群組（群組之後）
        "security/role_menu_groups.xml",
        # 淞源 C6：外部標案的多公司規則、視圖與選單
        "security/external_tender_rules.xml",
        "views/external_tender_views.xml",
        # 線 A1'：帳號設定
        "views/res_users_views.xml",
        # 主迴圈 11-06：新建公司必選公司類型（合約 §0b-30）
        "views/res_company_views.xml",
        "data/server_actions.xml",
        # 線 I：受限帳號移出公開頻道（每次升級重跑；合約 §0b-25）
        "data/restricted_channels.xml",
        # S2 fix2-W：後台角色帳號讀意見回饋的讀取權（construction_helpdesk 有裝才建）
        "data/feedback_acl.xml",
        # 線 B：政府辦公日曆（tools/dashboard/convert_dgpa_calendar.py 產生；年度表在前，例外日依年度一檔）
        "data/construction.official.calendar.year.csv",
        "data/construction.official.calendar-2017.csv",
        "data/construction.official.calendar-2018.csv",
        "data/construction.official.calendar-2019.csv",
        "data/construction.official.calendar-2020.csv",
        "data/construction.official.calendar-2021.csv",
        "data/construction.official.calendar-2022.csv",
        "data/construction.official.calendar-2023.csv",
        "data/construction.official.calendar-2024.csv",
        "data/construction.official.calendar-2025.csv",
        "data/construction.official.calendar-2026.csv",
        "data/construction.official.calendar-2027.csv",
        # 線 C：後台畫面（11-07 合約 §0b-33：看板換成雛型版三頁的 client action）
        "views/dashboard_page.xml",
        "views/menu.xml",
        "views/inspection_record_menu.xml",
        # 「儀表板」App 的試算表儀表板（11-06；群組要在 security 之後、JSON 由 tools/dashboard 產生）
        "data/spreadsheet_dashboard.xml",
        "views/project_form_rest_days.xml",
        # 線 D：前台公司儀表板頁與抽屜入口
        "views/portal_dashboard_templates.xml",
        # S2：角色帳號在手機的兩步驟驗證提示、電腦版後台入口
        "views/portal_role_templates.xml",
    ],
    "assets": {
        # 線 D：前台儀表板樣式（只用 --wb-*）
        "web.assets_frontend": [
            "construction_company_dashboard/static/src/portal/dashboard.css",
        ],
        "web.assets_backend": [
            "construction_company_dashboard/static/src/backend/company_service_patch.js",
            # S2 fix2-U（使用者 11-11 暫定）：唯讀帳號在私訊／群組對話的 @ 建議名單另列讀得到的內部同事
            "construction_company_dashboard/static/src/backend/mention_colleagues_patch.js",
            # 線 C → 11-07 合約 §0b-33：雛型版三頁（總覽／單一工程／標案地圖）
            "construction_company_dashboard/static/src/dashboard_page/dashboard_page.scss",
            "construction_company_dashboard/static/src/dashboard_page/dash_common.js",
            "construction_company_dashboard/static/src/dashboard_page/overview.js",
            "construction_company_dashboard/static/src/dashboard_page/overview.xml",
            "construction_company_dashboard/static/src/dashboard_page/project.js",
            "construction_company_dashboard/static/src/dashboard_page/project.xml",
            "construction_company_dashboard/static/src/dashboard_page/map_extras.scss",
            "construction_company_dashboard/static/src/dashboard_page/map.js",
            "construction_company_dashboard/static/src/dashboard_page/map.xml",
            "construction_company_dashboard/static/src/dashboard_page/charts.scss",
            "construction_company_dashboard/static/src/dashboard_page/charts.js",
            "construction_company_dashboard/static/src/dashboard_page/charts.xml",
            # 工程時程頁（甘特圖第一段，2026-12-01）
            "construction_company_dashboard/static/src/dashboard_page/timeline.scss",
            "construction_company_dashboard/static/src/dashboard_page/timeline.js",
            "construction_company_dashboard/static/src/dashboard_page/timeline.xml",
            "construction_company_dashboard/static/src/dashboard_page/deadlines.scss",
            "construction_company_dashboard/static/src/dashboard_page/todo_news.scss",
            "construction_company_dashboard/static/src/dashboard_page/todo_news.js",
            "construction_company_dashboard/static/src/dashboard_page/todo_news.xml",
            "construction_company_dashboard/static/src/progress_dashboard_ext/progress_dashboard_patch.js",
            "construction_company_dashboard/static/src/progress_dashboard_ext/progress_dashboard_patch.xml",
        ],
    },
    # 線 A1：營造廠歸屬回填＋驗算（合約 §3.5）
    "post_init_hook": "post_init_hook",
    # S3-B：有受限帳號就拒絕解除安裝（hooks.py 檔尾；runbook README_ROLE_ACCOUNTS.md）
    "uninstall_hook": "uninstall_hook",
    "installable": True,
    "application": False,
}
