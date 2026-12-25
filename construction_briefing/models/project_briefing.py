# -*- coding: utf-8 -*-
"""查核簡報要填進底版的資料。

數字一律用現成的算法，這裡只整理成底版要的「代號 → 字」「表 → 列」「圖 → 類別與數值」：

* 工期：construction_company_dashboard 的 ``_dash_workday_values``（與儀表板「第幾／共幾工作天」同一份）
* 進度：同模組的 ``_dash_progress_on``（與儀表板、進度報告同一份）
* 材料設備送審管制表：construction_template 的 ``mappings/review_control``（與印出來的管制總表同一份）
* 缺失依類別：同儀表板統計圖表的條件（``_dash_chart_domain``＋``_dash_chart_counts``，一般式＋預約式合併），
  只是分組從「狀態」換成「缺失類別」。類別收成查核簡報慣用的三類：職安／環境／施工。

0.3.0（2026-12-21）加的幾章也一樣用現成的：
* 已估驗：儀表板的累計估驗口徑（草稿以外各期的本次估驗金額），只算估驗日期到截止日為止的；占比＝÷ 契約金額（_dash_amount_percent）
* 工作項目表：契約工項第一層的契約金額、實際金額（project.task 現成的欄位；這兩個是現在的數字，不看截止日）
* 進度曲線：construction_progress 的 get_progress_chart_data（與儀表板進度曲線同一份），每個月取月底那一點
* 計畫書送審管制總表：construction_template 的 mappings/plan_control（與印出來的同一份）
* 自主檢查統計：儀表板統計圖表的 _dash_inspection_stats_rows（與下載的統計表同一份）
* 材料檢(試)驗統計：supervision.test.record 依試驗工項（material）分組數次數，一個試驗工項一列
* 降雨天數：施工日誌的上午／下午天氣
* 施工照片：supervision.photo 到截止日為止的照片，照拍攝日期平均挑幾張

0.4.0（2026-12-21，使用者：「我看到的內容看起來不是很好，至少是無法上臺報告」）改成上台用的排法，比照原本那份查核簡報：
一個主題一張、標題下一行大字結論、表格只放摘錄（逐筆的看管制總表）、能畫圖的畫圖。多給這幾樣（都是從上面同一批資料整理的）：
* 工程基本資料表（basics）：有填的才列，沒填的那一列不出
* 封面：單位（cover.party1～4，有填的才列；橫排三欄用 cover.role1～3／cover.name1～3）、封面照片（image:cover，最近拍的照片裡挑一張橫的）
* 材料設備送審：狀態圖（合格／條件式通過／不合格／審查中／尚未送審）＋最近送審的幾項
* 自主檢查、材料檢(試)驗：次數最多的幾項；檢(試)驗另有結果圖（合格／不合格／待判定）
* 缺失：最近的幾件（發現日期、缺失事項、類別、限期、改善完成）
* 降雨天數：每月降雨天數圖
沒有資料的那一張由 pptx_fill 整張拿掉（不出只寫「無資料」的投影片）。

都以按按鈕的人的權限讀（不 sudo）。權限開關表上「查」被關掉的功能：跟匯出、印報表同一條規則，有一項不能看就整份不出
（_briefing_check_sources），不出「少一章」的簡報。
"""
import base64
import logging
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.construction_company_dashboard.models.dashboard_charts import (
    CHART_BAR, CHART_RADAR, EMPTY_KEY, INSPECTION_MODELS, INSPECTION_STATS_RESULT_KEYS, UNIT_PERCENT,
)
from odoo.addons.construction_company_dashboard.models.project_dashboard import (
    DEFECT_MODELS, ESTIMATE_AMOUNT_FIELD, ESTIMATE_EXCLUDED_STATES, STATUS_OK, WORKDAY_ERROR, WORKDAY_NO_CALENDAR, WORKDAY_NO_DATES,
)
from odoo.addons.construction_supervision_base.models import access_features as af
from odoo.addons.construction_template.mappings import plan_control, review_control
from odoo.addons.construction_template.utils.formatters import contractor_name, roc_date_cn

from ..utils.pptx_charts import CHART_SCHEDULE
from ..utils.pptx_fill import BriefingFillError, prepare_image
from .briefing_chart import BRIEFING_BY_KEY, SCHEDULE_DATASET

# 雷達圖至少要幾個類別（跟統計圖表頁 charts.js 的同名常數一樣，測試鎖住）
RADAR_MIN_CATEGORIES = 3

_logger = logging.getLogger(__name__)

