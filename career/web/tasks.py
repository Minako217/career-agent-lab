"""后台任务：在线程中运行原有命令，把打印输出和终端提问（input）转发到网页控制台。

各模块仍用 print / input；安装 install_console() 后，任务线程里的 sys.stdout 写入该任务的日志，
sys.stdin.readline() 阻塞到网页提交回答为止，其他线程照常使用真实终端。
"""

import itertools
import re
import sys
import threading
import time

_local = threading.local()
MAX_LINES = 5000
ANSI = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')


def choices_for(question):
    """按提示文字给网页加快捷按钮；任何提问都仍可自由输入。"""
    if re.search(r'\[(?:y/N|Y/n)\]', question):
        return [('是', 'y'), ('否', 'n')]
    if re.search(r'\[第 \d+ 页\] >', question):
        return [('读取当前页', ''), ('下一页', 'n'), ('结束采集', 'q')]
    if re.search(r'\[已填 \d+/\d+\] >', question):
        return [('核对并填写当前页', ''), ('结束填写', 'q')]
    if '按回车关闭浏览器' in question:
        return [('关闭浏览器', '')]
    if '回车跳过' in question:
        return [('跳过', '')]
    return []


class Task:
    def __init__(self, task_id, kind, title, ref=None):
        self.id, self.kind, self.title, self.ref = task_id, kind, title, ref
        self.status = 'running'  # running / waiting / done / failed / cancelled
        self.lines, self.partial = [], ''
        self.question = None
        self.exit_code = self.result = None
        self.started, self.finished = time.time(), None
        self._answer = None
        self._cancelled = False
        self._cond = threading.Condition()

    def write(self, text):
        with self._cond:
            *done, self.partial = (self.partial + ANSI.sub('', text)).split('\n')
            self.lines.extend(done)
            del self.lines[:-MAX_LINES]

    def readline(self):
        """input() 的提示已写入 partial；等网页回答后把「提示+回答」记成一行。"""
        with self._cond:
            if self._cancelled:
                return ''
            self.question, self.partial = self.partial, ''
            self.status = 'waiting'
            while self._answer is None and not self._cancelled:
                self._cond.wait()
            answer, self._answer = self._answer, None
            self.lines.append(f"{self.question}{'（已取消）' if answer is None else answer}")
            self.question, self.status = None, 'running'
            return '' if answer is None else answer + '\n'

    def answer(self, text):
        with self._cond:
            if self.question is None:
                raise ValueError('该任务当前没有在等待回答')
            self._answer = text.replace('\n', ' ')
            self._cond.notify_all()

    def cancel(self):
        with self._cond:
            self._cancelled = True
            self._cond.notify_all()

    def finish(self, status, exit_code=None):
        with self._cond:
            if self.partial:
                self.lines.append(self.partial)
                self.partial = ''
            self.status, self.exit_code, self.finished = status, exit_code, time.time()

    def view(self, since=0):
        with self._cond:
            return {'id': self.id, 'kind': self.kind, 'title': self.title, 'ref': self.ref, 'status': self.status,
                    'total': len(self.lines), 'lines': self.lines[since:], 'partial': self.partial,
                    'question': self.question, 'choices': choices_for(self.question) if self.question else [],
                    'exit_code': self.exit_code, 'result': self.result,
                    'started': self.started, 'finished': self.finished}


class TaskManager:
    """exclusive 相同的任务同时只能运行一个（如浏览器只能有一个窗口使用登录目录）。"""

    def __init__(self):
        self.tasks = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def running(self, exclusive):
        return next((t for t in self.tasks.values()
                     if getattr(t, 'exclusive', None) == exclusive and t.status in ('running', 'waiting')), None)

    def start(self, kind, title, fn, ref=None, exclusive=None):
        with self._lock:
            if exclusive and (busy := self.running(exclusive)):
                raise ValueError(f'「{busy.title}」仍在运行，请先结束它（任务 {busy.id}）')
            task = Task(next(self._ids), kind, title, ref)
            task.exclusive = exclusive
            self.tasks[task.id] = task

        def body():
            _local.task = task
            status, code = 'done', None
            try:
                result = fn()
                if isinstance(result, int) and not isinstance(result, bool):
                    code = result
                    status = 'done' if result == 0 else 'failed'
                else:
                    task.result = result
            except SystemExit as error:  # argparse 报错或命令以退出码结束
                code = error.code if isinstance(error.code, int) else 1
                if isinstance(error.code, str):
                    task.write(error.code + '\n')
                status = 'done' if code == 0 else 'failed'
            except EOFError:
                status = 'cancelled'
                task.write('\n已取消。\n')
            except Exception as error:
                status = 'failed'
                task.write(f'\n出错：{type(error).__name__}：{error}\n')
            finally:
                task.finish('cancelled' if task._cancelled and status != 'done' else status, code)
                _local.task = None

        threading.Thread(target=body, name=f'task-{task.id}', daemon=True).start()
        return task

    def get(self, task_id):
        task = self.tasks.get(task_id)
        if task is None:
            raise KeyError(f'没有任务 {task_id}')
        return task

    def recent(self, limit=30):
        return [t.view(since=10**9) for t in sorted(self.tasks.values(), key=lambda t: -t.id)[:limit]]


class _Stdout:
    def __init__(self, real):
        self.real = real

    def write(self, text):
        task = getattr(_local, 'task', None)
        return task.write(text) or len(text) if task else self.real.write(text)

    def flush(self):
        if getattr(_local, 'task', None) is None:
            self.real.flush()

    def isatty(self):  # 任务线程不是终端：argparse 等不输出颜色控制码
        return getattr(_local, 'task', None) is None and self.real.isatty()

    def __getattr__(self, name):
        return getattr(self.real, name)


class _Stdin:
    """故意不提供 fileno：input() 因而不走终端行编辑，而是调用这里的 readline。"""

    def __init__(self, real):
        self.real = real

    def readline(self, *args):
        task = getattr(_local, 'task', None)
        return task.readline() if task else self.real.readline(*args)


def install_console():
    if not isinstance(sys.stdout, _Stdout):
        sys.stdout = _Stdout(sys.stdout)
    if not isinstance(sys.stderr, _Stdout):  # argparse 的参数错误写在 stderr
        sys.stderr = _Stdout(sys.stderr)
    if not isinstance(sys.stdin, _Stdin):
        sys.stdin = _Stdin(sys.stdin)
