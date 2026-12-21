# -*- coding: utf-8 -*-
"""測試用的小底版：用 python-pptx 現做（不放真的簡報檔進 repo）。三張：文字、表格、圖表。

0.3.0 另有兩份：make_photo_template（只有照片頁）、make_second_template（第二版各章各一張）。
"""
import io
import zipfile

from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.oxml.ns import qn
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.util import Inches, Pt

BLANK_LAYOUT = 6
SPLIT_TOKEN_PARTS = (('工程：{{pro', 20), ('ject.na', 28), ('me}}（{{briefing.date}}）', 20))
TABLE_HEADERS = ('項次', '名稱', '結果')
TABLE_ROW_TOKENS = ('{{row.no}}', '{{row.name}}', '{{row.finalReviewResult}}')
TABLE_TITLE = '送審表（第 {{page.no}}／{{page.total}} 張）應送 {{review.total}} 項'
SUMMARY_TEXT = '工期 {{workday.text}}；進度 {{progress.text}}；缺失 {{defect.total}} 件、已結案 {{defect.closed}} 件'


def make_template(three_d=False, body_rows=3, extra_text=None):
    """回一份小底版的位元組。three_d：把圓餅改成立體圓餅；extra_text：多放一個文字框（測不認得的代號）。"""
    presentation = Presentation()
    blank = presentation.slide_layouts[BLANK_LAYOUT]
    # 第 1 張：文字（第一個代號故意拆成三段、字級不同）
    slide = presentation.slides.add_slide(blank)
    paragraph = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text_frame.paragraphs[0]
    for part, size in SPLIT_TOKEN_PARTS:
        run = paragraph.add_run()
        run.text = part
        run.font.size = Pt(size)
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(1)).text_frame.text = SUMMARY_TEXT
    if extra_text:
        slide.shapes.add_textbox(Inches(1), Inches(3), Inches(8), Inches(1)).text_frame.text = extra_text
    # 第 2 張：表格（表頭＋body_rows 列資料列）
    slide = presentation.slides.add_slide(blank)
    slide.shapes.add_textbox(Inches(1), Inches(0.3), Inches(8), Inches(0.6)).text_frame.text = TABLE_TITLE
    frame = slide.shapes.add_table(1 + body_rows, len(TABLE_HEADERS), Inches(1), Inches(1.2), Inches(8), Inches(3))
    frame.name = 'table:review'
    for index, head in enumerate(TABLE_HEADERS):
        frame.table.cell(0, index).text = head
    for index, token in enumerate(TABLE_ROW_TOKENS):
        frame.table.cell(1, index).text = token
    # 第 3 張：圓餅
    slide = presentation.slides.add_slide(blank)
    data = CategoryChartData()
    data.categories = ['甲', '乙']
    data.add_series('件數', (1, 2))
    chart_frame = slide.shapes.add_chart(XL_CHART_TYPE.PIE, Inches(1), Inches(1), Inches(6), Inches(4), data)
    chart_frame.name = 'chart:defect_category'
    if three_d:
        chart_frame.chart._chartSpace.chart.plotArea.find(qn('c:pieChart')).tag = qn('c:pie3DChart')
    output = io.BytesIO()
    presentation.save(output)
    return output.getvalue()


def read_back(content):
    """把產出的簡報讀回來：{'texts': [每張的文字…], 'tables': [[每列的格子…]…], 'chart': (類別, 數值), 'slides': 張數, 'pie3d': bool}"""
    presentation = Presentation(io.BytesIO(content))
    texts, tables, chart, pie3d = [], [], None, False
    for slide in presentation.slides:
        slide_text = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                slide_text.append(shape.text_frame.text)
            if getattr(shape, 'has_table', False) and shape.has_table:
                tables.append([[cell.text for cell in row.cells] for row in shape.table.rows])
            if getattr(shape, 'has_chart', False) and shape.has_chart:
                space = shape.chart_part._element
                categories = [point.findtext(qn('c:v')) for point in space.iter(qn('c:pt'))
                              if point.getparent().getparent().tag == qn('c:strRef')
                              and point.getparent().getparent().getparent().tag == qn('c:cat')]
                numbers = [float(point.findtext(qn('c:v'))) for point in space.iter(qn('c:pt'))
                           if point.getparent().tag == qn('c:numCache')]
                chart = (categories, numbers)
                pie3d = space.find('.//' + qn('c:pie3DChart')) is not None
        texts.append(slide_text)
    return {'texts': texts, 'tables': tables, 'chart': chart, 'slides': len(presentation.slides), 'pie3d': pie3d}


