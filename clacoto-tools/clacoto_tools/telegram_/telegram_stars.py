"""Bot payments with Telegram Stars (currency `XTR`): invoice, confirmation, crediting, refund.

Search: Telegram Stars payments XTR, invoice refund for a bot, digital goods payment without a provider.
Documentation: telegram_stars

Stars are a digital currency inside Telegram: the user buys them in the app,
the bot receives them for digital goods and services without a payment
provider, KYC or card acquiring. The whole exchange is four Bot API calls and
two kinds of updates, the same for any bot. Here they are assembled without
tying to a bot library (aiogram, python-telegram-bot, your own long-polling):
input is a token and an update as a `dict`, output is `{'ok', …, 'error'}`.

## Flow of one payment

1. `telegram_stars_invoice_send` (invoice as a message into the chat) or
   `telegram_stars_invoice_link` (invoice link — for a button, Mini App, channel);
2. the user presses "Pay" — a `pre_checkout_query` update arrives:
   `telegram_stars_checkout` parses it, `telegram_stars_checkout_answer`
   answers "yes" or "no with words" — **within 10 seconds**;
3. money charged — a message with `successful_payment` arrives:
   `telegram_stars_payment` parses it; credit only from here;
4. the service did not work out — `telegram_stars_refund` returns the stars.

Reconciliation: `telegram_stars_balance` — how many stars the bot has,
`telegram_stars_transactions` — the journal of receipts and refunds.

⚠⚠ **Payment confirmation is only `successful_payment`.** A "yes" answer to
`pre_checkout_query` is not money yet: the charge may fail, and the user will
be left without stars and without the service. Crediting on `pre_checkout` is
giving the goods away for free.

⚠⚠ **Credit idempotently by `charge_id`.** Telegram delivers the update again
if the bot did not acknowledge it in time (restart, slow handler) — the same
payment will arrive twice. A unique key on `charge_id` in the payments table
turns the second arrival into a no-op, not a double balance.

⚠ The bot token is part of the request address (`/bot<token>/method`). Neither
the address nor an httpx exception with the address inside goes into the log or
the response: the error text is assembled here without it.
"""

import argparse
import asyncio

import httpx

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.json_.json_out import json_out
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# Stars currency in the Bot API. ⚠ Another code (`USD`, `RUB`) requires a
# payment provider and `provider_token` — that is no longer Stars.
TELEGRAM_STARS_CURRENCY = 'XTR'

TELEGRAM_STARS_API = 'https://api.telegram.org'

# How many seconds the bot has to answer `pre_checkout_query`. Not a setting —
# a Telegram rule: no answer — the user's payment fails on its own.
TELEGRAM_STARS_CHECKOUT_DEADLINE = 10

# Invoice `payload` limit in UTF-8 bytes (Bot API: 1–128).
TELEGRAM_STARS_PAYLOAD_MAX = 128

# Token variable name — CLI only. Functions take the token as an argument:
# what it is called in the project, the layer does not know.
TELEGRAM_STARS_TOKEN_ENV = 'TELEGRAM_BOT_TOKEN'


async def telegram_stars_invoice_send(token: str, chat_id: int, title: str,
                                      description: str, payload: str, amount: int,
                                      *, label: str = '', photo_url: str = '',
                                      timeout: float = 20.0) -> dict:
    """Issue a stars invoice as a message into the chat — a "Pay" button under it.

    Search: send a stars invoice into a chat, telegram invoice with a pay button, ask a user to pay with stars

    Args:
        token: bot token from @BotFather.
        chat_id: where to send the invoice (the user's private chat).
        title: product name, 1–32 characters.
        description: description, 1–255 characters.
        payload: your order identifier, 1–128 bytes; comes back in
            `pre_checkout_query` and `successful_payment` — the order is recognized by it.
        amount: price in stars, integer ≥ 1.
        label: price line label; empty — `title`.
        photo_url: product picture in the invoice.

    Returns:
        `{'ok': bool, 'message_id': int, 'error': str}`.

    ⚠ The user does not see `payload`, but do not make it a secret either: it
    is an order key, not a signature. Match the order by it in your own database.
    """
    params = _invoice_params(title, description, payload, amount, label, photo_url)
    if 'error' in params:
        return {'ok': False, 'message_id': 0, 'error': params['error']}
    params['chat_id'] = chat_id

    answer = await _call(token, 'sendInvoice', params, timeout)
    message = answer['result'] if isinstance(answer['result'], dict) else {}

    return {'ok': answer['ok'], 'message_id': int(message.get('message_id') or 0),
            'error': answer['error']}


