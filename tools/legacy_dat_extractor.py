#!/usr/bin/env python3
"""
Extractor for the Clarion/TopSpeed .DAT files used by MultiLETS Manager V1R3
(1994 build, "Mlets Suite / Mlets V1R3"), plus the 1993 "mlets3" build.

FILE FORMAT (fully reverse engineered, verified against ground truth)
--------------------------------------------------------------------
  0x00  'C3' 0x?0            signature (0xa0 / 0x80)
  0x18  u32 LE                offset of the first RECORD HEADER
  0x25  'RECORD' + padding + 3-char table name
  then  field descriptors:
            'PFX:FIELD' (space padded)
            u16 offset   byte offset of the column within the record body
            u16 width    width of the column in bytes
  then  index-descriptor trailers (names contain ':BY_' -> not data columns)
  then  records, each:
            5-byte record header
            field data, laid out at the descriptor offsets (total width W)

Column types (README.XCH, confirmed by widths and decoded values):
  text(n)        n bytes, space padded
  byte           1 byte
  long           4 bytes LE signed int
  decimal(p,s)   Clarion scaled decimal: (width-1) bytes magnitude LE
                 plus a 1-byte sign, value = magnitude / 10**s
  date           4 bytes LE, days since 1800-01-01
"""
import csv
import datetime
import json
import os
import re
import struct
import sys

NAME_RE = re.compile(rb'[A-Z]{3}:[A-Z0-9_]{1,24}')
DATE_EPOCH = datetime.date(1800, 1, 1)

DECIMALS = {
    'LED:OBALANCE': 2, 'LED:OTURNOVER': 2, 'LED:ORATIO': 2, 'LED:CBALANCE': 2,
    'LED:CTURNOVER': 2, 'LED:CRATIO': 2, 'LED:NCRATIO': 2, 'LED:CHARGEFRACT': 2,
    'JOU:AMOUNT': 2, 'JHS:AMOUNT': 2, 'AST:AMOUNT': 2, 'ACK:AMOUNT': 2,
}
DATES = {'ORI:JOINDATE', 'JOU:POSTDATE', 'JOU:ACKDATE', 'JHS:POSTDATE',
         'JHS:ACKDATE', 'AST:ACKDATE', 'ACK:ACKDATE', 'NTC:CREATEDATE',
         'NTC:EXPIRYDATE', 'SET:CLOSE_DATE'}
BYTES = {'ORI:STATUS', 'ORI:CHARGE', 'SET:CLOSE_STATUS', 'SET:PAGE_LENGTH'}
LONGS = {'LED:OTRANSACT', 'LED:CTRANSACT', 'AST:ERROR_FLAG'}


def parse_columns(buf):
    raw, seen = [], set()
    for m in NAME_RE.finditer(buf):
        name = m.group().decode()
        if name in seen:
            continue
        seen.add(name)
        raw.append((name, m.start(), m.end()))
    cols, expect = [], 0
    for name, _start, end in raw:
        if ':BY_' in name:
            continue
        for p in range(end, min(end + 20, len(buf) - 4)):
            off, width = struct.unpack_from('<HH', buf, p)
            if off == expect and 0 < width <= 64:
                cols.append((name, off, width))
                expect = off + width
                break
    return cols, expect


def record_score(buf, cols, base):
    """Plausibility of one record body starting at `base`.

    Only *text* columns are scored: numeric/date columns are binary by
    nature and must not be penalised for containing non-printable bytes.
    """
    good = bad = 0
    for name, off, w in cols:
        if name in DATES or name in DECIMALS or name in LONGS or name in BYTES:
            continue
        raw = buf[base + off: base + off + w]
        if len(raw) < w:
            return -1e9
        printable = sum(1 for c in raw if 32 <= c < 127)
        if printable == w:
            good += w
        else:
            bad += w
    first = buf[base: base + cols[0][2]]
    if not first.strip(b' \x00'):
        bad += 100          # identifier column must carry a value
    return good - 3 * bad


def read_table(path):
    with open(path, 'rb') as fh:
        buf = fh.read()
    if buf[:2] != b'C3':
        raise ValueError('not a Clarion DAT file')
    cols, W = parse_columns(buf)
    if not cols:
        raise ValueError('no columns parsed')
    stride = 5 + W

    # Records are [5-byte header][body] appended at EOF, so the first record
    # header sits at len(buf) - n*stride.  Pick the n whose every record
    # decodes as clean data.
    best = None
    for n in range(1, len(buf) // stride + 1):
        start = len(buf) - n * stride
        scores = [record_score(buf, cols, start + i * stride + 5) for i in range(n)]
        total = sum(scores)
        worst = min(scores)
        key = (worst > 0, worst, total, n)
        if best is None or key > best[0]:
            best = (key, n, start)
    if best is None or not best[0][0]:
        return cols, W, []
    _, n, start = best
    recs = []
    for i in range(n):
        base = start + i * stride + 5
        rec = {name: buf[base + off: base + off + w] for name, off, w in cols}
        rec['__hdr__'] = buf[start + i * stride: start + i * stride + 5]
        recs.append(rec)
    return cols, W, recs


def decode(col, raw):
    if col in DATES and len(raw) == 4:
        v = struct.unpack('<I', raw)[0]
        if v == 0:
            return None
        try:
            return (DATE_EPOCH + datetime.timedelta(days=v)).isoformat()
        except Exception:
            return v
    if col in DECIMALS:
        mag = int.from_bytes(raw[:-1], 'little', signed=True)
        return round(mag / (10 ** DECIMALS[col]), 2)
    if col in LONGS and len(raw) >= 4:
        return struct.unpack('<i', raw[:4])[0]
    if col in BYTES and len(raw) == 1:
        return chr(raw[0]) if 32 <= raw[0] < 127 else raw[0]
    return raw.decode('latin-1').rstrip('\x00').rstrip()


def main(indir, outdir):
    os.makedirs(outdir, exist_ok=True)
    summary = {}
    for fn in sorted(os.listdir(indir)):
        if not fn.upper().endswith('.DAT'):
            continue
        path = os.path.join(indir, fn)
        try:
            cols, W, recs = read_table(path)
        except Exception as e:
            print(f'!! {fn}: {e}')
            continue
        table = cols[0][0].split(':')[0]
        names = [c.split(':')[1] for c, _, _ in cols]
        rows = [{c.split(':')[1]: decode(c, r[c]) for c, _, _ in cols} for r in recs]
        with open(os.path.join(outdir, f'{table}.csv'), 'w', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=names)
            w.writeheader()
            w.writerows(rows)
        summary[table] = {'source': fn, 'records': len(recs), 'record_width': W,
                          'columns': [f'{c.split(":")[1]}:{ww}' for c, _, ww in cols]}
        print(f'{table:<6} records={len(recs):<3} width={W:<4} -> {table}.csv')
        for r in rows:
            print('     ', {k: v for k, v in r.items() if v not in (None, '', 0)})
    with open(os.path.join(outdir, 'schema.json'), 'w') as fh:
        json.dump(summary, fh, indent=2)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
