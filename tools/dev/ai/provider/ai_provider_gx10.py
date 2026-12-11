"""
GX10 — локальная модель на vLLM (раньше сервером был llama.cpp).

Три особенности, и все не сводятся к общему случаю.

**Сервер строг к имени модели.** vLLM знает только имя, под которым поднял
модель, — `qwen3.8-flash-next` (`GX10_MODEL` в `~/.claude/gx10.env`); на
реестровый хвост `qwen-large` отвечает 404, которого llama.cpp не показывал
вовсе — он принимал любое. Отсюда `raw_model`: в тело запроса идёт
`GX10_<РАЗМЕР>_MODEL`, иначе `GX10_MODEL`, иначе имя из реестра как есть.
Адрес по-прежнему на каждый размер свой (`GX10_LARGE_API_URL`,
`GX10_VISION_API_URL`); ключ тоже сперва свой по размеру
(`GX10_<РАЗМЕР>_API_KEY`), а без переопределения — общий `GX10_API_KEY`:
на ферму с vLLM переезжают раньше остальных, и её ключ отличается от ключа
llama.cpp-серверов, а отвечать с проды обе должны одновременно.

**Размышления переключаются не полем запроса, а аргументом шаблона чата** —
`chat_template_kwargs.enable_thinking`. Шаблон Qwen под vLLM его понимает:
проверено живьём — с `false` ответ непустой и `reasoning` пуст, с `true`
модель размышляет (на малом бюджете — `content: null` при непустом `reasoning`).
Профиля этой модели в pydantic-ai нет, и единый ключ `thinking` до неё не
доехал бы: библиотека сочла бы, что модель размышлять не умеет, и убрала
настройку.

Отсюда же правило значения: передаём всегда, обе стороны. У шаблона своё
умолчание, и «не передали» здесь означает не «выключено», а «как решит модель».
Поэтому смотрим на `thinking` — просьбу шага с учётом запрета, — а не на один
только запрет, как у соседей.

**Грамматика ответа (GBNF) едет обоим стекам сразу.** Поля такого в
pydantic-ai нет, грамматика идёт в `extra_body`, и полей под неё там два:
`grammar` — поле llama.cpp, `structured_outputs: {'grammar': …}` — поле vLLM.
Незнакомого поля сервер не отвергает, но и не применяет — каждый живёт своим,
и в смешанном парке только пара держит грамматику живой на обеих стеках:
один `grammar` на vLLM означал, что грамматика спит (проверено живьём: с
грамматикой, разрешающей одно «pong», модель вернула «Pong»). С грамматикой
дополнительно гасится thinking: reasoning-блок в грамматику не влезает, и с
размышлениями модель возвращает пустой `content` (замер на ноде).

Рядом с переключателем каждый запрос везёт потолок размышлений —
`thinking_token_budget` (константа `AI_PROVIDER_GX10_THINKING_BUDGET`). При
llama.cpp тот же потолок держали серверным флагом `--reasoning-budget 256`,
под vLLM это поле запроса, своё на каждый запрос. Ключ едет всегда, на обе
стеки: vLLM им ограничивает внутренний монолог, llama.cpp незнакомое поле
проходит молча.

Практический повод: с включёнными размышлениями эта модель тратит на внутренний
монолог весь бюджет ответа и возвращает пустой `content`. По той же причине
`enable_thinking: false` зашит в `~/.claude/bin/gx10`.
"""
from pydantic_ai import ModelSettings
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from ai.framework.ai_framework_model import AiFrameworkModel
from ai.provider.ai_provider import AiProvider
from config.config import config_get

# Потолок размышлений на запрос: под vLLM — поле `thinking_token_budget`,
# при llama.cpp та же величина жила серверным флагом `--reasoning-budget 256`.
# llama.cpp незнакомое поле не заметит, поэтому ключ едет всегда, а не только
# под vLLM: смешанный парк переживает переезд без разницы в поведении.
AI_PROVIDER_GX10_THINKING_BUDGET = 256


