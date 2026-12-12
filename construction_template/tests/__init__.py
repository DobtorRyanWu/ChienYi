# -*- coding: utf-8 -*-
from . import test_progress_report_amounts
from . import test_daily_log_material_block  # 日報表第一聯查核材料：只印人工手填列
from . import test_daily_log_c1_checkboxes  # 營造版日誌第一聯：第四項、第五項(一)勾選跟資料走
from . import test_defect_improvement_tokens  # 附表12：缺失改善補監造廠商、檢查日期、位置、複查日期、複查結果勾選
from . import test_progress_cumulative  # 日誌預定／實際進度印累計值
from . import test_self_inspection_marks  # 自主檢查分欄勾記（新北固定清單檢查表）
from . import test_docx_sandbox  # docx 套印用沙箱化 Jinja2（樣板注入）
from . import test_ntpc_new_forms  # 新北附表11、估驗附件（進度報告表＋查對表）
from . import test_seed_guard  # 升級不覆蓋被人換過的系統預設樣板
from . import test_template_probe_item_no  # 硬編樣板第二欄是「項次」時，項目名稱取下一欄
from . import test_ntpc_contract_forms  # 契約附表 10 種（只帶表頭；附表6-2、附表7）
from . import test_seed_self_inspection_migration  # 3.8.1 升級補灌自主檢查表樣板
from . import test_authority_blank  # 機關沒填印空白（T5-1）
from . import test_material_test_letterhead  # 送審函抬頭不印死某一家的人與信箱（T5-2）
from . import test_template_metadata_clean  # 預設樣板 metadata／內網路徑清乾淨（T5-3）
from . import test_seed_3_8_2_migration  # 3.8.2 舊版換新版、客製不覆蓋（T5-4）
from . import test_template_attachment_private  # 預設樣板附件不公開（T7）
from . import test_docx_photo_layout  # 照片段落不固定行高、不超出格子（11-05）
from . import test_xlsx_template_fixes  # 日報表（一）施工項目列高、calcChain、3.9.0 換樣板（11-05）
from . import test_defect_outcome  # 缺失改善成果確認只勾一格（11-05）
from . import test_self_inspection_timing  # 複製的檢查類型也印得出檢查時機（11-05）
from . import test_estimate_report_categories  # 估驗計價單分類＝最上層大類、累計、合計僅合約項（11-05）
from . import test_layout_fixes_20261105  # 跑版檢查：結尾空白頁、日報二工程名稱、c1 縮頁、c2 百分比等（11-05）
from . import test_export_xlsx_preview  # 產出的 xlsx 直接在瀏覽器唯讀預覽、docx 照舊下載（11-08）
from . import test_restricted_export_gc  # 唯讀帳號的匯出檔每日清理（S2 fix2-V，11-11）
from . import test_daily_log_c1_inspections  # 營造版日誌第一聯：當天已完成的自主檢查帶進取樣試驗欄（淞源 C1，11-12）
# 淞源 C3（2026-11-12）：樣板的「欄位對照」生效——三種樣板模式、沒設時不變、寫錯存檔就擋、匯出時的把關
from . import test_field_mapping
from . import test_daily_log_c1_wrap_text  # 11-16：第一聯其他多行文字欄換行
from . import test_progress_actual_correction  # 11-24：印的累計實際進度照「校正後累計實際進度」
from . import test_company_scope_20261125  # W5 H1／H2：樣板公司檢查只看真的有變的、複製專案層級樣板歸工程的公司（2026-11-25）
from . import test_daily_log_test_records_20261130  # 11-30：檢試驗紀錄帶進日誌取樣試驗欄（m1126-14）
from . import test_progress_schedule_gantt_20261202  # 預定進度表自動帶工作項目、工作天與長條（甘特圖第五段，2026-12-02）
from . import test_docx_pdf  # 自主檢查表轉 PDF：照片頁、說明、楷體字型；環境不齊算失敗（淞源 1126，2026-11-30）
from . import test_songyuan_tokens_20261207  # 淞源版樣板的新欄位：施工相片表一頁三列、日誌第一聯契約編號（m1126-15／22，2026-12-07）
from . import test_songyuan_qp_20261213  # 淞源品質計畫樣板：第二聯全部工項、不用分頁就不分頁、頻率欄合併照表頭找、7-x 表號與階段頁（2026-12-13）
