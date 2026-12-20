# -*- coding: utf-8 -*-
"""查核簡報：把資料填進 pptx 底版（只用 python-pptx，不碰 Odoo，可以單獨測）。

1209 會議老闆：「我直接按一個輸出，他就會…簡報出來」「每個元件都是要可以被編輯的」——
所以做法是「拿公司自己的簡報當底版抽換」，產出來的文字、表格、圖表都還是 PowerPoint 的原生元件。

底版怎麼準備（每家公司自己的簡報檔整理一次）：

* 文字：要換的地方寫 ``{{代號}}``，例如 ``{{project.name}}``。PowerPoint 常把一段字拆成好幾段
  （中途換過字型、被拼字檢查切開），代號被拆開也換得到；換進去的字沿用代號開頭那一段的字型。
* 表格：在「選取窗格」把表格命名成 ``table:名稱``。表頭照畫；資料列畫幾列，一張投影片就放幾筆——
  第一列資料列的每一格寫 ``{{row.欄位}}``，其餘資料列只是佔位置（會換成第一列的樣子）。
  資料比一張放得下的多，那一張投影片會自動複製成第二張、第三張……同一張上可以寫
  ``{{page.no}}``、``{{page.total}}``（第幾張／共幾張）。
* 圖表：在「選取窗格」把圖表命名成 ``chart:名稱``。只換類別與數值，樣式、顏色、標籤設定都留著。

產出前檢查：還有沒換掉的 ``{{…}}``、底版要的表格或圖表沒有資料，都報錯不出檔
（寧可不出，也不要把代號印在簡報上交出去）。
"""
import copy
import functools
import io
import logging
import re
import zipfile

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.shapes.group import GroupShape

TOKEN_RE = re.compile(r'\{\{\s*([A-Za-z0-9_.]+)\s*\}\}')
TABLE_PREFIX = 'table:'
CHART_PREFIX = 'chart:'
ROW_PREFIX = 'row.'
PAGE_NO = 'page.no'
PAGE_TOTAL = 'page.total'
NO_DATA_TEXT = '（無資料）'
BYTES_PER_MB = 1024 * 1024
# 底版解開後的總量上限。pptx 是壓縮檔，幾百 KB 的檔解開可以有幾百 MB，python-pptx 又是整包讀進記憶體。
# 這裡看的是壓縮檔自己宣告的大小：擋得住誤傳的大檔，擋不住故意把大小寫假的檔——現在只有系統管理員能上傳；
# 要開放給別人上傳以前，得改成實際邊解邊算。
MAX_UNPACKED_BYTES = 200 * BYTES_PER_MB
# 其中的 XML（投影片、版面、圖表…）另外設一個小得多的上限：XML 讀進來會展開成物件，吃的記憶體是檔案大小的十倍上下
# （50 MB 的投影片 XML 實測多吃約 640 MB）。真實的 46 張查核簡報 XML 合計 2.5 MB，20 MB 是它的八倍。
# 用副檔名認 XML：一樣擋不住故意把 XML 取成別種檔名的檔。
MAX_XML_BYTES = 20 * BYTES_PER_MB
XML_SUFFIXES = ('.xml', '.rels', '.vml')
CANNOT_OPEN_MESSAGE = '底版打不開，請確認它是 .pptx 檔（不是 .ppt，也沒有加密碼）。（%s）'
BROKEN_MESSAGE = '底版裡面有壞掉的地方，系統讀不了；請用 PowerPoint 打開它、另存成一份新的 .pptx 再上傳。'
TOO_BIG_MESSAGE = '底版解開後有 %d MB，超過上限 %d MB；請把很大的圖片或影片拿掉再上傳。'
TOO_MUCH_XML_MESSAGE = '底版不算圖片的內容解開後有 %d MB，超過上限 %d MB；一般的簡報不會這麼大，請確認這個檔。'
LINE_BREAK_AS = '　'            # 換進去的字如果有換行，改成全形空白（一段文字裡的換行 PowerPoint 不認）
# 複製投影片時要跟著改的關聯代號屬性（圖片、連結）
REL_ATTRIBUTES = (qn('r:embed'), qn('r:link'), qn('r:id'), qn('r:pict'))
# 複製投影片時不複製的關聯：版面配置由新投影片自己帶、備忘稿不帶
SKIP_REL_TYPES = (RT.SLIDE_LAYOUT, RT.NOTES_SLIDE)
# 這幾種關聯指向「每張投影片自己一份」的東西（圖表有自己的資料檔），共用同一份會互相蓋掉，所以不自動加頁
UNSHARABLE_REL_TYPES = (RT.CHART,)
SHAPE_TREE_FIXED_CHILDREN = 2   # spTree 的頭兩個子元素是群組本身的屬性，不是圖形
# python-pptx 認不得的立體圖型（換資料時會丟 ValueError），資料的結構跟平面版一樣：
# 換資料的那一下先把它當平面版處理，換完改回原本的圖型（樣式、立體設定都不動）
PLOT_TAG_STAND_INS = {
    qn('c:pie3DChart'): qn('c:pieChart'),
    qn('c:bar3DChart'): qn('c:barChart'),
    qn('c:line3DChart'): qn('c:lineChart'),
}
STAND_IN_MARK = 'briefingOriginalTag'       # 暫時記在元素上的原本圖型，換完資料就拿掉


