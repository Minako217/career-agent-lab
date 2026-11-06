"""网页后台的接口，每个页面一个路由模块。"""

from career.web.api import assist, collect, es, favorites, general, history, job, mail_watch, match, mypage, profile, records, schedule, wallpaper

ROUTERS = [general.router, collect.router, match.router, job.router, es.router, assist.router, records.router, mail_watch.router, schedule.router,
           mypage.router, profile.router, favorites.router, history.router, wallpaper.router]
