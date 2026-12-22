"""Application logging: JSON lines to a rotating file plus a flat stdout copy, trace ids, quieter libraries.

Search: turn on the application log, json log file with rotation and stdout copy, write a line to the log
Documentation: logging_setup

`logging_init` wires file and stdout handlers once at startup; `logger_info` and
`logger_exception` are the two write points every module uses; `logger_reset_trace_id`
marks a new unit of work; `log_request_body` and `log_response_body` are httpx event
hooks that record a call whole and time it.
"""
import json
import logging
import sys
import time
import uuid
from logging.handlers import RotatingFileHandler

import httpx
from pathlib import Path
from pythonjsonlogger.json import JsonFormatter

from clacoto_tools.config_.config_ import config_get

level = logging.INFO
logger: logging.Logger = logging.getLogger()
trace_id: str = str(uuid.uuid4())


def logger_info(msg: str, **kwargs):
    """Write a line to the log — the main way to speak from code.

    Search: write a line to the log, log a message with extra json fields, the main way to speak from code

    Args:
        msg: the message; longer than 50 000 characters it is cut.
        **kwargs: extra fields of the JSON record (request body, headers, status) —
            they go to the file in full and do not reach the flat `docker logs` output.

    ⚠ `trace_id` is taken from the module variable, one per process: parallel
    tasks write under the shared label until `logger_reset_trace_id` changes it.

    ⚠ The name is historical, it has no namespace prefix (`logger_`, not `logging_`).
    Renaming would break neighbouring projects — the name is not touched.
    """
    logger.info(msg[:50000], extra={'trace_id': trace_id} | kwargs)


def logger_exception(msg: str, exc: BaseException | None = None, **kwargs):
    """Writes the exception with a traceback. Called from under an `except`.

    Search: log an exception with a traceback, write the error from an except block, log an exception from gather results

    `logger_info` keeps only the text, and the text does not let you dig to the cause:
    «'NoneType' object has no attribute 'get'» does not show exactly where.
    The exception can also be passed explicitly in `exc=` — when the handling is not
    the current one, e.g. the exception arrived from `asyncio.gather(..., return_exceptions=True)`.

    Outside an `except` the call is still legal and writes without a traceback: `exc_info=True`
    finds `(None, None, None)` there and simply adds nothing silently.
    """
    logger.error(msg[:50000], exc_info=exc if exc is not None else True,
                 extra={'trace_id': trace_id} | kwargs)


