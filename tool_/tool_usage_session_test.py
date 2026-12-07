from tool_.tool_usage import TOOL_USAGE_SESSION_ENV, tool_usage_log
from tool_.tool_usage_session import tool_usage_session_counts


def test_counts_by_session_from_environment(tmp_path, monkeypatch):
    path = tmp_path / 'u.jsonl'
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    for name in TOOL_USAGE_SESSION_ENV:
        monkeypatch.delenv(name, raising=False)  # «без сессии — ничья» требует чистого окружения консоли
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's1')
    tool_usage_log('run', 'cai', str(path), name='a_.a_x', rc=0, sec=1)
    tool_usage_log('run', 'cai', str(path), name='a_.a_x', rc=2, sec=1)
    tool_usage_log('find', 'cai', str(path), query='q', hits=[])
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    tool_usage_log('run', 'cai', str(path), name='b_.b_y', rc=0, sec=1)  # без сессии — ничья
    path.open('a').write('мусор\n')
    assert tool_usage_session_counts(str(path)) == {
        's1': {'runs': 2, 'finds': 1, 'failed': 1, 'recipes': 0, 'tools': {'a_.a_x': 2},
               'projects': {'cai': {'a_.a_x': 2}}}}


def test_missing_journal_is_empty(tmp_path):
    assert tool_usage_session_counts(str(tmp_path / 'нет.jsonl')) == {}


def test_overall_counts_everyone_within_days(tmp_path):
    from tool_.tool_usage_session import tool_usage_session_overall
    path = tmp_path / 'u.jsonl'
    path.write_text('\n'.join([
        '{"t": 1, "kind": "run", "name": "old_.old", "rc": 0}',
        '{"t": 9999999999, "kind": "run", "name": "a_.a_x", "rc": 1, "session": "s1"}',
        '{"t": 9999999999, "kind": "run", "name": "a_.a_x", "rc": 0}',
        '{"t": 9999999999, "kind": "run", "name": "b_.b_y", "rc": 0}',
        '{"t": 9999999999, "kind": "find", "query": "q"}']) + '\n')
    assert tool_usage_session_overall(str(path), days=7) == {
        'runs': 3, 'finds': 1, 'failed': 1, 'recipes': 0, 'tools': {'a_.a_x': 2, 'b_.b_y': 1},
        'projects': {'?': {'a_.a_x': 2, 'b_.b_y': 1}}, 'days': 7}


def test_projects_split_shared_layer_last(tmp_path, monkeypatch):
    """Подсказка: инструменты проекта сверху, общего слоя (`py_modules`) — ниже."""
    import json as _json
    from tool_.tool_usage_session import tool_usage_session_counts
    journal = tmp_path / 'usage.jsonl'
    rows = [{'t': 1, 'kind': 'run', 'project': 'py_modules', 'name': 'web_.web_shot', 'session': 's'}] * 3 + \
           [{'t': 1, 'kind': 'run', 'project': 'cai', 'name': 'db_.db_query', 'session': 's'}]
    journal.write_text(''.join(_json.dumps(row) + '\n' for row in rows))
    item = tool_usage_session_counts(str(journal))['s']
    assert list(item['projects']) == ['cai', 'py_modules']
    assert item['projects']['py_modules'] == {'web_.web_shot': 3} and item['runs'] == 4


def test_recipe_records_count_into_recipes_not_tools(tmp_path, monkeypatch):
    """Показанный рецепт — «℞»; в запуски, поиски и топ инструментов он не входит.

    Показ двух рецептов в одном ответе — две записи, +2. Записи прежних видов
    (`run`/`find`) считаются ровно как раньше: колонка «⚒» от новых записей не плывёт.
    """
    journal = tmp_path / 'usage.jsonl'
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's1')
    tool_usage_log('run', 'cai', str(journal), name='a_.a_x', rc=0, sec=1)
    tool_usage_log('find', 'cai', str(journal), query='q', hits=[])
    tool_usage_log('recipe', 'cai', str(journal), recipe='tool_.chain:цепочка', root='/py_modules')
    tool_usage_log('recipe', 'cai', str(journal), recipe='db_.chain:дамп', root='/py_modules')
    item = tool_usage_session_counts(str(journal))['s1']
    assert item['runs'] == 1 and item['finds'] == 1 and item['failed'] == 0
    assert item['recipes'] == 2
    assert item['tools'] == {'a_.a_x': 1} and item['projects'] == {'cai': {'a_.a_x': 1}}


def test_recipe_records_without_session_are_nobody(tmp_path):
    """Рецепт без номера сессии — ничей, как запуск из ручного терминала."""
    import json as _json
    from tool_.tool_usage_session import tool_usage_session_counts
    journal = tmp_path / 'usage.jsonl'
    journal.write_text(_json.dumps({'t': 1, 'kind': 'recipe', 'project': 'cai',
                                    'recipe': 'x', 'root': '/'}) + '\n')
    assert tool_usage_session_counts(str(journal)) == {}


def test_service_modules_are_not_runs(tmp_path):
    """Служебные модули поиска и диагностики — не запуски: диагностика не работа инструментами,
    а находка уже учтена в `finds` (поиск пишет журнал сам). Старые записи чистятся тем же правилом."""
    import json as _json
    from tool_.tool_usage_session import tool_usage_session_counts
    journal = tmp_path / 'usage.jsonl'
    rows = [{'t': 1, 'kind': 'run', 'name': name, 'session': 's1', 'project': 'py_modules'}
            for name in ('tool_.tool_usage', 'tool_.tool_usage_bash', 'tool_.tool_usage_session',
                         'tool_.tool_find', 'tool_.recipe.tool_recipe_store')] + \
           [{'t': 1, 'kind': 'run', 'name': 'web_.web_shot', 'session': 's1', 'project': 'py_modules'},
            {'t': 1, 'kind': 'find', 'query': 'q', 'session': 's1', 'project': 'py_modules'}]
    journal.write_text(''.join(_json.dumps(row) + '\n' for row in rows))
    item = tool_usage_session_counts(str(journal))['s1']
    assert item['runs'] == 1 and item['finds'] == 1 and item['failed'] == 0
    assert item['tools'] == {'web_.web_shot': 1} and item['projects'] == {'py_modules': {'web_.web_shot': 1}}