def break_package(content, drop=None, replace=None, add=None):
    """把一份 pptx 重新打包：drop＝拿掉的部件路徑、replace＝{路徑: 新內容}、add＝{路徑: 內容}。回位元組。"""
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as source, \
            zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            if info.filename == drop:
                continue
            target.writestr(info.filename, (replace or {}).get(info.filename, source.read(info.filename)))
        for name, data in (add or {}).items():
            target.writestr(name, data)
    return output.getvalue()


# ── 0.3.0：照片頁與第二版各章 ───────────────────────────────────────────
PHOTO_TITLE = '照片（第 {{page.no}}／{{page.total}} 張）共 {{photo.total}} 張'
PHOTO_CAPTION = '{{photo.no}}｜{{photo.date}}｜{{photo.caption}}'
PHOTO_SLOT_SIZE = (Inches(3), Inches(3))          # 正方形的格子：橫的照片上下留白、直的左右留白
PHOTO_SLOT_GAP = Inches(0.3)
PHOTO_SLOT_TOP = Inches(1.5)
SECOND_TEXT = ('估驗 {{estimate.text}}；計畫書 {{plan.total}}／{{plan.submitted}}／{{plan.approved}}；'
               '送審 {{review.total}}／{{review.submitted}}／{{review.approved}}；檢試驗 {{test.total}} 次 {{test.items}} 項 '
               '合格 {{test.pass}} 待判定 {{test.pending}}；降雨 {{rain.total}}／{{rain.logDays}}；自主檢查 {{inspection.total}}｜{{inspection.text}}；檢試驗項目 {{test.standards}}；'
               '工作項目合計 {{works.total}}；照片 {{photo.total}}')
SECOND_TABLES = (
    ('works', ('{{row.no}}', '{{row.name}}', '{{row.amount}}', '{{row.weight}}', '{{row.doneAmount}}', '{{row.doneRate}}')),
    ('plan', ('{{row.itemNo}}', '{{row.name}}', '{{row.firstSubmit}}', '{{row.authorityApprove}}')),
    ('inspection', ('{{row.no}}', '{{row.type}}', '{{row.count}}', '{{row.pass}}', '{{row.fail}}', '{{row.passRate}}')),
    ('test', ('{{row.no}}', '{{row.name}}', '{{row.items}}', '{{row.count}}', '{{row.pass}}', '{{row.fail}}', '{{row.pending}}',
              '{{row.lastDate}}')),
    ('rain', ('{{row.month}}', '{{row.logDays}}', '{{row.rainDays}}')),
)
SECOND_BODY_ROWS = 6


def make_image(width, height, color=(200, 30, 30), fmt='JPEG', orientation=None, mode='RGB'):
    """一張純色的圖。orientation：EXIF 的方向（6＝手機直拍，存檔是橫的、要轉 90 度才正）。"""
    image = Image.new(mode, (width, height), color if mode == 'RGB' else color + (128,))
    output = io.BytesIO()
    options = {}
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        options['exif'] = exif
    image.save(output, fmt, **options)
    return output.getvalue()


def _add_photo_slots(slide, slots, key='construction', captions=True):
    width, height = PHOTO_SLOT_SIZE
    for index in range(slots):
        left = Inches(0.4) + index * (width + PHOTO_SLOT_GAP)
        if captions:
            caption = slide.shapes.add_textbox(left, PHOTO_SLOT_TOP - Inches(0.5), width, Inches(0.4))
            caption.name = 'caption:' + key
            caption.text_frame.text = PHOTO_CAPTION
        slot = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, PHOTO_SLOT_TOP, width, height)
        slot.name = 'photo:' + key
        slot.text_frame.text = '照片位置'


