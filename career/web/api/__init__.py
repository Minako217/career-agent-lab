"""网页后台的接口，每个页面一个路由模块。"""

from career.web.api import assist, collect, es, es_archive, favorites, general, history, job, mail_watch, match, mypage, profile, records, schedule, scout, urgent, wallpaper

ROUTERS = [general.router, collect.router, match.router, job.router, es.router, es.lessons_router, es_archive.router, assist.router, records.router, mail_watch.router, schedule.router, scout.router, urgent.router,
           mypage.router, profile.router, favorites.router, history.router, wallpaper.router]
