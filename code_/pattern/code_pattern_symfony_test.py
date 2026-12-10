"""Тесты Symfony-диалектов детектора: голосовалки, подписчики, компайл-пассы, сериализаторы,
конфиг контейнера.

Отдельно от базового сниппета: здесь проверяется покрытие диалектов, которые в чистом GoF-коде не
встречаются — контракт вне дерева (`implements UserProviderInterface`), теги контейнера
(`findTaggedServiceIds`), конфиг `services.yaml` с ключами `factory:`/`decorates:`. Негативы —
именной подписчик и «чекер» без структуры: только подсказка, не инстанс. Живой код не читается.
"""
import tempfile
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from code_.map.code_map_parse import code_map_parse  # noqa: E402
from code_.pattern.code_pattern_detect import code_pattern_detect  # noqa: E402


def _detect(files: dict) -> dict:
    """Разобрать сниппеты во временном дереве (с путями в подкаталоги) и вернуть результат.

    Детекция — внутри временного каталога: конфиг-дискавери ходит по диску вверх от исходников.
    """
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            target = Path(tmp, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding='utf-8')
        facts = code_map_parse([tmp])
        texts = {path: Path(path).read_text(encoding='utf-8') for path in facts['paths']}
        return code_pattern_detect(facts, texts)


def _instances(found: dict) -> set:
    return {item['id'] for item in found['instances']}


def test_voters_are_strategy():
    """Голосовалки: две реализации контракта доступа + держатель — стратегия (в т.ч. по вендорскому
    контракту, объявленному вне дерева)."""
    found = _detect({'voters.php': '''<?php
interface VoterInterface { public function vote($token, string $attribute, $object): int; }
class TokenVoter implements VoterInterface {
    public function vote($token, string $attribute, $object): int { return 1; }
}
class ScopeVoter implements VoterInterface {
    public function vote($token, string $attribute, $object): int { return -1; }
}
class AccessGuard {
    private VoterInterface $voter;
    public function __construct(VoterInterface $voter) { $this->voter = $voter; }
    public function decide(string $attribute): bool { return $this->voter->vote('', $attribute, null) > 0; }
}
''', 'providers.php': '''<?php
class AdminUserProvider implements UserProviderInterface {
    public function loadUserByIdentifier(string $id): object { return new \\stdClass(); }
}
class BackOfficeUserProvider implements UserProviderInterface {
    public function loadUserByIdentifier(string $id): object { return new \\stdClass(); }
}
class ApiAuthenticator extends AbstractAuthenticator {
    private UserProviderInterface $provider;
    public function __construct(UserProviderInterface $provider) { $this->provider = $provider; }
    public function authenticate(): object { return $this->provider->loadUserByIdentifier('api'); }
}
'''})
    assert 'strategy' in _instances(found)


def test_event_subscriber_is_observer():
    """Подписчик событий: EventSubscriberInterface + getSubscribedEvents — наблюдатель (диалект)."""
    found = _detect({'subscriber.php': '''<?php
class AuditSubscriber implements EventSubscriberInterface {
    public static function getSubscribedEvents(): array {
        return ['kernel.request' => ['onRequest', 128], 'audit.done' => 'onAudit'];
    }
    public function onRequest(object $event): void {}
    public function onAudit(object $event): void {}
}
'''})
    instances = _instances(found)
    assert 'observer_via_listeners' in instances or 'observer' in instances


def test_compiler_pass_is_chain_registry_strategy():
    """Компайл-пасс: этап конвейера сборки, сервис-локатор по тегу и стратегии по ключу тега."""
    found = _detect({'pass.php': '''<?php
class ProcessorCompilerPass implements CompilerPassInterface {
    public function process(ContainerBuilder $container): void {
        foreach ($container->findTaggedServiceIds('app.processor') as $id => $attributes) {
            $definition = $container->getDefinition('app.registry');
            $definition->addMethodCall('addProcessor',
                [new Reference($id), $attributes[0][self::ATTRIBUTE_NAME]]);
        }
    }
}
'''})
    instances = _instances(found)
    assert 'chain_of_responsibility' in instances
    assert 'registry' in instances
    assert 'strategy_via_tagged_services' in instances or 'strategy' in instances


