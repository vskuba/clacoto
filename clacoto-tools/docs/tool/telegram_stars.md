# telegram_stars — bot payments in Telegram Stars

> Stars (`XTR`) are a currency inside Telegram. `telegram_stars` covers the Bot API exchange around one payment: invoice, pre-checkout answer, crediting on `successful_payment`, refund and reconciliation.

Search: telegram stars payments XTR, bot invoice and refund, digital goods payment without provider, pre checkout query telegram bot

## 1. Purpose

`telegram_stars_invoice_send(token, chat_id, title, description, payload, amount)` sends an invoice into a chat; `telegram_stars_invoice_link` creates a reusable link. `telegram_stars_checkout(update)` parses a `pre_checkout_query`, and `telegram_stars_checkout_answer(token, query_id, ok, error)` answers it. `telegram_stars_payment(update)` parses `successful_payment`; `telegram_stars_refund(token, user_id, charge_id)` returns stars. `telegram_stars_balance` and `telegram_stars_transactions` reconcile. The CLI has `balance`, `transactions` and `link`.

Use it for digital goods a bot sells for stars. Input is a token and an update dict; output is `{'ok', ..., 'error'}`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.telegram_.telegram_stars balance
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.telegram_.telegram_stars transactions --limit 50
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.telegram_.telegram_stars link 'Pro report' 100 --payload order-42
```

`balance` reads the bot's stars; `transactions` takes `--offset` and `--limit`; `link` takes a title, an amount in stars, `--description` and `--payload`. The token comes from `TELEGRAM_BOT_TOKEN` in the environment or `.env`. From Python, the network functions (invoice, answer, refund, balance, transactions) are async; `telegram_stars_checkout` and `telegram_stars_payment` parse updates synchronously.

## 3. How it works

The payment flow is: send an invoice or a link; the user presses “Pay”; a `pre_checkout_query` arrives and must be answered within ten seconds; after the charge, a message with `successful_payment` arrives and the goods are credited; a refund returns the stars. `telegram_stars_checkout` and `telegram_stars_payment` parse those updates without a bot framework. `telegram_stars_refund` uses `charge_id`; `telegram_stars_transactions` returns the journal with `kind` `in` or `out`, and an incoming record's `id` equals the payment's `charge_id`. `telegram_stars_balance` reads the bot's stars. The invoice payload is an order key of 1–128 bytes; the price is whole stars and exactly one `prices` line, and `provider_token` is not passed at all. An invoice link is multi-use and can be used from a button, a Mini App `openInvoice` or a channel post; the order is recognized by the payment's `payload` and `user_id`, not by the link.

Credit only on `successful_payment`, never on the pre-checkout answer: a “yes” is not money yet. Credit idempotently by `charge_id`, because Telegram can deliver the same update again after a restart or a slow handler. A refusal without text (`ok=False` without `error`) is not accepted by Telegram, so the module answers before any network call. The Bot API token is in the request URL, so the module's errors are assembled from the API `description` or the exception type, not from httpx's full exception string.

## 4. Known problems

- **A pre-checkout “yes” is not payment.** The charge can still fail; credit only on `successful_payment`.
- **Credit must be idempotent by `charge_id`.** A repeated update is common; a unique key makes the second arrival a no-op.
- **The pre-checkout answer has a ten-second limit.** A slow handler leaves the user without a decision.
- **The invoice link is reusable.** The order is identified by `payload` plus `user_id`, not by the link.
- **The price is one line in XTR.** A non-empty `provider_token` is rejected for stars; the module omits it.
- **The payload is an order key, not a signature.** Do not put a secret in it.
- **A missing token is a refusal.** The CLI reads `TELEGRAM_BOT_TOKEN`; a bot token in a log is a credential leak.
- **Refunds are per charge.** Keep the `charge_id` from the payment row; a refund without it cannot target the charge. A repeated refund answers `CHARGE_ALREADY_REFUNDED` with `ok=False` although the money is already with the user; mark the refund on your side at the first success.
- **A refusal without text is refused by Telegram.** The module returns `ok=False` before the network call rather than sending an empty `error`.
- **The token is in the query's address.** The module builds errors from the Bot API `description` or the exception type, not from httpx's `str(exc)`, which contains the full address.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7e083bf6
telegram_stars 7f7010e4
-->