class AiProviderGx10(AiProvider):
    """
    Стратегия локальной модели на GX10: vLLM, раньше — llama.cpp.

    Отличия от общего случая — в шапке файла: строгость к имени модели,
    размышления аргументом шаблона чата с потолком `AI_PROVIDER_GX10_THINKING_BUDGET`
    на каждый запрос и грамматика, которая едет обоим стекам сразу.
    """

    name = 'gx10'

    # Модель крутится на нашей машине (vLLM на GX10) — одна карта на все роли.
    local = True

    def model_get(self, model_name: str, framework_model: AiFrameworkModel) -> Model:
        """
        Собрать модель: thinking и потолок размышлений — в каждый запрос,
        грамматику — в оба адресата сразу.

        `thinking_token_budget` везётся всегда: под vLLM это поле запроса,
        при llama.cpp тот же потолок держали флагом сервера, а незнакомое
        поле тот проходит молча. С грамматикой thinking гасится: reasoning-блок
        в грамматику не влезает, и с размышлениями модель возвращает пустой
        `content` (замер на ноде). Ключ к адресу — сперва свой по размеру
        (`GX10_<РАЗМЕР>_API_KEY`, как у `gx10/qwen4` на vLLM), без переопределения —
        общий `GX10_API_KEY`.
        """
        provider = OpenAIProvider(
            base_url=config_get(f'{self.name.upper()}_{self._size(model_name)}_API_URL'),
            api_key=config_get(f'{self.name.upper()}_{self._size(model_name)}_API_KEY')
                    or config_get(self.name.upper() + '_API_KEY'),
            http_client=self.http_client,
        )

        extra_body: dict = {
            'chat_template_kwargs': {'enable_thinking': framework_model.thinking},
            'thinking_token_budget': AI_PROVIDER_GX10_THINKING_BUDGET,
        }

        if framework_model.gbnf_grammar:
            # Грамматика и размышления в одном ответе не живут: thinking-блок в
            # грамматику не влезает, и с включёнными размышлениями модель возвращает
            # пустой `content` (замер на ноде). Куда идёт грамматика, там thinking
            # гасится — независимо от просьбы шага.
            extra_body['chat_template_kwargs']['enable_thinking'] = False
            # Один текст — в два поля: `grammar` понимает llama.cpp,
            # `structured_outputs` — vLLM. Каждый чужое поле проходит молча,
            # так грамматика работает на обеих стеках смешанного парка.
            extra_body['grammar'] = framework_model.gbnf_grammar
            extra_body['structured_outputs'] = {'grammar': framework_model.gbnf_grammar}

        return OpenAIChatModel(
            self.raw_model(model_name),
            provider=provider,
            settings=ModelSettings(extra_body=extra_body),
        )

    def raw_model(self, model_name: str) -> str:
        """
        Имя, которое знает сервер: `GX10_<РАЗМЕР>_MODEL`, иначе `GX10_MODEL`.

        vLLM принимает только имя, под которым поднял модель, и на реестровое
        отвечает 404; переопределение по размеру даёт той модели, что сидит на
        своём порту, своё имя, а `GX10_MODEL` — общее на машину. Ни одной
        переменной нет — остаётся имя из реестра, как было при llama.cpp.
        """
        return str(config_get(f'{self.name.upper()}_{self._size(model_name)}_MODEL')
                   or config_get(self.name.upper() + '_MODEL')
                   or model_name)

    def raw_endpoint(self, model_name: str) -> tuple[str, str]:
        """
        Адрес свой на каждый размер модели — то же правило, что и при сборке.

        Ключ — тоже сперва по размеру (`GX10_<РАЗМЕР>_API_KEY`), и лишь когда
        переопределения нет — общий `GX10_API_KEY`: машина раньше была одна и
        ключ был один, но переехавшая на vLLM ферма заводит свой, и с проды
        обе должны отвечать разом.
        """
        return (str(config_get(f'{self.name.upper()}_{self._size(model_name)}_API_URL') or ''),
                str(config_get(f'{self.name.upper()}_{self._size(model_name)}_API_KEY')
                    or config_get(self.name.upper() + '_API_KEY') or ''))

    def raw_body_no_thinking(self) -> dict:
        """
        Размышления гасит аргумент шаблона чата, а не поле запроса (так же было и
        при llama.cpp, и под vLLM шаблон Qwen его понимает).

        Значение передаём явно: у шаблона своё умолчание, и «не передали» здесь
        означает не «выключено», а «как решит модель». Проверено живьём на vLLM —
        с `false` ответ непустой, с `true` на малом бюджете — пустой `content`
        при непустом `reasoning`.
        """
        return {'chat_template_kwargs': {'enable_thinking': False}}

    @staticmethod
    def _size(model_name: str) -> str:
        """Размер модели из хвоста имени: `qwen-medium` -> `MEDIUM`, он же часть адреса."""
        return model_name.split('-')[-1].upper()