async def telegram_stars_invoice_link(token: str, title: str, description: str,
                                      payload: str, amount: int, *, label: str = '',
                                      photo_url: str = '', timeout: float = 20.0) -> dict:
    """Stars invoice link — for a button, Mini App (`openInvoice`) or a post.

    Search: stars invoice link for a button, openinvoice link for a mini app, pay link with stars for a post

    Args — as in `telegram_stars_invoice_send`, without `chat_id`: anyone who
    has the link can open it.

    Returns:
        `{'ok': bool, 'link': 'https://t.me/$…', 'error': str}`.

    ⚠ The link is reusable: anyone can pay through it, and more than once. The
    order is recognized by `payload` + `user_id` from `successful_payment`, not
    by the link itself.
    """
    params = _invoice_params(title, description, payload, amount, label, photo_url)
    if 'error' in params:
        return {'ok': False, 'link': '', 'error': params['error']}

    answer = await _call(token, 'createInvoiceLink', params, timeout)

    return {'ok': answer['ok'], 'link': str(answer['result'] or '') if answer['ok'] else '',
            'error': answer['error']}


def telegram_stars_checkout(update: dict) -> dict | None:
    """Parse the "user presses Pay" update (`pre_checkout_query`); not it — `None`.

    Search: parse the pay button press, pre checkout query of a payment, did the user press pay

    Returns:
        `{'query_id', 'user_id', 'amount', 'currency', 'payload'}` — what is
        needed to decide whether to accept the payment and answer
        `telegram_stars_checkout_answer`.
    """
    query = (update or {}).get('pre_checkout_query')
    if not isinstance(query, dict):
        return None

    return {'query_id': str(query.get('id') or ''),
            'user_id': int((query.get('from') or {}).get('id') or 0),
            'amount': int(query.get('total_amount') or 0),
            'currency': str(query.get('currency') or ''),
            'payload': str(query.get('invoice_payload') or '')}


async def telegram_stars_checkout_answer(token: str, query_id: str, ok: bool = True,
                                         error: str = '', *, timeout: float = 5.0) -> dict:
    """Answer `pre_checkout_query`: accept the payment or refuse with words.

    Search: answer pre checkout accept or refuse, approve a telegram payment, decline a payment with words

    Args:
        query_id: `query_id` from `telegram_stars_checkout`.
        ok: accept the payment.
        error: on refusal — the text the user will see ("the product is out of stock").

    Returns:
        `{'ok': bool, 'error': str}`.

    ⚠⚠ **10 seconds** for the answer (`TELEGRAM_STARS_CHECKOUT_DEADLINE`). The
    check here is fast: the order exists, the price matches. Long work (a run,
    generation) — after `successful_payment`, otherwise the payment fails on timeout.

    ⚠ "Yes" here is not money: see `telegram_stars_payment`.
    """
    if not ok and not error:
        return {'ok': False, 'error': 'refusal without text: Telegram requires error_message'}

    params = {'pre_checkout_query_id': query_id, 'ok': bool(ok)}
    if not ok:
        params['error_message'] = error

    answer = await _call(token, 'answerPreCheckoutQuery', params, timeout)

    return {'ok': answer['ok'], 'error': answer['error']}


