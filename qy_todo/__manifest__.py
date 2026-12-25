# -*- coding: utf-8 -*-
{
    'name': '待辦與行事曆（行事曆、延期、工時、週報）',
    'version': '18.0.1.10.5',
    'category': 'Productivity',
    'summary': '行事曆、待辦事項兩個入口：行事曆上看得到自己的待辦，日／週／月切換時右側清單跟著變',
    'description': """
把任務、商機、會議等各處排出來的待辦（mail.activity）和會議收在一起：主選單兩個入口「行事曆」「待辦事項」
（1.2.0～1.8.0 是一個入口「待辦與行事曆」；1.9.0 使用者要拆開，只拆入口，兩邊的畫面都沒有拿掉東西）。

* 1.9.0 入口拆成兩個：「行事曆」（行事曆、設定）排前面，「待辦事項」（待辦事項、我的週報、完成紀錄、管理）排後面
* 1.10.0 逾期罰款（1209 會議老闆交辦）：「待辦事項」清單分三區——即將逾期（今天起 7 天內）、已逾期、之後；
  每筆待辦可填「罰款依據」：定額（法規或契約寫死一天罰多少）手填每日罰款，有公式的由別的模組算
  （照契約金額算見 qy_todo_office）。同一區裡罰得多的排前面，已逾期的看累計罰款（逾期天數 × 每日罰款）。
  到期狀況跟今天有關，排程每小時重算一次
* 1.10.1 罰款的用詞改口語（使用者 12-21：像他跟老闆講話那樣）：罰款依據→怎麼罰（不會罰／一天罰固定金額）、
  每日罰款→一天罰多少、累計罰款→已經被罰、罰款條款→依據哪一條、篩選「有罰款」→會被罰的。只改畫面上的字
* 1.10.2 即將逾期要看得到「逾期就罰」（使用者 12-21：還有救的比已經被罰的重要）：「待辦事項」清單的
  即將逾期（7 天內）整列標紅，多一欄「逾期就罰」＝一過期就一天罰多少；區標題列的合計不顯示 0
* 1.10.3 用詞改回契約的說法（1223 會議老闆：字眼「弄的專業一點」；使用者 12-24：「改專業」）：怎麼罰→違約金計算方式
  （不計違約金／每日定額）、一天罰多少→每日違約金、已經被罰→累計違約金、逾期就罰→逾期每日計罰、依據哪一條→依據條款、
  篩選「會被罰的」→有違約金。只改畫面上的字，算法與排序不變
* 1.10.4 舊資料庫的排程名稱也跟著改成「累計違約金」（排程資料是 noupdate，升級不會自己改）
* 1.10.5 已完成的待辦，逾期天數與違約金停在完成那時的數字：之後改工程的契約條款不會重算；重新開啟才再算

* 行事曆：原生日曆畫面，日／週／月／年用它自己的切換；除了會議也畫出自己的待辦（從計畫日到截止日），可開關
* 右側欄最上面「我的待辦」：逾期的排最前，再來是畫面正在看的那一段（小標寫出實際範圍）
* 月檢視：電腦滾滑鼠滾輪、手機上下滑換月份（1.6.0 起所有日曆都有，不只行事曆）
* 1.7.0：行事曆的抬頭從「會議」改成「行事曆」；「新增」變成下拉，可選行程或待辦（開了待辦圖層的日曆都有）
* 1.7.0：待辦可選填「時間」與「到時間通知」——有填時間的排在行事曆那個時段，時間到了通知負責人
  （畫面跳提示＋收件匣，排程每 5 分鐘看一次）
* 1.7.0：日曆右上角切換鈕多一個「活動」（時鐘圖示），列出指派給自己的全部活動；
  自己註冊的檢視類型 qy_activities，別的模組的日曆要用見 models/ir_ui_view.py
* 1.8.0 行事曆互通：開了待辦圖層的日曆也畫出「別張行事曆的東西」（來源登記表
  static/src/calendar_overlay/calendar_sources.js）。本模組登記原生日曆的會議（畫到別張日曆上叫「行程」，
  只畫自己有參加的）；工程行事曆的事項由 qy_todo_office 登記。工具列每個來源一顆開關；
  畫進來的不能拖曳，點了跳它自己的表單視窗。用標準的 search_read 讀（照看的人的權限），沒有新的伺服器方法與欄位
* 「我的待辦」那一組（右側清單、橫條與開關、右側欄拖寬）1.6.0 起做成圖層，掛在所有日曆共用的類別上，
  登記過的日曆才開（static/src/calendar_overlay/layer_registry.js）；本模組登記原生日曆，
  別張日曆由別的模組登記（工程行事曆見 qy_todo_office）
* 待辦事項：自己的待辦一頁列完（可篩逾期、今天到期、緊急，直接按完成或延期）；
  右上角可切清單／看板／日曆，看板上方可再切「依緊急程度｜天｜週｜月」（天／週／月＝看的範圍），
  日曆用原生的日／週／月／年
* 原生「日曆」「待辦事項」兩個圖示收起來（模組與資料都還在），由上面兩個入口取代
* 原生待辦事項（個人便條）1.4.0 起併進待辦：升級時把沒做完的搬成待辦、原本那筆封存；
  Alt+Shift+T「Add a To-Do」改開我們的新增待辦
* 獨立待辦：不屬於任何文件的待辦，掛在每人一筆的「個人待辦收件匣」上（不再借用私人任務）
* 延期（留次數）、完成（可順手登記工時）、取消（要寫原因）
* 排程紀錄：排入、改排、延期、退回等待，計畫日期每變一次記一筆
* 完成紀錄：不管活動類型有沒有設「保留已完成」，完成的待辦都查得到
* 週報：本週計畫快照、完成率、計畫外完成的項目
* 週看板、月看板（1.4.0 拿掉選單；1.5.0 起從「待辦事項」的看板切換進去）
""",
    'author': 'QYTech',
    'license': 'LGPL-3',
    'depends': ['mail', 'project', 'hr_timesheet', 'calendar', 'project_todo'],
    'data': [
        'security/qy_todo_security.xml',
        'security/ir.model.access.csv',
        'data/activity_type.xml',
        'data/cron.xml',
        'wizard/wizard_views.xml',
        'views/mail_activity_views.xml',
        'views/qy_todo_log_views.xml',
        'views/qy_weekly_report_views.xml',
        'views/menus.xml',
        # 要排在 views/mail_activity_views.xml 後面：改原生日曆的動作（抬頭、切換鈕加「活動」）
        'data/calendar_action.xml',
    ],
    'post_init_hook': '_qy_todo_post_init',
    'uninstall_hook': '_qy_todo_uninstall',
    'assets': {
        'web.assets_backend': [
            # 「待辦事項」清單（依到期狀況分區）：區標題列的合計不顯示 0（1.10.2）
            'qy_todo/static/src/due_list/due_list.js',
            # Alt+Shift+T「Add a To-Do」改開我們的新增待辦（要排在原生待辦事項的同名 patch 後面）
            'qy_todo/static/src/activity_menu/activity_menu_patch.js',
            # 「待辦事項」幾種看板的切換（緊急程度、天、週、月看板都用，所以排在它們前面）
            'qy_todo/static/src/board_switch/board_switch.js',
            'qy_todo/static/src/board_switch/board_switch.xml',
            'qy_todo/static/src/week_board/week_search_model.js',
            'qy_todo/static/src/week_board/week_board_controller.js',
            'qy_todo/static/src/week_board/week_board_controller.xml',
            'qy_todo/static/src/week_board/week_board_header.js',
            'qy_todo/static/src/week_board/week_board_header.xml',
            'qy_todo/static/src/week_board/week_board_view.js',
            'qy_todo/static/src/week_board/week_board.scss',
            # 天看板（只看一天；搜尋模型、controller、欄頭都接在週看板上，所以排在週看板後面）
            'qy_todo/static/src/day_board/day_search_model.js',
            'qy_todo/static/src/day_board/day_board_controller.js',
            'qy_todo/static/src/day_board/day_board.xml',
            'qy_todo/static/src/day_board/day_board_view.js',
            # 緊急程度看板（「待辦事項」選單預設的看板；樣式寫在 week_board.scss）
            'qy_todo/static/src/urgency_board/urgency_board.js',
            'qy_todo/static/src/urgency_board/urgency_board.xml',
            # 月看板（欄頭的工時合計沿用週看板的元件，所以排在週看板後面）
            'qy_todo/static/src/month_board/month_search_model.js',
            'qy_todo/static/src/month_board/month_board_controller.js',
            'qy_todo/static/src/month_board/month_board_header.js',
            'qy_todo/static/src/month_board/month_board.xml',
            'qy_todo/static/src/month_board/month_board_view.js',
            # 待辦日曆（「待辦事項」「待辦總覽」的日曆）：只多一個外框 class，樣式在 todo_overlay.scss
            'qy_todo/static/src/todo_calendar/todo_calendar_view.js',
            # 日曆上的「我的待辦」圖層（掛在所有日曆共用的類別上，登記過的日曆才開）＋所有日曆的滾輪換月
            'qy_todo/static/src/calendar_overlay/layer_registry.js',
            # 行事曆互通（1.8.0）：別張行事曆的東西也畫進來——來源登記表
            'qy_todo/static/src/calendar_overlay/calendar_sources.js',
            'qy_todo/static/src/calendar_overlay/todo_overlay_model.js',
            'qy_todo/static/src/calendar_overlay/todo_overlay_renderer.js',
            'qy_todo/static/src/calendar_overlay/todo_panel.js',
            'qy_todo/static/src/calendar_overlay/todo_panel.xml',
            'qy_todo/static/src/calendar_overlay/sidebar_resizer.js',
            'qy_todo/static/src/calendar_overlay/month_scroll.js',
            'qy_todo/static/src/calendar_overlay/todo_overlay_controller.js',
            'qy_todo/static/src/calendar_overlay/todo_overlay_controller.xml',
            'qy_todo/static/src/calendar_overlay/todo_mobile_bar.xml',
            'qy_todo/static/src/calendar_overlay/todo_overlay.scss',
            # 「活動」檢視（日曆右上角切換鈕的時鐘圖示）：列出指派給自己的全部活動
            'qy_todo/static/src/activities_view/activities_view.js',
            'qy_todo/static/src/activities_view/activities_view.xml',
        ],
    },
    'application': True,
    'installable': True,
}
