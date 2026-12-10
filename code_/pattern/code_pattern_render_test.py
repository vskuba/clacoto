"""Тесты `code_pattern_render`: блок-схема состава инстанса паттерна (текст Mermaid).

Здесь — чистый текст схемы по инстансу и фактам (без разбора): роли узлов, рёбра и их метки
по каждому виду карты. Отрисовка на странице и JS-крюк — в `code_pattern_test`.
"""
from code_.pattern.code_pattern_render import code_pattern_render_diagram

STRATEGY = {'id': 'strategy', 'name_ru': 'Стратегия', 'name_en': 'Strategy', 'confidence': 'high',
            'classes': ['ApiAuthenticator', 'UserProviderInterface'],
            'evidence': [{'text': 'контекст держит стратегию UserProviderInterface (≥2 взаимозаменяемых реализации)'},
                         {'text': 'стратегия внедряется конструктором — алгоритм меняется на входе'}]}
IMPLS = {'classes': {'ApiAuthenticator': [], 'UserProviderInterface': [],
                     'AdminUserProvider': ['UserProviderInterface'],
                     'BackOfficeUserProvider': ['UserProviderInterface']}}


def test_strategy_diagram_composition():
    """Стратегия: контекст --держит(из улики)--> контракт, пунктир «реализации» на потомков контракта."""
    diagram = code_pattern_render_diagram(STRATEGY, IMPLS)
    assert diagram.startswith('%%{init:') and 'flowchart LR' in diagram
    for name in ('ApiAuthenticator', 'UserProviderInterface', 'AdminUserProvider', 'BackOfficeUserProvider'):
        assert name in diagram, f'класса {name} в схеме нет'
    assert 'роль: контекст' in diagram and 'роль: контракт' in diagram and 'роль: реализации' in diagram
    assert '-- "внедряется конструктором" -->' in diagram, 'метки ребра из улики нет'
    assert '-.реализации.->' in diagram, 'пунктирных рёбер реализаций нет'
    assert 'classDef pctx' in diagram and 'class n1 pcontract' in diagram


def test_singleton_chain_repository_roles():
    """Синглтон — класс и экземпляр; цепочка — обработчики «следующий»; репозиторий — сущность по суффиксу."""
    single = code_pattern_render_diagram({'id': 'singleton', 'name_ru': 'Одиночка', 'classes': ['Logger'],
                                          'evidence': []}, None)
    assert 'роль: класс' in single and 'роль: экземпляр' in single and '-- "единственный экземпляр" -->' in single
    chain = code_pattern_render_diagram({'id': 'chain_of_responsibility', 'name_ru': 'Цепочка',
                                         'classes': ['A', 'B', 'C'], 'evidence': []}, None)
    assert chain.count('роль: обработчик') == 3 and chain.count('-- "следующий" -->') == 2
    repo = code_pattern_render_diagram({'id': 'repository', 'name_ru': 'Репозиторий',
                                        'classes': ['PaymentDataRepository'], 'evidence': []}, None)
    assert 'PaymentData<br/>роль: сущность' in repo and '-- "читает/пишет" -->' in repo


def test_labels_are_syntax_safe_and_empty_gives_nothing():
    """Имя класса с ломными символами не рвёт Mermaid; пустой инстанс — пустая схема."""
    tricky = code_pattern_render_diagram({'id': 'member', 'name_ru': 'Участник',
                                          'classes': ['A"B|C'], 'evidence': []}, None)
    assert 'A B C<br/>роль: участник' in tricky
    assert code_pattern_render_diagram({'id': 'strategy', 'classes': [], 'evidence': []}) == ''


def test_without_facts_diagram_loses_impls_only():
    """Без фактов (род не передан) схема остаётся: носитель и контракт на месте, узлов реализаций нет."""
    diagram = code_pattern_render_diagram(STRATEGY, None)
    assert 'ApiAuthenticator' in diagram and 'UserProviderInterface' in diagram
    assert 'AdminUserProvider' not in diagram and 'class n1 pcontract' in diagram
