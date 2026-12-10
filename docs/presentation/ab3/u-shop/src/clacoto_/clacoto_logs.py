"""Журнал «Удалого»: один файл на всю витрину.

Источник один, сервис в нём не выделяется — строки размечены уровнем (`ERROR`) и
номером заказа (`order=…`).

    .clacoto/bin/cct project_.project_logs ERROR --env dev
"""
from project_.project_logs import LogSource

SHOP_LOGS = LogSource(kind='file', env='dev', path='logs/shop.log')
