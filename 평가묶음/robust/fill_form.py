"""새평가 json → PNT 양식 Excel (가상 자료).

빈 양식 PNT_양식_복제원본.xlsx 에 안건을 위에서부터 4행씩(제목 / pnt / 고객사 / 빈 줄) 채운다.
안건이 많으면 양식 아래로 이어 쓴다(긴 회의록). layout.shift 는 양식 전체를 n행 아래로 민다.
사용: python fill_hidden.py 새평가_v1.json PNT_양식_복제원본.xlsx 출력폴더
"""
import hashlib
import json
import shutil
import sys
from copy import copy
from pathlib import Path

from openpyxl import load_workbook


def common(ws, d, author='가상 담당자'):
    ws['P2'] = d['project']; ws['P3'] = author; ws['I4'] = d['title']; ws['V2'] = d['date']
    ws['E7'] = d['date']; ws['E8'] = '가상 회의실'; ws['E9'] = '고객사 : 가상 담당자'
    ws['E10'] = 'PNT : 가상 기술 담당'; ws['E11'] = '협력사 : '
    ws['E15'] = None; ws['E16'] = None; ws['E18'] = d['equipment']; ws['E19'] = None


def build(d, master, path, author='가상 담당자'):
    wb = load_workbook(master)
    ws = wb.active
    common(ws, d, author)
    for r in range(21, 47):
        for col in 'CERTV':
            ws[f'{col}{r}'] = None
    style = {col: copy(ws[f'{col}22']._style) for col in 'CERTV'}
    row = 21
    for t in d['topics']:
        ws[f'E{row}'] = t['heading'] or None
        ws[f'C{row+1}'] = 'pnt'; ws[f'E{row+1}'] = t['pnt'] or None
        ws[f'C{row+2}'] = '고객사'; ws[f'E{row+2}'] = t['customer'] or None
        ws[f'R{row+2}'] = t['owner'] or None; ws[f'T{row+2}'] = t['due'] or None; ws[f'V{row+2}'] = t['note'] or None
        if row + 3 > 46:
            for r in range(row, row + 4):
                for col in 'CERTV':
                    ws[f'{col}{r}']._style = copy(style[col])
        row += 4
    shift = (d.get('layout') or {}).get('shift', 0)
    if shift:
        merges = [str(m) for m in ws.merged_cells.ranges]
        for m in merges:
            ws.unmerge_cells(m)
        ws.insert_rows(1, shift)
        from openpyxl.worksheet.cell_range import CellRange
        for m in merges:
            cr = CellRange(m); cr.shift(row_shift=shift); ws.merge_cells(cr.coord)
    wb.save(path)


def main(src, master, out):
    data = json.loads(Path(src).read_text(encoding='utf-8'))
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    docs = {d['id']: d for d in data['documents']}
    manifest = []
    for d in data['documents']:
        path = out / f"{d['id']}.xlsx"
        if d.get('reupload_of'):
            shutil.copyfile(out / f"{d['reupload_of']}.xlsx", path)
        elif d.get('resave_of'):
            build(docs[d['resave_of']], master, path, author='가상 담당자(재저장)')
        else:
            build(d, master, path)
        manifest.append({k: d[k] for k in ('id', 'project', 'title', 'date')} |
                        {'file': path.name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                         **({'reupload_of': d['reupload_of']} if d.get('reupload_of') else {}),
                         **({'resave_of': d['resave_of']} if d.get('resave_of') else {})})
    (out / 'input_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
    print(len(manifest), 'files')


if __name__ == '__main__':
    main(*sys.argv[1:4])