def telegram_stars_payment(update: dict) -> dict | None:
    """Parse the successful payment update (`successful_payment`) — the only confirmation of money.

    Search: parse the successful payment update, the only confirmation money arrived, successful payment of stars

    Accepts the whole update (`{'message': {…}}`) or the message itself.

    Returns:
        `{'charge_id', 'user_id', 'chat_id', 'amount', 'currency', 'payload'}` or
        `None` if the update has no payment. `charge_id` is the key for a refund
        and for idempotent crediting.

    ⚠⚠ Credit by `charge_id` with a unique key: Telegram sends the update again
    if the bot did not acknowledge it in time (restart in the middle of handling).
    """
    message = (update or {}).get('message', update) or {}
    paid = message.get('successful_payment') if isinstance(message, dict) else None
    if not isinstance(paid, dict):
        return None

    return {'charge_id': str(paid.get('telegram_payment_charge_id') or ''),
            'user_id': int((message.get('from') or {}).get('id') or 0),
            'chat_id': int((message.get('chat') or {}).get('id') or 0),
            'amount': int(paid.get('total_amount') or 0),
            'currency': str(paid.get('currency') or ''),
            'payload': str(paid.get('invoice_payload') or '')}


async def telegram_stars_refund(token: str, user_id: int, charge_id: str,
                                *, timeout: float = 20.0) -> dict:
    """Return stars for a payment to the user — the service did not work out, the order is cancelled.

    Search: refund stars to a user, return stars for a cancelled order, give back a payment in stars

    Args:
        user_id: who paid (`user_id` from `telegram_stars_payment`).
        charge_id: `charge_id` from `telegram_stars_payment`.

    Returns:
        `{'ok': bool, 'error': str}`.

    ⚠ Telegram rejects a repeated refund of the same payment
    (`CHARGE_ALREADY_REFUNDED`): this is `ok=False`, but the money is already
    with the user — mark the refund in your records on the first success and do
    not call a second time.
    """
    answer = await _call(token, 'refundStarPayment',
                         {'user_id': int(user_id), 'telegram_payment_charge_id': charge_id},
                         timeout)

    return {'ok': answer['ok'], 'error': answer['error']}


async def telegram_stars_balance(token: str, *, timeout: float = 20.0) -> dict:
    """How many stars are on the bot's account now — reconciliation with your own records.

    Search: how many stars the bot holds, stars balance reconciliation, how much did the bot earn in stars

    Returns:
        `{'ok': bool, 'amount': int, 'error': str}` — whole stars; the fractional
        part (`nanostar_amount`) is discarded.
    """
    answer = await _call(token, 'getMyStarBalance', {}, timeout)
    result = answer['result'] if isinstance(answer['result'], dict) else {}

    return {'ok': answer['ok'], 'amount': int(result.get('amount') or 0),
            'error': answer['error']}


async def telegram_stars_transactions(token: str, offset: int = 0, limit: int = 100,
                                      *, timeout: float = 20.0) -> dict:
    """Bot stars journal: receipts and refunds, from new to old — for reconciliation with the database.

    Search: stars receipts and refunds journal, stars transactions for reconciliation, ledger of the bot star income

    Args:
        offset: how many records to skip (paging).
        limit: how many to return, 1–100.

    Returns:
        `{'ok': bool, 'transactions': [{'id', 'amount', 'date', 'user_id',
        'kind'}], 'error': str}`; `kind` — `in` (arrived from a user) or `out`
        (left: refund, withdrawal). An incoming `id` equals the payment's `charge_id`.
    """
    answer = await _call(token, 'getStarTransactions',
                         {'offset': max(0, int(offset)), 'limit': max(1, min(100, int(limit)))},
                         timeout)
    result = answer['result'] if isinstance(answer['result'], dict) else {}

    return {'ok': answer['ok'],
            'transactions': [_transaction(row) for row in result.get('transactions') or []],
            'error': answer['error']}


