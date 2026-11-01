"""文本归一化：证据比对与标签匹配共用，不依赖模型或网络。"""
import re
import unicodedata


def squash(text):
    """证据比较用：NFKC 归一化并去掉全部空白，表单文字被拆到多个节点或换行不同不算差异；不允许增删实际文字。"""
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',text or ''))