_logger = logging.getLogger(__name__)


class BriefingFillError(Exception):
    """底版或資料有問題、不能出檔。訊息是給操作的人看的白話。"""


def iter_shapes(shapes):
    """走過所有圖形，群組裡面的也算。"""
    for shape in shapes:
        yield shape
        if isinstance(shape, GroupShape):
            yield from iter_shapes(shape.shapes)


def _paragraphs(shape):
    """這個圖形裡所有的段落：文字框的，加上表格每一格的。"""
    if getattr(shape, 'has_text_frame', False) and shape.has_text_frame:
        yield from shape.text_frame.paragraphs
    if getattr(shape, 'has_table', False) and shape.has_table:
        for row in shape.table.rows:
            for cell in row.cells:
                yield from cell.text_frame.paragraphs


def _clean(value):
    if value is None or value is False:
        return ''
    return str(value).replace('\r\n', '\n').replace('\r', '\n').replace('\n', LINE_BREAK_AS)


def substitute_runs(runs, lookup):
    """把一段文字（好幾個 run）裡的代號換掉。lookup(代號) 回字串，或回 None 表示不認得（原樣留著）。

    代號可能橫跨好幾個 run：換進去的字放在代號開頭那個 run，中間的 run 清空，結尾那個 run 留下代號之後的字。
    換過的位置不再往回看（資料本身剛好長得像代號時，不會被當成代號再換一次）。
    回傳 (換掉了哪些代號, 不認得的代號)；不認得的只算底版原本寫的，換進去的資料長得像代號不算。
    """
    used, unknown = [], []
    search_from = 0
    while True:
        texts = [run.text for run in runs]
        joined = ''.join(texts)
        match, value = None, None
        for candidate in TOKEN_RE.finditer(joined, search_from):
            value = lookup(candidate.group(1))
            if value is not None:
                match = candidate
                break
            unknown.append(candidate.group(1))
            search_from = candidate.end()
        if match is None:
            return used, unknown
        value = _clean(value)
        position = 0
        first = last = None
        for index, text in enumerate(texts):
            if first is None and match.start() < position + len(text):
                first, first_offset = index, match.start() - position
            if first is not None and match.end() <= position + len(text):
                last, last_offset = index, match.end() - position
                break
            position += len(text)
        if first == last:
            runs[first].text = texts[first][:first_offset] + value + texts[first][last_offset:]
        else:
            runs[first].text = texts[first][:first_offset] + value
            for index in range(first + 1, last):
                runs[index].text = ''
            runs[last].text = texts[last][last_offset:]
        used.append(match.group(1))
        search_from = match.start() + len(value)


def _substitute_shape(shape, lookup):
    used, unknown = [], []
    for paragraph in _paragraphs(shape):
        done, missing = substitute_runs(paragraph.runs, lookup)
        used.extend(done)
        unknown.extend(missing)
    return used, unknown


def _named(slide, prefix):
    """這一張上名字是「前綴＋名稱」的圖形：[(名稱, 圖形)]"""
    found = []
    for shape in iter_shapes(slide.shapes):
        name = (shape.name or '').strip()
        if name.startswith(prefix) and name[len(prefix):].strip():
            found.append((name[len(prefix):].strip(), shape))
    return found