def logging_init():
    """Turn on the application log — a file with rotation plus a flat duplicate in stdout.

    Search: turn on the application log, json log file with rotation and stdout copy, log setup at startup

    Called once at startup. The file — `data/log/app.log`, JSON lines, 10 MB each
    with seven backups in reserve; the same stream goes to stdout as flat text, so
    errors are visible in `docker logs` without stepping into the container.

    ⚠ Handlers are **added**, not replaced: a second call will double every
    log line.

    ⚠ `httpx` and `httpcore` are deliberately muted to WARNING: at INFO they print
    the full request address, and the Telegram Bot API puts the token right in the path —
    that is how the secret already landed in the log.
    """
    # Set the minimal logging level for the main logger
    logger.setLevel(level)

    formatter = JsonFormatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(threadName)s %(message)s",
        rename_fields={"levelname": "severity", "asctime": "timestamp"},
        json_ensure_ascii=False
    )

    # The required file handler
    log_handler = RotatingFileHandler(
        _logging_filename_get(),
        maxBytes=10 * 1024 * 1024,
        backupCount=7
    )
    log_handler.setFormatter(formatter)
    logger.addHandler(log_handler)

    # A duplicate in stdout so errors are visible in `docker logs <container>`:
    # without it the only way to learn about a problem is to open data/log/app.log
    # inside the container. The format is flat, not JSON: extra fields (HTTP request
    # bodies, headers) stay only in the file and do not clog the docker output.
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setFormatter(logging.Formatter(
        fmt='%(asctime)s %(levelname)s %(name)s %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    ))
    logger.addHandler(stdout_handler)

    # 3. Third-party library setup
    for lib in [
        "github",
        "urllib3",
        "mcp",
        'pydantic_ai',
        'xai_sdk',
        'stdio_client',
        "mcp.client.stdio",
        "anyio"
    ]:
        lib_logger = logging.getLogger(lib)
        lib_logger.setLevel(level)

    # httpx at INFO prints a line «HTTP Request: METHOD URL status» — and together
    # with it everything that lies in the address itself. The Telegram Bot API puts
    # the token right in the path (`/bot<token>/sendMessage`), so every bot call laid
    # the secret into `data/log/app.log`, into `docker logs`, and into the output of
    # cron jobs. Caught on the daily log-cleanup report of Cronicle.
    #
    # The diagnostic value of this line is small: the response code is visible at the
    # call site anyway, and request bodies are written by the `log_request_body` /
    # `log_response_body` hooks where they are needed. The library's own errors do not
    # go anywhere at WARNING.
    for lib in ("httpx", "httpcore"):
        logging.getLogger(lib).setLevel(logging.WARNING)

    logger_info('📝 logging enabled', status='ready')


async def log_request_body(request: httpx.Request):
    """httpx hook: write the outgoing request whole — method, address, headers, body.

    Search: log the outgoing http request whole, httpx hook that writes request headers and body, what did we send to the api

    Hung on the client as `event_hooks={'request': [log_request_body]}`.

    Args:
        request: the request that is about to go out.

    ⚠ Adds a `Datetime` header with a timestamp to the request — `log_response_body`
    counts the duration from it. Without this hook there is no duration.

    ⚠ The body is written **as is**, together with keys and passwords if they lie in it.
    Hang it only where this is consciously needed.
    """
    request.headers['Datetime'] = str(int(time.time()))

    body = await request.aread()
    logger_info(
        f"🌐📤 HTTP Request: {request.method} {request.url}\n\n",
        body=body.decode(errors='ignore'),
        headers=dict(request.headers)
    )


async def log_response_body(response: httpx.Response):
    """httpx hook: write the response — status, duration, body, and for an LLM also the dialog.

    Search: log the http response with duration, httpx hook writing status and body, what did the llm answer in the dialog

    Hung as `event_hooks={'response': [log_response_body]}`. A pydantic-ai request
    is recognized by `user-agent`: then the correspondence by roles is additionally
    laid into the log (👤 human, 🧠 model, 🔧 tool) together with the `total_tokens` counter.

    Args:
        response: the response received.

    ⚠ The body is read whole via `aread()` — on a streaming response this materializes it.

    ⚠ The duration is counted from the `Datetime` header set by `log_request_body`:
    without the paired hook it will not be in the record.
    """
    body_response = await response.aread()
    request = response.request

    request_time = None
    if 'Datetime' in request.headers:
        request_time = time.time() - float(request.headers['Datetime'])

    http_status = response.status_code
    http_status_icon = '✅' if http_status == 200 else '⚠️'
    request_time_message = f", request time {request_time:.2f}s" if request_time is not None else ''

    logger_info(
        f"🌐📥 {http_status_icon} HTTP Response: {response.status_code}{request_time_message}",
        body=body_response.decode(errors='ignore'),
        headers=dict(response.headers),
        duration=request_time
    )

    dialog = []
    total_tokens = 0
    if 'user-agent' in request.headers and 'pydantic-ai/' in request.headers['user-agent']:
        try:
            request_json_data = json.loads(request.content)
            if 'messages' in request_json_data:
                messages = request_json_data['messages']

                # Safely try to parse the LLM response JSON
                try:
                    response_json_data = json.loads(body_response.decode(errors='ignore'))
                    if response_json_data.get('choices') and response_json_data['choices'][0].get('message'):
                        messages = messages + [response_json_data['choices'][0]['message']]

                    if response_json_data.get('usage') and response_json_data['usage'].get('total_tokens'):
                        total_tokens = response_json_data['usage']['total_tokens']
                except json.JSONDecodeError:
                    # If the server returned not JSON (a gateway/network error), simply do not add the response to the dialog
                    pass

                for m in messages:
                    role = '🧠' if m['role'] == 'assistant' else ('🔧' if m['role'] == 'tool' else '👤')
                    replica = m.get('reasoning') or m.get('content') or ''
                    tool_calls = []
                    if 'tool_calls' in m and m['tool_calls']:
                        for tc in m['tool_calls']:
                            tool_calls.append(f"🔧 {tc['function']['name']} -> ({tc['function']['arguments']})")
                    if tool_calls:
                        replica += '\n\n' + '\n'.join(tool_calls)
                    dialog.append(f"\n{role}: {replica}\n")
        except json.JSONDecodeError:
            # In case the outgoing pydantic-ai request itself turns out to be damaged
            pass

    if dialog:
        # the title is a separate string, not a second argument: without concatenation the two
        # literals were glued and the title became the join separator
        title = f"👤-🧠 Current conversation history: {'(total_tokens: ' + str(total_tokens) + ')' if total_tokens > 0 else ''}"
        logger_info(title + '\n' + '\n'.join(dialog))


def logger_reset_trace_id():
    """Start a new end-to-end `trace_id` label — usually at the beginning of request handling.

    Search: start a new trace id, fresh end-to-end log label per request, reset the trace id for the next request

    ⚠ The label lives in the module variable, one per process: the reset is seen by **all**
    tasks, not only the one that made it. Parallel handlers in one process
    overwrite each other's labels.
    """
    global trace_id
    trace_id = str(uuid.uuid4())


def _logging_filename_get() -> str:
    """
    Get the filename for the logs
    """
    filename = '/'.join([
        config_get('data_dir'),
        config_get('log_dir'),
        f'app.log'
    ])
    file_path = Path(filename)
    file_path.parent.mkdir(parents=True, exist_ok=True)

    return filename