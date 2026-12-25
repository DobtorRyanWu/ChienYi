# -*- coding: utf-8 -*-
{
    'name': '待辦圖層：工程行事曆',
    'version': '18.0.1.4.1',
    'category': 'Productivity',
    'summary': '「工程管理 > 行事曆」也有我的待辦，並和主選單的「行事曆」內容互通（工程事項、行程兩邊都看得到）',
    'description': """
把 qy_todo 的「我的待辦」圖層接到 construction_office 的工程行事曆（construction.calendar.event）：

* 右側欄最上面多「我的待辦」清單，原本的「期限待辦」表接在它下面
* 格子裡畫出自己的待辦（虛線框），抬頭有開關
* 格子與右側欄中間有分隔條，可拖曳調寬
* 1.1.0：工具列多一顆「新增」下拉（工程事項／待辦）；右上角切換鈕多一個「活動」（指派給自己的全部活動）
* 1.2.0 行事曆互通：把工程事項登記成「來源」——主選單的「行事曆」也畫出工程事項（顏色照燈號），
  工程行事曆也畫出自己的行程（qy_todo 登記的會議來源）；工具列各有一顆開關，點一筆跳它自己的表單視窗

* 1.3.0 逾期罰款「照契約金額算」：待辦的罰款依據多這一種，每日罰款＝工程的契約金額 × 每日比率
  （工程表單「契約資訊」多一欄「逾期違約金每日比率（‰）」，預設千分之一）；累計罰款以契約金額兩成為上限。
  只能掛自己讀得到的工程（由 construction_supervision_base 既有的關聯欄位守衛擋）
* 1.3.1 罰款的用詞改口語（跟 qy_todo 1.10.1 一起）：選項改成「照契約金額的千分之幾罰（自動算）」、
  工程表單那一欄改成「逾期一天罰契約金額的千分之幾」。只改畫面上的字
* 1.4.0 照每本契約計罰（1223 會議老闆：「每個不一樣」、要看契約的罰則；使用者 12-24：「罰款金額查契約」）：
  工程表單「契約資訊」多「逾期違約金上限（契約價金 %）」與「逾期違約金條款」——原本上限寫死兩成，
  但八里契約寫 10%，會多算；沒填的維持 20%。用詞跟 qy_todo 1.10.3 一起改成契約的說法
* 1.4.1 上限填 0（沒有上限）、每日比率高過 100‰ 時跳提醒，只提醒不擋；已完成的待辦不跟著契約條款重算

工程行事曆原本的東西（期限待辦表、燈號顏色、權責人篩選、拖曳改時間）都不變。
帳號叫不到待辦資料時（公司儀表板的方法閘門擋後台唯讀帳號）整組不顯示，也不跳錯誤。

為什麼另開一個模組：qy_todo 只依賴 Odoo 核心；construction_office 在 addons（另一個 repo），
不能寫到 qy 的東西。兩個都裝了才會自動安裝。Python 模型只有逾期違約金（models/）；
data/ 只把「活動」檢視加到工程行事曆的動作上（改資料庫紀錄，不改 construction_office 的檔案）。
""",
    'author': 'QYTech',
    'license': 'LGPL-3',
    'depends': ['qy_todo', 'construction_office'],
    'data': [
        'data/office_calendar_action.xml',
        'views/penalty_views.xml',
    ],
    'uninstall_hook': '_qy_todo_office_uninstall',
    'assets': {
        'web.assets_backend': [
            'qy_todo_office/static/src/office_todo_layer.js',
            'qy_todo_office/static/src/office_todo_layer.xml',
        ],
    },
    'auto_install': True,
    'installable': True,
}