def make_photo_template(slots=2, with_table=False, orphan_caption=False):
    """一張照片頁：slots 個方框＋圖說。with_table：同一張再放一張會加頁的表（測「兩樣都放不下」）。"""
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[BLANK_LAYOUT])
    slide.shapes.add_textbox(Inches(0.4), Inches(0.2), Inches(8), Inches(0.5)).text_frame.text = PHOTO_TITLE
    _add_photo_slots(slide, slots)
    if orphan_caption:
        box = slide.shapes.add_textbox(Inches(0.4), Inches(6), Inches(3), Inches(0.4))
        box.name = 'caption:nothing'
        box.text_frame.text = '{{photo.caption}}'
    if with_table:
        frame = slide.shapes.add_table(2, 1, Inches(0.4), Inches(5), Inches(4), Inches(1))
        frame.name = 'table:review'
        frame.table.cell(0, 0).text = '名稱'
        frame.table.cell(1, 0).text = '{{row.name}}'
    output = io.BytesIO()
    presentation.save(output)
    return output.getvalue()


def make_second_template(photo_slots=2):
    """第二版各章各一張：一行文字、五張表、進度曲線（折線圖）、照片頁。"""
    presentation = Presentation()
    blank = presentation.slide_layouts[BLANK_LAYOUT]
    slide = presentation.slides.add_slide(blank)
    slide.shapes.add_textbox(Inches(0.4), Inches(0.4), Inches(9), Inches(2)).text_frame.text = SECOND_TEXT
    for key, tokens in SECOND_TABLES:
        slide = presentation.slides.add_slide(blank)
        frame = slide.shapes.add_table(1 + SECOND_BODY_ROWS, len(tokens), Inches(0.4), Inches(0.6), Inches(9), Inches(4))
        frame.name = 'table:' + key
        for index, token in enumerate(tokens):
            frame.table.cell(0, index).text = '欄 %d' % (index + 1)
            frame.table.cell(1, index).text = token
    slide = presentation.slides.add_slide(blank)
    data = CategoryChartData()
    data.categories = ['1 月', '2 月']
    data.add_series('預定', (10, 100))
    data.add_series('實際', (8, None))
    slide.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, Inches(0.4), Inches(0.6), Inches(9), Inches(4), data).name = 'chart:progress_curve'
    slide = presentation.slides.add_slide(blank)
    slide.shapes.add_textbox(Inches(0.4), Inches(0.2), Inches(8), Inches(0.5)).text_frame.text = PHOTO_TITLE
    _add_photo_slots(slide, photo_slots)
    output = io.BytesIO()
    presentation.save(output)
    return output.getvalue()


def read_slides(content):
    """逐張讀回：[{'texts': [...], 'pictures': [(名稱, 左, 上, 寬, 高)…], 'tables': {名稱: [[格…]…]}, 'charts': {名稱: {數列: [值或 None…]}},
    'categories': {名稱: [類別…]}, 'names': [圖形名稱…]}]"""
    presentation = Presentation(io.BytesIO(content))
    slides = []
    for slide in presentation.slides:
        entry = {'texts': [], 'pictures': [], 'tables': {}, 'charts': {}, 'categories': {}, 'names': []}
        for shape in slide.shapes:
            entry['names'].append(shape.name)
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                entry['pictures'].append((shape.name, shape.left, shape.top, shape.width, shape.height))
            elif shape.has_text_frame:
                entry['texts'].append(shape.text_frame.text)
            if getattr(shape, 'has_table', False) and shape.has_table:
                entry['tables'][shape.name] = [[cell.text for cell in row.cells] for row in shape.table.rows]
            if getattr(shape, 'has_chart', False) and shape.has_chart:
                plot = shape.chart.plots[0]
                entry['categories'][shape.name] = list(plot.categories)
                entry['charts'][shape.name] = {series.name: list(series.values) for series in plot.series}
        slides.append(entry)
    return slides
