"""엑셀 회의록 원본을 화면에 그릴 수 있게 셀 격자로 읽는다 (2026-12-02, '원본' 탭).

반환: {'widths':[px…], 'rows':[{'h':px,'cells':[{'c':열,'v':글,'rs':,'cs':,'b':굵게,'al':가로정렬,'va':세로정렬,
       'bd':'tblr 중 선 있는 쪽','bg':'#색','fs':pt,'wrap':bool}]}], 'sheet':시트 이름}
병합 셀은 왼쪽 위 칸에만 rs/cs를 주고 나머지 칸은 뺀다. 값은 엑셀에 보이는 글 그대로(숫자는 정수면 소수점 없이).
"""
from pathlib import Path

MAX_ROWS, MAX_COLS = 400, 40


def _text(value):
    if value is None:
        return ''
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f'{value:g}'
    return str(value)


def read(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == '.xls':
        return _xls(path)
    if suffix in ('.xlsx', '.xlsm'):
        return _xlsx(path)
    return None


def _trim(rows, last_row, last_col):
    out = []
    for r in rows[:last_row + 1]:
        r['cells'] = [x for x in r['cells'] if x['c'] <= last_col]
        out.append(r)
    return out


def _xls(path):
    import xlrd
    book = xlrd.open_workbook(str(path), formatting_info=True)
    sh = book.sheet_by_index(0)
    nrows, ncols = min(sh.nrows, MAX_ROWS), min(sh.ncols, MAX_COLS)
    merged = {}
    covered = set()
    for rlo, rhi, clo, chi in sh.merged_cells:
        if rlo >= nrows or clo >= ncols:
            continue
        merged[(rlo, clo)] = (min(rhi, nrows) - rlo, min(chi, ncols) - clo)
        for r in range(rlo, min(rhi, nrows)):
            for c in range(clo, min(chi, ncols)):
                if (r, c) != (rlo, clo):
                    covered.add((r, c))
    colours = book.colour_map
    widths = []
    for c in range(ncols):
        info = sh.colinfo_map.get(c)
        units = info.width if info else sh.defcolwidth * 256 if sh.defcolwidth else 2340
        widths.append(max(8, round(units / 256 * 7 + 5)))
    rows, last_row, last_col = [], 0, 0
    for r in range(nrows):
        info = sh.rowinfo_map.get(r)
        height = round((info.height if info else 300) / 20 * 1.33)
        cells = []
        for c in range(ncols):
            if (r, c) in covered:
                continue
            cell = sh.cell(r, c)
            xf = book.xf_list[cell.xf_index]
            font = book.font_list[xf.font_index]
            b = xf.border
            sides = ''.join(k for k, v in (('t', b.top_line_style), ('b', b.bottom_line_style),
                                           ('l', b.left_line_style), ('r', b.right_line_style)) if v)
            bg = colours.get(xf.background.pattern_colour_index) if xf.background.fill_pattern else None
            value = _text(cell.value)
            rs, cs = merged.get((r, c), (1, 1))
            item = {'c': c, 'v': value, 'rs': rs, 'cs': cs, 'b': bool(font.bold), 'fs': round(font.height / 20, 1),
                    'al': {1: 'left', 2: 'center', 3: 'right'}.get(xf.alignment.hor_align, ''),
                    'va': {0: 'top', 1: 'middle', 2: 'bottom'}.get(xf.alignment.vert_align, 'middle'),
                    'bd': sides, 'wrap': bool(xf.alignment.text_wrapped)}
            if bg and bg != (255, 255, 255):
                item['bg'] = '#%02x%02x%02x' % bg
            if value or sides or 'bg' in item:
                last_row, last_col = max(last_row, r + rs - 1), max(last_col, c + cs - 1)
            cells.append(item)
        rows.append({'h': height, 'cells': cells})
    return {'sheet': sh.name, 'widths': widths[:last_col + 1], 'rows': _trim(rows, last_row, last_col)}


def _xlsx(path):
    import openpyxl
    from openpyxl.utils import column_index_from_string
    wb = openpyxl.load_workbook(str(path), data_only=True)
    ws = wb.worksheets[0]
    nrows, ncols = min(ws.max_row, MAX_ROWS), min(ws.max_column, MAX_COLS)
    merged, covered = {}, set()
    for rng in ws.merged_cells.ranges:
        rlo, clo, rhi, chi = rng.min_row - 1, rng.min_col - 1, rng.max_row, rng.max_col
        if rlo >= nrows or clo >= ncols:
            continue
        merged[(rlo, clo)] = (min(rhi, nrows) - rlo, min(chi, ncols) - clo)
        for r in range(rlo, min(rhi, nrows)):
            for c in range(clo, min(chi, ncols)):
                if (r, c) != (rlo, clo):
                    covered.add((r, c))
    widths = []
    for c in range(ncols):
        dim = ws.column_dimensions.get(openpyxl.utils.get_column_letter(c + 1))
        widths.append(max(8, round(((dim.width if dim and dim.width else 8.43) * 7) + 5)))
    rows, last_row, last_col = [], 0, 0
    for r in range(nrows):
        dim = ws.row_dimensions.get(r + 1)
        height = round(((dim.height if dim and dim.height else 15)) * 1.33)
        cells = []
        for c in range(ncols):
            if (r, c) in covered:
                continue
            cell = ws.cell(r + 1, c + 1)
            b = cell.border
            sides = ''.join(k for k, s in (('t', b.top), ('b', b.bottom), ('l', b.left), ('r', b.right)) if s and s.style)
            value = _text(cell.value)
            rs, cs = merged.get((r, c), (1, 1))
            item = {'c': c, 'v': value, 'rs': rs, 'cs': cs, 'b': bool(cell.font and cell.font.b),
                    'fs': float(cell.font.sz) if cell.font and cell.font.sz else 10,
                    'al': cell.alignment.horizontal if cell.alignment.horizontal in ('left', 'center', 'right') else '',
                    'va': {'center': 'middle'}.get(cell.alignment.vertical, cell.alignment.vertical or 'middle'),
                    'bd': sides, 'wrap': bool(cell.alignment.wrap_text)}
            color = cell.fill.fgColor.rgb if cell.fill and cell.fill.fill_type == 'solid' and isinstance(cell.fill.fgColor.rgb, str) else None
            if color and color[-6:].upper() != 'FFFFFF':
                item['bg'] = '#' + color[-6:]
            if value or sides or 'bg' in item:
                last_row, last_col = max(last_row, r + rs - 1), max(last_col, c + cs - 1)
            cells.append(item)
        rows.append({'h': height, 'cells': cells})
    return {'sheet': ws.title, 'widths': widths[:last_col + 1], 'rows': _trim(rows, last_row, last_col)}
