"""按组件记录的数据库结构版本：同一个 SQLite 文件中的岗位库、申请等各自升级，互不影响。

每个组件提供有序的迁移函数列表；第 n 个函数把结构从版本 n-1 升到 n。已执行的不会重复执行；
调用方应在写事务中调用 migrate，使迁移与版本号一起提交或回滚。
"""


def migrate(db, component, steps):
    """执行尚未执行的迁移并返回当前版本；数据库版本高于代码已知版本时报错（防止旧代码写坏新结构）。"""
    db.execute('CREATE TABLE IF NOT EXISTS schema_versions (component TEXT PRIMARY KEY, version INTEGER NOT NULL)')
    row = db.execute('SELECT version FROM schema_versions WHERE component=?', (component,)).fetchone()
    current = row[0] if row else 0
    if current > len(steps):
        raise RuntimeError(f'数据库中 {component} 的结构版本为 {current}，高于当前代码支持的 {len(steps)}，请更新代码')
    for version, step in enumerate(steps[current:], start=current + 1):
        step(db)
        db.execute('INSERT INTO schema_versions(component, version) VALUES (?, ?) '
                   'ON CONFLICT(component) DO UPDATE SET version=excluded.version', (component, version))
    return len(steps)
