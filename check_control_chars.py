# -*- coding: utf-8 -*-
"""批127 · 控制字符检查工具。

扫描指定文件是否含控制字符（\x00-\x08, \x0b, \x0c, \x0e-\x1f）。
有则报错退出非零，无则 exit 0。
用法：python check_control_chars.py <file1> [file2 ...]
"""
import sys

# 控制字符范围（不含 \t=\x09, \n=\x0a, \r=\x0d 这些合法空白）
BAD = set(range(0x00, 0x09)) | {0x0B, 0x0C} | set(range(0x0E, 0x20))

def check(path):
    raw = open(path, 'rb').read()
    bad = []
    for i, b in enumerate(raw):
        if b in BAD:
            bad.append((i, hex(b)))
    return bad

def main():
    if len(sys.argv) < 2:
        print('用法: python check_control_chars.py <file...>')
        sys.exit(1)
    total_bad = 0
    for path in sys.argv[1:]:
        try:
            bad = check(path)
        except FileNotFoundError:
            print(f'[SKIP] {path} 不存在')
            continue
        if bad:
            total_bad += len(bad)
            print(f'[FAIL] {path}: {len(bad)} 个控制字符')
            for pos, hx in bad[:10]:
                print(f'  offset={pos} char={hx}')
        else:
            print(f'[PASS] {path}')
    if total_bad:
        print(f'\n共 {total_bad} 个控制字符——长中文文本写入时须用 fileio.write_text_lf 或 io.open(newline=参数)')
        sys.exit(1)
    print('\n全部通过')

if __name__ == '__main__':
    main()
