"""`hello_world_test`: приветствие по алфавиту имени; пример теста рядом с модулем."""
from hello_.hello_world import hello_world_greet


def test_hello_world_greet_cyrillic():
    assert hello_world_greet('Вася') == 'Привет, Вася!'


def test_hello_world_greet_latin():
    assert hello_world_greet('Ann') == 'Hello, Ann!'
