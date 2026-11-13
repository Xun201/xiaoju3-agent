# -*- coding: utf-8 -*-
"""fileio —— 统一 LF 写文件工具（批115 CRLF 防治工具化）。

背景：Windows 下 io.open(..., 'w', encoding='utf-8') 不带 newline 参数时，
'\n' 被翻译成 '\r\n'（os.linesep），是仓库 CRLF 混入的根因。
统一走 write_text_lf，写出的文件恒为 LF。
"""
import io


def write_text_lf(path, content, encoding='utf-8'):
    """写文本文件，恒定 LF 换行（不随 os.linesep 翻译）。

    content 里的 '\r\n' 会被归一成 '\n' 再写出。
    """
    data = str(content).replace('\r\n', '\n')
    with io.open(path, 'w', encoding=encoding, newline='\n') as f:
        f.write(data)