# 誰能產出查核簡報：系統管理員（工程管理者帶這個群組）、代操作員、公司員工。
# 2026-12-21 使用者核可開給代操作員與公司員工——兩個一起開：公司儀表板鎖住「公司員工與代操作員的模型存取權、選單完全相同」
# （test_company_staff.test_same_business_access_as_operator）。底版的上傳、修改、刪除照舊只給系統管理員
# （底版要先整理成帶代號的版本才能用；開放別人上傳以前，pptx_fill 的大小檢查要先補上故意寫假大小的檔）。
SYSTEM_GROUP = 'base.group_system'
OPERATOR_GROUP = 'construction_supervision_base.group_operator'
COMPANY_STAFF_GROUP = 'construction_supervision_base.group_company_staff'
BRIEFING_STAFF_GROUPS = (OPERATOR_GROUP, COMPANY_STAFF_GROUP)
# 簡報要讀的業務資料（進度表、施工日誌、送審管制、兩種缺失單）：這些模型所屬的功能在權限開關表上「查」被關掉的人不能產出。
# 施工日誌：簡報沒有直接列日誌，但累計實際進度是日誌加總出來的（construction_progress 的 progress_calc，內部以 sudo 讀）；
# 簡報是帶得走的檔，所以從嚴——日誌不能看的人不出檔（2026-12-21 審查，有重現）
# 0.3.0 加的幾章各自讀的資料也列進來：計畫書送審、檢試驗、照片、估驗、契約工項、自主檢查（一樣是有一項不能看就整份不出）
BRIEFING_SOURCE_MODELS = (
    'progress.schedule', 'daily.log.sheet', 'supervision.review.application', 'supervision.plan.control',
    'supervision.test.record', 'supervision.photo', 'payment.estimate', 'project.task',
) + tuple(DEFECT_MODELS) + tuple(INSPECTION_MODELS)
SWITCH_MODEL = 'construction.access.switch'
EXTRA_OPEN_START = '最早'                 # 加放的統計圖沒選開始日
ROC_YEAR_OFFSET = 1911
PERCENT_DIGITS = 1                       # 與儀表板畫面相同：一位小數
WORKDAY_BAD_STATES = (WORKDAY_NO_CALENDAR, WORKDAY_NO_DATES, WORKDAY_ERROR)
NO_SCHEDULE_TEXT = '未建進度表'
EVEN_TEXT = '持平'
DEFECT_DATE_FIELD = 'found_date'         # 與儀表板「缺失改善狀態」同一個日期欄位
DEFECT_STATE_CLOSED = 'closed'
# 查核簡報的缺失三類。缺失類別（defect_category）是 safety／environment 的各自一類，其餘（材料、施工品質、尺寸、文件、其他）都算施工；
# 沒填類別的另外算一類、有才列出來（不硬塞進施工）
DEFECT_GROUP_SAFETY = 'safety'
DEFECT_GROUP_ENVIRONMENT = 'environment'
DEFECT_GROUP_CONSTRUCTION = 'construction'
DEFECT_GROUP_UNSET = 'unset'
DEFECT_GROUP_LABELS = (
    (DEFECT_GROUP_SAFETY, '職安'),
    (DEFECT_GROUP_ENVIRONMENT, '環境'),
    (DEFECT_GROUP_CONSTRUCTION, '施工'),
)
DEFECT_UNSET_LABEL = '未分類'
CHART_SERIES_LABEL = '件數'
REVIEW_APPROVED_RESULTS = ('pass', 'conditional')
TABLE_REVIEW = 'review'
TABLE_WORKS = 'works'
TABLE_MAIN_ITEMS = 'main_items'
TABLE_PLAN = 'plan'
TABLE_INSPECTION = 'inspection'
TABLE_TEST = 'test'
TABLE_RAIN = 'rain'
TABLE_BASICS = 'basics'
TABLE_REVIEW_RECENT = 'review_recent'
TABLE_INSPECTION_TOP = 'inspection_top'
TABLE_TEST_TOP = 'test_top'
TABLE_DEFECT_RECENT = 'defect_recent'
CHART_DEFECT_CATEGORY = 'defect_category'
CHART_PROGRESS_CURVE = 'progress_curve'
CHART_REVIEW_STATUS = 'review_status'
CHART_TEST_RESULT = 'test_result'
CHART_RAIN_MONTHLY = 'rain_monthly'
PHOTO_CONSTRUCTION = 'construction'
IMAGE_COVER = 'cover'
# 摘錄表放幾列：一張投影片放得下、字級還夠投影（13 級以上）的列數。逐筆完整的看各自的管制總表
EXCERPT_ROWS = 8
LUMP_SUM_UNIT = '式'
MAIN_ITEM_ROWS = 10                      # 主要工項數量表列幾項（臺北市的寫法：單位、契約數量、完成數量）
DEFECT_RECENT_ROWS = 5
DEFECT_TEXT_LIMIT = 26                   # 缺失事項超過這麼多字就截掉（整張寬的表，一列排一行）
ELLIPSIS = '…'
REVIEW_PENDING_LABEL = '審查中'
REVIEW_UNSENT_LABEL = '尚未送審'
REVIEW_RESULT_LABELS = (('pass', '合格'), ('conditional', '條件式通過'), ('fail', '不合格'))
REVIEW_STATUS_SERIES_LABEL = '項數'
TEST_RESULT_SERIES_LABEL = '次數'
TEST_RESULT_CATEGORIES = ('合格', '不合格', '待判定')
RAIN_SERIES_LABEL = '降雨天數'
DEFECT_IMPROVING_LABEL = '改善中'
DEFECT_CLOSED_LABEL = '已結案'
PHOTO_CAPTION_LIMIT = 10                 # 照片圖說超過這麼多字就截掉（同一行前面還有日期）
# 封面下方的單位：有填的才列，依序放進 cover.party1～4。系統沒有設計單位的欄位，所以不列（要放請在 PowerPoint 補）
COVER_PARTY_SLOTS = 4
COVER_PARTY_FORMAT = '%s　%s'
# 封面單位另一種排法（0.5.0）：橫排三欄、一欄一個單位（上面是角色、下面是名稱）。系統最多三個單位，
# 排進哪幾欄看有幾個：1 個放中間、2 個放左右、3 個全放——不管幾個都是對稱的，不會全擠在左邊。
COVER_COLUMN_SLOTS = 3
COVER_COLUMN_LAYOUT = {1: (2,), 2: (1, 3), 3: (1, 2, 3)}
# 封面照片：從簡報挑的那幾張施工照片裡挑。封面那一格是橫的、又要放大到整個版面寬，所以先看夠不夠寬
# （太小的圖放大會糊）；候選有好幾張時挑拍攝時間在中間的那一張——施工中段的畫面，
# 最早與最新的常常是告示牌、空地或完工後的零星照片（開發站工程 500 頭尾兩張都是告示牌）
COVER_MIN_WIDTH = 1200
EXCERPT_NAME_LIMIT = 24                  # 摘錄表裡的名稱超過這麼多字就截掉（半張寬的表，一列排兩行以內）
# 工程基本資料表的列：(標籤, 代號, 接在後面的字)。值是空白的那一列不出
BASICS_ROWS = (
    ('工程名稱', 'project.name', ''), ('契約編號', 'project.contractNo', ''), ('主辦機關', 'project.authority', ''),
    ('監造單位', 'project.supervision', ''), ('施工廠商', 'project.contractor', ''), ('工程地點', 'project.location', ''),
    ('契約金額', 'project.contractAmount', ' 元'), ('開工日期', 'project.startDate', ''),
    ('契約完工日期', 'project.endDate', ''), ('工期', 'workday.text', ''), ('進度', 'progress.text', ''),
    ('已估驗', 'estimate.text', ''), ('資料截止日', 'briefing.date', ''),
)
CONTRACT_AMOUNT_TOKEN = 'project.contractAmount'
FULL_PERCENT = 100.0
NO_ESTIMATE_TEXT = '尚無估驗'
NO_INSPECTION_TEXT = '尚無施工自主檢查紀錄（草稿不計）'
NO_CONTRACT_AMOUNT_TEXT = '未填契約金額'
ITEM_NO_SEPARATOR = '.'                  # 項次有這個字的是第二層以下（1.3.19），不列進工作項目表
TOTAL_LABEL = '合計'
PLANNED_SERIES_LABEL = '預定進度(%)'
ACTUAL_SERIES_LABEL = '實際進度(%)'
MONTH_LABEL = '%s/%02d'                  # 進度曲線的橫軸：114/03
MONTH_LABEL_CN = '%s年%s月'              # 降雨天數表：114年3月
TEST_RESULT_PASS, TEST_RESULT_FAIL = 'pass', 'fail'
TEST_NO_STANDARD_LABEL = '未指定試驗工項'
INSPECTION_RESULT_PASS = 'pass'
RAINY_WEATHERS = ('rainy', 'heavy_rain', 'typhoon')    # 上午或下午有一個是這幾種，算一個降雨天
WEATHER_FIELDS = ('weather_am', 'weather_pm')
# 施工照片：到截止日為止的照片照拍攝日期排好，平均挑這麼多張（底版一張放 6 張＝兩張投影片）。要多要少之後再調；
# 挑出來的打不開（不是圖片、檔案壞掉）就跳過，所以實際張數可能比這個少
PHOTO_LIMIT = 12
PHOTO_MIMETYPE_PREFIX = 'image/'
# 照片名稱像檔名（上傳時沒改名、舊系統轉進來的亂碼檔名）就不當圖說印出來
PHOTO_FILENAME_SUFFIXES = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.heic', '.webp', '.tif', '.tiff')

