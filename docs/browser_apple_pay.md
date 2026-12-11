# Эмуляция Apple Pay — `tools/web/browser_/browser_apple_pay.py`

Пройти тестовую оплату Apple Pay в Chromium, без Safari и телефона: до скриптов страницы
подкладывается подставной `window.ApplePaySession` с выдуманным токеном.

```bash
PYTHONPATH=. python3 -m browser_.browser_apple_pay URL --host sandbox.example.com --no-pay        # есть ли кнопка
PYTHONPATH=. python3 -m browser_.browser_apple_pay URL --host sandbox.example.com --out /tmp/ap   # оплатить и закрыть страницу
PYTHONPATH=. python3 -m browser_.browser_apple_pay URL --host sandbox.example.com --finish Finish # …и вернуться в магазин
```

Ответ — JSON: `button` (кнопка есть), `paid`, `finished`, `events` (шаги сессии), кадры. Код
возврата 1 — кнопки нет или оплата не прошла, 2 — хост не назван.

## Грабли

1. **Только песочница.** Хост называют явно (`--host`), иначе прогон не начнётся.
2. **Это не проверка Apple.** Домен продавца, сертификат и расшифровка токена не проверяются:
   перед выпуском всё равно нужен живой телефон.
3. **Кнопки нет во вложенном кадре.** Некоторые страницы прячут Apple Pay в iframe — сравните с
   той же страницей, открытой верхним окном.
4. **Без `--finish` клиент «закрыл страницу».** Так проверяют, доходит ли статус без возврата.