# ── 表格 ────────────────────────────────────────────────────────────────
def _table_pattern(key, shape):
    """表格的資料列從哪一列開始、一張放幾列。回 (第一列資料列的位置, 一張幾列)。"""
    if not getattr(shape, 'has_table', False) or not shape.has_table:
        raise BriefingFillError('底版裡名字是「%s%s」的東西不是表格。' % (TABLE_PREFIX, key))
    rows = list(shape.table.rows)
    for index, row in enumerate(rows):
        text = ''.join(cell.text_frame.text for cell in row.cells)
        if any(name.startswith(ROW_PREFIX) for name in TOKEN_RE.findall(text)):
            return index, len(rows) - index
    raise BriefingFillError(
        '底版的表格「%s%s」找不到資料列：請在第一列資料列的格子裡寫 {{row.欄位}}。' % (TABLE_PREFIX, key))


def _fill_table(shape, pattern_index, page_rows, lookup):
    """把這一張的資料列換成 page_rows（每筆一個 dict）。沒有資料時留一列寫「（無資料）」。"""
    table = shape.table
    tbl = table._tbl
    rows = list(tbl.tr_lst)
    pattern = copy.deepcopy(rows[pattern_index])
    for tr in rows[pattern_index:]:
        tbl.remove(tr)
    data = list(page_rows) or [None]
    for _ in data:
        tbl.append(copy.deepcopy(pattern))
    used, unknown = [], []
    for row, values in zip(list(table.rows)[pattern_index:], data):
        def row_lookup(name, values=values):
            if name.startswith(ROW_PREFIX):
                if values is None:
                    return ''
                key = name[len(ROW_PREFIX):]
                return values[key] if key in values else None
            return lookup(name)
        for cell in row.cells:
            for paragraph in cell.text_frame.paragraphs:
                done, missing = substitute_runs(paragraph.runs, row_lookup)
                used.extend(done)
                unknown.extend(missing)
        if values is None:
            first = row.cells[0].text_frame.paragraphs[0]
            if first.runs:
                first.runs[0].text = NO_DATA_TEXT
            else:
                first.add_run().text = NO_DATA_TEXT
    # 表頭那幾列也可能寫了代號
    for row in list(table.rows)[:pattern_index]:
        for cell in row.cells:
            for paragraph in cell.text_frame.paragraphs:
                done, missing = substitute_runs(paragraph.runs, lookup)
                used.extend(done)
                unknown.extend(missing)
    return used, unknown


# ── 複製投影片（表格一張放不下時加頁）──────────────────────────────────
def clone_slide(presentation, source, position):
    """複製一張投影片，放到第 position 張（0 起）。圖片與連結跟著複製；有圖表的不能複製。"""
    new = presentation.slides.add_slide(source.slide_layout)
    tree = new.shapes._spTree
    for element in list(tree)[SHAPE_TREE_FIXED_CHILDREN:]:
        tree.remove(element)
    rel_map = {}
    for rel in source.part.rels.values():
        if rel.reltype in SKIP_REL_TYPES:
            continue
        if rel.reltype in UNSHARABLE_REL_TYPES:
            raise BriefingFillError('底版裡要自動加頁的那一張（有資料很多的表格）上面還放了圖表；請把圖表移到別張。')
        if rel.is_external:
            rel_map[rel.rId] = new.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        else:
            rel_map[rel.rId] = new.part.relate_to(rel.target_part, rel.reltype)
    for element in list(source.shapes._spTree)[SHAPE_TREE_FIXED_CHILDREN:]:
        copied = copy.deepcopy(element)
        for node in copied.iter():
            for attribute in REL_ATTRIBUTES:
                value = node.get(attribute)
                if value in rel_map:
                    node.set(attribute, rel_map[value])
        tree.append(copied)
    slide_ids = presentation.slides._sldIdLst
    moved = slide_ids[-1]
    slide_ids.remove(moved)
    slide_ids.insert(position, moved)
    return new