# 底版可以寫的代號（代號, 說明）。上傳底版時拿來核對：底版寫了不在這裡的代號，先提醒、產出時不出檔
BRIEFING_TOKENS = (
    ('project.name', '工程名稱'),
    ('project.code', '工程代號'),
    ('project.contractNo', '契約編號'),
    ('project.authority', '業主／主辦機關'),
    ('project.supervision', '監造單位'),
    ('project.contractor', '施工廠商'),
    ('project.location', '工程地點'),
    ('project.contractAmount', '契約金額（元，千分位）'),
    ('project.startDate', '開工日期（實際開工日，沒有就契約開工日；113年9月23日這種寫法）'),
    ('project.endDate', '契約完工日期'),
    ('briefing.date', '資料截止日（115年12月21日這種寫法）'),
    ('briefing.dateDot', '資料截止日（115.12.21 這種寫法）'),
    ('workday.text', '工期一句話：第幾／共幾工作天，剩幾工作天'),
    ('workday.elapsed', '已過工作天'),
    ('workday.total', '總工作天'),
    ('workday.remaining', '剩餘工作天'),
    ('progress.text', '進度一句話：預定 x%　實際 y%　落後 z%'),
    ('progress.planned', '累計預定進度（%）'),
    ('progress.actual', '累計實際進度（%）'),
    ('progress.gap', '進度差：落後 x%／超前 x%／持平'),
    ('estimate.text', '已估驗一句話：累計估驗 x 元，占契約金額 y%（共 n 期）'),
    ('estimate.cumAmount', '累計估驗金額（元，千分位；草稿以外、估驗日期到截止日為止）'),
    ('estimate.percent', '累計估驗占契約金額（%）'),
    ('estimate.count', '已估驗期數'),
    ('review.total', '材料設備送審：應送項數（全部申請）'),
    ('review.submitted', '材料設備送審：已送項數（有送審日期，或已經有審查日期／審查結果）'),
    ('review.approved', '材料設備送審：核定項數（審查結果合格或條件式通過）'),
    ('plan.total', '計畫書送審：應送項數（全部）'),
    ('plan.submitted', '計畫書送審：已送項數（有第一次送審日期，或已經有後面的日期）'),
    ('plan.approved', '計畫書送審：核定項數（有機關核定日期）'),
    ('works.total', '工作項目表：契約金額合計（元，千分位）'),
    ('works.doneTotal', '工作項目表：已施工金額合計（元，千分位）'),
    ('inspection.total', '自主檢查次數（不含草稿，檢查日期到截止日為止）'),
    ('inspection.pass', '自主檢查合格次數'),
    ('inspection.fail', '自主檢查不合格次數'),
    ('inspection.passRate', '自主檢查合格率（%；合格 ÷ 有判定結果的次數）'),
    ('inspection.text', '自主檢查一句話（共幾次、合格幾次、不合格幾次、合格率；還沒有紀錄時寫「尚無施工自主檢查紀錄」）'),
    ('test.total', '材料檢(試)驗次數（進場或抽樣日期到截止日為止）'),
    ('test.items', '材料檢(試)驗的試驗工項數（統計表的列數）'),
    ('test.standards', '材料檢(試)驗的試驗項目數（一個試驗工項底下可以有好幾個試驗項目）'),
    ('test.pass', '材料檢(試)驗合格次數'),
    ('test.fail', '材料檢(試)驗不合格次數'),
    ('test.pending', '材料檢(試)驗待判定次數'),
    ('rain.total', '降雨天數合計（施工日誌上午或下午是雨天、豪雨、颱風）'),
    ('rain.logDays', '有施工日誌的天數'),
    ('photo.total', '工程照片張數（拍攝日期到截止日為止）'),
    ('defect.total', '缺失件數（發現日期在截止日以前）'),
    ('defect.closed', '缺失已結案件數'),
    ('defect.open', '缺失未結案件數'),
    ('defect.safety', '職安類缺失件數'),
    ('defect.environment', '環境類缺失件數'),
    ('defect.construction', '施工類缺失件數'),
    ('review.passed', '材料設備送審：審查合格項數'),
    ('review.conditional', '材料設備送審：條件式通過項數'),
    ('review.rejected', '材料設備送審：審查不合格項數'),
    ('review.pending', '材料設備送審：審查中項數（已送、還沒有審查結果）'),
    ('review.unsent', '材料設備送審：尚未送審項數'),
    ('cover.party1', '封面單位第 1 個（主辦機關、監造單位、施工廠商裡有填的依序放；寫法：主辦機關　○○○）'),
    ('cover.party2', '封面單位第 2 個（沒有就是空白）'),
    ('cover.party3', '封面單位第 3 個'),
    ('cover.party4', '封面單位第 4 個'),
    ('cover.role1', '封面單位橫排三欄：第 1 欄的角色（主辦機關／監造單位／施工廠商；1 個單位放第 2 欄、2 個放第 1、3 欄）'),
    ('cover.name1', '封面單位橫排三欄：第 1 欄的名稱'),
    ('cover.role2', '封面單位橫排三欄：第 2 欄的角色'),
    ('cover.name2', '封面單位橫排三欄：第 2 欄的名稱'),
    ('cover.role3', '封面單位橫排三欄：第 3 欄的角色'),
    ('cover.name3', '封面單位橫排三欄：第 3 欄的名稱'),
    ('extra.title', '加放的統計圖：圖的名稱（只有 extra:chart 那一張用得到）'),
    ('extra.subtitle', '加放的統計圖：期間與合計'),
    ('page.no', '第幾張（表格放不下自動加頁時）'),
    ('page.total', '共幾張'),
    ('page.label', '頁次（只有一張時空白；兩張以上是「（1／3）」）'),
)
# 表格每一列可以寫的欄位：{{row.欄位}}。材料設備送審管制表沿用印出來那份的欄位
BRIEFING_TABLES = {
    TABLE_REVIEW: ('材料設備送審管制表', (
        ('no', '項次'), ('name', '材料(設備)名稱'), ('number', '契約詳細表項次'), ('amount', '契約數量'),
        ('isTest', '是否取樣試驗'), ('expectedReviewDate', '預定送審日期'), ('reviewDate', '實際送審日期'),
        ('finalReviewDate', '審查日期'), ('finalReviewResult', '審查結果'), ('testUnit', '試驗單位'),
        ('doneDate', '完成日期'), ('archiveNumber', '歸檔編號'), ('note', '備註'),
    )),
}
BRIEFING_TABLES.update({
    TABLE_WORKS: ('工作項目表（契約工項第一層）', (
        ('no', '項次'), ('name', '工作項目'), ('amount', '契約金額（元）'), ('weight', '占契約金額合計（%）'),
        ('doneAmount', '已施工金額（元）'), ('doneRate', '已施工占該項（%）'),
    )),
    TABLE_MAIN_ITEMS: ('主要工項數量表（契約金額最大的 %d 個最細工項，照標單順序）' % MAIN_ITEM_ROWS, (
        ('no', '項次'), ('name', '工項名稱'), ('unit', '單位'), ('qty', '契約數量'), ('doneQty', '完成數量'),
        ('doneRate', '完成占契約數量（%）'),
    )),
    TABLE_PLAN: ('計畫書送審管制總表', (
        ('itemNo', '項次'), ('name', '計畫書名稱'), ('timing', '應送時機'), ('deadline', '預定送審日期'),
        ('firstSubmit', '第一次送審（日期＋文號）'), ('secondSubmit', '第二次送審'), ('supervisorReview', '監造審查'),
        ('authorityApprove', '機關核定'), ('note', '備註'),
    )),
    TABLE_INSPECTION: ('施工自主檢查統計表（依檢查類型）', (
        ('no', '項次'), ('type', '施工項目（檢查類型）'), ('count', '檢查次數'), ('pass', '合格'),
        ('conditional', '條件合格'), ('fail', '不合格'), ('none', '未判定'), ('passRate', '合格率（%）'),
    )),
    TABLE_TEST: ('材料檢(試)驗統計表（依試驗工項）', (
        ('no', '項次'), ('name', '試驗工項'), ('items', '試驗項目數'), ('count', '檢(試)驗次數'), ('pass', '合格'), ('fail', '不合格'),
        ('pending', '待判定'), ('lastDate', '最近一次抽樣（或進場）日期'),
    )),
    TABLE_RAIN: ('降雨天數表（依月份）', (
        ('month', '月份'), ('logDays', '有施工日誌的天數'), ('rainDays', '降雨天數'),
    )),
})
BRIEFING_TABLES.update({
    TABLE_BASICS: ('工程基本資料（有填的才列）', (('label', '項目'), ('value', '內容'))),
    TABLE_REVIEW_RECENT: ('材料設備送審：最近送審的 %d 項（摘錄）' % EXCERPT_ROWS, (
        ('no', '項次'), ('name', '材料(設備)名稱'), ('reviewDate', '送審日期'), ('finalReviewDate', '審查日期'),
        ('status', '審查結果（還沒審完寫「審查中」）'),
    )),
    TABLE_INSPECTION_TOP: ('施工自主檢查：次數最多的 %d 種檢查類型（摘錄）' % EXCERPT_ROWS, (
        ('no', '項次'), ('type', '施工項目（檢查類型）'), ('count', '檢查次數'), ('pass', '合格'),
        ('conditional', '條件合格'), ('fail', '不合格'), ('none', '未判定'), ('passRate', '合格率（%）'),
    )),
    TABLE_TEST_TOP: ('材料檢(試)驗：次數最多的 %d 個試驗工項（摘錄）' % EXCERPT_ROWS, (
        ('no', '項次'), ('name', '試驗工項'), ('items', '試驗項目數'), ('count', '檢(試)驗次數'), ('pass', '合格'), ('fail', '不合格'),
        ('pending', '待判定'), ('lastDate', '最近一次抽樣（或進場）日期'),
    )),
    TABLE_DEFECT_RECENT: ('缺失：最近發現的 %d 件（摘錄）' % DEFECT_RECENT_ROWS, (
        ('no', '項次'), ('date', '發現日期'), ('description', '缺失事項（超過 %d 字截掉）' % DEFECT_TEXT_LIMIT),
        ('category', '類別（職安／環境／施工）'), ('deadline', '限期完成日期'), ('improveDate', '改善完成日期（還沒完成寫「改善中」）'),
    )),
})
BRIEFING_CHARTS = {
    CHART_DEFECT_CATEGORY: '缺失依類別（職安／環境／施工）件數',
    CHART_PROGRESS_CURVE: '進度曲線（每月月底的累計預定、累計實際；請用折線圖）',
    CHART_REVIEW_STATUS: '材料設備送審狀態（合格／條件式通過／不合格／審查中／尚未送審）項數',
    CHART_TEST_RESULT: '材料檢(試)驗結果（合格／不合格／待判定）次數',
    CHART_RAIN_MONTHLY: '每月降雨天數（有施工日誌的月份）',
}
# 單張圖片：{名稱: 說明}。底版把方框命名成 image:名稱
BRIEFING_IMAGES = {
    IMAGE_COVER: ('封面照片（簡報挑的那幾張施工照片裡，寬 %d 像素以上的橫式照片中拍攝時間在中間的一張；'
                  '沒有夠寬的就從最寬的橫式照片裡挑）' % COVER_MIN_WIDTH),
}
# 照片組：{名稱: (說明, 圖說可以寫的欄位)}。底版把照片方框命名成 photo:名稱、圖說命名成 caption:名稱
BRIEFING_PHOTOS = {
    PHOTO_CONSTRUCTION: ('施工照片（到截止日為止，照拍攝日期平均挑 %d 張）' % PHOTO_LIMIT, (
        ('no', '第幾張'), ('date', '拍攝日期（115.12.21）'), ('caption', '照片說明（沒填說明、名稱又像檔名時是空白）'),
    )),
}


