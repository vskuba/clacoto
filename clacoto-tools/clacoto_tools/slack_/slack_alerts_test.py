"""Tests for slack_alerts alert parsing and bot-token refresh (no network)."""
import clacoto_tools.slack_.slack_alerts as alerts

FIRING_2 = {'ts': '1795013580.0', 'bot_id': 'B1', 'attachments': [{
    'title': '[FIRING:2] TooManyMessagesInDeadLetterQueueAppProd',
    'text': ('*Alert:* [`prod`] Dead letter queue worker_import_dl filling up\n'
             'Queue: `worker_import_dl`\nNum messages: `1`\n\n'
             '*Alert:* [`prod`] Dead letter queue worker_reports_dl filling up\n'
             'Queue: `worker_reports_dl`\nNum messages: `5`')}]}
FIRING_1 = {'ts': '1795004280.0', 'bot_id': 'B1', 'attachments': [{
    'title': '[FIRING:1] TooManyMessagesInDeadLetterQueueAppProd',
    'text': '*Alert:* x\nQueue: `worker_import_dl`'}]}
RESOLVED = {'ts': '1795100000.0', 'bot_id': 'B1', 'attachments': [{
    'title': '[RESOLVED] TooManyMessagesInDeadLetterQueueAppProd',
    'text': '*Alert:* x\nQueue: `worker_import_dl`'}]}
ELASTALERT = {'ts': '1795060000.0', 'subtype': 'bot_message', 'username': 'elastalert',
              'attachments': [{
                  'title': '[prod] Import Worker Failed',
                  'text': 'Worker `acme-agent` / <https://x|link>\n'
                          'customer email: someone@example.com'}]}
ALERTMANAGER = {'ts': '1795060100.0', 'subtype': 'bot_message', 'username': 'Alertmanager',
                'attachments': [{
                    'title': '[FIRING:1] HttpErrorRate500',
                    'text': 'At least 20 requests got status code 500 within 30 minutes\n'
                            'Queue: `http`  Num messages: `20`'}]}
ALERTMANAGER_BLOCKS = {'ts': '1795060200.0', 'bot_id': 'B3',
                       'blocks': [
                           {'type': 'header', 'text': {'type': 'plain_text',
                                                       'text': '[FIRING:1] DiskWillFill'}},
                           {'type': 'section', 'text': {'type': 'mrkdwn',
                                                        'text': 'Disk will fill up in 4 hours\n'
                                                                'Queue: `disk`'}}]}
LONG_BODY = {'ts': '1795060300.0', 'subtype': 'bot_message', 'username': 'elastalert',
             'attachments': [{'title': '[prod] Long Alert',
                              'text': 'x' * 300 + '\n' + 'y' * 300 + '\n' + 'z' * 300
                                      + '\n' + 'w' * 300}]}
HUMAN = {'ts': '1795000000.0', 'user': 'U1', 'text': 'look at the alerts, here is an email a@b.c'}


def test_slack_alerts_events_split_firing_n_into_alerts():
    """[FIRING:2] with two *Alert:* blocks — two events with different queues."""
    events = alerts.slack_alerts_events([FIRING_2])
    assert [(e['state'], e['subject']) for e in events] == [
        ('FIRING', 'worker_import_dl'), ('FIRING', 'worker_reports_dl')]


def test_slack_alerts_events_elastalert_keeps_only_ticks_of_first_line():
    """For elastalert the subject is the first line's `…` values; the body — up to three
    lines, a link collapsed into its caption; sender — the bot's username."""
    (event,) = alerts.slack_alerts_events([ELASTALERT])
    assert (event['name'], event['subject'], event['sender']) == (
        '[prod] Import Worker Failed', 'acme-agent', 'elastalert')
    assert event['text'] == ['Worker `acme-agent` / link', 'customer email: someone@example.com']
    assert 'https://x' not in ' '.join(event['text'])  # the link is its caption, not the url