# ── 圖表 ────────────────────────────────────────────────────────────────
def _fill_chart(key, shape, data):
    if not getattr(shape, 'has_chart', False) or not shape.has_chart:
        raise BriefingFillError('底版裡名字是「%s%s」的東西不是圖表。' % (CHART_PREFIX, key))
    categories = list(data.get('categories') or [])
    series = list(data.get('series') or [])
    if not categories or not series:
        raise BriefingFillError('圖表「%s%s」沒有資料可以畫。' % (CHART_PREFIX, key))
    chart_data = CategoryChartData()
    chart_data.categories = categories
    for name, values in series:
        values = list(values)
        if len(values) != len(categories):
            raise BriefingFillError('圖表「%s%s」的數列「%s」筆數跟類別對不上。' % (CHART_PREFIX, key, name))
        chart_data.add_series(name, values)
    try:
        _replace_chart_data(shape, chart_data)
    except BriefingFillError:
        raise
    except Exception as error:
        raise BriefingFillError(
            '圖表「%s%s」的圖型換不了資料，請在底版把它改成一般的圓餅圖或長條圖。（%s）' % (CHART_PREFIX, key, error))
    return len(categories)


def _replace_chart_data(shape, chart_data):
    """換圖表的資料。立體圖型（PLOT_TAG_STAND_INS）先當成平面版換，換完改回來。"""
    part = shape.chart_part
    stand_ins = list(part._element.iter(*PLOT_TAG_STAND_INS))
    if not stand_ins:
        part.chart.replace_data(chart_data)
        return
    for element in stand_ins:
        element.set(STAND_IN_MARK, element.tag)
        element.tag = PLOT_TAG_STAND_INS[element.tag]
    # 重新解析一次：python-pptx 是在解析時決定每個元素用哪個類別，只改標籤名稱它還是認不得
    part._element = parse_xml(etree.tostring(part._element))
    try:
        part.chart.replace_data(chart_data)
    finally:
        for element in part._element.iter(*PLOT_TAG_STAND_INS.values()):
            original = element.attrib.pop(STAND_IN_MARK, None)
            if original:
                element.tag = original


# ── 對外 ────────────────────────────────────────────────────────────────
def _plain_errors(function):
    """底版是外面來的檔：python-pptx 走到壞掉的部件會丟各種例外，一律換成看得懂的錯誤（原始錯誤留在 log）。"""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (BriefingFillError, MemoryError):
            raise
        except Exception as error:
            _logger.warning('查核簡報底版讀到一半出錯：%s', error, exc_info=True)
            raise BriefingFillError(BROKEN_MESSAGE) from error
    return wrapper


@_plain_errors
def scan_template(content):
    """讀底版，回它用到的東西：{'tokens': [...], 'tables': [...], 'charts': [...], 'slides': 張數}。讀不了就報錯。"""
    presentation = _open(content)
    tokens, tables, charts = [], [], []
    for slide in presentation.slides:
        for shape in iter_shapes(slide.shapes):
            for paragraph in _paragraphs(shape):
                tokens.extend(TOKEN_RE.findall(''.join(run.text for run in paragraph.runs)))
        tables.extend(key for key, _shape in _named(slide, TABLE_PREFIX))
        charts.extend(key for key, _shape in _named(slide, CHART_PREFIX))
    unique = lambda items: sorted(set(items))     # noqa: E731
    return {'tokens': unique(tokens), 'tables': unique(tables), 'charts': unique(charts), 'slides': len(presentation.slides)}