def main() -> None:
    """CLI: python -m telegram_.telegram_stars balance|transactions|link — token from TELEGRAM_BOT_TOKEN.

    Search: telegram stars from the command line, stars balance and link as cli, run the stars tool
    """
    parser = ToolArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('balance', help='stars on the bot account')
    p_tx = sub.add_parser('transactions', help='journal of receipts and refunds')
    p_tx.add_argument('--offset', type=int, default=0)
    p_tx.add_argument('--limit', type=int, default=20)
    p_link = sub.add_parser('link', help='invoice link (check price and look)')
    p_link.add_argument('title')
    p_link.add_argument('amount', type=int)
    p_link.add_argument('--description', default='')
    p_link.add_argument('--payload', default='cli-test')
    args = parser.parse_args()

    token = config_get(TELEGRAM_STARS_TOKEN_ENV, '')
    if not token:
        raise SystemExit(f'no {TELEGRAM_STARS_TOKEN_ENV} in environment or .env')

    if args.cmd == 'balance':
        result = asyncio.run(telegram_stars_balance(token))
    elif args.cmd == 'transactions':
        result = asyncio.run(telegram_stars_transactions(token, args.offset, args.limit))
    else:
        result = asyncio.run(telegram_stars_invoice_link(
            token, args.title, args.description or args.title, args.payload, args.amount))

    print(json_out(result))


# ── implementation details ──────────────────────────────────────────────────

async def _call(token: str, method: str, params: dict, timeout: float) -> dict:
    """One Bot API call: `{'ok', 'result', 'error'}`, no token in the error text.

    ⚠ The error text is assembled from the Bot API `description` or the
    exception type, but not from `str(exc)`: httpx has the request address
    there, and the address contains the token.
    """
    if not token:
        return {'ok': False, 'result': None, 'error': 'no bot token'}

    url = f'{TELEGRAM_STARS_API}/bot{token}/{method}'
    try:
        async with httpx.AsyncClient(timeout=timeout) as http:
            response = await http.post(url, json=params)
    except httpx.TimeoutException:
        return {'ok': False, 'result': None, 'error': f'{method}: no response within {timeout:g} s'}
    except httpx.HTTPError as exc:
        return {'ok': False, 'result': None, 'error': f'{method}: {type(exc).__name__}'}

    try:
        body = response.json()
    except ValueError:
        return {'ok': False, 'result': None,
                'error': f'{method}: response is not JSON (HTTP {response.status_code})'}

    if not body.get('ok'):
        return {'ok': False, 'result': None,
                'error': f"{method}: {body.get('description') or response.status_code}"}

    return {'ok': True, 'result': body.get('result'), 'error': ''}


def _invoice_params(title: str, description: str, payload: str, amount: int,
                    label: str, photo_url: str) -> dict:
    """Invoice body for sendInvoice/createInvoiceLink — or `{'error'}` before going to the network.

    ⚠ `provider_token` is not passed at all: for `XTR` it must be empty, and
    Telegram rejects any non-empty one. The price is exactly one line: stars do
    not accept several lines.
    """
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
        return {'error': f'price in stars must be an integer >= 1, got {amount!r}'}
    size = len((payload or '').encode('utf-8'))
    if not 1 <= size <= TELEGRAM_STARS_PAYLOAD_MAX:
        return {'error': f'payload must be 1–{TELEGRAM_STARS_PAYLOAD_MAX} bytes, got {size}'}
    if not title or not description:
        return {'error': 'invoice needs title and description'}

    params = {'title': title, 'description': description, 'payload': payload,
              'currency': TELEGRAM_STARS_CURRENCY,
              'prices': [{'label': label or title, 'amount': amount}]}
    if photo_url:
        params['photo_url'] = photo_url

    return params


def _transaction(row: dict) -> dict:
    """Stars journal row in flat form: who, how much, when, which direction."""
    source = row.get('source') or {}
    receiver = row.get('receiver') or {}
    party = source or receiver

    return {'id': str(row.get('id') or ''), 'amount': int(row.get('amount') or 0),
            'date': int(row.get('date') or 0),
            'user_id': int((party.get('user') or {}).get('id') or 0),
            'kind': 'in' if source else 'out'}


if __name__ == '__main__':
    main()
