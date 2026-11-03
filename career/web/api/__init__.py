"""网页后台的接口，每个页面一个路由模块。"""

from career.web.api import collect, es, general, job, match, profile, records, schedule

ROUTERS = [general.router, collect.router, match.router, job.router, es.router, records.router, schedule.router,
           profile.router]