def _check_unpacked_size(content):
    """打開以前先看解開後有多大，太大就不讀。"""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as package:
            sizes = [(info.filename.lower(), info.file_size) for info in package.infolist()]
    except Exception as error:
        raise BriefingFillError(CANNOT_OPEN_MESSAGE % error)
    unpacked = sum(size for _name, size in sizes)
    if unpacked > MAX_UNPACKED_BYTES:
        raise BriefingFillError(TOO_BIG_MESSAGE % (unpacked // BYTES_PER_MB, MAX_UNPACKED_BYTES // BYTES_PER_MB))
    xml_bytes = sum(size for name, size in sizes if name.endswith(XML_SUFFIXES))
    if xml_bytes > MAX_XML_BYTES:
        raise BriefingFillError(TOO_MUCH_XML_MESSAGE % (xml_bytes // BYTES_PER_MB, MAX_XML_BYTES // BYTES_PER_MB))


def _open(content):
    _check_unpacked_size(content)
    try:
        return Presentation(io.BytesIO(content))
    except Exception as error:
        raise BriefingFillError(CANNOT_OPEN_MESSAGE % error)


@_plain_errors
def fill_presentation(content, values, tables=None, charts=None):
    """把資料填進底版。

    content：底版 pptx 的位元組。values：{代號: 字}。tables：{名稱: [每筆一個 {欄位: 字}]}。
    charts：{名稱: {'categories': [...], 'series': [(數列名稱, [數值…]), …]}}。
    回 (產出的 pptx 位元組, 報告)；報告＝{'slides': 張數, 'tables': {名稱: 寫了幾筆}, 'charts': {名稱: 幾個類別},
    'tokens': [換掉的代號…]}。呼叫的人用報告核對「上游有幾筆、這裡就寫幾筆」。
    """
    tables = tables or {}
    charts = charts or {}
    presentation = _open(content)
    report = {'tables': {}, 'charts': {}, 'tokens': []}
    unknown = []                    # [(投影片 id, 代號)]：底版寫了、但系統不認得的

    def value_lookup(name):
        return values[name] if name in values else None

    originals = list(presentation.slides)
    position = 0
    for slide in originals:
        named_tables = _named(slide, TABLE_PREFIX)
        named_charts = _named(slide, CHART_PREFIX)
        for key, _shape in named_tables:
            if key not in tables:
                raise BriefingFillError('底版有表格「%s%s」，但這次沒有這張表的資料。' % (TABLE_PREFIX, key))
        for key, _shape in named_charts:
            if key not in charts:
                raise BriefingFillError('底版有圖表「%s%s」，但這次沒有這張圖的資料。' % (CHART_PREFIX, key))
        patterns = {key: _table_pattern(key, shape) for key, shape in named_tables}
        # 每張表要幾張投影片才放得完；同一張投影片上最多只能有一張表要加頁
        pages_of = {key: max(1, -(-len(tables[key]) // patterns[key][1])) for key, _shape in named_tables}
        overflow = [key for key, pages in pages_of.items() if pages > 1]
        if len(overflow) > 1:
            raise BriefingFillError(
                '底版同一張投影片上有兩張表都放不下（%s），請把它們分到不同張。' % '、'.join(sorted(overflow)))
        total = max(pages_of.values(), default=1)
        pages = [slide]
        for extra in range(1, total):
            pages.append(clone_slide(presentation, slide, position + extra))
        for page_index, page in enumerate(pages):
            page_values = {PAGE_NO: str(page_index + 1), PAGE_TOTAL: str(total)}

            def lookup(name, page_values=page_values):
                return page_values[name] if name in page_values else value_lookup(name)
            page_tables = dict(_named(page, TABLE_PREFIX))
            for key, _shape in named_tables:
                pattern_index, per_page = patterns[key]
                # 不用加頁的表只寫在第一張；跟著被複製出去的那幾張上留「（無資料）」會誤導，所以也寫同一份
                rows = tables[key]
                chunk = rows[page_index * per_page:(page_index + 1) * per_page] if pages_of[key] > 1 else rows
                done, missing = _fill_table(page_tables[key], pattern_index, chunk, lookup)
                report['tokens'].extend(done)
                unknown.extend((page.slide_id, name) for name in missing)
                if page_index == 0 or pages_of[key] > 1:
                    report['tables'][key] = report['tables'].get(key, 0) + len(chunk)
            table_ids = {id(shape._element) for shape in page_tables.values()}
            for shape in iter_shapes(page.shapes):
                if id(shape._element) not in table_ids:
                    done, missing = _substitute_shape(shape, lookup)
                    report['tokens'].extend(done)
                    unknown.extend((page.slide_id, name) for name in missing)
            if page_index == 0:
                for key, shape in named_charts:
                    report['charts'][key] = _fill_chart(key, shape, charts[key])
        position += total

    if unknown:
        number_of = {slide.slide_id: number for number, slide in enumerate(presentation.slides, 1)}
        leftovers = sorted({(number_of.get(slide_id, 0), name) for slide_id, name in unknown})
        raise BriefingFillError('底版裡有系統不認得的代號，沒有出檔：%s' % '、'.join(
            '第 %d 張 {{%s}}' % item for item in leftovers))

    report['slides'] = len(presentation.slides)
    report['tokens'] = sorted(set(report['tokens']))
    output = io.BytesIO()
    presentation.save(output)
    return output.getvalue(), report