def roc_date_dot(value):
    """115.12.21（查核簡報內文慣用；年不補零、月日補零）。"""
    if not value:
        return ''
    return '%s.%02d.%02d' % (value.year - ROC_YEAR_OFFSET, value.month, value.day)


def percent_text(value):
    return '%.*f' % (PERCENT_DIGITS, value or 0.0)


class ProjectProjectBriefing(models.Model):
    _inherit = 'project.project'

    # ── 入口 ────────────────────────────────────────────────────────────
    @api.model
    def _briefing_check_user(self):
        """誰能產出查核簡報（按鈕與存取權只認群組，這裡是伺服器端再擋一次）。

        代操作員、公司員工還要「不是受限帳號」（res.users._is_company_staff，全系統同一份判斷）：同時被設成
        營造廠主管、後台角色帳號的帳號照受限帳號算，叫不到。
        """
        user = self.env.user
        if user.has_group(SYSTEM_GROUP):
            return
        if user._is_company_staff() and any(user.has_group(group) for group in BRIEFING_STAFF_GROUPS):
            return
        raise AccessError(_('產出查核簡報只開放給工程管理者、代操作員與公司員工。'))

    @api.model
    def _briefing_check_sources(self):
        """簡報要讀的資料，按按鈕的人有一項不能看就不出檔。

        權限開關表的「查」不在讀取層擋（construction_supervision_base 的 access_gate：關掉＝選單消失、不能直接開、不能匯出、
        不能印報表；別的畫面順帶讀到的不擋），所以這裡要自己問表——產出簡報跟匯出、印報表是同一類事。
        不問的話，「查」被關掉的人照樣把那個功能的資料產進簡報帶走（2026-12-21 開給代操作員與公司員工時的測試抓到）。
        """
        Switch = self.env[SWITCH_MODEL]
        features = Switch._model_features()
        for model in BRIEFING_SOURCE_MODELS:
            self.env[model].check_access('read')
            feature = features.get(model)
            if feature and not self.env.su and Switch._user_denied(feature, af.OP_READ):
                raise Switch._deny_error(feature, af.OP_READ, model)

    def action_open_briefing_wizard(self):
        self.ensure_one()
        self._briefing_check_user()
        return {
            'type': 'ir.actions.act_window',
            'name': _('產出查核簡報'),
            'res_model': 'construction.briefing.export.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],         # 統計圖表頁用 orm.call 拿這個動作，前端不會自己補 views（少了會跳錯）
            'target': 'new',
            'context': {'default_project_id': self.id},
        }

    # ── 資料 ────────────────────────────────────────────────────────────
    def _briefing_data(self, cutoff, wanted=None):
        """這個工程到 cutoff（含）為止的簡報資料：{'values': {...}, 'tables': {...}, 'charts': {...}, 'photos': {...}}。

        回傳另有 'images': {名稱: 圖或 None}。
        wanted：底版讀出來的結果（scan_template 的回傳）。進度曲線要逐日算、照片要讀檔縮圖，比較花時間，
        底版沒放就不算；沒給 wanted 就全部算。文字代號、表格與其他的圖都便宜，一律算。
        """
        self.ensure_one()
        self._briefing_check_user()
        self.check_access('read')
        self._briefing_check_sources()

        def needs(kind, key):
            return wanted is None or key in (wanted.get(kind) or ())
        values = {}
        values.update(self._briefing_project_values(cutoff))
        values.update(self._briefing_workday_values(cutoff))
        values.update(self._briefing_progress_values(cutoff))
        values.update(self._briefing_estimate_values(cutoff))
        values.update(self._briefing_cover_values())
        tables, charts, photos, images = {}, {}, {}, {}
        tables[TABLE_BASICS] = self._briefing_basics(values)
        tables[TABLE_MAIN_ITEMS] = self._briefing_main_items()
        for key, builder in ((TABLE_WORKS, self._briefing_works), (TABLE_PLAN, self._briefing_plan)):
            tables[key], table_values = builder(cutoff)
            values.update(table_values)
        (tables[TABLE_REVIEW], review_values, tables[TABLE_REVIEW_RECENT],
         charts[CHART_REVIEW_STATUS]) = self._briefing_review(cutoff)
        tables[TABLE_INSPECTION], inspection_values = self._briefing_inspections(cutoff)
        tables[TABLE_INSPECTION_TOP] = self._briefing_top_rows(tables[TABLE_INSPECTION])
        tables[TABLE_TEST], test_values, charts[CHART_TEST_RESULT] = self._briefing_tests(cutoff)
        tables[TABLE_TEST_TOP] = self._briefing_top_rows(tables[TABLE_TEST])
        tables[TABLE_RAIN], rain_values, charts[CHART_RAIN_MONTHLY] = self._briefing_rain(cutoff)
        charts[CHART_DEFECT_CATEGORY], defect_values = self._briefing_defects(cutoff)
        tables[TABLE_DEFECT_RECENT] = self._briefing_defect_recent(cutoff)
        for more in (review_values, inspection_values, test_values, rain_values, defect_values):
            values.update(more)
        if needs('charts', CHART_PROGRESS_CURVE):
            charts[CHART_PROGRESS_CURVE] = self._briefing_progress_curve(cutoff)
        photo_records = self._briefing_photo_records(cutoff)
        values['photo.total'] = str(len(photo_records))
        picked = None
        if needs('photos', PHOTO_CONSTRUCTION):
            picked = photos[PHOTO_CONSTRUCTION] = self._briefing_photos(photo_records)
        if needs('images', IMAGE_COVER):
            # 封面從同一批照片裡挑（已經讀好、縮好了，不用再讀一次檔）；底版沒放施工照片時才另外讀
            images[IMAGE_COVER] = self._briefing_cover_image(
                picked if picked is not None else self._briefing_photos(photo_records))
        return {'values': values, 'tables': tables, 'charts': charts, 'photos': photos, 'images': images}

    def _briefing_extra_charts(self, charts, cutoff):
        """加放的統計圖（construction.briefing.chart）→ pptx_fill 要的資料，順序照清單。

        數字用儀表板同一支 get_dash_chart_data 重算（按的人自己的權限）；期間超過資料截止日的只算到截止日——
        同一份簡報裡的數字要算到同一天。讀不到、或這段期間沒有資料的，講清楚是哪一張，不出一張空白的圖。
        """
        self.ensure_one()
        extras = []
        for chart in charts:
            if chart.dataset == SCHEDULE_DATASET:
                extras.append(self._briefing_schedule_extra(cutoff))
                continue
            uses_period = bool(BRIEFING_BY_KEY[chart.dataset]['date_label'])
            start = chart.date_from if uses_period else False
            end = min(chart.date_to or cutoff, cutoff) if uses_period else False
            if start and end and start > end:
                raise UserError(_('加放的統計圖「%s」的期間在資料截止日之後，請把它拿掉或改資料截止日。') % chart.display_name)
            # 「全部期間」：結束日只是資料截止日，不是使用者選的期間 → 沒填日期的也算（同畫面、同 _briefing_tests）
            everything = uses_period and not chart.date_from and not chart.date_to
            data = self.env['project.project'].with_context(dash_chart_include_undated=everything).get_dash_chart_data(
                chart.dataset, [self.id], start and str(start), end and str(end))
            if data['status'] != STATUS_OK:
                raise UserError(_('加放的統計圖「%(name)s」讀不到資料：%(reason)s') % {
                    'name': chart.display_name, 'reason': data['message']})
            # 百分比（進度）的 0 是有意義的值，有類別就畫；件數類全部是 0 才算沒有資料（同統計圖表頁）
            if not data['categories'] or (data['unit'] != UNIT_PERCENT
                                          and not any(value for item in data['series'] for value in item['values'])):
                raise UserError(_('加放的統計圖「%s」這段期間沒有資料，請把它拿掉再產出。') % chart.display_name)
            if uses_period:
                # 寫資料實際算的起迄，不寫選的期間：每月件數最多只列 12 個月，選更長的期間時兩者不同
                shown_start, shown_end = (fields.Date.to_date(data[key] or None) for key in ('date_from', 'date_to'))
                period = '%s　%s ～ %s' % (
                    data['date_label'], roc_date_dot(shown_start) or EXTRA_OPEN_START, roc_date_dot(shown_end))
            else:
                period = _('今日的數字')
            total = _('　合計 %(total)s %(unit)s') % {
                'total': '{:,.0f}'.format(data['total']), 'unit': data['unit']} if data['total'] is not None else ''
            # 圖名括號裡的說明（例：自主檢查次數（依檢查類型））移到下面那一行：標題太長會折成兩行、上半截跑出投影片
            title, _mark, detail = data['label'].partition('（')
            if detail:
                period = '%s　%s' % (detail.rstrip('）'), period)
            # 類別不夠畫雷達圖時退回柱狀圖（同統計圖表頁）：兩個點的雷達圖只是一條線
            chart_type = chart.chart_type
            if chart_type == CHART_RADAR and len(data['categories']) < RADAR_MIN_CATEGORIES:
                chart_type = CHART_BAR
            extras.append({'title': title, 'subtitle': period + total, 'type': chart_type, 'data': data})
        return extras

    def _briefing_schedule_extra(self, cutoff):
        """施工進度表（只有這個工程）→ pptx_fill 要的資料：工期、進度都換成 0～100%，旁邊列數字。

        跟施工進度表頁的百分比看法同一套算法，只是「今天」換成資料截止日（同一份簡報的數字要算到同一天）；
        工期、進度、估驗各用這份簡報其他頁的同一支方法。沒有的那一條不畫、在表裡寫原因，不用 0% 冒充。
        """
        self.ensure_one()
        bars, rows = [], []

        def add_bar(key, label, value):
            bars.append({'key': key, 'label': label, 'value': round(value, 1)})
        workday = self._dash_workday_values(cutoff, self.env['construction.official.calendar']._dash_calendar_index())
        text = self._briefing_workday_values(cutoff)['workday.text']
        if workday['dash_workday_state'] not in WORKDAY_BAD_STATES and workday['dash_workday_total']:
            add_bar('elapsed', _('已過工期'), workday['dash_workday_elapsed'] / workday['dash_workday_total'] * FULL_PERCENT)
        rows.append((_('工期'), text))
        progress_values = self._briefing_progress_values(cutoff)
        _data, progress = self._dash_progress_on(cutoff)
        if progress is not None:
            add_bar('planned', _('預定進度'), progress['planned'])
            add_bar('actual', _('實際進度'), progress['actual'])
        rows.append((_('進度'), progress_values['progress.gap']))
        estimate = self._briefing_estimate_values(cutoff)
        if estimate['estimate.percent'] and int(estimate['estimate.count']):     # 還沒有估驗時占比也是 0.0，不能畫成一條
            add_bar('estimate', _('已估驗'), float(estimate['estimate.percent'].replace(',', '')))
        rows.append((_('估驗'), estimate['estimate.text']))
        start, end, original = self.contract_start_date, self.contract_end_date, self.original_contract_end_date
        if start and end:
            rows.append((_('契約工期'), '%s ～ %s' % (roc_date_dot(start), roc_date_dot(end))))
            if original and start <= original < end:
                rows.append((_('展延'), _('%(days)s 天（原完工日 %(date)s）') % {'days': (end - original).days, 'date': roc_date_dot(original)}))
        if self.actual_start_date:
            rows.append((_('實際開工'), roc_date_dot(self.actual_start_date)))
        if not bars:
            raise UserError(_('加放的「施工進度表」沒有資料：這個工程的工期、進度、估驗都還算不出來，請把它拿掉再產出。'))
        return {'title': BRIEFING_BY_KEY[SCHEDULE_DATASET]['label'], 'subtitle': _('算到 %s') % roc_date_dot(cutoff),
                'type': CHART_SCHEDULE, 'data': {'bars': bars, 'rows': rows}}

    def _briefing_cover_values(self):
        """封面下方的單位：有填的才列，依序放進 cover.party1～4（用不到的是空白，不會留一個只有「監造單位」四個字的空格）；
        另外給橫排三欄用的 cover.role1～3／cover.name1～3（排法見 COVER_COLUMN_LAYOUT）。"""
        parties = [(label, name.strip()) for label, name in (
            ('主辦機關', self.authority_name or ''), ('監造單位', self.management_company_name or ''),
            ('施工廠商', contractor_name(self) or ''),
        ) if name.strip()]
        values = {
            'cover.party%d' % (index + 1): COVER_PARTY_FORMAT % parties[index] if index < len(parties) else ''
            for index in range(COVER_PARTY_SLOTS)
        }
        # 橫排三欄：用不到的欄是空白
        columns = dict(zip(COVER_COLUMN_LAYOUT.get(len(parties), ()), parties))
        for slot in range(1, COVER_COLUMN_SLOTS + 1):
            role, name = columns.get(slot, ('', ''))
            values['cover.role%d' % slot] = role
            values['cover.name%d' % slot] = name
        return values

    def _briefing_basics(self, values):
        """工程基本資料表：BASICS_ROWS 裡有值的才列（沒填契約編號、監造單位的工程，不出一列空白）。"""
        rows = []
        for label, token, suffix in BASICS_ROWS:
            value = (values.get(token) or '').strip()
            if token == CONTRACT_AMOUNT_TOKEN and not self.contract_amount:
                continue                                # 沒填契約金額：不印「0 元」
            if value:
                rows.append({'label': label, 'value': value + suffix})
        return rows

    @api.model
    def _briefing_top_rows(self, rows, count_field='count', limit=EXCERPT_ROWS):
        """次數最多的幾列（同次數的維持原本的順序），項次重新編。rows 是統計表的列（每列一個 dict，數字是字串）。"""
        ordered = sorted(rows, key=lambda row: -int(row.get(count_field) or 0))[:limit]
        return [dict(row, no=str(sequence)) for sequence, row in enumerate(ordered, 1)]

    @api.model
    def _briefing_cover_image(self, photos):
        """封面照片：photos（_briefing_photos 挑好縮好的，照拍攝日期由舊到新）裡，
        候選＝夠寬（COVER_MIN_WIDTH 以上）的橫式照片；沒有夠寬的，候選＝最寬的那幾張橫式照片；連橫的都沒有，候選＝最寬的那幾張。
        從候選裡挑拍攝時間在中間的那一張；一張照片都沒有回 None（封面那一格留底色）。
        產出後是一般的圖片，可以在 PowerPoint 換掉、調整裁剪範圍。
        """
        if not photos:
            return None
        landscape = [photo for photo in photos if photo['width'] >= photo['height']]
        candidates = [photo for photo in landscape if photo['width'] >= COVER_MIN_WIDTH]
        if not candidates:
            pool = landscape or photos
            widest = max(photo['width'] for photo in pool)
            candidates = [photo for photo in pool if photo['width'] == widest]
        chosen = candidates[len(candidates) // 2]
        return {'image': chosen['image'], 'width': chosen['width'], 'height': chosen['height']}

    def _briefing_project_values(self, cutoff):
        return {
            'project.name': self.name or '',
            'project.code': self.code or '',
            'project.contractNo': self.contract_no or '',
            'project.authority': self.authority_name or '',
            'project.supervision': self.management_company_name or '',
            'project.contractor': contractor_name(self),
            'project.location': self.location or '',
            'project.contractAmount': '{:,.0f}'.format(self.contract_amount or 0.0),
            'project.startDate': roc_date_cn(self.actual_start_date or self.contract_start_date),
            'project.endDate': roc_date_cn(self.contract_end_date),
            'briefing.date': roc_date_cn(cutoff),
            'briefing.dateDot': roc_date_dot(cutoff),
        }

    def _briefing_workday_values(self, cutoff):
        """工期：與儀表板同一支 _dash_workday_values，只是「今天」換成資料截止日。"""
        index = self.env['construction.official.calendar']._dash_calendar_index()
        data = self._dash_workday_values(cutoff, index)
        elapsed, total = data['dash_workday_elapsed'], data['dash_workday_total']
        remaining, note = data['dash_workday_remaining'], data['dash_workday_note'] or ''
        if data['dash_workday_state'] in WORKDAY_BAD_STATES:
            # 缺日曆、缺日期：不寫數字，只寫原因（與儀表板相同）
            return {'workday.text': note or '工作天無法計算', 'workday.elapsed': '', 'workday.total': '', 'workday.remaining': ''}
        finished = bool(self.actual_end_date and self.actual_end_date <= cutoff)
        tail = ''
        if finished:
            tail = '，%s完工' % roc_date_cn(self.actual_end_date)
        elif elapsed <= total:
            tail = '，剩 %s 工作天' % remaining
        text = '第 %s／%s 工作天%s%s' % (elapsed, total, tail, '（%s）' % note if note else '')
        return {'workday.text': text, 'workday.elapsed': str(elapsed), 'workday.total': str(total),
                'workday.remaining': str(remaining)}

    def _briefing_progress_values(self, cutoff):
        """進度：與儀表板同一支 _dash_progress_on（沒有啟用過的進度表時回 None）。"""
        _data, progress = self._dash_progress_on(cutoff)
        if progress is None:
            return {'progress.text': NO_SCHEDULE_TEXT, 'progress.planned': '', 'progress.actual': '', 'progress.gap': NO_SCHEDULE_TEXT}
        variance = progress['variance']
        if variance < 0:
            gap = '落後 %s%%' % percent_text(-variance)
        elif variance > 0:
            gap = '超前 %s%%' % percent_text(variance)
        else:
            gap = EVEN_TEXT
        planned, actual = percent_text(progress['planned']), percent_text(progress['actual'])
        return {
            'progress.text': '預定 %s%%　實際 %s%%　%s' % (planned, actual, gap),
            'progress.planned': planned,
            'progress.actual': actual,
            'progress.gap': gap,
        }

    def _briefing_review(self, cutoff):
        """材料設備送審管制表：列的內容用印管制總表的那一支（review_control._item），順序也相同。

        已送、核定只算日期在截止日以前的；應送是全部申請（管制表本來就把還沒送的一起列出來）。
        已送（2026-12-21 改，使用者：「先全部做完我再一次修改」，照我建議的做法）：有實際送審日期的，加上已經有審查日期或
        審查結果的——審都審了一定送過，只是送審日期沒補填。原本只認送審日期：工程 500 有 6 筆審查合格但沒填送審日期，
        算出來「已送 93、核定 97」，核定比已送多、查核時會被問。這樣改以後核定一定不會超過已送。
        """
        applications = self.env['supervision.review.application'].search(
            [('project_id', '=', self.id)], order='expected_review_date, id')
        rows = [review_control._item(application, sequence) for sequence, application in enumerate(applications, 1)]

        def reviewed(application):
            """已經審過（到截止日為止）：有審查結果或審查日期；審查日期填了、但在截止日之後的不算。"""
            if application.final_review_date:
                return application.final_review_date <= cutoff
            return bool(application.final_review_result)
        submitted = applications.filtered(lambda a: (a.review_date and a.review_date <= cutoff) or reviewed(a))
        approved = applications.filtered(lambda a: a.final_review_result in REVIEW_APPROVED_RESULTS and reviewed(a))
        # 狀態圖（0.4.0）：到截止日為止，每一項恰好落在一類——有審查結果的照結果分；已送但還沒有結果的是審查中；其餘尚未送審
        judged = {key: len(applications.filtered(lambda a, key=key: a.final_review_result == key and reviewed(a)))
                  for key, _label in REVIEW_RESULT_LABELS}
        pending = len(submitted) - sum(judged.values())
        unsent = len(applications) - len(submitted)
        chart = {
            'categories': [label for _key, label in REVIEW_RESULT_LABELS] + [REVIEW_PENDING_LABEL, REVIEW_UNSENT_LABEL],
            'series': [(REVIEW_STATUS_SERIES_LABEL, [judged[key] for key, _label in REVIEW_RESULT_LABELS] + [pending, unsent])],
        }
        # 最近送審的幾項（摘錄）：有實際送審日期、到截止日為止的，由新到舊
        recent = applications.filtered(lambda a: a.review_date and a.review_date <= cutoff).sorted(
            key=lambda a: (a.review_date, a.id), reverse=True)[:EXCERPT_ROWS]
        recent_rows = []
        result_labels = dict(REVIEW_RESULT_LABELS)
        for sequence, application in enumerate(recent, 1):
            row = review_control._item(application, sequence)
            if len(row['name']) > EXCERPT_NAME_LIMIT:
                row['name'] = row['name'][:EXCERPT_NAME_LIMIT] + ELLIPSIS
            done = reviewed(application)
            row['finalReviewDate'] = row['finalReviewDate'] if done else ''
            # 用詞跟旁邊的狀態圖一致（系統欄位的選項名稱；管制總表印的是「條件通過」）
            row['status'] = (result_labels.get(application.final_review_result) if done else '') or REVIEW_PENDING_LABEL
            recent_rows.append(row)
        return rows, {
            'review.total': str(len(applications)),
            'review.submitted': str(len(submitted)),
            'review.approved': str(len(approved)),
            'review.passed': str(judged['pass']),
            'review.conditional': str(judged['conditional']),
            'review.rejected': str(judged['fail']),
            'review.pending': str(pending),
            'review.unsent': str(unsent),
        }, recent_rows, chart

    def _briefing_defects(self, cutoff):
        """缺失依類別（一般式＋預約式合併；條件同儀表板統計圖表，日期用發現日期、到截止日為止）。"""
        Project = self.env['project.project']
        groups = {key: 0 for key, _label in DEFECT_GROUP_LABELS}
        groups[DEFECT_GROUP_UNSET] = 0
        closed = 0
        for model in DEFECT_MODELS:
            # 沒填發現日期的也算（儀表板選「全部期間」時也算它們）；有填的只算到截止日
            domain = Project._dash_chart_domain(model, self, True, None, None, None) + [
                '|', (DEFECT_DATE_FIELD, '<=', cutoff), (DEFECT_DATE_FIELD, '=', False)]
            for category, count in Project._dash_chart_counts(model, domain, 'defect_category').items():
                if category in (DEFECT_GROUP_SAFETY, DEFECT_GROUP_ENVIRONMENT):
                    groups[category] += count
                elif category:
                    groups[DEFECT_GROUP_CONSTRUCTION] += count
                else:
                    groups[DEFECT_GROUP_UNSET] += count
            closed += Project._dash_chart_counts(model, domain, 'state').get(DEFECT_STATE_CLOSED, 0)
        total = sum(groups.values())
        categories = [label for _key, label in DEFECT_GROUP_LABELS]
        counts = [groups[key] for key, _label in DEFECT_GROUP_LABELS]
        if groups[DEFECT_GROUP_UNSET]:
            categories.append(DEFECT_UNSET_LABEL)
            counts.append(groups[DEFECT_GROUP_UNSET])
        chart = {'categories': categories, 'series': [(CHART_SERIES_LABEL, counts)]}
        return chart, {
            'defect.total': str(total),
            'defect.closed': str(closed),
            'defect.open': str(total - closed),
            'defect.safety': str(groups[DEFECT_GROUP_SAFETY]),
            'defect.environment': str(groups[DEFECT_GROUP_ENVIRONMENT]),
            'defect.construction': str(groups[DEFECT_GROUP_CONSTRUCTION]),
        }

    def _briefing_defect_recent(self, cutoff):
        """最近發現的幾件缺失（摘錄；一般式＋預約式合併，條件同上面的圓餅，只是沒填發現日期的排不了先後、不列）。"""
        Project = self.env['project.project']
        found = []
        for model in DEFECT_MODELS:
            domain = Project._dash_chart_domain(model, self, True, None, None, None) + [(DEFECT_DATE_FIELD, '<=', cutoff)]
            found.extend(Project._dash_chart_model(model).search(
                domain, order='%s desc, id desc' % DEFECT_DATE_FIELD, limit=DEFECT_RECENT_ROWS))
        found.sort(key=lambda record: (record[DEFECT_DATE_FIELD], record.id), reverse=True)
        labels = dict(DEFECT_GROUP_LABELS)

        def category(record):
            if record.defect_category in (DEFECT_GROUP_SAFETY, DEFECT_GROUP_ENVIRONMENT):
                return labels[record.defect_category]
            return labels[DEFECT_GROUP_CONSTRUCTION] if record.defect_category else DEFECT_UNSET_LABEL

        def description(record):
            text = ' '.join((record.defect_description or '').split())
            return text if len(text) <= DEFECT_TEXT_LIMIT else text[:DEFECT_TEXT_LIMIT] + ELLIPSIS

        def improved(record):
            day = record.improvement_date or (record.closure_date if record.state == DEFECT_STATE_CLOSED else False)
            if day:
                return roc_date_dot(day) if day <= cutoff else DEFECT_IMPROVING_LABEL
            # 已結案但兩個日期都沒填（舊資料匯入常見）：不能寫「改善中」，會跟上面「已結案 N 件」打架
            return DEFECT_CLOSED_LABEL if record.state == DEFECT_STATE_CLOSED else DEFECT_IMPROVING_LABEL
        return [{
            'no': str(sequence), 'date': roc_date_dot(record[DEFECT_DATE_FIELD]), 'description': description(record),
            'category': category(record), 'deadline': roc_date_dot(record.deadline), 'improveDate': improved(record),
        } for sequence, record in enumerate(found[:DEFECT_RECENT_ROWS], 1)]

    # ── 0.3.0 加的幾章 ──────────────────────────────────────────────────
    def _briefing_estimate_values(self, cutoff):
        """已估驗（金額）：草稿以外、估驗日期到截止日為止各期的本次估驗金額加總（沒填估驗日期的也算，與儀表板累計相同）。"""
        estimates = self.env['payment.estimate'].search([
            ('project_id', '=', self.id), ('state', 'not in', ESTIMATE_EXCLUDED_STATES),
            '|', ('estimate_date', '<=', cutoff), ('estimate_date', '=', False)])
        cumulative = sum(estimates.mapped(ESTIMATE_AMOUNT_FIELD))
        amount = '{:,.0f}'.format(cumulative)
        has_contract = bool(self.contract_amount and self.contract_amount > 0)
        percent = percent_text(self._dash_amount_percent(cumulative, self.contract_amount)) if has_contract else ''
        if not estimates:
            text = NO_ESTIMATE_TEXT
        elif has_contract:
            text = '累計估驗 %s 元，占契約金額 %s%%（共 %s 期）' % (amount, percent, len(estimates))
        else:
            text = '累計估驗 %s 元（%s，共 %s 期）' % (amount, NO_CONTRACT_AMOUNT_TEXT, len(estimates))
        return {'estimate.text': text, 'estimate.cumAmount': amount, 'estimate.percent': percent,
                'estimate.count': str(len(estimates))}

    def _briefing_works(self, cutoff):
        """工作項目表：契約工項第一層（沒有上層、項次不是 1.2 這種）有契約金額的，最後一列合計。

        契約金額、已施工金額是工項現成的欄位（已施工＝已確認日誌的完成數量 × 單價，逐層加總）——是現在的數字，不看截止日。
        「不計入契約金額」的列不列（標單表尾的「總價(總計)」匯入時就標了；列進來合計會變兩倍），跟工程的契約金額同一個口徑。
        占比的分母是這張表的契約金額合計（不是工程的契約金額：兩個對不上時表裡的占比加起來才會是 100%）。
        """
        # 明寫 active：呼叫端的 context 帶 active_test=False 時，封存的工項也不可以跑進簡報
        tasks = self.env['project.task'].search(
            [('project_id', '=', self.id), ('parent_id', '=', False), ('planned_amount', '>', 0), ('active', '=', True),
             ('exclude_from_contract_amount', '=', False)],
            order='sequence, id')
        tasks = tasks.filtered(lambda task: ITEM_NO_SEPARATOR not in (task.item_no or ''))
        total = sum(tasks.mapped('planned_amount'))
        done_total = sum(tasks.mapped('actual_amount'))

        def share(part, whole):
            return percent_text(part / whole * FULL_PERCENT) if whole else ''
        rows = [{
            'no': task.item_no or str(sequence),
            'name': task.name or '',
            'amount': '{:,.0f}'.format(task.planned_amount),
            'weight': share(task.planned_amount, total),
            'doneAmount': '{:,.0f}'.format(task.actual_amount or 0.0),
            'doneRate': share(task.actual_amount or 0.0, task.planned_amount),
        } for sequence, task in enumerate(tasks, 1)]
        if rows:
            rows.append({'no': '', 'name': TOTAL_LABEL, 'amount': '{:,.0f}'.format(total), 'weight': share(total, total),
                         'doneAmount': '{:,.0f}'.format(done_total), 'doneRate': share(done_total, total)})
        return rows, {'works.total': '{:,.0f}'.format(total), 'works.doneTotal': '{:,.0f}'.format(done_total)}

    def _briefing_main_items(self):
        """主要工項數量表：契約金額最大的幾個最細工項，照標單順序列單位、契約數量、完成數量。

        單位是「式」的（稅什費、管理費這些）、整包費用項、按比例算的、不計入契約金額的不列：它們沒有「做了多少」可以寫。
        完成數量是工項現成的欄位（已確認日誌的加總）——是現在的數字，不看截止日（同工作項目表）。
        """
        tasks = self.env['project.task'].search(
            [('project_id', '=', self.id), ('active', '=', True), ('is_summary_item', '=', False), ('is_lump_sum', '=', False),
             ('tax_misc_rate', '=', 0), ('exclude_from_contract_amount', '=', False), ('planned_qty', '>', 0),
             ('planned_amount', '>', 0)], order='sequence, id').filtered(lambda task: (task.unit or '').strip() != LUMP_SUM_UNIT)
        biggest = set(tasks.sorted(lambda task: -task.planned_amount)[:MAIN_ITEM_ROWS].ids)

        def short(name):
            return name if len(name) <= EXCERPT_NAME_LIMIT else name[:EXCERPT_NAME_LIMIT] + ELLIPSIS

        def quantity(value):
            return '{:,.2f}'.format(value or 0.0).rstrip('0').rstrip('.')
        return [{
            'no': str(number), 'name': short(task.name or ''), 'unit': task.unit or '',
            'qty': quantity(task.planned_qty), 'doneQty': quantity(task.actual_qty),
            'doneRate': percent_text((task.actual_qty or 0.0) / task.planned_qty * FULL_PERCENT),
        } for number, task in enumerate(tasks.filtered(lambda task: task.id in biggest), 1)]

    def _briefing_plan(self, cutoff):
        """計畫書送審管制總表：列的內容與順序用印出來的那一支（plan_control._item；只列「計畫書」這一類）。

        應送＝全部；已送＝有第一次送審日期（到截止日為止），或已經有後面的日期（二次送審、監造審查、機關核定）；
        核定＝有機關核定日期（到截止日為止）。算法是我定的，跟材料設備送審同一個想法（核定不會超過已送）。
        """
        records = self.env['supervision.plan.control'].search(
            [('project_id', '=', self.id)] + plan_control.SOURCE_DOMAIN(self.env), order='item_sequence, sequence, id')
        rows = [plan_control._item(record) for record in records]

        def on_or_before(value):
            return bool(value and value <= cutoff)
        approved = records.filtered(lambda r: on_or_before(r.authority_approve_date))
        submitted = records.filtered(lambda r: any(on_or_before(value) for value in (
            r.first_submit_date, r.second_submit_date, r.supervisor_review_date, r.authority_approve_date)))
        return rows, {'plan.total': str(len(records)), 'plan.submitted': str(len(submitted)),
                      'plan.approved': str(len(approved))}

    def _briefing_inspections(self, cutoff):
        """施工自主檢查統計表：儀表板統計圖表「下載統計表」的同一支（一般式＋預約式、不含草稿），期間到截止日為止。"""
        stats = self.env['project.project']._dash_inspection_stats_rows(self, True, None, cutoff)

        def rate(row):
            judged = sum(row[key] for key in INSPECTION_STATS_RESULT_KEYS)
            return percent_text(row[INSPECTION_RESULT_PASS] / judged * FULL_PERCENT) if judged else ''
        rows = [{
            'no': str(sequence), 'type': row['type_name'], 'count': str(row['count']),
            'pass': str(row['pass']), 'conditional': str(row['conditional_pass']), 'fail': str(row['fail']),
            'none': str(row[EMPTY_KEY]), 'passRate': rate(row),
        } for sequence, row in enumerate(stats, 1)]
        total = {key: sum(row[key] for row in stats) for key in ('count', EMPTY_KEY) + INSPECTION_STATS_RESULT_KEYS}
        if not total['count']:
            sentence = NO_INSPECTION_TEXT
        else:
            sentence = '施工自主檢查共%s次，合格%s次、不合格%s次' % (total['count'], total['pass'], total['fail'])
            if rate(total):
                sentence += '，合格率%s%%' % rate(total)
        return rows, {'inspection.total': str(total['count']), 'inspection.pass': str(total['pass']),
                      'inspection.fail': str(total['fail']), 'inspection.passRate': rate(total), 'inspection.text': sentence}

    def _briefing_tests(self, cutoff):
        """材料檢(試)驗統計表：一個試驗工項（material，例：HDPE、鋼筋）一列，數底下有幾個試驗項目、幾次、結果（合格／不合格／待判定）。

        哪一天算數：抽樣日期，沒有就實際進場日期；兩個都沒填的也算（還沒排日期的紀錄不該憑空消失）。
        查核簡報原本是整張管制總表的掃描圖；紀錄常有幾百筆，逐筆列會多出二十幾張投影片，所以簡報放統計，逐筆的看管制總表。
        為什麼不是一個試驗項目一列：試驗項目的顯示名稱就是試驗工項（HDPE 的比重、延伸率、抗拉強度都顯示成 HDPE），
        一個一列會出現好幾列一樣的名稱（開發站工程 500：72 列裡只有 30 個不同的名稱）。
        """
        records = self.env['supervision.test.record'].search([('project_id', '=', self.id)])
        groups = {}
        for record in records:
            day = record.sample_date or record.in_site_date
            if day and day > cutoff:
                continue
            standard = record.standard_id
            name = (standard.material or standard.name or '').strip() or TEST_NO_STANDARD_LABEL
            group = groups.setdefault(name, {
                'sequence': standard.sequence or 0, 'first': standard.id or 0, 'standards': set(),
                'count': 0, 'pass': 0, 'fail': 0, 'pending': 0, 'last': None})
            group['sequence'] = min(group['sequence'], standard.sequence or 0)
            group['first'] = min(group['first'], standard.id or 0)
            group['standards'].add(standard.id)
            group['count'] += 1
            if record.result == TEST_RESULT_PASS:
                group['pass'] += 1
            elif record.result == TEST_RESULT_FAIL:
                group['fail'] += 1
            else:
                group['pending'] += 1
            if day and (group['last'] is None or day > group['last']):
                group['last'] = day
        ordered = sorted(groups.items(), key=lambda item: (item[1]['sequence'], item[1]['first'], item[0]))
        rows = [{
            'no': str(sequence), 'name': name, 'items': str(len(group['standards'])), 'count': str(group['count']),
            'pass': str(group['pass']), 'fail': str(group['fail']), 'pending': str(group['pending']),
            'lastDate': roc_date_dot(group['last']),
        } for sequence, (name, group) in enumerate(ordered, 1)]
        total = {key: sum(group[key] for group in groups.values()) for key in ('count', 'pass', 'fail', 'pending')}
        standards = set().union(*(group['standards'] for group in groups.values())) if groups else set()
        chart = {'categories': list(TEST_RESULT_CATEGORIES),
                 'series': [(TEST_RESULT_SERIES_LABEL, [total['pass'], total['fail'], total['pending']])]}
        return rows, {'test.total': str(total['count']), 'test.items': str(len(groups)), 'test.standards': str(len(standards)),
                      'test.pass': str(total['pass']), 'test.fail': str(total['fail']),
                      'test.pending': str(total['pending'])}, chart

    def _briefing_rain(self, cutoff):
        """降雨天數表：施工日誌上午或下午的天氣是雨天、豪雨、颱風的日子，依月份數（同一天有兩本日誌只算一天）。"""
        sheets = self.env['daily.log.sheet'].search([('project_id', '=', self.id), ('log_date', '<=', cutoff)])
        days = {}
        for sheet in sheets:
            if not sheet.log_date:
                continue
            rainy = any(sheet[field] in RAINY_WEATHERS for field in WEATHER_FIELDS)
            days[sheet.log_date] = days.get(sheet.log_date, False) or rainy
        months = {}
        for day, rainy in days.items():
            month = months.setdefault((day.year, day.month), [0, 0])
            month[0] += 1
            month[1] += 1 if rainy else 0
        rows = [{
            'month': MONTH_LABEL_CN % (year - ROC_YEAR_OFFSET, month), 'logDays': str(count), 'rainDays': str(rain),
        } for (year, month), (count, rain) in sorted(months.items())]
        ordered = sorted(months.items())
        chart = {'categories': [MONTH_LABEL % (year - ROC_YEAR_OFFSET, month) for (year, month), _counts in ordered],
                 'series': [(RAIN_SERIES_LABEL, [rain for _key, (_count, rain) in ordered])]}
        return rows, {'rain.total': str(sum(rain for _count, rain in months.values())), 'rain.logDays': str(len(days))}, chart

    def _briefing_progress_curve(self, cutoff):
        """進度曲線：get_progress_chart_data（與儀表板進度曲線同一份）每個月取月底那一點；實際進度只畫到截止日。

        沒有啟用過的進度表時給一個空白點（圖是空的，旁邊的 {{progress.text}} 會寫「未建進度表」），不讓整份簡報出不來。
        """
        data = self.get_progress_chart_data()
        points = {}
        for iso, planned, actual in zip(data['dates'], data['planned'], data['actual']):
            day = date.fromisoformat(iso)
            # 同一個月後面的點蓋掉前面的：留下月底（或最後一天）那一點；契約變更那天的兩個點留變更後的
            points[(day.year, day.month)] = (planned, actual if day <= cutoff else None)
        if not points:
            return {'categories': [NO_SCHEDULE_TEXT], 'series': [(PLANNED_SERIES_LABEL, [None]), (ACTUAL_SERIES_LABEL, [None])]}
        # 截止日那個月還沒到月底：月底那一點的實際是空的，補上截止日當天的累計實際（跟 {{progress.actual}} 同一個數字）
        key = (cutoff.year, cutoff.month)
        if key in points and points[key][1] is None:
            _data, progress = self._dash_progress_on(cutoff)
            if progress is not None:
                points[key] = (points[key][0], round(progress['actual'], 2))
        ordered = sorted(points.items())
        return {
            'categories': [MONTH_LABEL % (year - ROC_YEAR_OFFSET, month) for (year, month), _point in ordered],
            'series': [(PLANNED_SERIES_LABEL, [point[0] for _key, point in ordered]),
                       (ACTUAL_SERIES_LABEL, [point[1] for _key, point in ordered])],
        }

    def _briefing_photo_records(self, cutoff):
        """到截止日為止的工程照片（只要圖片檔、不含封存的），照拍攝日期由舊到新。

        「是不是圖片」不寫進搜尋條件、改用照片自己的 mimetype 欄位濾：搜尋條件帶 attachment_id.mimetype 會走附件的搜尋，
        非系統管理員搜不到「沒有歸屬」的附件（舊系統匯入的照片附件就是這樣），結果同一個工程管理員挑得到 892 張、
        公司員工只挑得到 60 張（開發站工程 500）——可是那些照片他在照片管理裡本來就看得到。
        """
        records = self.env['supervision.photo'].search(
            [('project_id', '=', self.id), ('shot_date', '<=', cutoff), ('active', '=', True)], order='shot_date, id')
        return records.filtered(lambda photo: (photo.mimetype or '').startswith(PHOTO_MIMETYPE_PREFIX))

    @api.model
    def _briefing_photo_caption(self, photo):
        """圖說：有填說明用說明；沒有就用名稱，但名稱像檔名（IMG_1234.jpg、舊系統的亂碼檔名）時不印。"""
        text = (photo.description or '').strip() or (photo.name or '').strip()
        if text.lower().endswith(PHOTO_FILENAME_SUFFIXES):
            return ''
        text = ' '.join(text.split())       # 圖說只有一行，太長會蓋到隔壁那張照片
        return text if len(text) <= PHOTO_CAPTION_LIMIT else text[:PHOTO_CAPTION_LIMIT] + ELLIPSIS

    def _briefing_photos(self, records):
        """從 records 照順序平均挑 PHOTO_LIMIT 張，讀檔、縮好。打不開的跳過（記在 log），不讓一張壞圖擋住整份簡報。"""
        count = len(records)
        if count <= PHOTO_LIMIT:
            picked = records
        else:
            step = (count - 1) / (PHOTO_LIMIT - 1)
            picked = records.browse([records[round(index * step)].id for index in range(PHOTO_LIMIT)])
        photos = []
        for photo in picked.with_context(bin_size=False):
            try:
                image, width, height = prepare_image(base64.b64decode(photo.image or b''))
            except BriefingFillError as error:
                _logger.warning('查核簡報：工程 %s 的照片 %s 放不進簡報，跳過（%s）', self.id, photo.id, error)
                continue
            photos.append({'image': image, 'width': width, 'height': height, 'no': str(len(photos) + 1),
                           'date': roc_date_dot(photo.shot_date), 'caption': self._briefing_photo_caption(photo)})
        return photos
