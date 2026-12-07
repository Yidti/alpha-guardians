#!/usr/bin/env python3
"""dataset 筆記：把「這個 dataset 要怎麼處理」記下來，安檢門檢查時會自動提醒。

借用 12/01 Office Hour 給 Alpha Tailor 的建議：資料清洗以 dataset 為單位，過去好用的處理方式記下來、下次直接援引。
筆記由 agent 依模擬結果自己寫（附依據），下次產生 expression 前先讀。

    python notes.py add other553 "欄位多是 VECTOR，先 vec_avg" --evidence "11/04 一批被擋" --file catalog/dataset_notes.json
    python notes.py list --file catalog/dataset_notes.json
    python notes.py show other553 --file catalog/dataset_notes.json
"""
import argparse
import json
from datetime import date
from pathlib import Path


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def main():
    ap = argparse.ArgumentParser(description='dataset 筆記')
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('add')
    a.add_argument('dataset')
    a.add_argument('note')
    a.add_argument('--evidence', default='', help='依據：哪一批、什麼結果（沒有依據的筆記不要寫）')
    for p in (a, sub.add_parser('list'), sub.add_parser('show')):
        p.add_argument('--file', default='catalog/dataset_notes.json')
    sub.choices['show'].add_argument('dataset')
    args = ap.parse_args()
    data = load(args.file)
    if args.cmd == 'add':
        if not args.evidence:
            raise SystemExit('請附 --evidence（哪一批、什麼結果）；沒有依據的筆記會誤導下一輪')
        data.setdefault(args.dataset, []).append(
            {'note': args.note, 'evidence': args.evidence, 'added': date.today().isoformat()})
        Path(args.file).parent.mkdir(parents=True, exist_ok=True)
        Path(args.file).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'已記下 {args.dataset}（共 {len(data[args.dataset])} 條）')
    elif args.cmd == 'list':
        for ds, items in sorted(data.items()):
            print(f'{ds}：{len(items)} 條')
    else:
        for it in data.get(args.dataset, []):
            print(f"- {it['note']}（{it.get('added', '')}；依據：{it.get('evidence', '')}）")


if __name__ == '__main__':
    main()
