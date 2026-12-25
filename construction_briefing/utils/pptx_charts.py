# -*- coding: utf-8 -*-
"""把一張統計圖畫進投影片的方框（python-pptx 的原生圖表與表格，在 PowerPoint 裡改得了）。

畫法跟公司儀表板「統計圖表」頁同一套（charts.js）：同一組顏色、名稱長的柱狀圖改橫條、圓餅最多六塊、
圓餅旁邊放一張對齊、沒有框線的表（1223 會議老闆：「類似用表格，但是可以沒有框線」）。
"""
from decimal import ROUND_HALF_UP, Decimal

try:
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls, qn
    from pptx.util import Pt
except ImportError:
    # 少了 python-pptx 時整個模組照樣載入（原因見 pptx_fill.py）；真的要畫圖以前，fill_presentation 就會報錯
    CategoryChartData = RGBColor = XL_CHART_TYPE = XL_LABEL_POSITION = XL_LEGEND_POSITION = None
    MSO_ANCHOR = PP_ALIGN = parse_xml = nsdecls = qn = Pt = None

CHART_BAR, CHART_PIE, CHART_RADAR = 'bar', 'pie', 'radar'
CHART_SCHEDULE = 'schedule'                 # 施工進度表：這個工程的工期、進度、估驗，同一把 0～100% 的尺
# 顏色與幾個門檻要跟 charts.js 一樣（tests/test_briefing_charts.py 逐項比對）
SERIES_COLORS = ('2a78d6', 'eb6834', '1baf7a', 'eda100', 'e87ba4', '008300')
ROLE_COLORS = {'good': '0ca30c', 'warning': 'fab219', 'critical': 'd03b3b', 'neutral': '9aa3ad'}
PIE_MAX_SLICES = 6
HORIZONTAL_LABEL_LENGTH = 6
HORIZONTAL_CATEGORY_COUNT = 8
OTHER_KEY, OTHER_LABEL = 'other', '其他'
INK, MUTE = '2b2f36', '6c757d'
PERCENT_UNIT = '%'
CHART_NAME = '統計圖 %s'
TABLE_NAME = '統計表 %s'
AXIS_FONT, LABEL_FONT, TABLE_FONT, TABLE_HEAD_FONT = 14, 16, 18, 14     # 級數：投影看得清楚
BAR_GAP_WIDTH = 60                          # 柱子之間的空隙（柱寬的百分之幾）
PIE_SHARE_OF_BOX = 0.46                     # 圓餅佔方框左邊多寬，其餘給表
# 圓餅（不含外側的占比）佔左半邊的範圍：左、上、寬、高的比例。不設的話 PowerPoint 會把圓餅撐到最寬，左右兩側的占比壓在圓上
PIE_PLOT_AREA = (0.16, 0.12, 0.68, 0.76)
PIE_TABLE_GAP = 0.03
PIE_TABLE_COLUMNS = (0.07, 0.49, 0.22, 0.22)    # 色塊、名稱、數量、占比各佔表寬多少
PIE_TABLE_ROW_POINTS = 34
SWATCH = '■'
# 施工進度表：左邊橫條、右邊數字表。顏色跟施工進度表頁同一個意思（已過工期、實際＝綠，預定＝橘，已估驗＝紫）
SCHEDULE_COLORS = {'elapsed': '1baf7a', 'planned': 'eda100', 'actual': '008300', 'estimate': '7b5ea7'}
SCHEDULE_CHART_SHARE = 0.56
SCHEDULE_TABLE_COLUMNS = (0.24, 0.76)
SCHEDULE_TABLE_FONT = 14
SCHEDULE_ROW_POINTS = 40
SCHEDULE_AXIS_STEP = 25
SCHEDULE_LABEL_ROOM = 15                    # 最長那一條右邊至少留幾個百分點寫數字，不夠就把尺再加一格
HIDE_ZERO_FORMAT = '%s;-%s;;'               # 多條數列時 0 不標字：沒有柱子，只會跟別的 0 疊成一團
NO_STYLE_NO_GRID = '{2D5ABB26-0587-4C30-8999-92F81FD0307C}'     # PowerPoint 內建的「無樣式、無格線」


