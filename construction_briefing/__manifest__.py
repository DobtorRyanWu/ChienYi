# -*- coding: utf-8 -*-
{
    'name': '查核簡報產出',
    # 0.1.0（2026-12-21，雛形）：1209 會議老闆交辦「我直接按一個輸出，他就會…簡報出來」「每個元件都是要可以被編輯的」。
    #        拿公司自己的簡報（pptx）當底版：文字寫 {{代號}}、表格命名 table:名稱、圖表命名 chart:名稱，
    #        工程表單按「產出查核簡報」→ 選底版與資料截止日 → 下載 pptx（文字、表格、圖表都是 PowerPoint 原生元件）。
    #        這一版做通三種內容各一章：文字（工程基本資料、工期、進度）、表（材料設備送審管制表，放不下自動加頁）、
    #        圖（缺失依類別：職安／環境／施工）。照片換圖、其餘章節還沒做。只給系統管理員（工程管理者）。
    # 0.2.0（2026-12-21）：使用者核可開給代操作員與公司員工（兩個一起開；按鈕、存取權、伺服器端三層）。底版照舊只有系統管理員
    #        能上傳與修改，這兩種帳號只能選來用。資料都用按的人自己的權限讀：權限開關表關掉「查」的功能有一項讀不到就不出檔。
    #        產出的檔改放在產出視窗自己的紀錄上、只有按的人下載得到（0.1.0 掛在工程上，能看工程的人都拿得到）。
    # 0.3.0（2026-12-21，第二版；使用者：「先全部做完我再一次修改」）：多幾章——基本資料加「已估驗」（累計估驗金額占契約金額）、
    #        工作項目表、進度曲線（原生折線圖）、施工照片（photo:名稱 的方框換成照片，放不下自動加頁）、計畫書送審管制總表、
    #        施工自主檢查統計表、材料檢(試)驗統計表、降雨天數表。材料設備送審「已送」的算法改成「有送審日期，或已經有審查日期／
    #        審查結果」（核定不會再比已送多）。新讀的資料（計畫書、檢試驗、照片、估驗、契約工項、自主檢查）一樣列進
    #        「權限開關表上有一項不能看就整份不出」。
    # 0.5.1（2026-12-22，上正式站前審查的兩個低風險，使用者說「修正」）：伺服器少了 python-pptx 時模組照樣載入
    #        （原本一載入就 ImportError，共用容器的每個站都起不來），只有讀底版與產出簡報報錯；
    #        照片 JPEG 解碼時就縮小、其他格式解開後超過 2,500 萬像素就跳過（原本 9000×9000 一張多吃約 300 MB）。
    # 0.5.2（2026-12-23，正式站中正橋產出的檔 PowerPoint 打不開）：前面有沒資料的投影片不出、後面照片或表格又要加頁時，
    #        加的那一頁會跟還在的某一張同檔名。存檔前照播放順序重新編號，並檢查沒有重複的檔名（有就報錯、不出壞檔）。
    # 0.5.3（2026-12-23，正式站中正橋、八里的「工作項目與契約金額」合計是契約金額的兩倍）：標單表尾的「總價(總計)」
    #        （匯入時已標「不計入契約金額」）不再列進工作項目表，合計與占比跟著對。
    # 0.6.0（2026-12-24，1223 會議老闆交辦兩項）：
    #        ① 統計圖表可以直接放進簡報（「可以直接拖進查核簡報的話，那其實就會很棒」）：公司儀表板「統計圖表」頁選一個工程、
    #        按「放進查核簡報」，產出時多一張——PowerPoint 的原生圖表（圓餅旁邊是沒有框線的表），改得了；數字在產出那一刻重算，
    #        算到資料截止日為止。底版可以自己畫 extra:chart 那一張，沒有就照底版現有的圖表頁做一張（已經上傳的底版不用重做）。
    #        ② 底版分業主（「新北的表達跟台北不一樣，到時候也是要換一個轉換而已」）：底版多一欄「適用業主」，
    #        產出時自動帶業主對得上的那一份；選了別的業主的會提醒。沒填的跟以前一樣，哪個業主都能用。
    'version': '18.0.0.6.0',
    'category': 'Construction',
    'summary': '拿公司自己的簡報當底版，一鍵把工程資料填進去（產出後每個元件都還能在 PowerPoint 裡改）',
    'author': 'Engineering Supervision System',
    'license': 'LGPL-3',
    # 資料一律用現成的：工期與進度（construction_company_dashboard 的 _dash_workday_values、_dash_progress_on）、
    # 缺失統計的條件（同模組 dashboard_charts）、送審管制表（construction_template 的 mappings/review_control）。
    # 0.3.0 用到的檢試驗、照片、估驗、自主檢查都由 construction_template 的依賴帶進來（test、payment、quality → photo）
    'depends': [
        'construction_company_dashboard',
        'construction_template',
        'construction_review',
    ],
    # python-pptx 只宣告在這個模組：沒裝套件的站只是這個模組裝不起來，不會拖垮既有模組的升級
    'external_dependencies': {
        'python': ['python-pptx'],
    },
    'data': [
        'security/ir.model.access.csv',
        'security/briefing_security.xml',
        'wizard/briefing_export_wizard_views.xml',
        'views/briefing_template_views.xml',
        'views/project_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            # 統計圖表頁多一顆「放進查核簡報」（patch construction_company_dashboard 的 charts.js，它的資源先載入）
            'construction_briefing/static/src/charts_briefing/charts_briefing.js',
            'construction_briefing/static/src/charts_briefing/charts_briefing.xml',
        ],
    },
    'installable': True,
    'application': False,
}
