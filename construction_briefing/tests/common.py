# -*- coding: utf-8 -*-
"""測試用的小底版：用 python-pptx 現做（不放真的簡報檔進 repo）。三張：文字、表格、圖表。"""
import io
import zipfile

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.oxml.ns import qn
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