def test_processor_middleware_stack():
    """Процессоры swarrot: ≥2 звена одного контракта — цепочка; конфигуратор звена — диалект стека."""
    found = _detect({'processors.php': '''<?php
class CheckPaymentStatusProcessor implements ProcessorInterface {
    public function process(Message $message, array $context): void {}
}
class CryptoCallbackProcessor implements ProcessorInterface {
    public function process(Message $message, array $context): void {}
}
class TraceRefreshProcessorConfigurator implements ProcessorConfiguratorInterface {
    public function getProcessorArguments(Message $message, array $context): array {
        return [TraceRefreshProcessor::class, []];
    }
}
'''})
    instances = _instances(found)
    assert 'chain_of_responsibility' in instances or 'cor_via_middleware_stack' in instances
    assert 'cor_via_middleware_stack' in instances


def test_serializer_handler_is_adapter_and_observer():
    """Хендлер сериализатора: пара serialize/deserialize — адаптер контракта, getSubscribingMethods —
    наблюдатель."""
    found = _detect({'handler.php': '''<?php
class CurrencySerializerHandler implements SubscribingHandlerInterface {
    public static function getSubscribingMethods(): array {
        return [['type' => Currency::class, 'method' => 'serializeCurrencyToJson']];
    }
    public function serializeCurrencyToJson(object $currency): string { return '1.00'; }
    public function deserializeCurrencyFromJson(string $raw): object { return new \\stdClass(); }
}
'''})
    instances = _instances(found)
    assert 'adapter_via_wrappers' in instances or 'adapter' in instances
    assert 'observer_via_listeners' in instances or 'observer' in instances


def test_container_config_factory_and_decorator():
    """Конфиг контейнера: factory: делает из класса фабрику сервиса, decorates: — из обёртки
    декоратор; имена файлов — config/services.yaml рядом с src."""
    found = _detect({
        'src/Api/HttpClientFactory.php': '''<?php
class HttpClientFactory {
    public function createApiClient(string $url): HttpClient { return new HttpClient($url); }
}
''',
        'src/Api/HttpClient.php': '''<?php
class HttpClient implements ClientInterface {
    public function request(string $path): string { return ''; }
}
''',
        'src/Api/LoggingDecorator.php': '''<?php
class LoggingDecorator implements ClientInterface {
    private ClientInterface $inner;
    public function __construct(ClientInterface $inner) { $this->inner = $inner; }
    public function request(string $path): string { return $this->inner->request($path); }
}
''',
        'config/services.yaml': '''services:
    App\\Api\\HttpClientFactory: ~
    App\\Api\\HttpClient:
        factory: ['@App\\Api\\HttpClientFactory', 'createApiClient']
    App\\Api\\LoggingDecorator:
        decorates: App\\Api\\HttpClient
''',
    })
    instances = _instances(found)
    assert 'factory_via_di_container' in instances
    assert 'decorator_via_decoration' in instances or 'decorator' in instances


def test_template_method_via_parent_call():
    """Шаблонный метод без abstract: переопределение с вызовом parent::() сохраняет скелет базы."""
    found = _detect({'sync.php': '''<?php
class BaseCommand {
    public function configure(): void {}
    public function run(): void { $this->configure(); }
}
class SyncCommand extends BaseCommand {
    public function configure(): void { parent::configure(); }
}
'''})
    assert 'template_method' in _instances(found)


def test_symfony_name_heuristics_are_only_hints():
    """Негативы: подписчик и «чекер» одними именами и конфиг без factory:/decorates: — подсказки,
    не инстансы."""
    found = _detect({
        'src/names.php': '''<?php
class ReportSubscriber {
    public function report(): string { return ''; }
}
class CacheChecker {
    public function warm(): void {}
}
''',
        'config/services.yaml': '''services:
    App\\ReportSubscriber: ~
    App\\CacheChecker:
        class: App\\CacheChecker
''',
    })
    instances = _instances(found)
    assert 'observer' not in instances and 'observer_via_listeners' not in instances
    assert 'strategy' not in instances
    assert 'factory_via_di_container' not in instances
    hints = {hint['id']: hint['level'] for hint in found['hints']}
    assert hints.get('observer', hints.get('observer_via_listeners')) == 'warn'
    assert hints.get('strategy') == 'warn'
