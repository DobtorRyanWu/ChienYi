# -*- coding: utf-8 -*-
"""各樣板類型的儲存格對照表。

檔名必須等於 document.template 的 template_type，template_render.get_mapping()
以此動態載入；沒有對應檔案的類型會回報「還沒建立欄位對照表」而不是默默出空白檔。

兩種模式（由模組的 MODE 決定）：
  'cells'（預設）  座標對照，給沒有佔位符的舊樣板用（如監造版日報表）
  'placeholder'    ${token} / ${table:coll.field}，給 EAGLE 帶來的樣板用

已完成：daily_log_1（監造日報表第一聯，座標，單筆）
        daily_log_2（監造日報表第二聯，佔位符，單筆——2026-08-05 重做樣板）
        daily_log_c1 / daily_log_c2（施工日誌一二聯 營造版，佔位符，單筆）
        self_inspection（自主檢查總表，佔位符，**專案層級彙總**）
        self_inspection_form（自主檢查表單張，docx，**一張檢查紀錄一份檔**——
        樣板來源是檢查類型上傳的檔，沒上傳才用系統預設樣板）
        defect_improvement / defect_control / review_control / test_control
        （皆 docx，專案層級彙總）
        plan_control（計畫書送審管制總表，xlsx 佔位符，**專案層級彙總**——
        計畫書／分項計畫／施工圖三張表共用，由 context 的 plan_control_type 決定）
        notification_slip（預約式施工回報單，佔位符——2026-08-05 重做樣板，雙工作表）
        estimate_report（工程估驗計價單，佔位符——2026-08-05 重做樣板）
        progress_schedule（預定進度表：表頭＋第一層大項的工作天數與預定長條，
        長條與加列由對照表的 POSTPROCESS 改產出檔——2026-12-02）
        acceptance_report / material_test（docx，2026-08-05 重做樣板）
        material_inspection_record（附表11 材料設備品質抽(查)驗紀錄表，docx，單筆）
        estimate_progress_report（估驗附件：工程施工進度報告表＋品質管理文件查對表，docx）
        ——兩者 2026-10-25 從新北市政府工程契約原表切出（tools/ntpc_forms/）
        契約附表（3.7.0）：plan_review_opinion_construction／_quality、qc_staff_register、
        site_staff_register、quality_evaluation、engineer_supervision_record、
        technician_sign_sheet、soil_transport_attachments（都 import project_header，只帶表頭）、
        plan_review_stamp（附表6-2，計畫送審）、material_review_record（附表7，材料送審）
待建立：progress_report（等 EAGLE 版樣板）
"""

from . import daily_log_1
from . import daily_log_2
from . import daily_log_c1
from . import daily_log_c2
from . import self_inspection
from . import self_inspection_form
from . import defect_improvement
from . import defect_control
from . import review_control
from . import plan_control
from . import test_control
from . import notification_slip
from . import estimate_report
from . import progress_schedule
from . import acceptance_report
from . import material_test
from . import material_inspection_record
from . import estimate_progress_report
from . import project_header
from . import plan_review_opinion_construction
from . import plan_review_opinion_quality
from . import plan_review_stamp
from . import material_review_record
from . import qc_staff_register
from . import site_staff_register
from . import quality_evaluation
from . import engineer_supervision_record
from . import technician_sign_sheet
from . import soil_transport_attachments
