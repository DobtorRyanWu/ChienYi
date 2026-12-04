# -*- coding: utf-8 -*-
{
    'name': '工程監造系統 - 契約變更管理',
    # 1.1.0: 契約工項清單注入的「變更紀錄」欄改為預設隱藏，配合
    #        construction_supervision_base 18.0.5.1.0 把顯示欄位定為 7 欄
    # 2.3.2: 前台三個角色（老闆／主管／現場）的 ORM 寫入權收回（ir.model.access.csv 改 1,0,0,0）。前台頁面一律走 sudo＋controller 守衛寫入，不受影響；營造廠帳號不能再繞過前台直接打 RPC 改資料
    # 2.3.3: 前台成員讀取規則補到掛在工程底下的業務資料（老闆另加公司範圍）：原本前台讀得到、沒有任何前台規則，非成員經 RPC 讀得到別案：契約變更與明細
    'version': '18.0.2.9.1',  # 2.9.1（2026-12-04，同事回報幣別用新台幣測試會錯）：①測試 test_contract_amount_rules_20261202 的 test_6_migration 情形 a 期待值改成照工程幣別進位（新台幣 rounding 1 存成整數，原本寫死 14,019,487.28，在新台幣的庫會失敗）；②migrations/18.0.2.9.0/end-migrate.py 的 M1 目標值改照工程幣別進位（原本留 2 位小數：新台幣下寫進去被進位成整數，再跑一次又判成不同、又列成「有改」，跑第二次不會停）。還沒升 2.9.0 的庫照舊跑這支 migration；已經是 2.9.0 的庫不會重跑。沒有資料庫欄位異動。 2.9.0（2026-12-02，使用者定案契約金額規則 R1～R7，要搭配 construction_supervision_base 6.15.0）：有已套用的契約變更單 → 工程契約金額＝原始契約金額＋歷次已套用變更單的本次變更金額（R4，覆寫 _compute_contract_amount；工項合計不再拿來算）；套用第一張變更單時記下套用前的契約金額當原始契約金額、之後固定（R3）；本次變更金額拆成只看這一張的 compute：一般式跟以前算出來的相同（頂層彙總明細新－原，沒有頂層明細＝發包工程費調整），預約式只算發包工程費調整（R5，工項照樣可新增、改單價）；變更前＝已套用：原始＋前面已套用的本次合計／還沒套用：工程現在的契約金額，變更後＝變更前＋本次（S4，_adjustment_before 拿掉）；工程表單原始契約金額唯讀、有已套用變更單之後契約金額與「手動輸入」唯讀（新增不存資料庫的 contract_amount_locked 給畫面用）；精靈新增頂層項次：預約式只說明「預約式工項不影響契約金額」、不用確認；拿掉精靈寫變更單 original_contract_amount 的死碼、工程的 _onchange_contract_amount 與 action_set_original_values。migration 18.0.2.9.0：原始契約金額照通用規則重設（M1，手動輸入又有已套用變更單的不改、列出）、全部重算（M2，走 ORM）、預約式舊頂層彙總列補調整（M3），逐筆寫進 log。沒有資料表、資料庫欄位異動。 2.8.0（2026-11-22，鈺鈞補列、使用者決定，清單 CC-10）：「修改」的既有工項可以在變更明細上改名稱（原本唯讀；單位本來就能改），套用變更時把改過的名稱、單位寫回工項，並在變更單討論區記下「舊 → 新」。
    #        2.7.0（2026-11-20 回復原版 5/6）：變更明細的新數量、新單價可以是負數。 2.6.0（2026-11-20）：同一工程同一時間只能有一張還沒套用、也沒駁回的變更單（建立、改工程、退回草稿都檢查）；新增工項（不是新群組）單位必填、一般工項新單價不能是 0（整包項、稅什費例外，數量照舊可為 0）；已有施工日誌完成數量或估驗數量、金額的工項不能選「刪除」，請改用「歸零」。 2.5.0（2026-11-16）：變更單的「變更前／變更後契約金額」兩處修正——(a) 已套用的單，「之前的調整」改成排在它前面（變更編號較小）、已套用的變更單的調整金額加總（以前用工程今天的累計調整、只扣自己這一張 → 前面那張被算進後面才發生的調整；正式站 112-07-AEG 第 1 次 14,920,000 顯示成 18,420,000）；還沒套用的單照舊用工程現在的累計調整。(b) 套用時，單上一列頂層明細都沒有（只調上限、或只有葉項）→ 模組自己補「壹 發包工程費」那一列（原＝套用前、新＝套用後＋本次調整）；匯入工具補這一列前會先查有沒有，有就跳過，所以照現在鎖住的工具匯入就對（以前工具補的不含調整 → 112-07 第 2 次 +3,500,000 顯示成 0）。附 migrations/18.0.2.5.0 重算全部變更單的四個金額（stored compute，-u 不會自己重算）。另：0445a91f（2026-11-16）改了 security/security.xml 的前台成員讀取規則（排除未開始／終止的工程）、當時沒升版號，從 2.4.1 升上來的庫在 2.5.0 一起帶到。  2.4.1（2026-11-11，S3 fix1）：公司規則檔頭註解收成一份（說明在 construction_supervision_base/security/company_rules.xml），規則本體不變；有工程的變更單（明細）不能改成工程空白由 construction_supervision_base 擋。 2.4.0（2026-11-11，S3）：變更單與明細補全域公司規則（security/company_rules.xml；原本的「公司隔離」是 Internal User 群組規則，被「工程後台使用者 (1=1)」OR 掉）；工程空白的草稿與其明細只給建立者。  # 2.3.0: 父工項改選：廢掉 parent_ref（fields.Reference 沒有 domain，下拉會跑出別的工程甚至 Odoo demo 的工項），改成 parent_kind 三選（原契約已有的彙總項／本次變更新增的彙總項／無父項（頂層項次））＋兩個限本工程的挑選欄；新增頂層項次且計入契約金額時要明確確認並顯示金額變化；wizard line 的 parent_task_id 補上工程 domain。 2.2.0: XLSX 匯入兩項修正——(a) 金額核對報告的「系統」值改讀 wizard_line.new_amount（原本重用 F1-C 的模擬器，它沒有比例項分支，報告會憑空少算一整筆稅什費）；(b) 在契約樹裡找不到父工項的章節列（政府表尾的「總計／總價／合計」）一律送進待裁決頁籤，並依「找不到父項＋位置在最後＋底下無子項」預勾「不計入契約金額」——這種列沒有父項，套用後是第二個頂層工項，會直接墊高契約金額。 2.1.0: 修正整包費用項／比例項明細列的「原金額」失真——原本是即時鏡射 task.planned_amount，而套用變更正是去改 planned_amount，套用完成當下原金額就變成新金額、「追加」顯示 0（磺港溪 111-22-AEF 自主品管費、稅什費兩列）。改以明細列自己的「原數量 × 原單價」（qty=1 × 變更前契約金額）為真相載體：精靈建立明細與 _onchange_task_id 都會寫進去，action_apply 再以 _freeze_lump_original_prices() 做最後一道保險；「單價增減」對這兩種列一律歸 0。附 migrations/18.0.2.1.0 重算既有資料（原單價本來就有值者自動修好）。 2.0.0: 整包費用項（自主品管費等）的契約變更改填「新金額」——套用時寫回 xml_amount 而非 unit_price，不再污染單價欄害下游通報單的手填金額閘門被關掉；歸零時一併把 xml_amount 歸零（原本只改數量，對整包項等於沒作用）；新增整包項會帶 is_lump_sum 與 xml_amount（原本永遠 0 元）；明細列的「原金額」對整包項改讀工項契約金額；工項列表加「比例 (%)」「比例基數」兩欄（optional）。 1.3.1: 工程案件表單的 change_limit_exempt 宣告移出它所控制的 group，比照同檔 change_order_count 的既有寫法。 1.3.0: 採購法 50% 管制新增豁免路徑（機關改依其他法源核准變更時使用）——勾選即必填緣由，核定後本工程之後的變更一律沿用並註明由第幾次啟用，被沿用時不得取消。 1.2.0: 發包工程費調整金額（工項不動的契約金額追加/追減，會落到頂層彙總明細）、採購法第 22 條 50% 累計變更管制、預備單價項目不計入契約金額。
    'category': 'Construction/Supervision',
    'summary': '工程契約變更單管理 (參考 OCA project_version 設計)',
    'description': """
工程監造系統 - 契約變更管理
============================

此模組提供工程契約變更追蹤與管理功能：

主要功能
--------
* 契約變更單 (contract.change.order)
* 變更明細 (contract.change.order.line)
* 支援金額/數量/工期變更追蹤
* 工項新增、修改、刪除變更類型
* 自動更新專案契約資訊

狀態流程
--------
* draft (草稿) -> submitted (已提送)
* submitted -> reviewing (審查中)
* reviewing -> approved (已核定) / rejected (已駁回)
* approved -> applied (已套用)

技術特點
--------
* 參考 OCA project_version 設計模式
* 完整的變更金額與比率計算
* 自動套用變更至工項與專案
* 累計變更追蹤
    """,
    'author': 'Engineering Supervision System',
    'website': '',
    'license': 'LGPL-3',
    'depends': [
        'mail',  # 關鍵！支援 Chatter 功能
        'construction_supervision_base',
    ],
    # openpyxl ← pip openpyxl（契約變更 XLSX 匯入精靈解析用）
    'external_dependencies': {
        'python': ['openpyxl'],
    },
    'data': [
        # Security
        # 注意：ir.model.access.csv 必須先載入，才能刪除舊群組
        'security/ir.model.access.csv',
        'security/security.xml',
        'security/company_rules.xml',  # 全域公司隔離（S3）
        # Data
        'data/ir_sequence_data.xml',
        # Views
        'views/contract_change_order_views.xml',
        'views/contract_change_wizard_views.xml',
        'views/contract_change_file_import_wizard_views.xml',
        'views/project_task_views.xml',
        'views/menu.xml',
    ],
    'demo': [],
    'installable': True,
    'application': False,
    'auto_install': False,
    'sequence': 15,
}