def test_slack_alerts_events_alertmanager_attachment_style():
    """Alertmanager: [FIRING:1] in the title, subject — the queue, body — description and labels."""
    (event,) = alerts.slack_alerts_events([ALERTMANAGER])
    assert (event['state'], event['name'], event['subject'], event['sender']) == (
        'FIRING', 'HttpErrorRate500', 'http', 'Alertmanager')
    assert event['text'] == ['At least 20 requests got status code 500 within 30 minutes',
                             'Queue: `http` Num messages: `20`']  # the double space is collapsed


def test_slack_alerts_events_blocks_only_message():
    """A post without attachments, blocks only: the header carries the state, sections — the body."""
    (event,) = alerts.slack_alerts_events([ALERTMANAGER_BLOCKS])
    assert (event['state'], event['name'], event['subject']) == ('FIRING', 'DiskWillFill', 'disk')
    assert event['text'] == ['Disk will fill up in 4 hours', 'Queue: `disk`']


def test_slack_alerts_body_capped_three_lines_160_chars():
    """A long body: no more than three lines, none longer than 160 characters."""
    (event,) = alerts.slack_alerts_events([LONG_BODY])
    assert len(event['text']) <= 3
    assert all(len(line) <= 160 for line in event['text'])
    assert event['text'][0].endswith('…')  # 300 characters truncated with an ellipsis


def test_slack_alerts_event_lines_body_indented_unless_brief():
    """The feed: an event line + indented "sender: body" lines; brief — a single line."""
    events = alerts.slack_alerts_events([ALERTMANAGER])
    lines = alerts.slack_alerts_event_lines(events)
    assert lines[0] == ('11-19 03:48  FIRING   ' + 'HttpErrorRate500'.ljust(50) + ' http')
    assert lines[1] == '    Alertmanager: At least 20 requests got status code 500 within 30 minutes'
    assert lines[2] == '    Alertmanager: Queue: `http` Num messages: `20`'
    assert alerts.slack_alerts_event_lines(events, brief=True) == [lines[0]]


def test_slack_alerts_main_events_header_and_body(tmp_path, monkeypatch, capsys):
    """--events: the "UTC time" header, per event a line and a body with the sender."""
    env = tmp_path / '.env'
    env.write_text('SLACK_BOT_TOKEN=live\nSLACK_BOT_TOKEN_EXPIRES_AT=4102444800\n'
                   'SLACK_CHANNEL_ALERTS_CRITICAL=C1\n')
    monkeypatch.setattr(alerts, 'slack_alerts_history', lambda *a, **k: [ALERTMANAGER])
    assert alerts.slack_alerts_main(['--env-file', str(env), '--events']) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == 'UTC time' and len(out) == 4  # header + event line + two body lines