def pie_slices(categories, values):
    """圓餅的各塊：值是 0 的不畫；超過 PIE_MAX_SLICES 塊時最小的併成「其他」（與 charts.js 的 pieSlices 相同）。"""
    slices = [dict(category, value=value or 0) for category, value in zip(categories, values) if value and value > 0]
    if len(slices) <= PIE_MAX_SLICES:
        return slices
    named = sorted((item for item in slices if item['key'] != OTHER_KEY), key=lambda item: -item['value'])
    kept = named[:PIE_MAX_SLICES - 1]
    rest = sum(item['value'] for item in slices) - sum(item['value'] for item in kept)
    return kept + [{'key': OTHER_KEY, 'label': OTHER_LABEL, 'role': 'neutral', 'value': rest}]


def category_colors(categories):
    """每一塊的顏色：類別本身有好壞意義的用狀態色，其餘照順序用序列色。"""
    colors, used = [], 0
    for category in categories:
        role = category.get('role')
        if role in ROLE_COLORS:
            colors.append(ROLE_COLORS[role])
        else:
            colors.append(SERIES_COLORS[used % len(SERIES_COLORS)])
            used += 1
    return colors


def number_text(value):
    return '{:,.0f}'.format(value) if float(value).is_integer() else '{:,.2f}'.format(value).rstrip('0').rstrip('.')


def share_text(value, total):
    """占比，小數一位、四捨五入（PowerPoint 與 charts.js 都是這樣；Python 的 % 格式遇到 76.25 會寫成 76.2）。"""
    if not total:
        return ''
    ratio = Decimal(str(value)) * 100 / Decimal(str(total))
    return '%s%%' % ratio.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


def _paint(target, color):
    target.fill.solid()
    target.fill.fore_color.rgb = RGBColor.from_string(color.upper())


def _font(font, size, color=INK, bold=False):
    font.size, font.bold = Pt(size), bold
    font.color.rgb = RGBColor.from_string(color.upper())


def _add_chart(slide, chart_type, box, categories, series, number_format, name):
    data = CategoryChartData(number_format=number_format)
    data.categories = categories
    for label, values in series:
        data.add_series(label, values)
    frame = slide.shapes.add_chart(chart_type, *box, data)
    frame.name = CHART_NAME % name
    frame.chart.has_title = False
    _font(frame.chart.font, AXIS_FONT)
    return frame.chart


def _fix_plot_area(chart, area):
    """把繪圖區固定在圖表框裡的某一塊（左、上、寬、高的比例，不含資料標籤）。"""
    plot_area = chart._chartSpace.chart.plotArea
    for old in plot_area.findall(qn('c:layout')):
        plot_area.remove(old)
    values = ''.join('<c:%s val="%s"/>' % pair for pair in zip(('x', 'y', 'w', 'h'), area))
    plot_area.insert(0, parse_xml(
        '<c:layout %s><c:manualLayout><c:layoutTarget val="inner"/><c:xMode val="edge"/><c:yMode val="edge"/>%s'
        '</c:manualLayout></c:layout>' % (nsdecls('c'), values)))


