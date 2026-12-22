# Telegram Stars: payment in a bot with stars

> Stars (`XTR`) are a currency inside Telegram: a bot takes them for digital goods and
> services without a payment provider, KYC, or acquiring. The module
> `clacoto_tools/telegram_/telegram_stars.py` is the whole Bot API exchange around a payment: an invoice,
> a confirmation, a credit, a refund, and reconciliation. It does not depend on the bot's library:
> on the input a token and an update as a `dict`, on the output `{'ok', …, 'error'}`.

## The course of one payment

```python
from telegram_.telegram_stars import (telegram_stars_checkout, telegram_stars_checkout_answer,
                                      telegram_stars_invoice_send, telegram_stars_payment,
                                      telegram_stars_refund)

# 1. an invoice: payload is your order's key (1–128 bytes), the price — whole stars
await telegram_stars_invoice_send(token, chat_id, 'Upscale ×4', 'A sharp photo from a small one',
                                  payload=f'order-{order_id}', amount=20)

# 2. "Pay" was pressed — answer within 10 seconds
if (query := telegram_stars_checkout(update)):
    order = await order_get(query['payload'])           # a quick check, not a run
    await telegram_stars_checkout_answer(token, query['query_id'],
                                         ok=order is not None and order.price == query['amount'],
                                         error='The order expired, create a new one')

# 3. the money is charged — credit exactly once
if (paid := telegram_stars_payment(update)):
    await payment_save(paid['charge_id'], paid['user_id'], paid['amount'], paid['payload'])
    # an INSERT with UNIQUE(charge_id): a repeat update is a no-op, not a doubled balance

# 4. the service did not come off — refund
await telegram_stars_refund(token, paid['user_id'], paid['charge_id'])
```

An invoice link instead of a message (a button, a Mini App `openInvoice`, a post in a channel)
— `telegram_stars_invoice_link`. Reconciling the accounting: `telegram_stars_balance` —
the stars on the bot's account, `telegram_stars_transactions` — the log of receipts (`in`)
and refunds (`out`); an incoming record's `id` equals the payment's `charge_id`.

```bash
# the token is from TELEGRAM_BOT_TOKEN (the environment or the project's .env)
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.telegram_.telegram_stars balance
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.telegram_.telegram_stars transactions --limit 20
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.telegram_.telegram_stars link 'Upscale' 20
```

## Pitfalls

1. **A "yes" to a `pre_checkout_query` is not money yet.** The charge may not go through
   after it. The only confirmation is `successful_payment`; issuing a service by
   `pre_checkout` is issuing it for free.
2. **A payment update comes again** if the bot did not confirm it in time
   (a restart in the middle of processing). Credit with a unique key on `charge_id`.
3. **The answer to `pre_checkout_query` has 10 seconds.** The check there is only a quick
   one (the order exists, the price matched); a run, generation, a call to a farm — after
   `successful_payment`.
4. **The `provider_token` for stars is empty.** The module does not pass it at all;
   a non-empty one Telegram rejects. The price is exactly one `prices` line.
5. **An invoice link is multi-use**: by it anyone pays, as many times as they want.
   The order is recognized by the payment's `payload` and `user_id`, not by the link.
6. **A repeated refund** answers `CHARGE_ALREADY_REFUNDED` (`ok=False`), although
   the money is already with the user: mark the refund on your side by the first success.
7. **The token is in the query's address.** The error text is assembled from the Bot
   API's `description` or the exception's type, not from httpx's `str(exc)`, where the address is whole.
8. **A refusal without text** (`ok=False` without `error`) Telegram does not accept — the module
   answers `ok=False` before the trip into the network.