def test_slack_alerts_main_summary_header_without_body(tmp_path, monkeypatch, capsys):
    """The summary (no --events): the same "UTC time" header, group lines — as before."""
    env = tmp_path / '.env'
    env.write_text('SLACK_BOT_TOKEN=live\nSLACK_BOT_TOKEN_EXPIRES_AT=4102444800\n'
                   'SLACK_CHANNEL_ALERTS_CRITICAL=C1\n')
    monkeypatch.setattr(alerts, 'slack_alerts_history', lambda *a, **k: [ALERTMANAGER])
    assert alerts.slack_alerts_main(['--env-file', str(env)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == 'UTC time' and len(out) == 2
    assert out[1].startswith('11-19 03:48 .. 11-19 03:48  fired=1   resolved=0   FIRING')


def test_slack_alerts_main_without_channel_id_is_refusal(tmp_path, capsys):
    """The env file names no channel — code 1, the reason in stderr, as `SystemExit` said before."""
    env = tmp_path / '.env'
    env.write_text('SLACK_BOT_TOKEN=live\n')
    assert alerts.slack_alerts_main(['--env-file', str(env)]) == 1
    err = capsys.readouterr().err
    assert 'no channel id' in err and 'SLACK_CHANNEL_ALERTS_CRITICAL' in err


def test_slack_alerts_main_token_error_is_refusal(tmp_path, monkeypatch, capsys):
    """A bot-token failure reads as a refusal: code 1, one `error:` line in stderr, no traceback."""
    env = tmp_path / '.env'
    env.write_text('SLACK_BOT_TOKEN=x\nSLACK_CHANNEL_ALERTS_CRITICAL=C1\n')
    monkeypatch.setattr(alerts, 'slack_alerts_bot_token',
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError('no token in env')))
    assert alerts.slack_alerts_main(['--env-file', str(env)]) == 1
    assert 'error: no token in env' in capsys.readouterr().err


def test_slack_alerts_main_empty_channel_names_the_silence(tmp_path, monkeypatch, capsys):
    """A channel without alerts is not a breakage: code 0 and one honest line."""
    env = tmp_path / '.env'
    env.write_text('SLACK_BOT_TOKEN=live\nSLACK_BOT_TOKEN_EXPIRES_AT=4102444800\n'
                   'SLACK_CHANNEL_ALERTS_CRITICAL=C1\n')
    monkeypatch.setattr(alerts, 'slack_alerts_history', lambda *a, **k: [])
    assert alerts.slack_alerts_main(['--env-file', str(env)]) == 0
    assert 'no alerts' in capsys.readouterr().out


def test_slack_alerts_events_skip_human_messages():
    """Human replies are not alerts — their text never reaches the events."""
    assert alerts.slack_alerts_events([HUMAN]) == []


def test_slack_alerts_summary_first_last_repeats_resolved():
    """A group (name, queue): first/last FIRING, repeats, RESOLVED, the final state."""
    rows = alerts.slack_alerts_summary(alerts.slack_alerts_events([FIRING_2, FIRING_1, RESOLVED]))
    dlq = next(r for r in rows if r['subject'] == 'worker_import_dl')
    assert (dlq['first'], dlq['fired'], dlq['resolved'], dlq['state']) == (
        1795004280.0, 2, 1, 'RESOLVED')


def test_slack_alerts_bot_token_live_token_no_refresh(tmp_path, monkeypatch):
    """The token is live — the network is untouched."""
    env = tmp_path / '.env'
    env.write_text('SLACK_BOT_TOKEN=live\nSLACK_BOT_TOKEN_EXPIRES_AT=2000\n')
    monkeypatch.setattr(alerts, 'slack_api_call', lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    assert alerts.slack_alerts_bot_token(str(env), now=1000) == 'live'


def test_slack_alerts_bot_token_refresh_writes_both_halves(tmp_path, monkeypatch):
    """Stale — refresh, the new access and the single-use refresh are written into the file."""
    env = tmp_path / '.env'
    env.write_text('OTHER=1\nSLACK_BOT_TOKEN=old\nSLACK_REFRESH_TOKEN=r1\n'
                   'SLACK_BOT_TOKEN_EXPIRES_AT=100\nSLACK_CLIENT_ID=c\nSLACK_CLIENT_SECRET=s\n')
    calls = []

    def fake(method, token='', params=None, **kw):
        calls.append((method, params['refresh_token']))
        return {'ok': True, 'access_token': 'new', 'refresh_token': 'r2', 'expires_in': 43200}, None

    monkeypatch.setattr(alerts, 'slack_api_call', fake)
    assert alerts.slack_alerts_bot_token(str(env), now=1000) == 'new'
    assert calls == [('oauth.v2.access', 'r1')]
    text = env.read_text()
    assert 'SLACK_BOT_TOKEN=new\n' in text and 'SLACK_REFRESH_TOKEN=r2\n' in text
    assert 'SLACK_BOT_TOKEN_EXPIRES_AT=44200\n' in text and text.startswith('OTHER=1\n')