def _draw_pie(slide, box, data, name):
    left, top, width, height = box
    slices = pie_slices(data['categories'], data['series'][0]['values'])
    colors = category_colors(slices)
    total = sum(item['value'] for item in slices)
    pie_width = int(width * PIE_SHARE_OF_BOX)
    chart = _add_chart(slide, XL_CHART_TYPE.PIE, (left, top, pie_width, height),
                       [item['label'] for item in slices], [(data['series'][0]['label'], [item['value'] for item in slices])],
                       'General', name)
    chart.has_legend = False
    _fix_plot_area(chart, PIE_PLOT_AREA)
    plot = chart.plots[0]
    plot.has_data_labels = True
    labels = plot.data_labels
    labels.show_percentage, labels.show_value = True, False
    labels.number_format, labels.number_format_is_linked = '0.0%', False
    labels.position = XL_LABEL_POSITION.OUTSIDE_END
    _font(labels.font, LABEL_FONT, bold=True)
    for index, color in enumerate(colors):
        _paint(plot.series[0].points[index].format, color)
    unit = data.get('unit') or ''
    rows = [('', '項目', '數量（%s）' % unit if unit else '數量', '占比')]
    rows += [(SWATCH, item['label'], number_text(item['value']), share_text(item['value'], total)) for item in slices]
    rows.append(('', '合計', number_text(total), share_text(total, total)))
    table_left = left + pie_width + int(width * PIE_TABLE_GAP)
    table_width = left + width - table_left
    row_height = min(Pt(PIE_TABLE_ROW_POINTS), height // len(rows))
    table_top = top + max((height - row_height * len(rows)) // 2, 0)
    frame = slide.shapes.add_table(len(rows), len(PIE_TABLE_COLUMNS), table_left, table_top, table_width, row_height * len(rows))
    frame.name = TABLE_NAME % name
    table = frame.table
    properties = table._tbl.tblPr
    for flag in ('firstRow', 'bandRow'):
        properties.set(flag, '0')
    properties.find(qn('a:tableStyleId')).text = NO_STYLE_NO_GRID
    for index, ratio in enumerate(PIE_TABLE_COLUMNS):
        table.columns[index].width = int(table_width * ratio)
    last = len(rows) - 1
    for row_index, texts in enumerate(rows):
        table.rows[row_index].height = row_height
        for column, text in enumerate(texts):
            cell = table.cell(row_index, column)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = Pt(4)
            cell.margin_top = cell.margin_bottom = Pt(1)
            paragraph = cell.text_frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.LEFT if column < 2 else PP_ALIGN.RIGHT
            run = paragraph.add_run()
            run.text = text
            if row_index == 0:
                _font(run.font, TABLE_HEAD_FONT, MUTE)
            elif column == 0 and text:
                _font(run.font, TABLE_FONT, colors[row_index - 1])
            else:
                _font(run.font, TABLE_FONT, bold=row_index == last)


def _draw_bar(slide, box, data, name):
    categories, series = data['categories'], data['series']
    single = len(series) == 1
    horizontal = (max(len(category['label']) for category in categories) > HORIZONTAL_LABEL_LENGTH
                  or len(categories) > HORIZONTAL_CATEGORY_COUNT)
    number_format = '0.0"%"' if data.get('unit') == PERCENT_UNIT else '#,##0'
    chart = _add_chart(slide, XL_CHART_TYPE.BAR_CLUSTERED if horizontal else XL_CHART_TYPE.COLUMN_CLUSTERED, box,
                       [category['label'] for category in categories],
                       [(item['label'], item['values']) for item in series], number_format, name)
    plot = chart.plots[0]
    plot.gap_width = BAR_GAP_WIDTH
    plot.has_data_labels = True
    plot.data_labels.show_value = True
    label_format = number_format if single else HIDE_ZERO_FORMAT % (number_format, number_format)
    plot.data_labels.number_format, plot.data_labels.number_format_is_linked = label_format, False
    plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    _font(plot.data_labels.font, AXIS_FONT)
    if horizontal:
        chart.category_axis.reverse_order = True        # 橫條由上到下照清單順序（PowerPoint 預設由下往上）
    chart.value_axis.visible = False                    # 數字已經寫在柱子旁邊
    chart.value_axis.has_major_gridlines = False
    chart.value_axis.minimum_scale = 0
    if single:
        # 一條數列：每根柱子同一個顏色，類別本身有好壞意義的那一根用狀態色（與 charts.js 的 barColors 相同）
        for index, category in enumerate(categories):
            _paint(plot.series[0].points[index].format, ROLE_COLORS.get(category.get('role'), SERIES_COLORS[0]))
    else:
        _legend(chart)
        for index, item in enumerate(plot.series):
            _paint(item.format, SERIES_COLORS[index % len(SERIES_COLORS)])
    chart.has_legend = not single


def _legend(chart):
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.BOTTOM
    chart.legend.include_in_layout = False
    _font(chart.legend.font, AXIS_FONT)


def _draw_radar(slide, box, data, name):
    chart = _add_chart(slide, XL_CHART_TYPE.RADAR_MARKERS, box, [category['label'] for category in data['categories']],
                       [(item['label'], item['values']) for item in data['series']], '#,##0', name)
    for index, item in enumerate(chart.plots[0].series):
        color = RGBColor.from_string(SERIES_COLORS[index % len(SERIES_COLORS)].upper())
        item.format.line.color.rgb = color
        item.format.line.width = Pt(2.25)
        _paint(item.marker.format, SERIES_COLORS[index % len(SERIES_COLORS)])
    if len(data['series']) > 1:
        _legend(chart)
    else:
        chart.has_legend = False


def _draw_schedule(slide, box, data, name):
    """施工進度表：data＝{'bars': [{'key', 'label', 'value'（%）}], 'rows': [(名稱, 文字)]}。圖和表都是 PowerPoint 原生的。"""
    left, top, width, height = box
    bars = data['bars']
    chart_width = int(width * SCHEDULE_CHART_SHARE)
    chart = _add_chart(slide, XL_CHART_TYPE.BAR_CLUSTERED, (left, top, chart_width, height), [item['label'] for item in bars],
                       [('%', [item['value'] for item in bars])], '0.0"%"', name)
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = BAR_GAP_WIDTH
    plot.has_data_labels = True
    plot.data_labels.show_value = True
    plot.data_labels.number_format, plot.data_labels.number_format_is_linked = '0.0"%"', False
    plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    _font(plot.data_labels.font, LABEL_FONT, bold=True)
    chart.category_axis.reverse_order = True            # 由上到下照清單順序
    # 固定 0～100% 的尺（超過 100 的往上加一格），不讓 PowerPoint 照最大值縮放：30% 就要看起來是三成
    axis = chart.value_axis
    top_value = max([100] + [item['value'] for item in bars])
    limit = -(-top_value // SCHEDULE_AXIS_STEP) * SCHEDULE_AXIS_STEP
    if limit - max(item['value'] for item in bars) < SCHEDULE_LABEL_ROOM:
        limit += SCHEDULE_AXIS_STEP
    axis.minimum_scale, axis.maximum_scale = 0, limit
    axis.major_unit = SCHEDULE_AXIS_STEP
    axis.tick_labels.number_format, axis.tick_labels.number_format_is_linked = '0"%"', False
    axis.has_major_gridlines = True
    axis.major_gridlines.format.line.color.rgb = RGBColor.from_string('E6E8EB')
    for index, item in enumerate(bars):
        _paint(plot.series[0].points[index].format, SCHEDULE_COLORS[item['key']])
    rows = data['rows']
    table_left = left + chart_width + int(width * PIE_TABLE_GAP)
    table_width = left + width - table_left
    row_height = min(Pt(SCHEDULE_ROW_POINTS), height // len(rows))
    table_top = top + max((height - row_height * len(rows)) // 2, 0)
    frame = slide.shapes.add_table(len(rows), 2, table_left, table_top, table_width, row_height * len(rows))
    frame.name = TABLE_NAME % name
    table = frame.table
    for flag in ('firstRow', 'bandRow'):
        table._tbl.tblPr.set(flag, '0')
    table._tbl.tblPr.find(qn('a:tableStyleId')).text = NO_STYLE_NO_GRID
    for index, ratio in enumerate(SCHEDULE_TABLE_COLUMNS):
        table.columns[index].width = int(table_width * ratio)
    for row_index, texts in enumerate(rows):
        table.rows[row_index].height = row_height
        for column, text in enumerate(texts):
            cell = table.cell(row_index, column)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = Pt(4)
            cell.margin_top = cell.margin_bottom = Pt(1)
            run = cell.text_frame.paragraphs[0].add_run()
            run.text = text
            _font(run.font, SCHEDULE_TABLE_FONT, MUTE if column == 0 else INK)


DRAWERS = {CHART_PIE: _draw_pie, CHART_BAR: _draw_bar, CHART_RADAR: _draw_radar, CHART_SCHEDULE: _draw_schedule}


def draw_statistics_chart(slide, box, chart_type, data, name):
    """在 slide 的 box（左、上、寬、高）畫一張統計圖。data＝get_dash_chart_data 的回傳（categories／series／unit）。"""
    DRAWERS[chart_type](slide, box, data, name)
