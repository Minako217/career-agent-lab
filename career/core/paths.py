"""项目路径：仓库根目录，以及仓库外存放个人档案、浏览器登录状态和 ES 快照的本地私有目录。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT.parent / '.career-os'
