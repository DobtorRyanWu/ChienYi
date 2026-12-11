{
    "name": "工程監造系統 - 控台（站台健康＋工程總覽快照）",
    "version": "18.0.1.5.0",
    "category": "Construction/Supervision",
    "summary": "千溢控台：各站健康燈號、模組版本對照、各監造公司庫的工程總覽快照（正式站只裝在千溢自己的庫 qy）",
    "description": """
控台（工程總覽快照）
====================

規格：odoo18-docker/docs/architecture/dashboard/實作合約_v2.md §8.3；命名沿用
docs/architecture/console/控台設計_多租戶集中管理.md 第四節。

* console.tenant：租戶（庫名、網址、資料時間、上次成功、上次失敗與原因）
* console.tenant.project：各租戶 dash_console_overview()（§8.1）的工程總覽列，唯讀
* replace_snapshot()：拉資料程式（tools/console_agent/pull_overview.py）在一個交易裡整批替換；
  伺服器端再檢查一次筆數（≠ project_count、或從大於 0 變成 0 → 拒寫、記失敗、舊快照保留）

console.server、console.job、主機代理白名單留給控台專案本身（不在本模組）。

站台健康（2026-12-10，18.0.1.1.0；主機訊號 18.0.1.2.0）
------------------------------------------------------------
每個客戶站一列：一顆總燈（取最嚴重的那一顆）＋九顆小燈——網頁（登入頁有沒有回應）、版本（庫裡跟線上程式
不一樣的模組數）、資料（工程數字有沒有拉到）、金鑰（拉資料用的金鑰還剩幾天）、工程（沒寫日誌、逾期缺失、
檢驗待補）、備份（最近一份是多久以前）、憑證（網址的憑證還剩幾天）、排程（有沒有該跑沒跑的）、
錯誤（量測前 24 小時 odoo.log 的錯誤、有設外寄伺服器的站寄信失敗）；站名旁是庫的大小。最前面是「主機」：
磁碟（最滿的掛載點）、資料庫（各庫合計）。點小燈看那一站那一類的明細。

首頁（18.0.1.3.0）同一份燈號有三種長相，控制列右邊的切換鈕換：檢查表（一站一列、打 ○△×／、蓋判定章）、
待處理（異常、注意分組列出）、站卡（一站一張卡、九格）；第四顆鈕開原本的清單。記住上次看哪一種（存在瀏覽器）。
資料一次從 console.site.get_board() 拿（照看的人自己的權限讀）。

時間軸（18.0.1.4.0）：replace_health() 同一個交易裡寫每站每天一筆（console.site.day，同一天重跑就蓋掉），
畫面上黃、紅燈旁寫「第 N 天」（連續幾天有狀況，中間沒量到就斷）、庫大小旁寫近 7 天長多少（主機看 30 天）；
回傳的 new_red 是今天新變紅的格子（拉資料程式拿去發 Discord；第一天、補寫過去、同一天重跑都不重複）。
「換版紀錄」頁跟同一站上一個有量到的那天比模組版號：每站現在落後幾個、從哪天起；近 60 天每天換了什麼。
新紅燈也在站內「小控台」頻道由 OdooBot 說一聲（只有控台檢視群組的人看得到、自動加入；不寄 email）。

客戶使用度與每週摘要（18.0.1.5.0）：客戶站的 dash_console_usage()（construction_company_dashboard）只回數字——
近 7 天有在用的人（登入或建過日誌／照片／自主檢查／缺失／留言；千溢的管理員、代操作員、控台讀取帳號不算）、
日誌填寫率（施工中工程昨天往前 7 天的工作天）、上傳照片；拉資料程式拉完工程總覽後用 replace_usage() 寫進來
（console.tenant 的使用度欄位＋console.tenant.usage.day 每天一筆）。「客戶使用度」頁一站一列，跟上週比、近 4 週折線。
「每週摘要」頁＝QWeb 報表（網頁；列印＝同一份模板的 A4 PDF）；weekly_digest_text() 給 NAS 每週一 08:30 發 Discord。

* 資料全部由正式站主機自己量：量測程式（tools/console_agent/nas/console_measure.py）每天量一次，
  拉資料程式（tools/console_agent/pull_health.py）判好燈號，用 replace_health() 整批寫進來
* console.health.source：量測來源（量測時間、上次成功、上次失敗與原因；「控台 › 量測狀態」）
* console.site／console.site.light／console.site.finding：站台、燈號、明細
* console.module.version：模組版本對照（一個模組一列：線上程式｜各站庫裡），庫沒升級的格子標紅
* console.site.day：每站每天一筆（燈號、庫大小、模組版號、落後的模組），所有帳號唯讀
* console.tenant.usage.day：每個租戶每天的使用度，所有帳號唯讀
* 規矩與 replace_snapshot() 相同：先整批檢查（每站該有的燈要齊全：站台九類、主機兩類），不合格舊資料不動；
  所有帳號對這幾張表唯讀；超過 26 小時沒有新的量測，整列變灰

裝在哪裡
--------
* 正式站：只裝在千溢自己的庫 **qy**（2026-11-17 決定；控台與租戶同在一個共用容器，沒有另開控台庫）。
  **不要**裝進客戶的庫（jt、th、hj、songyuan1）與開新站用的範本庫 golden。
  換版工具 tools/qytech_deploy/qd.py 的 INSTALL_SCOPE 也只准 qy。
* 本機預覽：/mnt/d/work/console-odoo（8073，庫名 console）。
* 拉資料：NAS 上每天 18:30 由 tools/console_agent/nas/console_pull.sh 啟動，走 Odoo 容器的內網位址
  （--via）＋ Host 標頭選庫，不經公網。部署設計見 docs/architecture/console/小控台_NAS部署設計.md。
    """,
    "author": "Engineering Supervision System",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail"],     # mail：站內「小控台」頻道（18.0.1.4.0；qy 經儀表板早就裝了）
    "data": [
        "security/groups.xml",
        "security/ir.model.access.csv",
        "views/console_views.xml",
        "data/console_health_data.xml",
        "data/console_channel_data.xml",
        "views/console_health_views.xml",
        "report/console_weekly_report.xml",
        "views/console_usage_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "construction_console/static/src/css/console_health.css",
            "construction_console/static/src/board/site_health_board.js",
            "construction_console/static/src/board/site_health_board.xml",
            "construction_console/static/src/board/site_health_board.scss",
            "construction_console/static/src/history/version_history.js",
            "construction_console/static/src/history/version_history.xml",
            "construction_console/static/src/history/version_history.scss",
            "construction_console/static/src/usage/usage_board.js",
            "construction_console/static/src/usage/usage_board.xml",
            "construction_console/static/src/usage/usage_board.scss",
        ],
    },
    "installable": True,
    "application": True,
}
