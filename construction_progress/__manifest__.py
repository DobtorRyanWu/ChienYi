# -*- coding: utf-8 -*-
# Copyright 2024-2025 Engineering Supervision System
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

{
    "name": "工程監造系統 - 進度表管理",
    # 1.4.0: 施工日誌表單「進度」區顯示「累計實際進度(%)」（actual_progress，原本隱藏；
    #        列印取當天或之前最後一次有填的值，見 construction_template 3.6.0）
    # 1.5.0: 撤回 1.4.0——實際進度照說明書填「本日實際進度」（每日增量），累計由進度表加總；
    #        actual_progress 回到只給舊系統 xlsm 匯入存累計值（後台不顯示），見 construction_template 3.8.0
    # 1.5.3: 進度圖表、進度看板的 Chart.js 外掛改用 construction_supervision_base 內建檔，客戶擋外網也畫得出來
    # 1.5.4: 前台三個角色（老闆／主管／現場）的 ORM 寫入權收回（ir.model.access.csv 改 1,0,0,0）。前台頁面一律走 sudo＋controller 守衛寫入，不受影響；營造廠帳號不能再繞過前台直接打 RPC 改資料
    # 1.5.5: 前台成員讀取規則補到掛在工程底下的業務資料（老闆另加公司範圍）：原本前台讀得到、沒有任何前台規則，非成員經 RPC 讀得到別案：進度表與區間
    # 1.6.0: 「今天」改台灣日期（local_today）；圖表看不到的變更單不帶名稱；單一工程頁進度摘要改用圖表同一份數字（不再呼叫會寫入的 _compute_current_progress）；缺失摘要改用 _dash_open_domain（公司儀表板合約 §5.3）
    # 1.7.0（2026-11-11，S3）：預定進度表與明細補全域公司規則（security/company_rules.xml；原本只有「工程後台使用者 (1=1)」）
    # 1.7.1（2026-11-11，S3 fix1）：公司規則檔頭註解收成一份（說明在 construction_supervision_base/security/company_rules.xml），規則本體不變。
    # 1.17.0（2026-12-01，使用者：把甘特圖加進工程管理系統；第一段）：新增共用的時程橫條元件 TimelineChart
    #        （static/src/components/timeline_chart/：名稱欄＋時間軸、週／月／季刻度、今天線、圖例、滑鼠與鍵盤提示框；唯讀）。
    #        公司儀表板的「工程時程」頁先用它；之後進度表橫條、契約工項施工時程也用同一個。沒有資料庫欄位異動。
    # 1.18.0（2026-12-01，甘特圖第二段）：進度表圖表多一個「曲線｜橫條」開關（預設曲線；使用者：進度表以曲線為主、可以切換）。
    #        橫條是同一份進度表，一個區間一列：新方法 project.project.get_progress_bar_data()，累計數字照共用算法
    #        （progress_calc），和曲線同一份；狀態門檻沿用 VARIANCE_TOLERANCE。時程元件支援每一列自己的軌道數。沒有資料庫欄位異動。
    # 1.19.0（2026-12-01，甘特圖第三段）：新增「工程管理 → 進度管理 → 工項施工時程」（工程案件表單也有按鈕）：
    #        每個契約工項兩條橫條——預定（工項的預定開始／完成時間；在畫面拖曳、拉長縮短、在空白處拖一段建立，或選一列直接填日期；
    #        上層工項沒填時由子項彙總）、實際（已確認的施工日誌裡有施作數量的最早與最晚日期，上層彙總）。
    #        新方法 project.project.get_task_schedule_data()、project.task.set_planned_dates()（以本人權限讀寫，不 sudo；
    #        日期以台灣的「日」為單位，讀寫同一組換算）。時程元件加拖曳編輯。沒有資料庫欄位異動（用工項既有的兩個欄位）。
    # 1.19.1（2026-12-02）：「進度明細」選單補名單「工程後台使用者」（group_supervisor_admin）。
    #        04-22 拿掉選單 groups 後新裝的庫沒有名單；公司儀表板 2.26.0 的 role_menu_groups.xml 對它加角色群組，
    #        名單就只剩角色群組 → 一般後台帳號（admin、匯入帳號）看不到。menuitem 的 groups 只加不清，不用 migration。
    "version": "18.0.1.19.1",  # 1.16.0（2026-11-27，pg18 本地、尚未進 repo，使用者逐項定案〔匯入_本機資料\進度表變更日與進度圖_決定清單_2026-11-27.md〕）：①進度圖：實際進度只把累計有變的日子當點、點跟點連直線（首頁、日報、報告照舊沿用最後一個）；時間軸不再一律畫到今天——已完工畫到預定與實際完工較晚者、不畫今日線，沒完工畫到預定完工與今天較晚者。②施工日誌「進度狀況」：變更那天預定那一格叫「原定本日預定進度」、下面多「變更後累計預定／實際進度」兩格（不存資料庫、跟進度圖同一套），不再顯示「變更後的預定進度」；「有無進度變更」不能手動勾、照進度表變更日期自動勾、第 1 版不算；變更那天「查看進度表」開那一天換上的那一版。③進度表使用中那一版可以直接改每一期的預定（變更日那一列除外）、變更後累計預定／實際、變更說明、備註，存檔就生效、活動紀錄留痕；日期、新增刪除期別等照舊只有草稿。④重設草稿：先提醒「重設後先回到第 N 版」，前一版自動改回使用中、工程預定完工日與累計展延改回；開工後已歸檔的不顯示這顆按鈕。新增精靈 progress.reset.draft.wizard（不存資料）。⑤啟用、重設草稿、改變更日期時，新舊兩天以後的日誌都重算有無進度變更、本日預定用哪一版、本日預定進度。migration 重算全部日誌的有無進度變更（第 1 版不算）與相關欄位。 1.15.2（2026-11-24，使用者定）：施工日誌改了、刪了，這個工程每一版進度表（使用中、已歸檔、草稿）的明細實際進度都跟著重算（以前存檔只重算這一天所屬那一版＋使用中那一版：三版以上時夾在中間的舊版、變更日之後的日子對舊版、還沒啟用的草稿，明細停在舊數字；刪日誌哪一版都不重算）。migration 把每一張進度表照現在的日誌重算一次實際進度。 1.15.1（2026-11-24，使用者實測回饋）：①改變更日期一律馬上把新的變更日切成獨立一列（以前匯入、手動建、1.15.0 以前建的版本要等填了兩格才切，改第二次還會被擋下）；這種版本改日期時，舊日期那一列併回原本那一段、在新日期切一列，其他明細不動（「建立新版本」建的照舊從原本那一版重切、歸零）。②清空「變更後累計預定進度」後變更日那一列回到原本的值（以前匯入、手動建的版本會留著填過的調整，暗藏一個下跌）。預定空白的意思分兩種：「建立新版本」建的＝前一版那一天的值、匯入或手動建的＝這一版自己那一天的份額（不替整張重排的修正表補平）。③切分、建立新版本之後馬上照日誌重算各段實際進度（以前要等啟用或有日誌存檔，表上的實際進度才對）。④切分照累計四捨五入（切開前後到每一天的累計不變）。進度明細 +3 欄（split_row／split_share／split_origin_id，系統內部用、畫面不顯示）；migration 把既有的變更日那一列補上這三欄。 1.15.0（2026-11-24，pg18 本地、尚未進 repo，使用者定案）：「計畫倒退校正」改成「變更日進度」，照舊系統的概念（EAGLE：變更日那天一列一天的區間存變更後累計預定、日誌的「變更後進度」存變更後累計實際）。①建立新版本先跳視窗問變更日期（一定要填、不預設今天），從原本那一版複製明細，變更日獨立成一列（前一段到前一天、後一段從隔天；兩段交界、空檔也一樣切），變更日以後各段預定歸零、日期分段留著；「從前一版本複製」同一套。②兩格「變更後累計預定／實際進度」都可以不填（跟舊系統一樣）：預定空白＝當天照變更前的值、實際空白＝照日誌加總；填了、改了、清空了，或改了變更日以前的段，變更日那一列馬上重算（拿掉「套用校正」按鈕）；旁邊顯示變更前的值。③拿掉「需要計畫基準校正」開關（原用途＝只准校正區間負數，11-20 起沒了）與「校正基準日」（直接用變更日）。④改變更日期（草稿）→ 照新日期從原本那一版重切，變更日以後再歸零（畫面先提醒）。⑤啟用時變更日以後全部是 0 → 提醒「是否遺漏填寫」，不擋。⑥自動切分、歸零只在建立新版本／改變更日期／從前一版本複製；匯入、手動建的版本只在填了兩格時切出變更日那一列、不歸零。內部欄位名稱不改、只改畫面名稱；新增精靈 progress.new.version.wizard、欄位 copied_from_id。migration：有校正的版本變更日改成原本的校正基準日（生效日不變、數字不變），拿掉舊欄位的資料表欄。 1.14.0（2026-11-24，pg18 本地、尚未進 repo）：累計進度統一成一套算法（models/progress_calc.py；使用者定：草稿日誌也算、首頁預定到今天、一段的預定當天算進去、契約變更當天用變更後〔進度曲線那天畫變更前、變更後兩個點〕）。首頁（不存、讀的時候現算到今天）、進度表各段與目前累計、進度報告（construction_general 3.12.1）、進度曲線、印出來的日報（construction_template 3.17.2）全部用它：預定照日期、交界日算前一段、空檔停在前一段的值；實際照日期加總所有日誌（空檔、開工前的也算），基準點＝校正後累計實際進度、舊系統匯入的累計值（取日期晚的）。各段實際進度＝自己的累計 − 前一段的累計（照日期排）；累計預定／實際照日期排、不再照序號。日誌的「本日所屬區間」交界日取照日期排前面的那一段、本日預定份額＝預定 ÷ 這一段自己的日子。新排程每天重算使用中進度表到今天的累計（清單篩選要用）。migration 重算全部進度區間與進度表目前累計、有共用交界日的工程重算日誌的所屬區間與本日預定。 1.13.0（2026-11-24，pg18 本地、尚未進 repo）：①交界日只算一次——上一段結束日＝下一段開始日時，那一天的施工日誌只算在前一段（跟日誌的「本日所屬區間」同一段；以前兩段各算一次，累計實際進度多算）；②計畫倒退校正碰到共用交界日：校正前累計預定把結束在交界日的前一段也算進去、新切的子區間序號接在它後面（以前少算一整段、子區間排到第一段前面，累計預定 45% 算成 95%、首頁工程進度 65% 算成 25%）；③啟用進度表時每一段的實際進度從日誌重算（以前新版前面幾段停在 0，首頁掉到只算部分段）；④計畫倒退校正多一格「校正後累計實際進度」：契約變更後已完成的占比要重新換算時填，系統在基準日那一小段放一筆調整，讓累計實際進度剛好等於填的數字（日誌不改、前面的日誌事後改了照樣等於填的數字、跟著新版本複製）；原本那一格顯示名稱改「校正後累計預定進度」；⑤施工日誌存檔時，使用中那一版包含這一天的區間也一起同步（變更前的日子指向舊版，以前使用中那一版不會跟著變）。migration 重算使用中的進度表、以及有共用交界日的舊版。 1.12.0（2026-11-22，使用者逐條決定，對照鈺鈞的意見表）：加回累計展延不可為負（存檔與啟用，清單 PG-12）、區間結束日不早於開始日（SQL 約束 date_check，清單 PG-07）；區間不重疊放寬後加回（上一段結束日＝下一段開始日不算重疊，清單 PG-06）。加總超過 100%、區間超出工期、單一區間超過 100% 或負數維持拿掉。
    #        1.11.0（2026-11-20 回復原版 6/6）：啟用進度表不再檢查區間涵蓋工期（_check_lines_cover_period 刪除）、不再因累計展延為負而拒絕。 1.10.0（2026-11-20 回復原版 5/6）：進度區間不再檢查日期先後、不超過 100%、不可負、不超出工期、不重疊；啟用不再檢查總和不超過 100%；累計展延可以是負數。 1.9.0（2026-11-20 回復原版，1118 會議 A2）：沒有進度表也能建施工日誌（拿掉 _check_progress_schedule_exists）。 1.8.0（2026-11-20）：開工前改契約日期 → 草稿進度表原完工日跟著變、新範圍外從沒填過的空白日誌刪掉（有填過的擋並列日期、要所有進度表都是草稿）；啟用時記下工程「進度表啟用過」；開工後已歸檔的舊版不能退回草稿；工程僅存的一張進度表不能刪；啟用時（精靈確認那一段）重檢進度區間（從開工日起、到調整後完工日、沒有空檔、不超出）。migration 回填 progress_ever_activated。
    "category": "Construction/Supervision",
    "summary": "工程進度表管理 - 支援每周/每兩周/自訂計算模式",
    "description": """
進度表管理模組
==============

此模組提供工程進度表管理功能。

主要功能
--------
* 進度表管理 (progress.schedule) - 每個專案可有多版進度表
* 進度表明細 (progress.schedule.line) - 時間區間進度規劃
* 支援每周、每兩周、自訂三種計算模式
* 累計進度自動計算
* 實際進度從施工日誌自動帶入
* 差異分析：超前/正常/落後狀態

業務流程
--------
1. 建立進度表，選擇計算模式
2. 自動產生時間區間（每周/每兩周）或手動新增（自訂）
3. 填寫各區間預定進度，系統自動計算累計進度
4. 從施工日誌同步實際進度
5. 系統自動計算差異與進度狀態
    """,
    "author": "Engineering Supervision System",
    "website": "https://github.com/engineering-supervision",
    "license": "LGPL-3",
    "depends": [
        "construction_supervision_base",
        "construction_daily_log",
    ],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "security/company_rules.xml",  # 全域公司隔離（S3）
        "wizard/progress_activate_wizard_views.xml",
        "wizard/progress_new_version_wizard_views.xml",  # 1.15.0：建立新版本先問變更日期
        "wizard/progress_reset_draft_wizard_views.xml",  # 1.16.0：重設草稿先提醒「回到第 N 版」
        "views/progress_schedule_views.xml",
        "views/progress_schedule_graph_views.xml",
        "views/task_schedule_views.xml",  # 1.19.0：契約工項施工時程（client action；要排在用到它的工程表單按鈕與選單前面）
        "views/supervision_project_views.xml",
        "views/daily_log_sheet_views.xml",
        "views/menu.xml",
        "data/progress_cron.xml",  # 1.14.0：每天重算使用中進度表到今天的累計
    ],
    "assets": {
        "web.assets_backend": [
            "construction_progress/static/src/components/progress_chart/progress_chart.js",
            "construction_progress/static/src/components/progress_chart/progress_chart.xml",
            "construction_progress/static/src/components/progress_dashboard/progress_dashboard.js",
            "construction_progress/static/src/components/progress_dashboard/progress_dashboard.xml",
            # 時程橫條（甘特圖）共用元件：多工程時程、進度表橫條、契約工項施工時程共用
            "construction_progress/static/src/components/timeline_chart/timeline_chart.scss",
            "construction_progress/static/src/components/timeline_chart/timeline_utils.js",
            "construction_progress/static/src/components/timeline_chart/timeline_chart.js",
            "construction_progress/static/src/components/timeline_chart/timeline_chart.xml",
            # 契約工項施工時程（甘特圖第三段）
            "construction_progress/static/src/components/task_schedule/task_schedule.scss",
            "construction_progress/static/src/components/task_schedule/task_schedule.js",
            "construction_progress/static/src/components/task_schedule/task_schedule.xml",
        ],
    },
    "installable": True,
    "auto_install": False,
    "application": False,
    "sequence": 20,
}
